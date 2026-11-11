//! `resample` capability: linear sample-rate conversion for offline pipelines.
//!
//! Input is mono 16-bit PCM or a 16-bit WAV container; output is the same
//! samples at `target_sample_rate`, encoded as WAV (default) or raw PCM. No
//! model asset and no network access are involved.

use super::{encode_output, reject_unknown_keys, OutputEncoding};
use crate::audio::{AudioBuffer, AudioError, AudioResult};
use crate::json;

/// Smallest accepted target rate (telephony narrow band).
const MIN_RATE: u32 = 8_000;
/// Largest accepted target rate (covers 384 kHz capture hardware).
const MAX_RATE: u32 = 384_000;

/// `resample` configuration: `{"target_sample_rate":16000,"output_encoding":"wav"}`.
#[derive(Clone, Copy, Debug, PartialEq, Eq)]
pub struct ResampleConfig {
    /// Requested output sample rate in Hz.
    pub target_sample_rate: u32,
    /// Container of the returned bytes.
    pub output_encoding: OutputEncoding,
}

impl ResampleConfig {
    /// Parse the capability config; unknown keys and out-of-range rates fail.
    pub fn from_json(cfg: Option<&str>) -> Result<Self, String> {
        let cfg = cfg.unwrap_or("{}");
        reject_unknown_keys(cfg, &["target_sample_rate", "output_encoding"])?;
        let target = json::u32_field(cfg, "target_sample_rate")
            .ok_or_else(|| "resample: 'target_sample_rate' is required".to_string())?;
        if !(MIN_RATE..=MAX_RATE).contains(&target) {
            return Err(format!(
                "resample: target_sample_rate {target} Hz is outside {MIN_RATE}..={MAX_RATE}"
            ));
        }
        let output_encoding = match json::str_field(cfg, "output_encoding") {
            Some(value) => OutputEncoding::parse(&value).map_err(|_| {
                format!(
                    "resample: unsupported output_encoding '{value}' (expected \"pcm_s16le\" or \"wav\")"
                )
            })?,
            None if cfg.contains("\"output_encoding\"") => {
                return Err("resample: 'output_encoding' must be a string".to_string())
            }
            None => OutputEncoding::Wav,
        };
        Ok(ResampleConfig {
            target_sample_rate: target,
            output_encoding,
        })
    }
}

/// The `resample` capability behind a unified handle.
pub struct Resample {
    pub config: ResampleConfig,
}

impl Resample {
    pub fn new(config: ResampleConfig) -> Self {
        Resample { config }
    }

    /// Build from the C ABI `config_json` string.
    pub fn from_json(cfg: Option<&str>) -> Result<Self, String> {
        Ok(Resample::new(ResampleConfig::from_json(cfg)?))
    }

    /// Decode the input buffer, resample it and encode the result.
    pub fn process(&self, buf: &AudioBuffer) -> Result<AudioResult, AudioError> {
        let frame = buf.decode_pcm()?;
        // The rate arrives from the caller (raw PCM) or the WAV header; reject
        // implausible values before the ratio can explode the output buffer.
        if !(MIN_RATE..=MAX_RATE).contains(&frame.sample_rate) {
            return Err(AudioError(format!(
                "resample: input sample_rate {} Hz is outside {MIN_RATE}..={MAX_RATE}",
                frame.sample_rate
            )));
        }
        let out = frame.resample(self.config.target_sample_rate);
        let input_samples = frame.len();
        let (data, encoding) = encode_output(&out, self.config.output_encoding);
        let mut result = AudioResult::with_audio(data, out.sample_rate, encoding);
        result.meta_json = Some(format!(
            "{{\"input_sample_rate\":{},\"output_sample_rate\":{},\"input_samples\":{},\"output_samples\":{},\"duration_ms\":{}}}",
            frame.sample_rate,
            out.sample_rate,
            input_samples,
            out.len(),
            out.duration_ms()
        ));
        Ok(result)
    }
}

#[cfg(test)]
mod tests {
    use super::*;
    use crate::audio::{encode_wav, parse_wav, AudioEncoding};

    fn tone(samples: usize, rate: u32) -> Vec<i16> {
        (0..samples)
            .map(|i| {
                let t = i as f32 / rate as f32;
                (8_000.0 * (2.0 * std::f32::consts::PI * 440.0 * t).sin()) as i16
            })
            .collect()
    }

    fn pcm_buffer(pcm: &[i16], rate: u32) -> AudioBuffer {
        AudioBuffer {
            data: pcm.iter().flat_map(|s| s.to_le_bytes()).collect(),
            sample_rate: rate,
            channels: 1,
            encoding: AudioEncoding::PcmS16Le,
        }
    }

    #[test]
    fn upsamples_16k_to_48k_with_three_times_the_samples() {
        let cap = Resample::from_json(Some(r#"{"target_sample_rate":48000}"#)).expect("config");
        let out = cap
            .process(&pcm_buffer(&tone(1600, 16000), 16000))
            .expect("process");
        let frame = parse_wav(&out.data).expect("wav output");
        assert_eq!(out.encoding, AudioEncoding::Wav);
        assert_eq!(frame.sample_rate, 48000);
        assert_eq!(frame.pcm.len(), 4800);
        let meta = out.meta_json.expect("meta");
        assert!(meta.contains("\"input_sample_rate\":16000"));
        assert!(meta.contains("\"output_sample_rate\":48000"));
        assert!(meta.contains("\"input_samples\":1600"));
        assert!(meta.contains("\"output_samples\":4800"));
    }

    #[test]
    fn downsamples_16k_to_8k_with_half_the_samples() {
        let cap = Resample::from_json(Some(r#"{"target_sample_rate":8000}"#)).expect("config");
        let out = cap
            .process(&pcm_buffer(&tone(1600, 16000), 16000))
            .expect("process");
        let frame = parse_wav(&out.data).expect("wav output");
        assert_eq!(frame.sample_rate, 8000);
        assert_eq!(frame.pcm.len(), 800);
    }

    #[test]
    fn same_rate_is_identity_and_keeps_samples() {
        let pcm = tone(320, 16000);
        let cap = Resample::from_json(Some(r#"{"target_sample_rate":16000}"#)).expect("config");
        let out = cap.process(&pcm_buffer(&pcm, 16000)).expect("process");
        let frame = parse_wav(&out.data).expect("wav output");
        assert_eq!(frame.pcm, pcm);
    }

    #[test]
    fn raw_pcm_output_matches_the_requested_length() {
        let cap = Resample::from_json(Some(
            r#"{"target_sample_rate":8000,"output_encoding":"pcm_s16le"}"#,
        ))
        .expect("config");
        let out = cap
            .process(&pcm_buffer(&tone(1600, 16000), 16000))
            .expect("process");
        assert_eq!(out.encoding, AudioEncoding::PcmS16Le);
        assert_eq!(out.data.len(), 800 * 2);
    }

    #[test]
    fn accepts_a_wav_container_on_input() {
        let pcm = tone(800, 16000);
        let buf = AudioBuffer {
            data: encode_wav(&pcm, 16000),
            sample_rate: 0,
            channels: 0,
            encoding: AudioEncoding::Wav,
        };
        let cap = Resample::from_json(Some(r#"{"target_sample_rate":16000}"#)).expect("config");
        let out = cap.process(&buf).expect("process");
        assert_eq!(parse_wav(&out.data).expect("wav").pcm, pcm);
    }

    #[test]
    fn rejects_missing_out_of_range_and_unknown_config() {
        assert!(Resample::from_json(Some("{}")).is_err());
        assert!(Resample::from_json(Some(r#"{"target_sample_rate":4000}"#)).is_err());
        assert!(Resample::from_json(Some(r#"{"target_sample_rate":500000}"#)).is_err());
        assert!(
            Resample::from_json(Some(r#"{"target_sample_rate":16000,"mode":"fast"}"#)).is_err()
        );
        assert!(Resample::from_json(Some(
            r#"{"target_sample_rate":16000,"output_encoding":"mp3"}"#
        ))
        .is_err());
    }

    #[test]
    fn accepts_the_boundary_rates() {
        assert!(Resample::from_json(Some(r#"{"target_sample_rate":8000}"#)).is_ok());
        assert!(Resample::from_json(Some(r#"{"target_sample_rate":384000}"#)).is_ok());
    }

    #[test]
    fn empty_input_yields_an_empty_result() {
        let cap = Resample::from_json(Some(r#"{"target_sample_rate":8000}"#)).expect("config");
        let out = cap
            .process(&pcm_buffer(&[], 16000))
            .expect("empty input is valid");
        let frame = parse_wav(&out.data).expect("wav output");
        assert!(frame.pcm.is_empty());
        assert!(out
            .meta_json
            .expect("meta")
            .contains("\"output_samples\":0"));
    }

    #[test]
    fn rejects_an_implausible_input_rate() {
        let cap = Resample::from_json(Some(r#"{"target_sample_rate":16000}"#)).expect("config");
        assert!(cap.process(&pcm_buffer(&tone(160, 1), 1)).is_err());
        assert!(cap
            .process(&pcm_buffer(&tone(160, 500_000), 500_000))
            .is_err());
    }

    #[test]
    fn rejects_non_string_and_unknown_output_encoding() {
        assert!(
            Resample::from_json(Some(r#"{"target_sample_rate":16000,"output_encoding":1}"#))
                .is_err()
        );
        assert!(Resample::from_json(Some(
            r#"{"target_sample_rate":16000,"output_encoding":"mp3"}"#
        ))
        .is_err());
    }

    #[test]
    fn rejects_non_audio_input() {
        let buf = AudioBuffer {
            data: b"hello".to_vec(),
            sample_rate: 16000,
            channels: 1,
            encoding: AudioEncoding::Utf8Text,
        };
        let cap = Resample::from_json(Some(r#"{"target_sample_rate":16000}"#)).expect("config");
        assert!(cap.process(&buf).is_err());
    }
}
