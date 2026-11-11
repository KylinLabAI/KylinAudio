//! `probe` capability: report format facts about an audio buffer.
//!
//! Unlike the other DSP capabilities this one emits **no audio**: it decodes the
//! input (PCM or WAV) to validate that it is usable and returns the discovered
//! sample rate, frame count, duration and container tag through `meta_json`.
//! No model asset and no network access.

use super::{encoding_name, reject_unknown_keys};
use crate::audio::{AudioBuffer, AudioError, AudioResult};

/// `probe` configuration: an empty object (unknown keys fail).
#[derive(Clone, Copy, Debug, Default, PartialEq, Eq)]
pub struct ProbeConfig;

impl ProbeConfig {
    /// Parse the capability config; `probe` takes no options.
    pub fn from_json(cfg: Option<&str>) -> Result<Self, String> {
        let cfg = cfg.unwrap_or("{}");
        reject_unknown_keys(cfg, &[])?;
        // `reject_unknown_keys` only sees quoted keys, so a non-object payload
        // (`[]`, `null`, `5`, `""`) must be rejected explicitly.
        let compact: String = cfg.chars().filter(|c| !c.is_whitespace()).collect();
        if compact != "{}" {
            return Err(format!(
                "probe: config must be an empty object (got '{cfg}')"
            ));
        }
        Ok(ProbeConfig)
    }
}

/// The `probe` capability behind a unified handle.
pub struct Probe {
    pub config: ProbeConfig,
}

impl Probe {
    pub fn new(config: ProbeConfig) -> Self {
        Probe { config }
    }

    /// Build from the C ABI `config_json` string.
    pub fn from_json(cfg: Option<&str>) -> Result<Self, String> {
        Ok(Probe::new(ProbeConfig::from_json(cfg)?))
    }

    /// Decode the input and report its format; no audio is produced.
    ///
    /// Facts describe the **decoded** frame the SDK would process: mono 16-bit
    /// PCM, so `channels` is always `1` (stereo WAV input is averaged, matching
    /// every other capability) and `bytes` is the length of the input buffer,
    /// container header included. A zero-length buffer is valid and reports
    /// `frames: 0`; unparseable audio is an error, so `decodable` is `true` on
    /// every successful result.
    pub fn process(&self, buf: &AudioBuffer) -> Result<AudioResult, AudioError> {
        let frame = buf.decode_pcm()?;
        let meta = format!(
            "{{\"decodable\":true,\"sample_rate\":{},\"channels\":1,\"frames\":{},\"duration_ms\":{},\"encoding\":\"{}\",\"bytes\":{}}}",
            frame.sample_rate,
            frame.len(),
            frame.duration_ms(),
            encoding_name(buf.encoding),
            buf.data.len()
        );
        let mut result = AudioResult::with_meta(meta);
        result.sample_rate = frame.sample_rate;
        result.channels = 1;
        Ok(result)
    }
}

#[cfg(test)]
mod tests {
    use super::*;
    use crate::audio::{encode_wav, AudioEncoding};

    fn pcm(samples: &[i16]) -> Vec<u8> {
        samples.iter().flat_map(|s| s.to_le_bytes()).collect()
    }

    fn buf(data: Vec<u8>, encoding: AudioEncoding, rate: u32) -> AudioBuffer {
        AudioBuffer {
            data,
            sample_rate: rate,
            channels: 1,
            encoding,
        }
    }

    /// Minimal 2-channel 16-bit PCM WAV builder (the SDK only writes mono).
    fn encode_stereo_wav(pairs: &[(i16, i16)], rate: u32) -> Vec<u8> {
        let channels = 2u16;
        let bits = 16u16;
        let block_align = channels * bits / 8;
        let byte_rate = rate * u32::from(block_align);
        let data_len = (pairs.len() * 4) as u32;
        let mut out = Vec::new();
        out.extend_from_slice(b"RIFF");
        out.extend_from_slice(&(36 + data_len).to_le_bytes());
        out.extend_from_slice(b"WAVEfmt ");
        out.extend_from_slice(&16u32.to_le_bytes());
        out.extend_from_slice(&1u16.to_le_bytes());
        out.extend_from_slice(&channels.to_le_bytes());
        out.extend_from_slice(&rate.to_le_bytes());
        out.extend_from_slice(&byte_rate.to_le_bytes());
        out.extend_from_slice(&block_align.to_le_bytes());
        out.extend_from_slice(&bits.to_le_bytes());
        out.extend_from_slice(b"data");
        out.extend_from_slice(&data_len.to_le_bytes());
        for (left, right) in pairs {
            out.extend_from_slice(&left.to_le_bytes());
            out.extend_from_slice(&right.to_le_bytes());
        }
        out
    }

    #[test]
    fn probes_raw_pcm_without_emitting_audio() {
        let samples = vec![0i16; 1600];
        let cap = Probe::from_json(Some("{}")).expect("config");
        let out = cap
            .process(&buf(pcm(&samples), AudioEncoding::PcmS16Le, 16000))
            .expect("process");
        assert!(out.data.is_empty());
        assert_eq!(out.sample_rate, 16000);
        assert_eq!(out.channels, 1);
        let meta = out.meta_json.expect("meta");
        assert!(meta.contains("\"decodable\":true"));
        assert!(meta.contains("\"sample_rate\":16000"));
        assert!(meta.contains("\"channels\":1"));
        assert!(meta.contains("\"frames\":1600"));
        assert!(meta.contains("\"duration_ms\":100"));
        assert!(meta.contains("\"encoding\":\"pcm_s16le\""));
        assert!(meta.contains("\"bytes\":3200"));
    }

    #[test]
    fn probes_wav_using_the_container_sample_rate() {
        let wav = encode_wav(&[1i16, 2, 3, 4], 8000);
        let bytes = wav.len();
        let cap = Probe::from_json(None).expect("config");
        let out = cap
            .process(&buf(wav, AudioEncoding::Wav, 0))
            .expect("process");
        assert!(out.data.is_empty());
        assert_eq!(out.sample_rate, 8000);
        let meta = out.meta_json.expect("meta");
        assert!(meta.contains("\"encoding\":\"wav\""));
        assert!(meta.contains(&format!("\"bytes\":{bytes}")));
        assert!(meta.contains("\"frames\":4"));
    }

    #[test]
    fn empty_pcm_probes_as_zero_length() {
        let cap = Probe::from_json(Some("{}")).expect("config");
        let out = cap
            .process(&buf(Vec::new(), AudioEncoding::PcmS16Le, 16000))
            .expect("process");
        let meta = out.meta_json.expect("meta");
        assert!(meta.contains("\"frames\":0"));
        assert!(meta.contains("\"duration_ms\":0"));
    }

    #[test]
    fn rejects_text_input() {
        let cap = Probe::from_json(Some("{}")).expect("config");
        assert!(cap
            .process(&buf(b"hello".to_vec(), AudioEncoding::Utf8Text, 16000))
            .is_err());
    }

    #[test]
    fn corrupt_wav_is_reported_clearly() {
        let cap = Probe::from_json(Some("{}")).expect("config");
        let err = cap
            .process(&buf(
                b"RIFF\x10\x00\x00\x00WAVE".to_vec(),
                AudioEncoding::Wav,
                0,
            ))
            .expect_err("corrupt wav");
        assert!(
            err.0.contains("malformed WAV"),
            "unexpected error: {}",
            err.0
        );
        let err = cap
            .process(&buf(b"not a wav at all".to_vec(), AudioEncoding::Wav, 0))
            .expect_err("not a wav");
        assert!(
            err.0.contains("not a WAV file"),
            "unexpected error: {}",
            err.0
        );
    }

    #[test]
    fn rejects_unknown_config_keys() {
        assert!(Probe::from_json(Some("{}")).is_ok());
        assert!(Probe::from_json(Some("{ }")).is_ok());
        assert!(Probe::from_json(None).is_ok());
        assert_eq!(
            ProbeConfig::from_json(Some(r#"{"mode":"fast"}"#)).unwrap_err(),
            "unknown config field 'mode'".to_string()
        );
    }

    #[test]
    fn rejects_non_object_config() {
        for cfg in ["[]", "null", "5", "", r#""text""#] {
            let err = ProbeConfig::from_json(Some(cfg)).unwrap_err();
            assert!(
                err.contains("config must be an empty object"),
                "unexpected error for {cfg}: {err}"
            );
        }
    }

    #[test]
    fn stereo_wav_reports_the_mono_decoded_channel_count() {
        // 2-channel WAV: parse_wav averages the pair, so probing reports mono.
        let stereo = encode_stereo_wav(&[(100, 300), (-100, -300)], 16000);
        let cap = Probe::from_json(Some("{}")).expect("config");
        let out = cap
            .process(&buf(stereo, AudioEncoding::Wav, 0))
            .expect("process");
        assert_eq!(out.channels, 1);
        assert_eq!(out.sample_rate, 16000);
        let meta = out.meta_json.expect("meta");
        assert!(meta.contains("\"channels\":1"));
        assert!(meta.contains("\"frames\":2"));
    }
}
