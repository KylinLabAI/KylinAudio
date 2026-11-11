//! `convert` capability: container conversion between raw 16-bit PCM and WAV.
//!
//! The samples themselves are untouched (no rate or channel change); only the
//! container/encoding tag changes. No model asset and no network access.

use super::{encode_output, encoding_name, reject_unknown_keys, OutputEncoding};
use crate::audio::{AudioBuffer, AudioError, AudioResult};
use crate::json;

/// `convert` configuration: `{"target_encoding":"wav"}`.
#[derive(Clone, Copy, Debug, PartialEq, Eq)]
pub struct ConvertConfig {
    /// Container of the returned bytes.
    pub target_encoding: OutputEncoding,
}

impl ConvertConfig {
    /// Parse the capability config; the target is required, unknown keys fail.
    pub fn from_json(cfg: Option<&str>) -> Result<Self, String> {
        let cfg = cfg.unwrap_or("{}");
        reject_unknown_keys(cfg, &["target_encoding"])?;
        let target = match json::str_field(cfg, "target_encoding") {
            Some(value) => value,
            None if cfg.contains("\"target_encoding\"") => {
                return Err("convert: 'target_encoding' must be a string".to_string())
            }
            None => return Err("convert: 'target_encoding' is required".to_string()),
        };
        let target_encoding = OutputEncoding::parse(&target).map_err(|_| {
            format!(
                "convert: unsupported target_encoding '{target}' (expected \"pcm_s16le\" or \"wav\")"
            )
        })?;
        Ok(ConvertConfig { target_encoding })
    }
}

/// The `convert` capability behind a unified handle.
pub struct Convert {
    pub config: ConvertConfig,
}

impl Convert {
    pub fn new(config: ConvertConfig) -> Self {
        Convert { config }
    }

    /// Build from the C ABI `config_json` string.
    pub fn from_json(cfg: Option<&str>) -> Result<Self, String> {
        Ok(Convert::new(ConvertConfig::from_json(cfg)?))
    }

    /// Decode the input container and re-encode it unchanged.
    pub fn process(&self, buf: &AudioBuffer) -> Result<AudioResult, AudioError> {
        let frame = buf.decode_pcm()?;
        let (data, encoding) = encode_output(&frame, self.config.target_encoding);
        let mut result = AudioResult::with_audio(data, frame.sample_rate, encoding);
        result.meta_json = Some(format!(
            "{{\"input_encoding\":\"{}\",\"output_encoding\":\"{}\",\"bytes_in\":{},\"bytes_out\":{},\"sample_rate\":{},\"frames\":{}}}",
            encoding_name(buf.encoding),
            encoding_name(encoding),
            buf.data.len(),
            result.data.len(),
            frame.sample_rate,
            frame.len()
        ));
        Ok(result)
    }
}

#[cfg(test)]
mod tests {
    use super::*;
    use crate::audio::{encode_wav, parse_wav, AudioEncoding};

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

    #[test]
    fn converts_pcm_to_wav_and_keeps_the_samples() {
        let samples = [0i16, 100, -100, 32000];
        let cap = Convert::from_json(Some(r#"{"target_encoding":"wav"}"#)).expect("config");
        let out = cap
            .process(&buf(pcm(&samples), AudioEncoding::PcmS16Le, 16000))
            .expect("process");
        assert_eq!(out.encoding, AudioEncoding::Wav);
        let frame = parse_wav(&out.data).expect("wav output");
        assert_eq!(frame.sample_rate, 16000);
        assert_eq!(frame.pcm, samples);
        let meta = out.meta_json.expect("meta");
        assert!(meta.contains("\"input_encoding\":\"pcm_s16le\""));
        assert!(meta.contains("\"output_encoding\":\"wav\""));
        assert!(meta.contains("\"bytes_in\":8"));
        assert!(meta.contains(&format!("\"bytes_out\":{}", out.data.len())));
        assert!(meta.contains("\"sample_rate\":16000"));
        assert!(meta.contains("\"frames\":4"));
    }

    #[test]
    fn converts_wav_to_raw_pcm() {
        let samples = [1i16, 2, 3, 4];
        let wav = encode_wav(&samples, 8000);
        let cap = Convert::from_json(Some(r#"{"target_encoding":"pcm_s16le"}"#)).expect("config");
        let out = cap
            .process(&buf(wav, AudioEncoding::Wav, 0))
            .expect("process");
        assert_eq!(out.encoding, AudioEncoding::PcmS16Le);
        assert_eq!(out.data, pcm(&samples));
        assert_eq!(out.sample_rate, 8000);
    }

    #[test]
    fn wav_to_wav_normalizes_to_mono_s16() {
        let wav = encode_wav(&[7i16, -7], 16000);
        let cap = Convert::from_json(Some(r#"{"target_encoding":"wav"}"#)).expect("config");
        let out = cap
            .process(&buf(wav, AudioEncoding::Wav, 0))
            .expect("process");
        assert_eq!(out.encoding, AudioEncoding::Wav);
        assert_eq!(parse_wav(&out.data).expect("wav").pcm, vec![7, -7]);
    }

    #[test]
    fn empty_input_is_valid_and_yields_zero_pcm_bytes() {
        let cap = Convert::from_json(Some(r#"{"target_encoding":"pcm_s16le"}"#)).expect("config");
        let out = cap
            .process(&buf(Vec::new(), AudioEncoding::PcmS16Le, 16000))
            .expect("process");
        assert!(out.data.is_empty());
        assert!(out.meta_json.expect("meta").contains("\"frames\":0"));
    }

    #[test]
    fn rejects_missing_unknown_and_invalid_target() {
        assert!(Convert::from_json(Some("{}")).is_err());
        assert!(Convert::from_json(Some(r#"{"target_encoding":"mp3"}"#)).is_err());
        assert!(Convert::from_json(Some(r#"{"target_encoding":"wav","rate":8000}"#)).is_err());
        assert_eq!(
            ConvertConfig::from_json(Some(r#"{"target_encoding":1}"#)).unwrap_err(),
            "convert: 'target_encoding' must be a string"
        );
    }

    #[test]
    fn rejects_text_input() {
        let cap = Convert::from_json(Some(r#"{"target_encoding":"wav"}"#)).expect("config");
        assert!(cap
            .process(&buf(b"hello".to_vec(), AudioEncoding::Utf8Text, 16000))
            .is_err());
    }
}
