//! `trim` capability: cut leading and trailing silence.
//!
//! Reuses the `vad` energy detector (`VadConfig` / `Vad::detect`) to locate the
//! first and last speech frame, then keeps that span plus a configurable
//! `pad_ms` on both sides. The input container is preserved (WAV in → WAV out,
//! raw PCM in → raw PCM out). All-silent input yields empty `data` and
//! `silent: true`.
//!
//! `meta_json` reports `start_sample` / `end_sample` as half-open offsets
//! (`[start, end)`) into the **decoded input** frame, so a caller cannot use
//! them to index the trimmed output; both are 0 when `silent` is true.

use super::{encode_output, reject_unknown_keys, OutputEncoding};
use crate::audio::{AudioBuffer, AudioEncoding, AudioError, AudioResult};
use crate::vad::{Vad, VadConfig};

/// Default speech threshold (matches [`VadConfig::default`]).
const DEFAULT_ENERGY_THRESHOLD: f32 = 0.02;
/// Default padding kept on each side, in milliseconds.
const DEFAULT_PAD_MS: u32 = 50;
/// Upper bound for `pad_ms` (10 s) to keep the config sane.
const MAX_PAD_MS: u32 = 10_000;

/// `trim` configuration: both keys are optional.
#[derive(Clone, Copy, Debug, PartialEq)]
pub struct TrimConfig {
    /// RMS energy threshold in `[0,1]` that marks a frame as speech.
    pub energy_threshold: f32,
    /// Silence padding kept on both sides of the trimmed span.
    pub pad_ms: u32,
}

impl Default for TrimConfig {
    fn default() -> Self {
        TrimConfig {
            energy_threshold: DEFAULT_ENERGY_THRESHOLD,
            pad_ms: DEFAULT_PAD_MS,
        }
    }
}

impl TrimConfig {
    /// Parse the capability config; unknown keys fail.
    pub fn from_json(cfg: Option<&str>) -> Result<Self, String> {
        let cfg = cfg.unwrap_or("{}");
        reject_unknown_keys(cfg, &["energy_threshold", "pad_ms"])?;

        let energy_threshold = match crate::json::f32_field(cfg, "energy_threshold") {
            Some(value) => value,
            None if cfg.contains("\"energy_threshold\"") => {
                return Err("trim: 'energy_threshold' must be a number".to_string())
            }
            None => DEFAULT_ENERGY_THRESHOLD,
        };
        if !(0.0..=1.0).contains(&energy_threshold) {
            return Err(format!(
                "trim: 'energy_threshold' must be within 0.0..=1.0 (got {energy_threshold})"
            ));
        }

        let pad_ms = match crate::json::u32_field(cfg, "pad_ms") {
            Some(value) => value,
            None if cfg.contains("\"pad_ms\"") => {
                return Err("trim: 'pad_ms' must be a non-negative integer".to_string())
            }
            None => DEFAULT_PAD_MS,
        };
        if pad_ms > MAX_PAD_MS {
            return Err(format!(
                "trim: 'pad_ms' must not exceed {MAX_PAD_MS} (got {pad_ms})"
            ));
        }

        Ok(TrimConfig {
            energy_threshold,
            pad_ms,
        })
    }
}

/// The `trim` capability behind a unified handle.
pub struct Trim {
    pub config: TrimConfig,
}

impl Trim {
    pub fn new(config: TrimConfig) -> Self {
        Trim { config }
    }

    /// Build from the C ABI `config_json` string.
    pub fn from_json(cfg: Option<&str>) -> Result<Self, String> {
        Ok(Trim::new(TrimConfig::from_json(cfg)?))
    }

    /// Trim silence from both ends and re-encode the kept span.
    pub fn process(&self, buf: &AudioBuffer) -> Result<AudioResult, AudioError> {
        let frame = buf.decode_pcm()?;
        let samples = &frame.pcm;
        let rate = frame.sample_rate;
        let total = samples.len();

        let vad = Vad::new(VadConfig {
            energy_threshold: self.config.energy_threshold,
            min_speech_ms: 0,
            ..VadConfig::default()
        });
        let segments = vad.detect(&frame);

        let (start, end, silent) = match (segments.first(), segments.last()) {
            (Some(first), Some(last)) => {
                let pad =
                    (f64::from(self.config.pad_ms) / 1000.0 * f64::from(rate)).round() as usize;
                (
                    first.start_sample.saturating_sub(pad),
                    last.end_sample.saturating_add(pad).min(total),
                    false,
                )
            }
            // No speech frame: trim everything.
            _ => (0, 0, true),
        };

        let kept: Vec<i16> = if end > start {
            samples[start..end].to_vec()
        } else {
            Vec::new()
        };
        let output_encoding = match buf.encoding {
            AudioEncoding::Wav => OutputEncoding::Wav,
            _ => OutputEncoding::PcmS16Le,
        };
        let original_ms = ms(samples.len(), rate);
        let trimmed_ms = ms(kept.len(), rate);
        // All-silent input keeps nothing: emit empty `data` (no container
        // header either — a header-only WAV would not be "empty") and keep the
        // container tag so callers can still see what the input was.
        let encoding = output_encoding.audio_encoding();
        let data = if kept.is_empty() {
            Vec::new()
        } else {
            encode_output(
                &crate::audio::AudioFrame {
                    pcm: kept,
                    sample_rate: rate,
                },
                output_encoding,
            )
            .0
        };

        let meta = format!(
            "{{\"start_sample\":{},\"end_sample\":{},\"original_ms\":{},\"trimmed_ms\":{},\"removed_ms\":{},\"silent\":{}}}",
            if silent { 0 } else { start },
            if silent { 0 } else { end },
            original_ms,
            trimmed_ms,
            original_ms - trimmed_ms,
            silent
        );
        let mut result = AudioResult::with_audio(data, rate, encoding);
        result.meta_json = Some(meta);
        Ok(result)
    }
}

/// Duration in whole milliseconds (floor division, like `AudioFrame`).
fn ms(samples: usize, rate: u32) -> u64 {
    if rate == 0 {
        0
    } else {
        (samples as u64 * 1000) / u64::from(rate)
    }
}

#[cfg(test)]
mod tests {
    use super::*;

    fn tone(sr: u32, seconds: f32, amp: f32) -> Vec<i16> {
        let n = (sr as f32 * seconds) as usize;
        (0..n)
            .map(|i| {
                let t = i as f32 / sr as f32;
                (amp * (2.0 * std::f32::consts::PI * 440.0 * t).sin() * 32767.0) as i16
            })
            .collect()
    }

    fn pcm_bytes(samples: &[i16]) -> Vec<u8> {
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

    fn silence_tone_silence(sr: u32) -> Vec<i16> {
        let mut pcm = vec![0i16; (sr / 2) as usize];
        pcm.extend(tone(sr, 0.5, 0.5));
        pcm.extend(vec![0i16; (sr / 2) as usize]);
        pcm
    }

    fn meta_number(meta: &str, key: &str) -> f64 {
        let needle = format!("\"{key}\":");
        let start = meta.find(&needle).expect("field") + needle.len();
        let rest = &meta[start..];
        let end = rest.find([',', '}']).expect("value end");
        rest[..end].parse().expect("number")
    }

    #[test]
    fn trims_leading_and_trailing_silence() {
        let sr = 16000;
        let pcm = silence_tone_silence(sr);
        let cap = Trim::from_json(Some(r#"{"pad_ms":0}"#)).expect("config");
        let out = cap
            .process(&buf(pcm_bytes(&pcm), AudioEncoding::PcmS16Le, sr))
            .expect("process");
        let kept = out.data.len() / 2;
        // One VAD analysis frame (20 ms = 320 samples) of slack on each side.
        assert!(
            (kept as i64 - 8000).abs() <= 640,
            "kept {kept} samples, expected ~8000"
        );
        let meta = out.meta_json.expect("meta");
        assert_eq!(meta_number(&meta, "original_ms"), 1500.0, "{meta}");
        assert!(
            (meta_number(&meta, "trimmed_ms") - 500.0).abs() <= 40.0,
            "{meta}"
        );
        assert!(
            (meta_number(&meta, "removed_ms") - 1000.0).abs() <= 40.0,
            "{meta}"
        );
        assert!(meta.contains("\"silent\":false"), "{meta}");
    }

    #[test]
    fn padding_keeps_extra_silence_on_both_sides() {
        let sr = 16000;
        let pcm = silence_tone_silence(sr);
        let unpadded = Trim::from_json(Some(r#"{"pad_ms":0}"#))
            .expect("config")
            .process(&buf(pcm_bytes(&pcm), AudioEncoding::PcmS16Le, sr))
            .expect("process");
        let padded = Trim::from_json(Some(r#"{"pad_ms":100}"#))
            .expect("config")
            .process(&buf(pcm_bytes(&pcm), AudioEncoding::PcmS16Le, sr))
            .expect("process");
        assert_eq!(
            padded.data.len(),
            unpadded.data.len() + 2 * 1600 * 2,
            "pad 100 ms at 16 kHz must add 1600 samples per side"
        );
    }

    #[test]
    fn all_silence_produces_empty_audio_and_silent_meta() {
        let sr = 16000;
        let pcm = vec![0i16; 8000];
        let cap = Trim::from_json(None).expect("config");
        let out = cap
            .process(&buf(pcm_bytes(&pcm), AudioEncoding::PcmS16Le, sr))
            .expect("process");
        assert!(out.data.is_empty());
        let meta = out.meta_json.expect("meta");
        assert!(meta.contains("\"silent\":true"), "{meta}");
        assert_eq!(meta_number(&meta, "trimmed_ms"), 0.0, "{meta}");
        assert_eq!(meta_number(&meta, "removed_ms"), 500.0, "{meta}");
        assert_eq!(meta_number(&meta, "start_sample"), 0.0, "{meta}");
        assert_eq!(meta_number(&meta, "end_sample"), 0.0, "{meta}");
    }

    #[test]
    fn wav_input_stays_wav() {
        let sr = 16000;
        let pcm = silence_tone_silence(sr);
        let wav = crate::audio::encode_wav(&pcm, sr);
        let cap = Trim::from_json(Some(r#"{"pad_ms":0}"#)).expect("config");
        let out = cap
            .process(&buf(wav, AudioEncoding::Wav, sr))
            .expect("process");
        assert_eq!(out.encoding, AudioEncoding::Wav);
        assert_eq!(&out.data[0..4], b"RIFF");
        let decoded = crate::audio::parse_wav(&out.data).expect("wav");
        assert_eq!(decoded.sample_rate, sr);
        assert!(!decoded.pcm.is_empty());
    }

    #[test]
    fn all_silence_wav_produces_empty_data_not_a_bare_header() {
        let sr = 16000;
        let wav = crate::audio::encode_wav(&vec![0i16; 8000], sr);
        let cap = Trim::from_json(None).expect("config");
        let out = cap
            .process(&buf(wav, AudioEncoding::Wav, sr))
            .expect("process");
        assert!(out.data.is_empty(), "got {} bytes", out.data.len());
        assert_eq!(out.encoding, AudioEncoding::Wav);
        assert_eq!(out.sample_rate, sr);
        let meta = out.meta_json.expect("meta");
        assert!(meta.contains("\"silent\":true"), "{meta}");
    }

    #[test]
    fn empty_input_is_silent() {
        let cap = Trim::from_json(None).expect("config");
        let out = cap
            .process(&buf(Vec::new(), AudioEncoding::PcmS16Le, 16000))
            .expect("process");
        assert!(out.data.is_empty());
        let meta = out.meta_json.expect("meta");
        assert!(meta.contains("\"silent\":true"), "{meta}");
        assert_eq!(meta_number(&meta, "removed_ms"), 0.0, "{meta}");
    }

    #[test]
    fn rejects_text_input() {
        let cap = Trim::from_json(None).expect("config");
        assert!(cap
            .process(&buf(b"hello".to_vec(), AudioEncoding::Utf8Text, 16000))
            .is_err());
    }

    #[test]
    fn rejects_invalid_config() {
        assert_eq!(
            TrimConfig::from_json(Some(r#"{"mode":"fast"}"#)).unwrap_err(),
            "unknown config field 'mode'".to_string()
        );
        assert_eq!(
            TrimConfig::from_json(Some(r#"{"energy_threshold":1.5}"#)).unwrap_err(),
            "trim: 'energy_threshold' must be within 0.0..=1.0 (got 1.5)".to_string()
        );
        assert_eq!(
            TrimConfig::from_json(Some(r#"{"pad_ms":-5}"#)).unwrap_err(),
            "trim: 'pad_ms' must be a non-negative integer".to_string()
        );
        assert!(TrimConfig::from_json(Some(r#"{"pad_ms":20000}"#)).is_err());
    }

    #[test]
    fn defaults_match_the_documented_values() {
        let cfg = TrimConfig::from_json(None).expect("config");
        assert_eq!(cfg.energy_threshold, DEFAULT_ENERGY_THRESHOLD);
        assert_eq!(cfg.pad_ms, DEFAULT_PAD_MS);
        let cfg =
            TrimConfig::from_json(Some(r#"{"energy_threshold":0.01,"pad_ms":0}"#)).expect("config");
        assert_eq!(cfg.energy_threshold, 0.01);
        assert_eq!(cfg.pad_ms, 0);
    }
}
