//! `level` capability: peak, RMS, true-peak, clipping and DC-offset statistics.
//!
//! Pure measurement over the decoded mono 16-bit frame; no audio is produced and
//! no model asset is required. `clipping_samples` counts samples with
//! `|sample| >= 32767` (so `-32768` also counts); `true_peak_dbfs` is an
//! unclamped 4× Catmull-Rom oversampling estimate (it can exceed 0 dBFS on
//! intersample peaks), not a certified ITU-R BS.1770 meter. All dBFS values are
//! clamped at a -120 dBFS floor. Empty input is valid and reported as silent.

use super::{reject_unknown_keys, require_empty_object};
use crate::audio::{AudioBuffer, AudioError, AudioResult};

/// Reported floor for silent/zero amplitude (`-120 dBFS`).
const FLOOR_DBFS: f64 = -120.0;
/// 16-bit full-scale magnitude used to normalize sample values.
const FULL_SCALE: f64 = 32768.0;

/// `level` configuration: an empty object (unknown keys fail).
#[derive(Clone, Copy, Debug, Default, PartialEq, Eq)]
pub struct LevelConfig;

impl LevelConfig {
    /// Parse the capability config; `level` takes no options.
    pub fn from_json(cfg: Option<&str>) -> Result<Self, String> {
        let cfg = cfg.unwrap_or("{}");
        reject_unknown_keys(cfg, &[])?;
        require_empty_object(cfg, "level")?;
        Ok(LevelConfig)
    }
}

/// The `level` capability behind a unified handle.
pub struct Level {
    pub config: LevelConfig,
}

impl Level {
    pub fn new(config: LevelConfig) -> Self {
        Level { config }
    }

    /// Build from the C ABI `config_json` string.
    pub fn from_json(cfg: Option<&str>) -> Result<Self, String> {
        Ok(Level::new(LevelConfig::from_json(cfg)?))
    }

    /// Measure the input and report statistics; no audio is produced.
    pub fn process(&self, buf: &AudioBuffer) -> Result<AudioResult, AudioError> {
        let frame = buf.decode_pcm()?;
        let samples = &frame.pcm;
        let frames = samples.len();

        let mut peak = 0.0f64;
        let mut sum = 0.0f64;
        let mut sum_sq = 0.0f64;
        let mut clipping = 0usize;
        for &sample in samples {
            let value = f64::from(sample) / FULL_SCALE;
            let magnitude = value.abs();
            if magnitude > peak {
                peak = magnitude;
            }
            if i32::from(sample).abs() >= 32767 {
                clipping += 1;
            }
            sum += value;
            sum_sq += value * value;
        }

        let rms = if frames == 0 {
            0.0
        } else {
            (sum_sq / frames as f64).sqrt()
        };
        let dc_offset = if frames == 0 {
            0.0
        } else {
            sum / frames as f64
        };
        let clipping_ratio = if frames == 0 {
            0.0
        } else {
            clipping as f64 / frames as f64
        };
        let true_peak = interpolated_peak(samples);

        let meta = format!(
            "{{\"peak_dbfs\":{:.4},\"rms_dbfs\":{:.4},\"true_peak_dbfs\":{:.4},\"clipping_samples\":{},\"clipping_ratio\":{:.6},\"dc_offset\":{:.6},\"silent\":{}}}",
            dbfs(peak),
            dbfs(rms),
            dbfs(true_peak),
            clipping,
            clipping_ratio,
            dc_offset,
            peak == 0.0
        );
        let mut result = AudioResult::with_meta(meta);
        result.sample_rate = frame.sample_rate;
        result.channels = 1;
        Ok(result)
    }
}

/// Convert a normalized amplitude to dBFS, clamped to [`FLOOR_DBFS`].
fn dbfs(amplitude: f64) -> f64 {
    if amplitude <= 0.0 {
        FLOOR_DBFS
    } else {
        (20.0 * amplitude.log10()).max(FLOOR_DBFS)
    }
}

/// 4× Catmull-Rom interpolated peak (an inter-sample true-peak estimate).
fn interpolated_peak(samples: &[i16]) -> f64 {
    let value = |index: isize| -> f64 {
        let clamped = index.clamp(0, samples.len().saturating_sub(1) as isize) as usize;
        f64::from(samples[clamped]) / FULL_SCALE
    };
    let mut peak = samples
        .iter()
        .map(|&s| (f64::from(s) / FULL_SCALE).abs())
        .fold(0.0f64, f64::max);
    for i in 0..samples.len().saturating_sub(1) {
        let i = i as isize;
        let (s0, s1, s2, s3) = (value(i - 1), value(i), value(i + 1), value(i + 2));
        for t in [0.25f64, 0.5, 0.75] {
            // Catmull-Rom basis between s1 and s2.
            let interpolated = 0.5
                * ((2.0 * s1)
                    + (-s0 + s2) * t
                    + (2.0 * s0 - 5.0 * s1 + 4.0 * s2 - s3) * t * t
                    + (-s0 + 3.0 * s1 - 3.0 * s2 + s3) * t * t * t);
            if interpolated.abs() > peak {
                peak = interpolated.abs();
            }
        }
    }
    peak
}

#[cfg(test)]
mod tests {
    use super::*;
    use crate::audio::AudioEncoding;

    fn pcm(samples: &[i16]) -> Vec<u8> {
        samples.iter().flat_map(|s| s.to_le_bytes()).collect()
    }

    fn buf(samples: &[i16]) -> AudioBuffer {
        AudioBuffer {
            data: pcm(samples),
            sample_rate: 16000,
            channels: 1,
            encoding: AudioEncoding::PcmS16Le,
        }
    }

    fn measure(samples: &[i16]) -> (AudioResult, String) {
        let cap = Level::from_json(Some("{}")).expect("config");
        let out = cap.process(&buf(samples)).expect("process");
        assert!(out.data.is_empty());
        let meta = out.meta_json.clone().expect("meta");
        (out, meta)
    }

    fn field(meta: &str, key: &str) -> f64 {
        let needle = format!("\"{key}\":");
        let start = meta.find(&needle).expect("field") + needle.len();
        let rest = &meta[start..];
        let end = rest.find(|c| c == ',' || c == '}').expect("value end");
        rest[..end].parse().expect("number")
    }

    #[test]
    fn full_scale_sine_peaks_at_zero_dbfs() {
        let samples: Vec<i16> = (0..1600)
            .map(|i| {
                let phase = 2.0 * std::f64::consts::PI * 440.0 * f64::from(i) / 16000.0;
                (32767.0 * phase.sin()).round() as i16
            })
            .collect();
        let (out, meta) = measure(&samples);
        assert_eq!(out.sample_rate, 16000);
        assert_eq!(out.channels, 1);
        assert!(field(&meta, "peak_dbfs").abs() < 0.01, "{meta}");
        assert!((field(&meta, "rms_dbfs") + 3.01).abs() < 0.1, "{meta}");
        assert!(field(&meta, "true_peak_dbfs") >= -0.01, "{meta}");
        assert!(field(&meta, "true_peak_dbfs") <= 0.1, "{meta}");
        assert!(field(&meta, "dc_offset").abs() < 0.001, "{meta}");
        assert!(meta.contains("\"silent\":false"), "{meta}");
    }

    #[test]
    fn silence_reports_the_floor_and_is_marked_silent() {
        let (_, meta) = measure(&vec![0i16; 800]);
        assert_eq!(field(&meta, "peak_dbfs"), -120.0, "{meta}");
        assert_eq!(field(&meta, "rms_dbfs"), -120.0, "{meta}");
        assert_eq!(field(&meta, "true_peak_dbfs"), -120.0, "{meta}");
        assert_eq!(field(&meta, "clipping_samples"), 0.0, "{meta}");
        assert_eq!(field(&meta, "clipping_ratio"), 0.0, "{meta}");
        assert!(meta.contains("\"silent\":true"), "{meta}");
    }

    #[test]
    fn square_wave_counts_every_clipped_sample() {
        let samples: Vec<i16> = (0..200)
            .map(|i| match i % 4 {
                0 => 32767,
                1 => -32767,
                2 => i16::MIN,
                _ => -32767,
            })
            .collect();
        let (_, meta) = measure(&samples);
        assert_eq!(field(&meta, "clipping_samples"), 200.0, "{meta}");
        assert_eq!(field(&meta, "clipping_ratio"), 1.0, "{meta}");
        assert!(field(&meta, "peak_dbfs").abs() < 0.01, "{meta}");
        assert!(meta.contains("\"silent\":false"), "{meta}");
    }

    #[test]
    fn constant_offset_reports_dc_and_matching_peak_and_rms() {
        let (_, meta) = measure(&vec![16384i16; 1600]);
        assert!((field(&meta, "dc_offset") - 0.5).abs() < 0.001, "{meta}");
        assert!((field(&meta, "peak_dbfs") + 6.02).abs() < 0.02, "{meta}");
        assert!((field(&meta, "rms_dbfs") + 6.02).abs() < 0.02, "{meta}");
    }

    #[test]
    fn empty_input_is_silent_with_zero_ratio() {
        let (_, meta) = measure(&[]);
        assert!(meta.contains("\"silent\":true"), "{meta}");
        assert_eq!(field(&meta, "clipping_ratio"), 0.0, "{meta}");
        assert_eq!(field(&meta, "dc_offset"), 0.0, "{meta}");
    }

    #[test]
    fn rejects_text_input() {
        let cap = Level::from_json(Some("{}")).expect("config");
        let input = AudioBuffer {
            data: b"hello".to_vec(),
            sample_rate: 16000,
            channels: 1,
            encoding: AudioEncoding::Utf8Text,
        };
        assert!(cap.process(&input).is_err());
    }

    #[test]
    fn rejects_unknown_and_non_object_config() {
        assert!(Level::from_json(None).is_ok());
        assert_eq!(
            LevelConfig::from_json(Some(r#"{"window":256}"#)).unwrap_err(),
            "unknown config field 'window'".to_string()
        );
        assert_eq!(
            LevelConfig::from_json(Some("[]")).unwrap_err(),
            "level: config must be an empty object (got '[]')".to_string()
        );
    }
}
