//! Acoustic model abstraction + deterministic reference implementation.

use std::ffi::c_int;

use super::feature;
use whisper_rs::{
    FullParams, SamplingStrategy, WhisperContext, WhisperContextParameters, WhisperError,
};

/// An acoustic model consumes features and returns a transcript + confidence.
///
/// Real models (loaded from a `.kyml` model package) implement this trait. The
/// `model_api` version lets the engine validate compatibility against the loaded
/// model's `model_api` major version (see `binary-distribution.md`).
pub trait AsrModel {
    /// Recognize from pre-extracted features (the Demo/feature path).
    ///
    /// Real models that consume raw PCM (whisper) override
    /// [`Self::recognize_pcm`] and keep this default no-op.
    fn recognize(&self, _features: &[f32]) -> (String, f32) {
        (String::new(), 0.0)
    }

    /// Recognize from raw mono 16-bit PCM at `sample_rate` Hz.
    ///
    /// Default: extract per-window energy features and delegate to
    /// [`Self::recognize`], preserving the deterministic Demo path. Real models
    /// (whisper.cpp) override this to run their own mel extraction + decoder.
    fn recognize_pcm(&self, pcm: &[i16], sample_rate: u32) -> (String, f32) {
        let feats = feature::frame_energy(pcm, sample_rate);
        self.recognize(&feats)
    }

    fn model_api(&self) -> u32 {
        1
    }
}

impl AsrModel for Box<dyn AsrModel> {
    fn recognize(&self, features: &[f32]) -> (String, f32) {
        (**self).recognize(features)
    }
    fn recognize_pcm(&self, pcm: &[i16], sample_rate: u32) -> (String, f32) {
        (**self).recognize_pcm(pcm, sample_rate)
    }
}

/// Deterministic, model-free reference recognizer.
///
/// It needs no weights and no network, so the full pipeline is runnable and
/// testable in CI. Output is stable for a given input (count of active feature
/// windows → token string) and confidence scales with mean energy.
pub struct DemoAsrModel;

impl AsrModel for DemoAsrModel {
    fn recognize(&self, features: &[f32]) -> (String, f32) {
        let active = features.iter().filter(|&&x| x > 0.05).count();
        let mean = if features.is_empty() {
            0.0
        } else {
            features.iter().sum::<f32>() / features.len() as f32
        };
        let conf = (mean * 0.85 + 0.1).clamp(0.0, 1.0);
        let text = format!("kylin-audio-demo://tokens/{}", active);
        (text, conf)
    }
}

/// Real offline recognizer backed by whisper.cpp (via `whisper-rs`).
///
/// Loads a ggml model file (`ggml-base.bin`, …) at construction and runs the
/// full transcription pipeline inside whisper.cpp — its own mel extraction,
/// decoder and segmentation. Audio is normalized to the 16 kHz mono 16-bit
/// contract before being handed to whisper.cpp. Confidence is the mean token
/// probability over non-special tokens.
pub struct WhisperCppModel {
    ctx: WhisperContext,
    language: String,
    n_threads: u32,
}

impl WhisperCppModel {
    /// Load a ggml whisper model. `language` is an ISO 639-1 code ("zh", "en",
    /// …) or "auto"; `n_threads` is clamped to >= 1.
    pub fn new(
        model_path: &str,
        language: Option<&str>,
        n_threads: u32,
    ) -> Result<Self, WhisperError> {
        let ctx = WhisperContext::new_with_params(model_path, WhisperContextParameters::default())?;
        Ok(WhisperCppModel {
            ctx,
            language: language.unwrap_or("auto").to_string(),
            n_threads: n_threads.max(1),
        })
    }
}

impl AsrModel for WhisperCppModel {
    fn recognize_pcm(&self, pcm: &[i16], sample_rate: u32) -> (String, f32) {
        const TARGET_SR: u32 = 16_000;
        let pcm16 = if sample_rate == TARGET_SR {
            pcm.to_vec()
        } else {
            resample_linear(pcm, sample_rate, TARGET_SR)
        };
        if pcm16.is_empty() {
            return (String::new(), 0.0);
        }
        let audio: Vec<f32> = pcm16.iter().map(|&s| s as f32 / 32768.0).collect();

        let mut params = FullParams::new(SamplingStrategy::Greedy { best_of: 1 });
        if self.language.is_empty() || self.language == "auto" {
            params.set_language(None);
        } else {
            params.set_language(Some(self.language.as_str()));
        }
        params.set_n_threads(self.n_threads as c_int);
        params.set_print_special(false);
        params.set_print_progress(false);

        let mut state = match self.ctx.create_state() {
            Ok(s) => s,
            Err(_) => return (String::new(), 0.0),
        };
        if state.full(params, &audio).is_err() {
            return (String::new(), 0.0);
        }

        let mut text = String::new();
        let mut conf_sum = 0.0f32;
        let mut conf_n = 0u32;
        for i in 0..state.full_n_segments() {
            if let Some(seg) = state.get_segment(i) {
                if !text.is_empty() {
                    text.push(' ');
                }
                text.push_str(seg.to_str_lossy().unwrap_or_default().trim());
                for t in 0..seg.n_tokens() {
                    if let Some(tok) = seg.get_token(t) {
                        let tok_text = tok.to_str_lossy().unwrap_or_default();
                        if !tok_text.starts_with('[') {
                            conf_sum += tok.token_probability();
                            conf_n += 1;
                        }
                    }
                }
            }
        }
        let conf = if conf_n == 0 {
            0.0
        } else {
            (conf_sum / conf_n as f32).clamp(0.0, 1.0)
        };
        (text, conf)
    }
}

/// Linear resampler used to normalize any input sample rate to whisper.cpp's
/// 16 kHz mono contract (server-side heavy lifting stays with ffmpeg).
pub(crate) fn resample_linear(pcm: &[i16], src_sr: u32, dst_sr: u32) -> Vec<i16> {
    if src_sr == dst_sr || pcm.is_empty() {
        return pcm.to_vec();
    }
    let ratio = src_sr as f64 / dst_sr as f64;
    let out_len = (pcm.len() as f64 / ratio) as usize;
    let mut out = Vec::with_capacity(out_len);
    for i in 0..out_len {
        let pos = i as f64 * ratio;
        let i0 = pos.floor() as usize;
        let i1 = (i0 + 1).min(pcm.len() - 1);
        let frac = (pos - i0 as f64) as f32;
        out.push((pcm[i0] as f32 * (1.0 - frac) + pcm[i1] as f32 * frac) as i16);
    }
    out
}
