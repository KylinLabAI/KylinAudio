//! Audio primitives shared across the SDK: in-memory buffers, WAV parsing /
//! encoding and linear resampling.
//!
//! All heavy audio handling lives here so language wrappers stay thin
//! (`kylin-sdk-architecture.md` §4): wrappers pass bytes in and get bytes out.

use std::io::Cursor;

pub mod registry;

pub use registry::{capabilities_json_cached, CapabilitySpec, CAPABILITIES};

/// A mono 16-bit PCM audio buffer at a fixed sample rate.
#[derive(Clone, Debug, Default)]
pub struct AudioFrame {
    pub pcm: Vec<i16>,
    pub sample_rate: u32,
}

impl AudioFrame {
    /// Build an `AudioFrame` from a slice of 16-bit PCM samples.
    pub fn from_i16(pcm: &[i16], sample_rate: u32) -> Self {
        AudioFrame {
            pcm: pcm.to_vec(),
            sample_rate,
        }
    }

    /// Number of samples in the buffer.
    pub fn len(&self) -> usize {
        self.pcm.len()
    }

    pub fn is_empty(&self) -> bool {
        self.pcm.is_empty()
    }

    /// Duration in milliseconds at this frame's sample rate.
    pub fn duration_ms(&self) -> u64 {
        if self.sample_rate == 0 {
            0
        } else {
            self.pcm.len() as u64 * 1000 / self.sample_rate as u64
        }
    }

    /// Linear-interpolation resample to `target_rate` (mono 16-bit).
    pub fn resample(&self, target_rate: u32) -> AudioFrame {
        resample(&self.pcm, self.sample_rate, target_rate)
    }

    /// Encode as a 16-bit PCM mono WAV byte buffer.
    pub fn to_wav(&self) -> Vec<u8> {
        encode_wav(&self.pcm, self.sample_rate)
    }
}

/// Error returned by audio parsing / synthesis helpers.
#[derive(Debug, Clone, PartialEq, Eq)]
pub struct AudioError(pub String);

impl std::fmt::Display for AudioError {
    fn fmt(&self, f: &mut std::fmt::Formatter<'_>) -> std::fmt::Result {
        write!(f, "{}", self.0)
    }
}

impl std::error::Error for AudioError {}

impl From<std::io::Error> for AudioError {
    fn from(e: std::io::Error) -> Self {
        AudioError(e.to_string())
    }
}

/// In-memory input buffer passed across the C ABI.
#[derive(Clone, Debug)]
pub struct AudioBuffer {
    /// Raw bytes (PCM, WAV container or UTF-8 text depending on `encoding`).
    pub data: Vec<u8>,
    /// Sample rate the caller says the audio is at (0 = derive from container).
    pub sample_rate: u32,
    /// Channel count (0 = derive from container / mono).
    pub channels: u16,
    pub encoding: AudioEncoding,
}

/// How [`AudioBuffer::data`] is encoded.
#[derive(Clone, Copy, Debug, Default, PartialEq, Eq)]
pub enum AudioEncoding {
    /// Raw little-endian 16-bit PCM samples.
    #[default]
    PcmS16Le,
    /// RIFF/WAVE container (16-bit PCM only).
    Wav,
    /// UTF-8 text (TTS input).
    Utf8Text,
}

impl AudioEncoding {
    pub fn from_u32(v: u32) -> Option<Self> {
        match v {
            0 => Some(AudioEncoding::PcmS16Le),
            1 => Some(AudioEncoding::Wav),
            2 => Some(AudioEncoding::Utf8Text),
            _ => None,
        }
    }

    /// C ABI tag (`0` PCM S16LE, `1` WAV, `2` UTF-8 text).
    pub fn as_u32(self) -> u32 {
        match self {
            AudioEncoding::PcmS16Le => 0,
            AudioEncoding::Wav => 1,
            AudioEncoding::Utf8Text => 2,
        }
    }
}

impl AudioBuffer {
    /// Decode to mono 16-bit PCM. WAV containers are parsed; raw PCM is
    /// interpreted using the declared sample rate.
    pub fn decode_pcm(&self) -> Result<AudioFrame, AudioError> {
        match self.encoding {
            AudioEncoding::PcmS16Le => {
                if self.data.len() % 2 != 0 {
                    return Err(AudioError("PCM byte length must be even".into()));
                }
                let sr = if self.sample_rate == 0 {
                    16000
                } else {
                    self.sample_rate
                };
                let samples = self
                    .data
                    .chunks_exact(2)
                    .map(|c| i16::from_le_bytes([c[0], c[1]]))
                    .collect::<Vec<_>>();
                Ok(AudioFrame {
                    pcm: samples,
                    sample_rate: sr,
                })
            }
            AudioEncoding::Wav => parse_wav(&self.data),
            AudioEncoding::Utf8Text => {
                Err(AudioError("text buffer cannot be decoded as audio".into()))
            }
        }
    }

    /// UTF-8 text payload (TTS input).
    pub fn decode_text(&self) -> Result<String, AudioError> {
        String::from_utf8(self.data.clone())
            .map_err(|_| AudioError("buffer is not valid UTF-8 text".into()))
    }
}

/// Parse a 16-bit PCM WAV byte buffer to mono PCM.
///
/// Accepts mono/stereo (stereo is averaged) and any sample rate. Anything
/// else, including compressed formats, is rejected with a clear error.
pub fn parse_wav(data: &[u8]) -> Result<AudioFrame, AudioError> {
    if data.len() < 12 || &data[0..4] != b"RIFF" || &data[8..12] != b"WAVE" {
        return Err(AudioError("not a WAV file".into()));
    }
    let mut pos = 12usize;
    let mut fmt: Option<(u16, u16, u32, u16)> = None; // format, channels, rate, bits
    let mut pcm: Option<&[u8]> = None;
    while pos + 8 <= data.len() {
        let cid = &data[pos..pos + 4];
        let csz = u32::from_le_bytes([data[pos + 4], data[pos + 5], data[pos + 6], data[pos + 7]])
            as usize;
        if pos + 8 + csz > data.len() {
            return Err(AudioError("malformed WAV: truncated chunk".into()));
        }
        let body = &data[pos + 8..pos + 8 + csz];
        if cid == b"fmt " {
            if body.len() < 16 {
                return Err(AudioError("malformed WAV: short fmt chunk".into()));
            }
            let format = u16::from_le_bytes([body[0], body[1]]);
            let channels = u16::from_le_bytes([body[2], body[3]]);
            let rate = u32::from_le_bytes([body[4], body[5], body[6], body[7]]);
            let bits = u16::from_le_bytes([body[14], body[15]]);
            fmt = Some((format, channels, rate, bits));
        } else if cid == b"data" {
            pcm = Some(body);
        }
        pos += 8 + csz + (csz & 1); // chunks are word-aligned
    }
    let (format, channels, rate, bits) =
        fmt.ok_or_else(|| AudioError("malformed WAV: missing fmt chunk".into()))?;
    let pcm = pcm.ok_or_else(|| AudioError("malformed WAV: missing data chunk".into()))?;
    if format != 1 || bits != 16 {
        return Err(AudioError(format!(
            "only 16-bit PCM WAV supported (format={format}, bits={bits})"
        )));
    }
    if channels == 0 || channels > 2 {
        return Err(AudioError(format!(
            "only mono/stereo WAV supported (channels={channels})"
        )));
    }
    let vals = pcm
        .chunks_exact(2)
        .map(|c| i16::from_le_bytes([c[0], c[1]]))
        .collect::<Vec<_>>();
    let samples = if channels == 1 {
        vals
    } else {
        vals.chunks_exact(2)
            .map(|pair| ((pair[0] as i32 + pair[1] as i32) / 2) as i16)
            .collect()
    };
    Ok(AudioFrame {
        pcm: samples,
        sample_rate: rate,
    })
}

/// Parse a 16-bit AIFF / AIFF-C container to mono PCM.
///
/// macOS `NSSpeechSynthesizer` writes AIFF-C (`twos`, big-endian 16-bit PCM), so
/// the system TTS backend decodes that container before re-encoding to WAV.
/// Only uncompressed 16-bit PCM (`NONE` / `twos` / `sowt`) is accepted.
pub fn parse_aiff(data: &[u8]) -> Result<AudioFrame, AudioError> {
    if data.len() < 12 || &data[0..4] != b"FORM" {
        return Err(AudioError("not an AIFF file".into()));
    }
    let form = &data[8..12];
    if form != b"AIFF" && form != b"AIFC" {
        return Err(AudioError("not an AIFF file (bad form type)".into()));
    }
    let mut pos = 12usize;
    let mut channels = 0u16;
    let mut frames = 0u32;
    let mut bits = 0u16;
    let mut rate = 0u32;
    let mut compression = *b"NONE";
    let mut audio: Option<&[u8]> = None;
    while pos + 8 <= data.len() {
        let cid = &data[pos..pos + 4];
        let csz = u32::from_be_bytes([data[pos + 4], data[pos + 5], data[pos + 6], data[pos + 7]])
            as usize;
        if pos + 8 + csz > data.len() {
            return Err(AudioError("malformed AIFF: truncated chunk".into()));
        }
        let body = &data[pos + 8..pos + 8 + csz];
        match cid {
            b"COMM" => {
                if body.len() < 18 {
                    return Err(AudioError("malformed AIFF: short COMM chunk".into()));
                }
                channels = u16::from_be_bytes([body[0], body[1]]);
                frames = u32::from_be_bytes([body[2], body[3], body[4], body[5]]);
                bits = u16::from_be_bytes([body[6], body[7]]);
                rate = extended_rate(&body[8..18]);
                if form == b"AIFC" && body.len() >= 22 {
                    compression = [body[18], body[19], body[20], body[21]];
                }
            }
            b"SSND" => {
                if body.len() < 8 {
                    return Err(AudioError("malformed AIFF: short SSND chunk".into()));
                }
                let offset = u32::from_be_bytes([body[0], body[1], body[2], body[3]]) as usize;
                if 8 + offset <= body.len() {
                    audio = Some(&body[8 + offset..]);
                }
            }
            _ => {}
        }
        pos += 8 + csz + (csz & 1); // chunks are word-aligned
    }
    let audio = audio.ok_or_else(|| AudioError("malformed AIFF: missing SSND chunk".into()))?;
    if bits != 16 {
        return Err(AudioError(format!(
            "only 16-bit AIFF supported (bits={bits})"
        )));
    }
    if channels == 0 || channels > 2 {
        return Err(AudioError(format!(
            "only mono/stereo AIFF supported (channels={channels})"
        )));
    }
    let little_endian = compression == *b"sowt";
    let mut vals = Vec::with_capacity(audio.len() / 2);
    for c in audio.chunks_exact(2) {
        vals.push(if little_endian {
            i16::from_le_bytes([c[0], c[1]])
        } else {
            i16::from_be_bytes([c[0], c[1]])
        });
    }
    let samples = if channels == 1 {
        vals
    } else {
        vals.chunks_exact(2)
            .map(|pair| ((pair[0] as i32 + pair[1] as i32) / 2) as i16)
            .collect()
    };
    if !(8000..=384_000).contains(&rate) {
        return Err(AudioError(format!(
            "unsupported AIFF sample rate: {rate} Hz"
        )));
    }
    let limit = frames as usize;
    let samples = if limit > 0 && samples.len() > limit {
        samples[..limit].to_vec()
    } else {
        samples
    };
    Ok(AudioFrame {
        pcm: samples,
        sample_rate: rate,
    })
}

/// Decode an 80-bit IEEE 754 extended float (AIFF sample rate) to Hz.
fn extended_rate(bytes: &[u8]) -> u32 {
    if bytes.len() < 10 {
        return 0;
    }
    let exponent = (u16::from_be_bytes([bytes[0], bytes[1]]) & 0x7FFF) as i32;
    let mantissa = u64::from_be_bytes([
        bytes[2], bytes[3], bytes[4], bytes[5], bytes[6], bytes[7], bytes[8], bytes[9],
    ]);
    if exponent == 0 || mantissa == 0 {
        return 0;
    }
    let value = mantissa as f64 * 2f64.powi(exponent - 16383 - 63);
    value.round().max(0.0) as u32
}

/// Encode mono 16-bit PCM as a RIFF/WAVE container.
pub fn encode_wav(pcm: &[i16], sample_rate: u32) -> Vec<u8> {
    let data_len = (pcm.len() * 2) as u32;
    let mut out = Vec::with_capacity(44 + data_len as usize);
    out.extend_from_slice(b"RIFF");
    out.extend_from_slice(&(36 + data_len).to_le_bytes());
    out.extend_from_slice(b"WAVE");
    out.extend_from_slice(b"fmt ");
    out.extend_from_slice(&16u32.to_le_bytes());
    out.extend_from_slice(&1u16.to_le_bytes()); // PCM
    out.extend_from_slice(&1u16.to_le_bytes()); // mono
    out.extend_from_slice(&sample_rate.to_le_bytes());
    out.extend_from_slice(&(sample_rate * 2).to_le_bytes()); // byte rate
    out.extend_from_slice(&2u16.to_le_bytes()); // block align
    out.extend_from_slice(&16u16.to_le_bytes()); // bits per sample
    out.extend_from_slice(b"data");
    out.extend_from_slice(&data_len.to_le_bytes());
    for s in pcm {
        out.extend_from_slice(&s.to_le_bytes());
    }
    out
}

/// Linear-interpolation resample (mono 16-bit).
pub fn resample(pcm: &[i16], from_rate: u32, to_rate: u32) -> AudioFrame {
    if from_rate == 0 || to_rate == 0 || pcm.is_empty() {
        return AudioFrame {
            pcm: pcm.to_vec(),
            sample_rate: if to_rate == 0 { from_rate } else { to_rate },
        };
    }
    if from_rate == to_rate {
        return AudioFrame {
            pcm: pcm.to_vec(),
            sample_rate: to_rate,
        };
    }
    let ratio = from_rate as f64 / to_rate as f64;
    let out_len = ((pcm.len() as f64) / ratio).round() as usize;
    let mut out = Vec::with_capacity(out_len);
    for i in 0..out_len {
        let src = i as f64 * ratio;
        let idx = src.floor() as usize;
        let frac = src - idx as f64;
        let a = pcm[idx.min(pcm.len() - 1)] as f64;
        let b = pcm[(idx + 1).min(pcm.len() - 1)] as f64;
        out.push((a + (b - a) * frac).round() as i16);
    }
    AudioFrame {
        pcm: out,
        sample_rate: to_rate,
    }
}

/// Logical result of one capability call (mirrors [`KylinAudioResult`] in the
/// C ABI). Keeping it here means every capability returns the same shape and
/// the FFI layer only converts, never re-invents it.
#[derive(Clone, Debug, Default)]
pub struct AudioResult {
    /// Audio output (WAV bytes for TTS; empty when the capability emits no audio).
    pub data: Vec<u8>,
    /// Recognized / synthesized text.
    pub text: Option<String>,
    /// Structured metadata JSON.
    pub meta_json: Option<String>,
    pub sample_rate: u32,
    pub channels: u16,
    /// Encoding of `data`.
    pub encoding: AudioEncoding,
}

impl AudioResult {
    /// Empty result with the default (PCM) encoding tag.
    pub fn new() -> Self {
        AudioResult::default()
    }

    /// Result carrying audio bytes.
    pub fn with_audio(data: Vec<u8>, sample_rate: u32, encoding: AudioEncoding) -> Self {
        let channels = if data.is_empty() { 0 } else { 1 };
        AudioResult {
            data,
            sample_rate,
            channels,
            encoding,
            ..AudioResult::default()
        }
    }

    /// Result carrying text / metadata only.
    pub fn with_text(text: String, meta_json: Option<String>) -> Self {
        AudioResult {
            text: Some(text),
            meta_json,
            ..AudioResult::default()
        }
    }

    /// Length of the audio payload in bytes.
    pub fn bytes_len(&self) -> usize {
        self.data.len()
    }

    /// Result carrying metadata only (VAD segments).
    pub fn with_meta(meta_json: String) -> Self {
        AudioResult {
            meta_json: Some(meta_json),
            ..AudioResult::default()
        }
    }
}

// Silence a dead-code warning for `Cursor` when the wav feature set changes.
#[allow(dead_code)]
fn _cursor_marker() {
    let _ = Cursor::new(Vec::<u8>::new());
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn wav_roundtrip_preserves_samples() {
        let frame = AudioFrame {
            pcm: vec![0, 100, -100, 32767, -32768],
            sample_rate: 16000,
        };
        let bytes = frame.to_wav();
        let parsed = parse_wav(&bytes).expect("valid wav");
        assert_eq!(parsed.sample_rate, 16000);
        assert_eq!(parsed.pcm, frame.pcm);
    }

    #[test]
    fn resample_doubles_and_halves_length() {
        let pcm = vec![0i16; 16000];
        assert_eq!(resample(&pcm, 16000, 8000).pcm.len(), 8000);
        assert_eq!(resample(&pcm, 16000, 48000).pcm.len(), 48000);
    }

    #[test]
    fn rejects_non_wav_bytes() {
        assert!(parse_wav(b"not a wav").is_err());
    }

    #[test]
    fn aiff_c_pcm_parses_to_the_same_samples() {
        let pcm = [100i16, -200, 300, -400];
        let aiff = build_aiff(&pcm, 16000);
        let frame = parse_aiff(&aiff).expect("valid aiff");
        assert_eq!(frame.sample_rate, 16000);
        assert_eq!(frame.pcm, pcm);
        assert!(parse_aiff(b"not aiff").is_err());
    }

    fn build_aiff(pcm: &[i16], rate: u32) -> Vec<u8> {
        let mut comm = Vec::new();
        comm.extend_from_slice(&1u16.to_be_bytes());
        comm.extend_from_slice(&(pcm.len() as u32).to_be_bytes());
        comm.extend_from_slice(&16u16.to_be_bytes());
        let rate_bytes = match rate {
            16000 => [0x40, 0x0C, 0xFA, 0, 0, 0, 0, 0, 0, 0],
            _ => [0x40, 0x0F, 0xAC, 0x44, 0, 0, 0, 0, 0, 0], // 44100
        };
        comm.extend_from_slice(&rate_bytes);
        let mut ssnd = Vec::new();
        ssnd.extend_from_slice(&0u32.to_be_bytes());
        ssnd.extend_from_slice(&0u32.to_be_bytes());
        for s in pcm {
            ssnd.extend_from_slice(&s.to_be_bytes());
        }
        let mut out = Vec::new();
        out.extend_from_slice(b"FORM");
        let form_len = (4 + 8 + comm.len() + 8 + ssnd.len()) as u32;
        out.extend_from_slice(&form_len.to_be_bytes());
        out.extend_from_slice(b"AIFF");
        out.extend_from_slice(b"COMM");
        out.extend_from_slice(&(comm.len() as u32).to_be_bytes());
        out.extend_from_slice(&comm);
        out.extend_from_slice(b"SSND");
        out.extend_from_slice(&(ssnd.len() as u32).to_be_bytes());
        out.extend_from_slice(&ssnd);
        out
    }

    #[test]
    fn capabilities_are_advertised() {
        // Feature-pruned builds advertise only what they compile, so assert
        // against the registry instead of a fixed capability list.
        let json = registry::capabilities_json();
        for cap in registry::CAPABILITIES {
            assert!(json.contains(&format!("\"{cap}\"")), "missing {cap}");
        }
    }

    #[test]
    fn audio_result_helpers_keep_the_contract() {
        let audio = AudioResult::with_audio(vec![1, 2, 3], 16000, AudioEncoding::Wav);
        assert_eq!(audio.encoding, AudioEncoding::Wav);
        assert_eq!(audio.channels, 1);
        assert_eq!(audio.bytes_len(), 3);
        let meta = AudioResult::with_meta("{}".into());
        assert!(meta.text.is_none());
        assert_eq!(meta.meta_json.as_deref(), Some("{}"));
    }
}
