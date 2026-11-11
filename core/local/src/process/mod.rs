//! Offline DSP capabilities that need no model asset (`resample`, `convert`,
//! `probe`, `level`, `trim`, …).
//!
//! Each capability owns its config parsing and processing; the FFI layer only
//! forwards buffers (capability-roadmap §4 Capability Contract). Shared helpers
//! stay here so every capability emits the same container tags.

#[cfg(feature = "agc")]
pub mod agc;
#[cfg(feature = "convert")]
pub mod convert;
#[cfg(feature = "denoise")]
pub mod denoise;
#[cfg(feature = "level")]
pub mod level;
#[cfg(feature = "probe")]
pub mod probe;
#[cfg(feature = "resample")]
pub mod resample;
#[cfg(feature = "trim")]
pub mod trim;

use crate::audio::{AudioEncoding, AudioFrame};

/// Stable name of an audio encoding (`pcm_s16le` / `wav` / `utf8`).
pub fn encoding_name(encoding: AudioEncoding) -> &'static str {
    match encoding {
        AudioEncoding::PcmS16Le => "pcm_s16le",
        AudioEncoding::Wav => "wav",
        AudioEncoding::Utf8Text => "utf8",
    }
}

/// Audio container requested by an `output_encoding` config field.
#[derive(Clone, Copy, Debug, PartialEq, Eq)]
pub enum OutputEncoding {
    /// Raw little-endian 16-bit PCM samples.
    PcmS16Le,
    /// RIFF/WAVE container.
    Wav,
}

impl OutputEncoding {
    /// Parse `"pcm_s16le"` / `"wav"`; any other value is a config error.
    pub fn parse(value: &str) -> Result<Self, String> {
        match value {
            "pcm_s16le" => Ok(OutputEncoding::PcmS16Le),
            "wav" => Ok(OutputEncoding::Wav),
            other => Err(format!(
                "unsupported audio encoding '{other}' (expected \"pcm_s16le\" or \"wav\")"
            )),
        }
    }

    /// C ABI encoding tag of the chosen container.
    pub fn audio_encoding(self) -> AudioEncoding {
        match self {
            OutputEncoding::PcmS16Le => AudioEncoding::PcmS16Le,
            OutputEncoding::Wav => AudioEncoding::Wav,
        }
    }
}

/// Encode `frame` in the requested container (mono 16-bit).
pub fn encode_output(frame: &AudioFrame, encoding: OutputEncoding) -> (Vec<u8>, AudioEncoding) {
    let data = match encoding {
        OutputEncoding::Wav => frame.to_wav(),
        OutputEncoding::PcmS16Le => frame
            .pcm
            .iter()
            .flat_map(|s| s.to_le_bytes())
            .collect::<Vec<u8>>(),
    };
    (data, encoding.audio_encoding())
}

/// Reject top-level config keys outside `allowed` (capability contract §4:
/// an unknown field must fail instead of being silently ignored).
pub fn reject_unknown_keys(cfg: &str, allowed: &[&str]) -> Result<(), String> {
    for key in crate::json::object_keys(cfg) {
        if !allowed.contains(&key.as_str()) {
            return Err(format!("unknown config field '{key}'"));
        }
    }
    Ok(())
}

/// Require `cfg` to be an empty JSON object (capabilities with no options).
///
/// `reject_unknown_keys` only sees quoted keys, so non-object payloads (`[]`,
/// `null`, `5`, `""`) would otherwise slip through.
pub fn require_empty_object(cfg: &str, capability: &str) -> Result<(), String> {
    let compact: String = cfg.chars().filter(|c| !c.is_whitespace()).collect();
    if compact != "{}" {
        return Err(format!(
            "{capability}: config must be an empty object (got '{cfg}')"
        ));
    }
    Ok(())
}

#[cfg(test)]
mod tests {
    use super::*;
    use crate::audio::AudioFrame;

    #[test]
    fn output_encoding_roundtrips_container_tags() {
        assert_eq!(OutputEncoding::parse("wav"), Ok(OutputEncoding::Wav));
        assert_eq!(
            OutputEncoding::parse("pcm_s16le"),
            Ok(OutputEncoding::PcmS16Le)
        );
        assert!(OutputEncoding::parse("mp3").is_err());
        assert_eq!(OutputEncoding::Wav.audio_encoding(), AudioEncoding::Wav);
        assert_eq!(
            OutputEncoding::PcmS16Le.audio_encoding(),
            AudioEncoding::PcmS16Le
        );
    }

    #[test]
    fn encode_output_matches_the_requested_container() {
        let frame = AudioFrame::from_i16(&[1, -1], 16000);
        let (wav, tag) = encode_output(&frame, OutputEncoding::Wav);
        assert_eq!(tag, AudioEncoding::Wav);
        assert_eq!(&wav[0..4], b"RIFF");
        let (pcm, tag) = encode_output(&frame, OutputEncoding::PcmS16Le);
        assert_eq!(tag, AudioEncoding::PcmS16Le);
        assert_eq!(pcm.len(), 4);
        assert_eq!(i16::from_le_bytes([pcm[0], pcm[1]]), 1);
    }

    #[test]
    fn rejects_unknown_top_level_keys_only() {
        assert!(
            reject_unknown_keys(r#"{"target_sample_rate":8000}"#, &["target_sample_rate"]).is_ok()
        );
        assert_eq!(
            reject_unknown_keys(
                r#"{"target_sample_rate":8000,"mode":"fast"}"#,
                &["target_sample_rate"]
            ),
            Err("unknown config field 'mode'".to_string())
        );
        // Nested objects are not config fields of the owning capability.
        assert!(reject_unknown_keys(r#"{"outer":{"mode":"fast"}}"#, &["outer"]).is_ok());
    }

    #[test]
    fn requires_an_empty_object_for_optionless_capabilities() {
        assert!(require_empty_object("{}", "probe").is_ok());
        assert!(require_empty_object("{ }", "probe").is_ok());
        for cfg in ["[]", "null", "5", "", r#""text""#] {
            assert!(require_empty_object(cfg, "probe").is_err(), "{cfg}");
        }
        assert_eq!(
            require_empty_object("[]", "level"),
            Err("level: config must be an empty object (got '[]')".to_string())
        );
    }
}
