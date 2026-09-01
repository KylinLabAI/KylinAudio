//! Voice Activity Detection (VAD) — locates speech segments, drops silence.
//!
//! A lightweight energy/periodicity detector operating on fixed-size frames.
//! Configurable; deterministic so it runs with zero model download (offline-first).

use crate::audio::AudioFrame;

/// VAD tunables.
#[derive(Clone, Debug)]
pub struct VadConfig {
    /// Analysis frame length in milliseconds.
    pub frame_ms: usize,
    /// Frame hop in milliseconds.
    pub hop_ms: usize,
    /// RMS energy threshold in [0,1] (normalized by 32768) to mark a frame as speech.
    pub energy_threshold: f32,
    /// Minimum speech segment duration (ms) to keep (filters out clicks).
    pub min_speech_ms: usize,
}

impl Default for VadConfig {
    fn default() -> Self {
        VadConfig {
            frame_ms: 20,
            hop_ms: 10,
            energy_threshold: 0.02,
            min_speech_ms: 200,
        }
    }
}

/// A detected speech segment, expressed in sample indices.
#[derive(Clone, Copy, Debug, PartialEq, Eq)]
pub struct Segment {
    pub start_sample: usize,
    pub end_sample: usize,
}

/// Voice Activity Detector.
pub struct Vad {
    pub config: VadConfig,
}

impl Vad {
    pub fn new(config: VadConfig) -> Self {
        Vad { config }
    }

    /// Detect speech segments in `frame`.
    pub fn detect(&self, frame: &AudioFrame) -> Vec<Segment> {
        let sr = frame.sample_rate as f32;
        let frame_len = (self.config.frame_ms as f32 / 1000.0 * sr).round() as usize;
        let hop = (self.config.hop_ms as f32 / 1000.0 * sr).round() as usize;
        let frame_len = frame_len.max(1);
        let hop = hop.max(1);
        let pcm = &frame.pcm;
        if pcm.is_empty() {
            return vec![];
        }

        // Per-frame speech flags.
        let mut flags = Vec::new();
        let mut i = 0;
        while i + frame_len <= pcm.len() {
            let energy = rms(&pcm[i..i + frame_len]);
            flags.push(energy >= self.config.energy_threshold);
            i += hop;
        }

        // Merge consecutive speech frames; keep segments longer than min_speech_ms.
        let mut segs = Vec::new();
        let mut start: Option<usize> = None;
        for (idx, &sp) in flags.iter().enumerate() {
            let pos = idx * hop;
            if sp && start.is_none() {
                start = Some(pos);
            }
            let last = idx == flags.len() - 1;
            if (!sp || last) && start.is_some() {
                let end = if sp { pos + frame_len } else { pos };
                let dur_ms = (end.saturating_sub(start.unwrap())) as f32 / sr * 1000.0;
                if dur_ms >= self.config.min_speech_ms as f32 {
                    segs.push(Segment {
                        start_sample: start.unwrap(),
                        end_sample: end.min(pcm.len()),
                    });
                }
                start = None;
            }
        }
        segs
    }
}

/// Root-mean-square of an i16 slice, normalized to [0,1].
pub fn rms(s: &[i16]) -> f32 {
    if s.is_empty() {
        return 0.0;
    }
    let sum: f64 = s.iter().map(|&x| (x as f64) * (x as f64)).sum();
    ((sum / s.len() as f64).sqrt() / 32768.0) as f32
}
