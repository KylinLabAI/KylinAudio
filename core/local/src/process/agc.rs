//! `agc` capability: model-free automatic gain control.
//!
//! A one-pole RMS envelope follower (≈50 ms window) drives a smoothed gain
//! that moves the signal towards `target_dbfs`, bounded by `max_gain_db`
//! (boost) and `max_cut_db` (attenuation). When a burst starts from digital
//! silence the envelope initializes to the first sample above the silence
//! threshold, so the opening is not boosted as if it were silence. The gain is
//! applied sample-by-sample, so the output has exactly the input length and no
//! delay, and the sample rate is preserved (8-48 kHz). No model asset and no
//! network access are involved.
//!
//! Quality boundary: this is a leveler, not a limiter or a compressor with
//! ratio/knee control. Transients faster than `attack_ms` briefly overshoot the
//! target (the output is saturating-clamped, never wrapped), and boosting a
//! noisy floor raises that noise along with the wanted signal. Silence (below
//! ≈ -100 dBFS) is passed through unchanged instead of being amplified.

use super::{encode_output, reject_unknown_keys, OutputEncoding};
use crate::audio::{AudioBuffer, AudioError, AudioResult};
use crate::json;

/// Smallest accepted input sample rate.
const MIN_RATE: u32 = 8_000;
/// Largest accepted input sample rate.
const MAX_RATE: u32 = 48_000;
/// 16-bit full-scale magnitude used to normalize sample values.
const FULL_SCALE: f64 = 32768.0;
/// Envelope power treated as digital silence (≈ -100 dBFS) and never boosted.
const SILENCE_POWER: f64 = 1.0e-10;
/// Reported floor for silent/zero amplitude (`-120 dBFS`).
const FLOOR_DBFS: f64 = -120.0;

/// Default output target level.
const DEFAULT_TARGET_DBFS: f32 = -20.0;
/// Default envelope/gain attack time.
const DEFAULT_ATTACK_MS: u32 = 10;
/// Default envelope/gain release time.
const DEFAULT_RELEASE_MS: u32 = 200;
/// Default maximum boost.
const DEFAULT_MAX_GAIN_DB: f32 = 20.0;
/// Default maximum attenuation.
const DEFAULT_MAX_CUT_DB: f32 = 12.0;
/// Accepted `target_dbfs` bounds. `-3` dBFS RMS is a full-scale sine, so a
/// higher target could only clip.
const MIN_TARGET_DBFS: f32 = -60.0;
const MAX_TARGET_DBFS: f32 = -3.0;
/// Level-detector window: a symmetric 50 ms RMS average, which keeps the
/// estimate unbiased for periodic signals (an asymmetric follower would lock
/// onto the ripple and over-estimate the level).
const LEVEL_WINDOW_MS: u32 = 50;
/// Accepted attack bounds in milliseconds.
const MIN_ATTACK_MS: u32 = 1;
const MAX_ATTACK_MS: u32 = 1_000;
/// Accepted release bounds in milliseconds.
const MIN_RELEASE_MS: u32 = 10;
const MAX_RELEASE_MS: u32 = 5_000;
/// Accepted boost/cut bounds in dB.
const MAX_MAX_GAIN_DB: f32 = 60.0;
const MAX_MAX_CUT_DB: f32 = 40.0;

/// `agc` configuration:
/// `{"target_dbfs":-20.0,"attack_ms":10,"release_ms":200,"max_gain_db":20.0,
/// "max_cut_db":12.0,"output_encoding":"wav"}`.
#[derive(Clone, Copy, Debug, PartialEq)]
pub struct AgcConfig {
    /// Desired output level in dBFS RMS (`-60.0..=-3.0`).
    pub target_dbfs: f32,
    /// Attack time constant in milliseconds (`1..=1000`).
    pub attack_ms: u32,
    /// Release time constant in milliseconds (`10..=5000`).
    pub release_ms: u32,
    /// Maximum boost in dB (`0.0..=60.0`).
    pub max_gain_db: f32,
    /// Maximum attenuation in dB (`0.0..=40.0`).
    pub max_cut_db: f32,
    /// Container of the returned bytes.
    pub output_encoding: OutputEncoding,
}

impl Default for AgcConfig {
    fn default() -> Self {
        AgcConfig {
            target_dbfs: DEFAULT_TARGET_DBFS,
            attack_ms: DEFAULT_ATTACK_MS,
            release_ms: DEFAULT_RELEASE_MS,
            max_gain_db: DEFAULT_MAX_GAIN_DB,
            max_cut_db: DEFAULT_MAX_CUT_DB,
            output_encoding: OutputEncoding::Wav,
        }
    }
}

impl AgcConfig {
    /// Parse the capability config; unknown keys and out-of-range values fail.
    pub fn from_json(cfg: Option<&str>) -> Result<Self, String> {
        let cfg = cfg.unwrap_or("{}");
        reject_unknown_keys(
            cfg,
            &[
                "target_dbfs",
                "attack_ms",
                "release_ms",
                "max_gain_db",
                "max_cut_db",
                "output_encoding",
            ],
        )?;

        let target_dbfs = match json::f32_field(cfg, "target_dbfs") {
            Some(value) => value,
            None if cfg.contains("\"target_dbfs\"") => {
                return Err("agc: 'target_dbfs' must be a number".to_string())
            }
            None => DEFAULT_TARGET_DBFS,
        };
        if !target_dbfs.is_finite() || !(MIN_TARGET_DBFS..=MAX_TARGET_DBFS).contains(&target_dbfs) {
            return Err(format!(
                "agc: 'target_dbfs' must be within {MIN_TARGET_DBFS}..={MAX_TARGET_DBFS} (got {target_dbfs})"
            ));
        }

        let attack_ms = match json::u32_field(cfg, "attack_ms") {
            Some(value) => value,
            None if cfg.contains("\"attack_ms\"") => {
                return Err("agc: 'attack_ms' must be a non-negative integer".to_string())
            }
            None => DEFAULT_ATTACK_MS,
        };
        if !(MIN_ATTACK_MS..=MAX_ATTACK_MS).contains(&attack_ms) {
            return Err(format!(
                "agc: 'attack_ms' must be within {MIN_ATTACK_MS}..={MAX_ATTACK_MS} (got {attack_ms})"
            ));
        }

        let release_ms = match json::u32_field(cfg, "release_ms") {
            Some(value) => value,
            None if cfg.contains("\"release_ms\"") => {
                return Err("agc: 'release_ms' must be a non-negative integer".to_string())
            }
            None => DEFAULT_RELEASE_MS,
        };
        if !(MIN_RELEASE_MS..=MAX_RELEASE_MS).contains(&release_ms) {
            return Err(format!(
                "agc: 'release_ms' must be within {MIN_RELEASE_MS}..={MAX_RELEASE_MS} (got {release_ms})"
            ));
        }

        let max_gain_db = match json::f32_field(cfg, "max_gain_db") {
            Some(value) => value,
            None if cfg.contains("\"max_gain_db\"") => {
                return Err("agc: 'max_gain_db' must be a number".to_string())
            }
            None => DEFAULT_MAX_GAIN_DB,
        };
        if !max_gain_db.is_finite() || !(0.0..=MAX_MAX_GAIN_DB).contains(&max_gain_db) {
            return Err(format!(
                "agc: 'max_gain_db' must be within 0.0..={MAX_MAX_GAIN_DB} (got {max_gain_db})"
            ));
        }

        let max_cut_db = match json::f32_field(cfg, "max_cut_db") {
            Some(value) => value,
            None if cfg.contains("\"max_cut_db\"") => {
                return Err("agc: 'max_cut_db' must be a number".to_string())
            }
            None => DEFAULT_MAX_CUT_DB,
        };
        if !max_cut_db.is_finite() || !(0.0..=MAX_MAX_CUT_DB).contains(&max_cut_db) {
            return Err(format!(
                "agc: 'max_cut_db' must be within 0.0..={MAX_MAX_CUT_DB} (got {max_cut_db})"
            ));
        }

        let output_encoding = match json::str_field(cfg, "output_encoding") {
            Some(value) => OutputEncoding::parse(&value).map_err(|_| {
                format!(
                    "agc: unsupported output_encoding '{value}' (expected \"pcm_s16le\" or \"wav\")"
                )
            })?,
            None if cfg.contains("\"output_encoding\"") => {
                return Err("agc: 'output_encoding' must be a string".to_string())
            }
            None => OutputEncoding::Wav,
        };

        Ok(AgcConfig {
            target_dbfs,
            attack_ms,
            release_ms,
            max_gain_db,
            max_cut_db,
            output_encoding,
        })
    }
}

/// The `agc` capability behind a unified handle.
#[derive(Debug)]
pub struct Agc {
    pub config: AgcConfig,
}

impl Agc {
    pub fn new(config: AgcConfig) -> Self {
        Agc { config }
    }

    /// Build from the C ABI `config_json` string.
    pub fn from_json(cfg: Option<&str>) -> Result<Self, String> {
        Ok(Agc::new(AgcConfig::from_json(cfg)?))
    }

    /// Decode the input buffer, apply the level control and encode the result.
    pub fn process(&self, buf: &AudioBuffer) -> Result<AudioResult, AudioError> {
        let frame = buf.decode_pcm()?;
        if !(MIN_RATE..=MAX_RATE).contains(&frame.sample_rate) {
            return Err(AudioError(format!(
                "agc: input sample_rate {} Hz is outside {MIN_RATE}..={MAX_RATE}",
                frame.sample_rate
            )));
        }

        let silent = frame.pcm.iter().all(|&s| s == 0);
        let input_samples = frame.len();
        let (samples, stats) = amplify(&frame.pcm, frame.sample_rate, &self.config);
        let out = crate::audio::AudioFrame {
            pcm: samples,
            sample_rate: frame.sample_rate,
        };
        let (data, encoding) = encode_output(&out, self.config.output_encoding);
        let mut result = AudioResult::with_audio(data, out.sample_rate, encoding);
        result.meta_json = Some(format!(
            "{{\"input_samples\":{},\"output_samples\":{},\"sample_rate\":{},\"duration_ms\":{},\"target_dbfs\":{:.4},\"attack_ms\":{},\"release_ms\":{},\"max_gain_db\":{:.4},\"max_cut_db\":{:.4},\"input_rms_dbfs\":{:.4},\"output_rms_dbfs\":{:.4},\"gain_min_db\":{:.4},\"gain_max_db\":{:.4},\"gain_mean_db\":{:.4},\"silent\":{silent}}}",
            input_samples,
            out.len(),
            out.sample_rate,
            out.duration_ms(),
            self.config.target_dbfs,
            self.config.attack_ms,
            self.config.release_ms,
            self.config.max_gain_db,
            self.config.max_cut_db,
            stats.input_rms_dbfs,
            stats.output_rms_dbfs,
            stats.gain_min_db,
            stats.gain_max_db,
            stats.gain_mean_db,
        ));
        Ok(result)
    }
}

/// Per-run statistics reported in `meta_json`.
struct Stats {
    input_rms_dbfs: f64,
    output_rms_dbfs: f64,
    gain_min_db: f64,
    gain_max_db: f64,
    gain_mean_db: f64,
}

/// Apply the level control and return exactly `pcm.len()` samples.
fn amplify(pcm: &[i16], sample_rate: u32, config: &AgcConfig) -> (Vec<i16>, Stats) {
    if pcm.is_empty() {
        return (
            Vec::new(),
            Stats {
                input_rms_dbfs: FLOOR_DBFS,
                output_rms_dbfs: FLOOR_DBFS,
                gain_min_db: 0.0,
                gain_max_db: 0.0,
                gain_mean_db: 0.0,
            },
        );
    }

    let target = 10.0f64.powf(f64::from(config.target_dbfs) / 20.0);
    let max_gain = 10.0f64.powf(f64::from(config.max_gain_db) / 20.0);
    let max_cut = 10.0f64.powf(-f64::from(config.max_cut_db) / 20.0);
    let attack = time_coefficient(config.attack_ms, sample_rate);
    let release = time_coefficient(config.release_ms, sample_rate);
    let level = time_coefficient(LEVEL_WINDOW_MS, sample_rate);

    let mut envelope = 0.0f64;
    let mut gain = 1.0f64;
    let mut out = Vec::with_capacity(pcm.len());
    let mut input_sq = 0.0f64;
    let mut output_sq = 0.0f64;
    let mut gain_min = f64::MAX;
    let mut gain_max = f64::MIN;
    let mut gain_sum = 0.0f64;

    for &sample in pcm {
        let value = f64::from(sample) / FULL_SCALE;
        let power = value * value;

        // A rise out of digital silence starts the envelope at the new value
        // instead of a near-zero one, which would otherwise command a full
        // boost for the first `LEVEL_WINDOW_MS` of a burst. Otherwise the
        // detector is a symmetric one-pole average of the power.
        if envelope <= SILENCE_POWER && power > SILENCE_POWER {
            envelope = power;
        } else {
            envelope = level * envelope + (1.0 - level) * power;
        }

        // `min`/`max` instead of `clamp`: a hand-built `AgcConfig` with a
        // non-finite cap must not panic, and valid configs clamp identically.
        let desired = if envelope <= SILENCE_POWER {
            1.0
        } else {
            (target / envelope.sqrt()).min(max_gain).max(max_cut)
        };
        let coefficient = if desired < gain { attack } else { release };
        gain = coefficient * gain + (1.0 - coefficient) * desired;

        input_sq += power;
        let limited = (value * gain).clamp(-1.0, 32767.0 / 32768.0);
        output_sq += limited * limited;
        gain_min = gain_min.min(gain);
        gain_max = gain_max.max(gain);
        gain_sum += gain;
        out.push((limited * FULL_SCALE).round() as i16);
    }

    let count = pcm.len() as f64;
    (
        out,
        Stats {
            input_rms_dbfs: dbfs((input_sq / count).sqrt()),
            output_rms_dbfs: dbfs((output_sq / count).sqrt()),
            gain_min_db: 20.0 * gain_min.log10(),
            gain_max_db: 20.0 * gain_max.log10(),
            gain_mean_db: 20.0 * (gain_sum / count).log10(),
        },
    )
}

/// One-pole coefficient for a time constant in milliseconds.
fn time_coefficient(ms: u32, sample_rate: u32) -> f64 {
    let seconds = f64::from(ms) / 1000.0;
    (-1.0 / (seconds * f64::from(sample_rate))).exp()
}

/// Convert a normalized amplitude to dBFS, clamped to [`FLOOR_DBFS`].
fn dbfs(amplitude: f64) -> f64 {
    if amplitude <= 0.0 {
        FLOOR_DBFS
    } else {
        (20.0 * amplitude.log10()).max(FLOOR_DBFS)
    }
}

#[cfg(test)]
mod tests {
    use super::*;
    use crate::audio::{parse_wav, AudioEncoding};

    fn pcm_buffer(samples: &[i16], rate: u32) -> AudioBuffer {
        AudioBuffer {
            data: samples.iter().flat_map(|s| s.to_le_bytes()).collect(),
            sample_rate: rate,
            channels: 1,
            encoding: AudioEncoding::PcmS16Le,
        }
    }

    fn sine(len: usize, amplitude: f64, rate: usize) -> Vec<i16> {
        (0..len)
            .map(|i| {
                let phase = 2.0 * std::f64::consts::PI * 1000.0 * i as f64 / rate as f64;
                (amplitude * FULL_SCALE * phase.sin()).round() as i16
            })
            .collect()
    }

    fn process(cfg: &str, samples: &[i16]) -> (Vec<i16>, AudioResult) {
        let cap = Agc::from_json(Some(cfg)).expect("config");
        let out = cap.process(&pcm_buffer(samples, 16000)).expect("process");
        let frame = parse_wav(&out.data).expect("wav output");
        (frame.pcm, out)
    }

    /// RMS in dBFS over the second half, i.e. after the attack/release settled.
    fn settled_rms_dbfs(samples: &[i16]) -> f64 {
        rms_dbfs(&samples[samples.len() / 2..])
    }

    /// RMS in dBFS over exactly the given slice.
    fn rms_dbfs(samples: &[i16]) -> f64 {
        let sum_sq: f64 = samples
            .iter()
            .map(|&s| {
                let v = f64::from(s) / FULL_SCALE;
                v * v
            })
            .sum();
        dbfs((sum_sq / samples.len() as f64).sqrt())
    }

    fn field(meta: &str, key: &str) -> f64 {
        let needle = format!("\"{key}\":");
        let start = meta.find(&needle).expect("field") + needle.len();
        let rest = &meta[start..];
        let end = rest.find(|c| c == ',' || c == '}').expect("value end");
        rest[..end].parse().expect("number")
    }

    #[test]
    fn quiet_tone_is_brought_to_the_target() {
        let samples = sine(16000, 0.03, 16000);
        let (out, result) = process("{}", &samples);
        let level = settled_rms_dbfs(&out);
        assert!(
            (level + 20.0).abs() < 1.0,
            "expected ≈ -20 dBFS, got {level:.2}"
        );
        let meta = result.meta_json.expect("meta");
        assert!(meta.contains("\"silent\":false"), "{meta}");
        assert!(field(&meta, "input_rms_dbfs") < -28.0, "{meta}");
        assert!(
            (field(&meta, "output_rms_dbfs") + 20.0).abs() < 1.5,
            "{meta}"
        );
        assert!(field(&meta, "gain_max_db") > 5.0, "{meta}");
    }

    #[test]
    fn loud_input_is_cut_toward_the_target() {
        let samples = sine(16000, 0.9, 16000);
        let (out, _) = process(r#"{"max_cut_db":30.0}"#, &samples);
        let level = settled_rms_dbfs(&out);
        assert!(
            (level + 20.0).abs() < 1.0,
            "expected ≈ -20 dBFS, got {level:.2}"
        );
    }

    #[test]
    fn max_cut_db_bounds_the_attenuation() {
        // Input RMS is about -3.9 dBFS; a 6 dB cap can only reach -9.9 dBFS.
        let samples = sine(16000, 0.9, 16000);
        let (out, result) = process(r#"{"max_cut_db":6.0}"#, &samples);
        let level = settled_rms_dbfs(&out);
        assert!(
            (level + 9.9).abs() < 1.0,
            "expected ≈ -9.9 dBFS, got {level:.2}"
        );
        let meta = result.meta_json.expect("meta");
        assert!(field(&meta, "gain_min_db") >= -6.01, "{meta}");
    }

    #[test]
    fn max_gain_db_bounds_the_boost() {
        let samples = sine(16000, 0.001, 16000);
        let (out, result) = process(r#"{"max_gain_db":10.0}"#, &samples);
        let level = settled_rms_dbfs(&out);
        // Input RMS is about -63 dBFS; a 10 dB cap lands near -53 dBFS.
        assert!(
            (level + 53.1).abs() < 1.5,
            "expected ≈ -53 dBFS, got {level:.2}"
        );
        let meta = result.meta_json.expect("meta");
        assert!(field(&meta, "gain_max_db") <= 10.01, "{meta}");
    }

    #[test]
    fn zero_gain_cap_leaves_a_quiet_signal_untouched() {
        let samples = sine(1024, 0.03, 16000);
        let (out, _) = process(r#"{"max_gain_db":0.0}"#, &samples);
        assert_eq!(out, samples);
    }

    #[test]
    fn preserves_length_rate_and_container() {
        for len in [0usize, 1, 511, 512, 513, 16000] {
            let (out, result) = process("{}", &sine(len, 0.5, 16000));
            assert_eq!(out.len(), len, "length {len}");
            assert_eq!(result.sample_rate, 16000);
            assert_eq!(result.channels, 1);
            assert_eq!(result.encoding, AudioEncoding::Wav);
            let meta = result.meta_json.expect("meta");
            assert!(meta.contains(&format!("\"input_samples\":{len}")), "{meta}");
            assert!(
                meta.contains(&format!("\"output_samples\":{len}")),
                "{meta}"
            );
        }
    }

    #[test]
    fn silence_stays_silent_and_gain_is_unity() {
        let (out, result) = process("{}", &vec![0i16; 1600]);
        assert!(out.iter().all(|&s| s == 0));
        let meta = result.meta_json.expect("meta");
        assert!(meta.contains("\"silent\":true"), "{meta}");
        assert!((field(&meta, "gain_max_db")).abs() < 0.01, "{meta}");
        assert_eq!(field(&meta, "input_rms_dbfs"), -120.0, "{meta}");
    }

    #[test]
    fn raw_pcm_output_keeps_the_configured_container() {
        let cap = Agc::from_json(Some(r#"{"output_encoding":"pcm_s16le"}"#)).expect("config");
        let out = cap
            .process(&pcm_buffer(&sine(1024, 0.5, 16000), 16000))
            .expect("process");
        assert_eq!(out.encoding, AudioEncoding::PcmS16Le);
        assert_eq!(out.data.len(), 2048);
    }

    #[test]
    fn attack_and_release_time_constants_change_the_transition() {
        // Fast attack: the cut is applied within the first 100 ms.
        let loud = sine(8000, 0.9, 16000);
        let fast = process(r#"{"max_cut_db":40.0,"attack_ms":1}"#, &loud).0;
        let slow = process(r#"{"max_cut_db":40.0,"attack_ms":1000}"#, &loud).0;
        let fast_head = rms_dbfs(&fast[..1600]);
        let slow_head = rms_dbfs(&slow[..1600]);
        assert!(
            fast_head + 6.0 < slow_head,
            "1 ms attack {fast_head:.2} dBFS vs 1000 ms {slow_head:.2} dBFS"
        );

        // Fast release: the boost is applied within the first 100 ms.
        let quiet = sine(8000, 0.03, 16000);
        let fast = process(r#"{"max_gain_db":40.0,"release_ms":10}"#, &quiet).0;
        let slow = process(r#"{"max_gain_db":40.0,"release_ms":5000}"#, &quiet).0;
        let fast_head = rms_dbfs(&fast[..1600]);
        let slow_head = rms_dbfs(&slow[..1600]);
        assert!(
            fast_head > slow_head + 6.0,
            "10 ms release {fast_head:.2} dBFS vs 5000 ms {slow_head:.2} dBFS"
        );
    }

    #[test]
    fn processing_is_deterministic_and_stateless() {
        let cap = Agc::from_json(Some("{}")).expect("config");
        let samples = sine(4096, 0.2, 16000);
        let first = cap
            .process(&pcm_buffer(&samples, 16000))
            .expect("first call");
        let second = cap
            .process(&pcm_buffer(&samples, 16000))
            .expect("second call");
        assert_eq!(first.data, second.data);
        assert_eq!(first.meta_json, second.meta_json);
    }

    #[test]
    fn full_scale_boost_saturates_at_the_rails_without_sign_wrap() {
        // A -3 dBFS RMS target is a full-scale sine: boosting a 0.5 amplitude
        // tone drives both rails, where the i16 conversion must saturate
        // without inverting the sign of a sample.
        let samples = sine(16000, 0.5, 16000);
        let (out, _) = process(
            r#"{"target_dbfs":-3.0,"max_gain_db":20.0,"release_ms":10}"#,
            &samples,
        );
        let peak = out.iter().map(|&s| i32::from(s)).max().unwrap();
        let trough = out.iter().map(|&s| i32::from(s)).min().unwrap();
        assert_eq!(peak, i32::from(i16::MAX), "positive rail");
        assert_eq!(trough, i32::from(i16::MIN), "negative rail");
        for (&input, &output) in samples.iter().zip(&out) {
            if input > 0 {
                assert!(output >= 0, "sign wrapped: {input} -> {output}");
            }
            if input < 0 {
                assert!(output <= 0, "sign wrapped: {input} -> {output}");
            }
        }
    }

    #[test]
    fn extreme_samples_and_dc_are_bounded() {
        let samples = [i16::MIN, i16::MIN, 0, i16::MAX, i16::MAX];
        let (out, _) = process(r#"{"target_dbfs":-3.0,"max_gain_db":60.0}"#, &samples);
        assert_eq!(out.len(), samples.len());
        assert!(out[0] < 0 && out[3] > 0, "signs preserved: {out:?}");

        let (dc, _) = process("{}", &vec![1000i16; 16000]);
        let level = settled_rms_dbfs(&dc);
        assert!(
            (level + 20.0).abs() < 1.0,
            "expected ≈ -20 dBFS for a DC input, got {level:.2}"
        );
    }

    #[test]
    fn single_non_zero_sample_is_processed() {
        let (out, result) = process("{}", &[1000]);
        assert_eq!(out.len(), 1);
        assert!(out[0] > 0);
        let meta = result.meta_json.expect("meta");
        assert!(meta.contains("\"input_samples\":1"), "{meta}");
        assert!(meta.contains("\"silent\":false"), "{meta}");
    }

    #[test]
    fn hand_built_non_finite_config_does_not_panic() {
        let config = AgcConfig {
            target_dbfs: f32::NAN,
            max_gain_db: f32::NAN,
            ..AgcConfig::default()
        };
        let out = Agc::new(config)
            .process(&pcm_buffer(&sine(512, 0.5, 16000), 16000))
            .expect("process");
        assert!(out.data.len() == 512 * 2 + 44);
    }

    #[test]
    fn rejects_unknown_and_out_of_range_config() {
        assert_eq!(
            Agc::from_json(Some(r#"{"mode":"fast"}"#)).unwrap_err(),
            "unknown config field 'mode'".to_string()
        );
        assert_eq!(
            Agc::from_json(Some(r#"{"target_dbfs":0}"#)).unwrap_err(),
            "agc: 'target_dbfs' must be within -60..=-3 (got 0)".to_string()
        );
        assert_eq!(
            Agc::from_json(Some(r#"{"target_dbfs":"loud"}"#)).unwrap_err(),
            "agc: 'target_dbfs' must be a number".to_string()
        );
        assert_eq!(
            Agc::from_json(Some(r#"{"attack_ms":0}"#)).unwrap_err(),
            "agc: 'attack_ms' must be within 1..=1000 (got 0)".to_string()
        );
        assert_eq!(
            Agc::from_json(Some(r#"{"attack_ms":1.5}"#)).unwrap_err(),
            "agc: 'attack_ms' must be a non-negative integer".to_string()
        );
        assert_eq!(
            Agc::from_json(Some(r#"{"max_gain_db":1e9}"#)).unwrap_err(),
            "agc: 'max_gain_db' must be within 0.0..=60 (got 1000000000)".to_string()
        );
        assert_eq!(
            Agc::from_json(Some(r#"{"release_ms":5}"#)).unwrap_err(),
            "agc: 'release_ms' must be within 10..=5000 (got 5)".to_string()
        );
        assert_eq!(
            Agc::from_json(Some(r#"{"max_gain_db":61}"#)).unwrap_err(),
            "agc: 'max_gain_db' must be within 0.0..=60 (got 61)".to_string()
        );
        assert_eq!(
            Agc::from_json(Some(r#"{"max_cut_db":41}"#)).unwrap_err(),
            "agc: 'max_cut_db' must be within 0.0..=40 (got 41)".to_string()
        );
        assert_eq!(
            Agc::from_json(Some(r#"{"output_encoding":"mp3"}"#)).unwrap_err(),
            "agc: unsupported output_encoding 'mp3' (expected \"pcm_s16le\" or \"wav\")"
                .to_string()
        );
    }

    #[test]
    fn accepts_the_rate_bounds_and_rejects_others() {
        let cap = Agc::from_json(None).expect("config");
        for rate in [MIN_RATE, MAX_RATE] {
            let input = pcm_buffer(&sine(160, 0.5, rate as usize), rate);
            assert!(cap.process(&input).is_ok(), "rate {rate} must be accepted");
        }
        for rate in [MIN_RATE - 1, MAX_RATE + 1] {
            let err = cap
                .process(&pcm_buffer(&[1i16; 64], rate))
                .unwrap_err()
                .to_string();
            assert!(err.contains("outside 8000..=48000"), "{err}");
        }
        let text = AudioBuffer {
            data: b"hello".to_vec(),
            sample_rate: 16000,
            channels: 1,
            encoding: AudioEncoding::Utf8Text,
        };
        assert!(cap.process(&text).is_err());
    }

    #[test]
    fn empty_input_is_valid() {
        let cap = Agc::from_json(None).expect("config");
        let out = cap.process(&pcm_buffer(&[], 16000)).expect("process");
        let frame = parse_wav(&out.data).expect("wav output");
        assert_eq!(frame.pcm.len(), 0);
        let meta = out.meta_json.expect("meta");
        assert!(meta.contains("\"input_samples\":0"), "{meta}");
        assert!(meta.contains("\"silent\":true"), "{meta}");
    }
}
