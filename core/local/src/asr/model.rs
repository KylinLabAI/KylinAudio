//! Acoustic model abstraction + deterministic reference implementation.

/// An acoustic model consumes features and returns a transcript + confidence.
///
/// Real models (loaded from a `.kyml` model package) implement this trait. The
/// `model_api` version lets the engine validate compatibility against the loaded
/// model's `model_api` major version (see `binary-distribution.md`).
pub trait AsrModel {
    fn recognize(&self, features: &[f32]) -> (String, f32);
    fn model_api(&self) -> u32 {
        1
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
        let text = format!("kylin-asr-demo://tokens/{}", active);
        (text, conf)
    }
}
