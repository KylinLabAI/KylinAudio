//! `denoise` capability: model-free spectral noise suppression.
//!
//! Decision-directed Wiener gain with minimum-statistics noise tracking over a
//! 512-point STFT (128-sample hop, periodic sqrt-Hann analysis/synthesis
//! windows). The gain is zero-phase, so the output has exactly the input length
//! and no delay. No model asset and no network access are involved.
//!
//! The noise estimate is the biased minimum of the smoothed periodogram over a
//! sliding window. While that window is still filling, the running mean of the
//! frames seen so far replaces it: a mean lags behind a sudden onset, so an
//! opening burst is judged against the earlier context instead of against
//! itself, and the first frames are not collapsed to the gain floor.
//!
//! Quality boundary: this is a conservative suppressor for stationary
//! background noise against non-stationary speech. It is not a neural
//! denoiser, does not dereverberate, keeps transients it cannot attribute to
//! noise, and a steady tonal signal is partly followed as "noise". A very low
//! `gain_floor_db` trades residual noise for musical-noise artifacts.

use std::collections::VecDeque;

use super::{encode_output, reject_unknown_keys, OutputEncoding};
use crate::audio::{AudioBuffer, AudioError, AudioResult};
use crate::json;

/// STFT size in samples (32 ms at 16 kHz).
const FFT_SIZE: usize = 512;
/// STFT hop in samples (8 ms at 16 kHz, 75 % overlap).
const HOP: usize = 128;
/// Smallest accepted input sample rate.
const MIN_RATE: u32 = 8_000;
/// Largest accepted input sample rate.
const MAX_RATE: u32 = 48_000;
/// Default maximum spectral attenuation.
const DEFAULT_FLOOR_DB: f32 = -8.0;
/// Default noise-tracking window.
const DEFAULT_WINDOW_MS: u32 = 500;
/// Noise-tracking window bounds in milliseconds.
const MIN_WINDOW_MS: u32 = 100;
const MAX_WINDOW_MS: u32 = 5_000;
/// Minimum accepted `gain_floor_db`.
const MIN_FLOOR_DB: f32 = -40.0;

/// Smoothing factor of the observed periodogram (5 frames ≈ 40 ms at 16 kHz).
const POWER_SMOOTH: f64 = 0.8;
/// Bias applied to the minimum power estimate. The minimum of a smoothed
/// periodogram sits below its mean (≈ 0.4 x for a stationary bin), so a factor
/// of 3 turns the minimum back into an unbiased noise-power estimate.
const NOISE_BIAS: f64 = 3.0;
/// Weight of the previous a-priori SNR in the decision-directed update.
const DD_ALPHA: f64 = 0.98;
/// Weight of the previous gain in the per-frame gain smoothing.
const GAIN_SMOOTH: f64 = 0.5;

/// `denoise` configuration:
/// `{"gain_floor_db":-8.0,"noise_window_ms":500,"output_encoding":"wav"}`.
#[derive(Clone, Copy, Debug, PartialEq)]
pub struct DenoiseConfig {
    /// Maximum spectral attenuation in dB (`-40.0..=0.0`).
    pub gain_floor_db: f32,
    /// Noise-tracking window in milliseconds (`100..=5000`).
    pub noise_window_ms: u32,
    /// Container of the returned bytes.
    pub output_encoding: OutputEncoding,
}

impl Default for DenoiseConfig {
    fn default() -> Self {
        DenoiseConfig {
            gain_floor_db: DEFAULT_FLOOR_DB,
            noise_window_ms: DEFAULT_WINDOW_MS,
            output_encoding: OutputEncoding::Wav,
        }
    }
}

impl DenoiseConfig {
    /// Parse the capability config; unknown keys and out-of-range values fail.
    pub fn from_json(cfg: Option<&str>) -> Result<Self, String> {
        let cfg = cfg.unwrap_or("{}");
        reject_unknown_keys(
            cfg,
            &["gain_floor_db", "noise_window_ms", "output_encoding"],
        )?;

        let gain_floor_db = match json::f32_field(cfg, "gain_floor_db") {
            Some(value) => value,
            None if cfg.contains("\"gain_floor_db\"") => {
                return Err("denoise: 'gain_floor_db' must be a number".to_string())
            }
            None => DEFAULT_FLOOR_DB,
        };
        if !gain_floor_db.is_finite() || !(MIN_FLOOR_DB..=0.0).contains(&gain_floor_db) {
            return Err(format!(
                "denoise: 'gain_floor_db' must be within {MIN_FLOOR_DB}..=0.0 (got {gain_floor_db})"
            ));
        }

        let noise_window_ms = match json::u32_field(cfg, "noise_window_ms") {
            Some(value) => value,
            None if cfg.contains("\"noise_window_ms\"") => {
                return Err("denoise: 'noise_window_ms' must be a non-negative integer".to_string())
            }
            None => DEFAULT_WINDOW_MS,
        };
        if !(MIN_WINDOW_MS..=MAX_WINDOW_MS).contains(&noise_window_ms) {
            return Err(format!(
                "denoise: 'noise_window_ms' must be within {MIN_WINDOW_MS}..={MAX_WINDOW_MS} (got {noise_window_ms})"
            ));
        }

        let output_encoding = match json::str_field(cfg, "output_encoding") {
            Some(value) => OutputEncoding::parse(&value).map_err(|_| {
                format!(
                    "denoise: unsupported output_encoding '{value}' (expected \"pcm_s16le\" or \"wav\")"
                )
            })?,
            None if cfg.contains("\"output_encoding\"") => {
                return Err("denoise: 'output_encoding' must be a string".to_string())
            }
            None => OutputEncoding::Wav,
        };

        Ok(DenoiseConfig {
            gain_floor_db,
            noise_window_ms,
            output_encoding,
        })
    }
}

/// The `denoise` capability behind a unified handle.
#[derive(Debug)]
pub struct Denoise {
    pub config: DenoiseConfig,
}

impl Denoise {
    pub fn new(config: DenoiseConfig) -> Self {
        Denoise { config }
    }

    /// Build from the C ABI `config_json` string.
    pub fn from_json(cfg: Option<&str>) -> Result<Self, String> {
        Ok(Denoise::new(DenoiseConfig::from_json(cfg)?))
    }

    /// Decode the input buffer, suppress stationary noise and encode the result.
    pub fn process(&self, buf: &AudioBuffer) -> Result<AudioResult, AudioError> {
        let frame = buf.decode_pcm()?;
        if !(MIN_RATE..=MAX_RATE).contains(&frame.sample_rate) {
            return Err(AudioError(format!(
                "denoise: input sample_rate {} Hz is outside {MIN_RATE}..={MAX_RATE}",
                frame.sample_rate
            )));
        }

        let silent = frame.pcm.iter().all(|&s| s == 0);
        let input_samples = frame.len();
        let (samples, stats) = suppress(&frame.pcm, frame.sample_rate, &self.config);
        let out = crate::audio::AudioFrame {
            pcm: samples,
            sample_rate: frame.sample_rate,
        };
        let (data, encoding) = encode_output(&out, self.config.output_encoding);
        let mut result = AudioResult::with_audio(data, out.sample_rate, encoding);
        result.meta_json = Some(format!(
            "{{\"input_samples\":{},\"output_samples\":{},\"sample_rate\":{},\"duration_ms\":{},\"fft_size\":{FFT_SIZE},\"hop_samples\":{HOP},\"frames\":{},\"mean_gain_db\":{:.4},\"min_gain_db\":{:.4},\"silent\":{silent}}}",
            input_samples,
            out.len(),
            out.sample_rate,
            out.duration_ms(),
            stats.frames,
            stats.mean_gain_db,
            stats.min_gain_db,
        ));
        Ok(result)
    }
}

/// Per-run statistics reported in `meta_json`.
struct Stats {
    frames: usize,
    mean_gain_db: f64,
    min_gain_db: f64,
}

/// Run the STFT denoiser and return exactly `pcm.len()` samples.
fn suppress(pcm: &[i16], sample_rate: u32, config: &DenoiseConfig) -> (Vec<i16>, Stats) {
    if pcm.is_empty() {
        return (
            Vec::new(),
            Stats {
                frames: 0,
                mean_gain_db: 0.0,
                min_gain_db: 0.0,
            },
        );
    }

    let fft = Fft::new(FFT_SIZE);
    let window: Vec<f64> = (0..FFT_SIZE)
        .map(|i| {
            (0.5 - 0.5 * (2.0 * std::f64::consts::PI * i as f64 / FFT_SIZE as f64).cos()).sqrt()
        })
        .collect();

    let pad = FFT_SIZE;
    let total = ((pcm.len() + 2 * pad - FFT_SIZE) / HOP + 1) * HOP + FFT_SIZE;
    let mut padded = vec![0.0f64; total];
    for (dst, &src) in padded[pad..pad + pcm.len()].iter_mut().zip(pcm) {
        *dst = f64::from(src) / 32768.0;
    }

    let frames = 1 + (total - FFT_SIZE) / HOP;
    let bins = FFT_SIZE / 2 + 1;
    let noise_frames = (((f64::from(config.noise_window_ms) / 1000.0) * f64::from(sample_rate)
        / HOP as f64)
        .round() as usize)
        .clamp(2, 2_000);

    let floor = 10.0f64.powf(f64::from(config.gain_floor_db) / 20.0);
    let mut re = vec![0.0f64; FFT_SIZE];
    let mut im = vec![0.0f64; FFT_SIZE];
    let mut smoothed = vec![0.0f64; bins];

    // Sliding minimum of the smoothed power per bin (monotonic queues), plus the
    // running mean used while the window is still filling.
    let mut windows: Vec<VecDeque<(usize, f64)>> = (0..bins).map(|_| VecDeque::new()).collect();
    let mut cumulative = vec![0.0f64; bins];
    let mut prev_gain = vec![1.0f64; bins];
    let mut prev_gamma = vec![1.0f64; bins];

    let mut out = vec![0.0f64; total];
    let mut norm = vec![0.0f64; total];
    let mut gain_sum = 0.0f64;
    let mut gain_count = 0usize;
    let mut min_gain = 1.0f64;

    for frame in 0..frames {
        analyse(&fft, &window, &padded, frame, &mut re, &mut im);

        for k in 0..bins {
            let power = re[k] * re[k] + im[k] * im[k];
            smoothed[k] = POWER_SMOOTH * smoothed[k] + (1.0 - POWER_SMOOTH) * power;
            cumulative[k] += smoothed[k];

            let queue = &mut windows[k];
            while let Some(&(_, back)) = queue.back() {
                if back >= smoothed[k] {
                    queue.pop_back();
                } else {
                    break;
                }
            }
            queue.push_back((frame, smoothed[k]));
            while let Some(&(front, _)) = queue.front() {
                if front + noise_frames <= frame {
                    queue.pop_front();
                } else {
                    break;
                }
            }

            // A partial window minimum would just be the current frame; the
            // running mean is the only estimate that stays conservative (it is
            // inflated by speech) while the window is still filling.
            let noise = if frame + 1 < noise_frames {
                (cumulative[k] / (frame + 1) as f64).max(1e-12)
            } else {
                (NOISE_BIAS * queue.front().map_or(smoothed[k], |entry| entry.1)).max(1e-12)
            };
            let gamma = power / noise;
            let xi = DD_ALPHA * prev_gain[k] * prev_gain[k] * prev_gamma[k]
                + (1.0 - DD_ALPHA) * (gamma - 1.0).max(0.0);
            let target = (xi / (1.0 + xi)).sqrt().max(floor);
            let gain =
                (GAIN_SMOOTH * prev_gain[k] + (1.0 - GAIN_SMOOTH) * target).clamp(floor, 1.0);
            prev_gain[k] = gain;
            prev_gamma[k] = gamma;
            gain_sum += gain;
            gain_count += 1;
            if gain < min_gain {
                min_gain = gain;
            }
            re[k] *= gain;
            im[k] *= gain;
            if k > 0 && k < FFT_SIZE - k {
                re[FFT_SIZE - k] *= gain;
                im[FFT_SIZE - k] *= gain;
            }
        }

        fft.inverse(&mut re, &mut im);
        for i in 0..FFT_SIZE {
            let sample = re[i] * window[i];
            out[frame * HOP + i] += sample;
            norm[frame * HOP + i] += window[i] * window[i];
        }
    }

    let mut samples = Vec::with_capacity(pcm.len());
    for i in 0..pcm.len() {
        let index = pad + i;
        let value = if norm[index] > 1e-9 {
            out[index] / norm[index]
        } else {
            0.0
        };
        samples.push((value * 32768.0).round().clamp(-32768.0, 32767.0) as i16);
    }

    let mean_gain_db = if gain_count == 0 {
        0.0
    } else {
        20.0 * (gain_sum / gain_count as f64).log10()
    };
    (
        samples,
        Stats {
            frames,
            mean_gain_db,
            min_gain_db: 20.0 * min_gain.log10(),
        },
    )
}

/// Window one STFT frame out of the padded signal and transform it in place.
fn analyse(
    fft: &Fft,
    window: &[f64],
    padded: &[f64],
    frame: usize,
    re: &mut [f64],
    im: &mut [f64],
) {
    let start = frame * HOP;
    for (i, (dst_re, dst_im)) in re.iter_mut().zip(im.iter_mut()).enumerate() {
        *dst_re = padded[start + i] * window[i];
        *dst_im = 0.0;
    }
    fft.forward(re, im);
}

/// In-place iterative radix-2 complex FFT (power-of-two size only).
struct Fft {
    reorder: Vec<usize>,
    cos: Vec<f64>,
    sin: Vec<f64>,
}

impl Fft {
    fn new(n: usize) -> Self {
        assert!(n.is_power_of_two(), "FFT size must be a power of two");
        let bits = n.trailing_zeros();
        let reorder = (0..n)
            .map(|i| ((i as u32).reverse_bits() >> (32 - bits)) as usize)
            .collect();
        let cos = (0..n / 2)
            .map(|k| (2.0 * std::f64::consts::PI * k as f64 / n as f64).cos())
            .collect();
        let sin = (0..n / 2)
            .map(|k| -(2.0 * std::f64::consts::PI * k as f64 / n as f64).sin())
            .collect();
        Fft { reorder, cos, sin }
    }

    fn forward(&self, re: &mut [f64], im: &mut [f64]) {
        let n = re.len();
        for i in 0..n {
            let j = self.reorder[i];
            if i < j {
                re.swap(i, j);
                im.swap(i, j);
            }
        }
        let mut len = 2;
        while len <= n {
            let half = len / 2;
            let step = n / len;
            for start in (0..n).step_by(len) {
                for j in 0..half {
                    let wr = self.cos[j * step];
                    let wi = self.sin[j * step];
                    let a = start + j;
                    let b = a + half;
                    let vr = re[b] * wr - im[b] * wi;
                    let vi = re[b] * wi + im[b] * wr;
                    re[b] = re[a] - vr;
                    im[b] = im[a] - vi;
                    re[a] += vr;
                    im[a] += vi;
                }
            }
            len *= 2;
        }
    }

    fn inverse(&self, re: &mut [f64], im: &mut [f64]) {
        let n = re.len();
        for value in im.iter_mut() {
            *value = -*value;
        }
        self.forward(re, im);
        for value in im.iter_mut() {
            *value = -*value / n as f64;
        }
        for value in re.iter_mut() {
            *value /= n as f64;
        }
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

    fn process(cfg: &str, samples: &[i16]) -> (Vec<i16>, AudioResult) {
        let cap = Denoise::from_json(Some(cfg)).expect("config");
        let out = cap.process(&pcm_buffer(samples, 16000)).expect("process");
        let frame = parse_wav(&out.data).expect("wav output");
        (frame.pcm, out)
    }

    fn snr_db(clean: &[i16], test: &[i16]) -> f64 {
        let mut signal = 0.0f64;
        let mut error = 0.0f64;
        for (&c, &t) in clean.iter().zip(test) {
            let c = f64::from(c);
            let t = f64::from(t);
            signal += c * c;
            error += (t - c) * (t - c);
        }
        if error <= 0.0 {
            f64::INFINITY
        } else {
            10.0 * (signal / error).log10()
        }
    }

    /// Deterministic white noise in `[-0.5, 0.5)`.
    fn white_noise(len: usize, seed: u32) -> Vec<f64> {
        let mut state = seed;
        (0..len)
            .map(|_| {
                state = state.wrapping_mul(1_664_525).wrapping_add(1_013_904_223);
                (state >> 8) as f64 / 16_777_216.0 - 0.5
            })
            .collect()
    }

    /// Mix `noise` into `clean` at the requested SNR.
    fn mix_at(clean: &[i16], noise: &[f64], snr_db: f64) -> Vec<i16> {
        let signal_power: f64 = clean
            .iter()
            .map(|&s| {
                let s = f64::from(s);
                s * s
            })
            .sum::<f64>()
            / clean.len() as f64;
        let noise_power: f64 = noise.iter().map(|n| n * n).sum::<f64>() / noise.len() as f64;
        let scale = (signal_power / (noise_power * 10f64.powf(snr_db / 10.0))).sqrt();
        clean
            .iter()
            .zip(noise)
            .map(|(&c, n)| (f64::from(c) + n * scale).round().clamp(-32768.0, 32767.0) as i16)
            .collect()
    }

    /// Harmonic stack with a 3 Hz syllabic envelope: non-stationary like speech,
    /// so minimum statistics can find the gaps and treat them as noise.
    fn speech_like(len: usize, rate: usize) -> Vec<i16> {
        (0..len)
            .map(|i| {
                let t = i as f64 / rate as f64;
                let envelope = (0.5 - 0.5 * (2.0 * std::f64::consts::PI * 3.0 * t).cos()).powi(2);
                let tone = (2.0 * std::f64::consts::PI * 220.0 * t).sin()
                    + 0.5 * (2.0 * std::f64::consts::PI * 440.0 * t).sin()
                    + 0.25 * (2.0 * std::f64::consts::PI * 880.0 * t).sin();
                (6000.0 * envelope * tone).round() as i16
            })
            .collect()
    }

    fn energy(samples: &[i16]) -> f64 {
        samples.iter().map(|&s| f64::from(s) * f64::from(s)).sum()
    }

    #[test]
    fn preserves_length_and_sample_rate() {
        for len in [0usize, 1, 511, 512, 513, 16000] {
            let samples = vec![1i16; len];
            let (out, result) = process("{}", &samples);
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
    fn suppresses_deterministic_noise_at_zero_db() {
        let rate = 16000usize;
        let clean: Vec<i16> = (0..rate)
            .map(|i| {
                (8000.0 * (2.0 * std::f64::consts::PI * 440.0 * i as f64 / rate as f64).sin())
                    .round() as i16
            })
            .collect();
        let noisy = mix_at(&clean, &white_noise(clean.len(), 0x1234_5678), 0.0);

        let (denoised, result) = process("{}", &noisy);
        let before = snr_db(&clean, &noisy);
        let after = snr_db(&clean, &denoised);
        assert!(
            after > before + 2.0,
            "expected > 2 dB improvement, before {before:.2}, after {after:.2}"
        );
        let meta = result.meta_json.expect("meta");
        assert!(meta.contains("\"silent\":false"), "{meta}");
    }

    /// Regression: a short (1 s) clip at 10 dB SNR must not be degraded while the
    /// noise window is still filling. Before the global-minimum warm-up this
    /// clip measured about -2.9 dB.
    #[test]
    fn short_clip_at_ten_db_is_not_degraded() {
        let rate = 16000usize;
        let clean = speech_like(rate, rate);
        let noisy = mix_at(&clean, &white_noise(clean.len(), 0x9E37_79B9), 10.0);
        let (denoised, _) = process("{}", &noisy);
        let improvement = snr_db(&clean, &denoised) - snr_db(&clean, &noisy);
        assert!(
            improvement >= 0.3,
            "1 s clip at 10 dB improved by only {improvement:.2} dB"
        );
    }

    /// A noise-only input must be attenuated: a passthrough or a gain that only
    /// follows the signal level would leave it untouched.
    #[test]
    fn noise_only_input_is_attenuated() {
        let samples: Vec<i16> = white_noise(16000, 0x0BAD_F00D)
            .iter()
            .map(|n| (n * 12000.0).round() as i16)
            .collect();
        let (denoised, _) = process("{}", &samples);
        let attenuation = 10.0 * (energy(&denoised) / energy(&samples)).log10();
        assert!(
            attenuation <= -3.0,
            "noise-only input was attenuated by only {attenuation:.2} dB"
        );
        assert!(energy(&denoised) > 0.0, "output must not be muted");
    }

    #[test]
    fn raw_pcm_output_keeps_the_configured_container() {
        let cap = Denoise::from_json(Some(r#"{"output_encoding":"pcm_s16le"}"#)).expect("config");
        let out = cap
            .process(&pcm_buffer(&vec![100i16; 1024], 16000))
            .expect("process");
        assert_eq!(out.encoding, AudioEncoding::PcmS16Le);
        assert_eq!(out.data.len(), 2048);
    }

    #[test]
    fn silence_is_preserved_and_marked() {
        let (out, result) = process("{}", &vec![0i16; 800]);
        assert!(out.iter().all(|&s| s == 0));
        let meta = result.meta_json.expect("meta");
        assert!(meta.contains("\"silent\":true"), "{meta}");
    }

    #[test]
    fn processing_is_deterministic() {
        let samples: Vec<i16> = (0..4096).map(|i| ((i * 37) % 2001 - 1000) as i16).collect();
        let (a, _) = process("{}", &samples);
        let (b, _) = process("{}", &samples);
        assert_eq!(a, b);
    }

    #[test]
    fn rejects_unknown_and_out_of_range_config() {
        assert_eq!(
            Denoise::from_json(Some(r#"{"mode":"fast"}"#)).unwrap_err(),
            "unknown config field 'mode'".to_string()
        );
        assert_eq!(
            Denoise::from_json(Some(r#"{"gain_floor_db":5}"#)).unwrap_err(),
            "denoise: 'gain_floor_db' must be within -40..=0.0 (got 5)".to_string()
        );
        assert_eq!(
            Denoise::from_json(Some(r#"{"gain_floor_db":"loud"}"#)).unwrap_err(),
            "denoise: 'gain_floor_db' must be a number".to_string()
        );
        assert_eq!(
            Denoise::from_json(Some(r#"{"noise_window_ms":10}"#)).unwrap_err(),
            "denoise: 'noise_window_ms' must be within 100..=5000 (got 10)".to_string()
        );
        assert_eq!(
            Denoise::from_json(Some(r#"{"noise_window_ms":1.5}"#)).unwrap_err(),
            "denoise: 'noise_window_ms' must be within 100..=5000 (got 1)".to_string()
        );
        assert_eq!(
            Denoise::from_json(Some(r#"{"output_encoding":"mp3"}"#)).unwrap_err(),
            "denoise: unsupported output_encoding 'mp3' (expected \"pcm_s16le\" or \"wav\")"
                .to_string()
        );
    }

    #[test]
    fn rejects_out_of_range_sample_rates_and_text() {
        let cap = Denoise::from_json(None).expect("config");
        for rate in [4_000u32, 96_000] {
            let err = cap.error_for(rate);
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

    impl Denoise {
        fn error_for(&self, rate: u32) -> String {
            let input = pcm_buffer(&[1i16; 64], rate);
            self.process(&input).unwrap_err().to_string()
        }
    }

    #[test]
    fn empty_input_is_valid() {
        let cap = Denoise::from_json(None).expect("config");
        let out = cap.process(&pcm_buffer(&[], 16000)).expect("process");
        let frame = parse_wav(&out.data).expect("wav output");
        assert_eq!(frame.pcm.len(), 0);
        let meta = out.meta_json.expect("meta");
        assert!(meta.contains("\"input_samples\":0"), "{meta}");
        assert!(meta.contains("\"silent\":true"), "{meta}");
    }

    #[test]
    fn fft_roundtrip_is_identity() {
        let fft = Fft::new(FFT_SIZE);
        let mut re: Vec<f64> = (0..FFT_SIZE).map(|i| (i as f64 * 0.37).sin()).collect();
        let mut im = vec![0.0f64; FFT_SIZE];
        let expected = re.clone();
        fft.forward(&mut re, &mut im);
        fft.inverse(&mut re, &mut im);
        for (a, b) in re.iter().zip(&expected) {
            assert!((a - b).abs() < 1e-9, "{a} vs {b}");
        }
    }
}
