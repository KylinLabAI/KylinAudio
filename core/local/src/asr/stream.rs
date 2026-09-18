//! True streaming / incremental recognition (KylinASR real-time upgrade, G5).
//!
//! [`WhisperStream`] feeds PCM chunks and produces partial transcripts on a
//! fixed hop, plus a final segment list on [`WhisperStream::finalize`]. It is
//! **incremental** — each partial re-runs whisper.cpp on the audio heard so
//! far, so it reflects everything fed up to that point. `finalize()` runs one
//! last whisper pass over the full buffer (whisper's own segmentation) and
//! resets the stream for reuse.
//!
//! This complements — and does not replace — the pseudo-streaming
//! `kylin_asr_recognize_stream`: that function VAD-segments a *complete* buffer
//! in one call, whereas `kylin_asr_stream_*` is a real incremental recognizer
//! with per-chunk partial results and an explicit `finalize`.

use std::ffi::c_int;

use super::model::resample_linear;
use whisper_rs::{
    FullParams, SamplingStrategy, WhisperContext, WhisperContextParameters, WhisperError,
};

/// Target sample rate: the streaming recognizer normalizes every input to
/// 16 kHz mono (the SDK-wide audio contract).
const TARGET_SR: u32 = 16_000;

/// Streaming tunables (config_json keys: `language` / `n_threads` / `hop_ms`).
#[derive(Clone, Debug)]
pub struct StreamConfig {
    /// Recognizer language ("zh", "en", ...); `None` = auto-detect.
    pub language: Option<String>,
    pub n_threads: u32,
    /// Run the incremental pass every `hop_ms` of newly-fed audio (default 480).
    pub hop_ms: u32,
}

impl Default for StreamConfig {
    fn default() -> Self {
        StreamConfig {
            language: None,
            n_threads: 4,
            hop_ms: 480,
        }
    }
}

/// One recognized segment returned by [`WhisperStream::finalize`]
/// (KylinASR `AsrSegment` shape: text + start/end ms + confidence).
#[derive(Clone, Debug)]
pub struct StreamSegment {
    pub text: String,
    pub start_ms: u64,
    pub end_ms: u64,
    pub confidence: f32,
}

/// A completed stream result (KylinASR `AsrResult` shape).
#[derive(Clone, Debug)]
pub struct StreamResult {
    pub language: String,
    pub duration_ms: u64,
    pub segments: Vec<StreamSegment>,
}

impl StreamResult {
    /// Space-joined transcript of all segments.
    pub fn full_text(&self) -> String {
        let mut s = String::new();
        for seg in &self.segments {
            if !s.is_empty() {
                s.push(' ');
            }
            s.push_str(&seg.text);
        }
        s
    }
}

/// Backend behind a stream: a real whisper.cpp context, or the deterministic
/// Demo model (NULL `model_path` — lets the streaming API run hermetically).
enum StreamModel {
    Whisper(WhisperContext),
    Demo,
}

/// Incremental recognizer. Feed PCM chunks, read partials, then finalize.
pub struct WhisperStream {
    model: StreamModel,
    config: StreamConfig,
    /// Accumulated 16 kHz mono audio as floats in [-1, 1].
    buffer: Vec<f32>,
    /// Samples fed since the last incremental run.
    since_last_run: usize,
    last_partial: String,
    last_conf: f32,
}

impl WhisperStream {
    /// Create a stream. Empty `model_path` selects the deterministic Demo
    /// backend (hermetic tests / no-model fallback).
    pub fn new(model_path: &str, config: StreamConfig) -> Result<Self, WhisperError> {
        let model = if model_path.is_empty() {
            StreamModel::Demo
        } else {
            let ctx =
                WhisperContext::new_with_params(model_path, WhisperContextParameters::default())?;
            StreamModel::Whisper(ctx)
        };
        Ok(WhisperStream {
            model,
            config,
            buffer: Vec::new(),
            since_last_run: 0,
            last_partial: String::new(),
            last_conf: 0.0,
        })
    }

    /// Hop expressed in 16 kHz samples (clamped >= 10 ms).
    fn hop_samples(&self) -> usize {
        self.config.hop_ms.max(10) as usize * TARGET_SR as usize / 1000
    }

    /// Feed a PCM chunk (any sample rate; resampled to 16 kHz mono inside).
    ///
    /// Returns the current partial transcript + confidence. The partial is
    /// refreshed only when `hop_ms` of new audio has accumulated since the
    /// last run; otherwise the previous partial is returned unchanged.
    pub fn feed(&mut self, pcm: &[i16], sample_rate: u32) -> (String, f32) {
        let pcm16 = if sample_rate == TARGET_SR {
            pcm.to_vec()
        } else {
            resample_linear(pcm, sample_rate, TARGET_SR)
        };
        self.buffer
            .extend(pcm16.iter().map(|&s| s as f32 / 32768.0));
        self.since_last_run += pcm16.len();
        if self.since_last_run >= self.hop_samples() {
            self.since_last_run = 0;
            self.run();
        }
        (self.last_partial.clone(), self.last_conf)
    }

    /// Force a partial refresh without feeding audio (no-op when no audio yet
    /// or nothing new to decode).
    pub fn partial(&mut self) -> (String, f32) {
        if !self.buffer.is_empty() {
            self.run();
        }
        (self.last_partial.clone(), self.last_conf)
    }

    /// Finalize the stream: one last full pass over everything fed so far.
    ///
    /// Returns the final segments (whisper's own segmentation over the full
    /// buffer) and resets the stream, so it can be reused for the next
    /// utterance.
    pub fn finalize(&mut self) -> StreamResult {
        let result = self.run_result();
        let full = result.full_text();
        let conf = if result.segments.is_empty() {
            0.0
        } else {
            result.segments.iter().map(|s| s.confidence).sum::<f32>()
                / result.segments.len() as f32
        };
        self.buffer.clear();
        self.since_last_run = 0;
        self.last_partial = full;
        self.last_conf = conf;
        result
    }

    /// Run the incremental pass and cache the partial text/confidence.
    fn run(&mut self) {
        let res = self.run_result();
        self.last_partial = res.full_text();
        self.last_conf = if res.segments.is_empty() {
            0.0
        } else {
            res.segments.iter().map(|s| s.confidence).sum::<f32>()
                / res.segments.len() as f32
        };
    }

    fn run_result(&self) -> StreamResult {
        let language = self
            .config
            .language
            .clone()
            .unwrap_or_else(|| "auto".to_string());
        let duration_ms = self.buffer.len() as u64 * 1000 / TARGET_SR as u64;
        let segments = match &self.model {
            StreamModel::Demo => self.run_demo(),
            StreamModel::Whisper(ctx) => run_whisper(ctx, &self.config, &self.buffer),
        };
        StreamResult {
            language,
            duration_ms,
            segments,
        }
    }

    /// Deterministic Demo backend: single segment whose text derives from the
    /// number of active-energy frames (mirrors `DemoAsrModel` semantics).
    fn run_demo(&self) -> Vec<StreamSegment> {
        let frame_len = (20 * TARGET_SR as usize) / 1000;
        let hop = (10 * TARGET_SR as usize) / 1000;
        let mut active = 0usize;
        let mut sum = 0.0f32;
        let mut n = 0usize;
        let mut i = 0;
        while i + frame_len <= self.buffer.len() {
            let frame = &self.buffer[i..i + frame_len];
            let rms = (frame.iter().map(|x| x * x).sum::<f32>() / frame.len() as f32).sqrt();
            sum += rms;
            n += 1;
            if rms > 0.05 {
                active += 1;
            }
            i += hop;
        }
        let conf = if n == 0 {
            0.0
        } else {
            ((sum / n as f32) * 0.85 + 0.1).clamp(0.0, 1.0)
        };
        let text = format!("kylin-asr-demo-stream://tokens/{}", active);
        let end_ms = self.buffer.len() as u64 * 1000 / TARGET_SR as u64;
        vec![StreamSegment {
            text,
            start_ms: 0,
            end_ms,
            confidence: conf,
        }]
    }
}

/// Run whisper.cpp over `audio` (16 kHz mono floats) and aggregate segments.
fn run_whisper(ctx: &WhisperContext, config: &StreamConfig, audio: &[f32]) -> Vec<StreamSegment> {
    if audio.is_empty() {
        return Vec::new();
    }
    let mut params = FullParams::new(SamplingStrategy::Greedy { best_of: 1 });
    match config.language.as_deref() {
        Some(lang) if !lang.is_empty() && lang != "auto" => params.set_language(Some(lang)),
        _ => params.set_language(None),
    }
    params.set_n_threads(config.n_threads.max(1) as c_int);
    params.set_print_special(false);
    params.set_print_progress(false);

    let mut state = match ctx.create_state() {
        Ok(s) => s,
        Err(_) => return Vec::new(),
    };
    if state.full(params, audio).is_err() {
        return Vec::new();
    }

    let mut segments = Vec::new();
    for i in 0..state.full_n_segments() {
        if let Some(seg) = state.get_segment(i) {
            let text = seg.to_str_lossy().unwrap_or_default().trim().to_string();
            let mut conf_sum = 0.0f32;
            let mut conf_n = 0u32;
            for t in 0..seg.n_tokens() {
                if let Some(tok) = seg.get_token(t) {
                    let tok_text = tok.to_str_lossy().unwrap_or_default();
                    if !tok_text.starts_with('[') {
                        conf_sum += tok.token_probability();
                        conf_n += 1;
                    }
                }
            }
            let conf = if conf_n == 0 {
                0.0
            } else {
                (conf_sum / conf_n as f32).clamp(0.0, 1.0)
            };
            // whisper timestamps are centiseconds -> milliseconds.
            let start_ms = seg.start_timestamp().max(0) as u64 * 10;
            let end_ms = seg.end_timestamp().max(0) as u64 * 10;
            segments.push(StreamSegment {
                text,
                start_ms,
                end_ms,
                confidence: conf,
            });
        }
    }
    segments
}
