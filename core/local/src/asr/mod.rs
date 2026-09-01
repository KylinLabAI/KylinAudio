//! Acoustic model + decoding: feature extraction → model → CTC-style decode.

pub mod decode;
pub mod feature;
pub mod model;

use crate::audio::AudioFrame;
use crate::vad::{Segment, Vad, VadConfig};
pub use model::{AsrModel, DemoAsrModel, WhisperCppModel};

/// ASR engine configuration.
#[derive(Clone, Debug)]
pub struct AsrConfig {
    pub sample_rate: u32,
    pub n_mels: usize,
    pub frame_ms: usize,
    pub hop_ms: usize,
}

impl Default for AsrConfig {
    fn default() -> Self {
        AsrConfig {
            sample_rate: 16000,
            n_mels: 80,
            frame_ms: 20,
            hop_ms: 10,
        }
    }
}

/// A recognized utterance.
#[derive(Clone, Debug)]
pub struct Utterance {
    pub text: String,
    pub confidence: f32,
    pub start_ms: u64,
}

/// The ASR engine: VAD + acoustic model + decode, in one reusable object.
pub struct AsrEngine<M: AsrModel> {
    pub config: AsrConfig,
    pub model: M,
    vad: Vad,
}

impl<M: AsrModel> AsrEngine<M> {
    pub fn new(config: AsrConfig, model: M) -> Self {
        let vad = Vad::new(VadConfig {
            frame_ms: config.frame_ms,
            hop_ms: config.hop_ms,
            energy_threshold: 0.02,
            min_speech_ms: config.frame_ms,
        });
        AsrEngine { config, model, vad }
    }

    pub fn vad(&self) -> &Vad {
        &self.vad
    }

    /// Recognize a single segment (already bounded by VAD).
    pub fn recognize_segment(&self, frame: &AudioFrame, seg: &Segment) -> Utterance {
        let end = seg.end_sample.min(frame.pcm.len());
        let slice = if end > seg.start_sample {
            &frame.pcm[seg.start_sample..end]
        } else {
            &frame.pcm[..]
        };
        // Real models consume raw PCM directly (whisper.cpp); the Demo model's
        // default `recognize_pcm` still routes through `feature::frame_energy`.
        // Use the frame's own sample rate so non-16 kHz input resamples correctly.
        let (text, conf) = self.model.recognize_pcm(slice, frame.sample_rate);
        let start_ms = seg.start_sample as u64 * 1000 / frame.sample_rate as u64;
        Utterance {
            text,
            confidence: conf,
            start_ms,
        }
    }

    /// Recognize every segment, returning one `Utterance` per segment.
    pub fn recognize(&self, frame: &AudioFrame, segments: &[Segment]) -> Vec<Utterance> {
        segments
            .iter()
            .map(|s| self.recognize_segment(frame, s))
            .collect()
    }
}
