//! `TtsEngine` abstraction shared by every TTS backend.
//!
//! All engines return a WAV byte buffer so the trait is usable directly from
//! both the C ABI and the streaming handle without a PCM re-encode step.

use crate::audio::AudioError;

use super::{system, TtsConfig};

/// A text-to-speech backend.
pub trait TtsEngine: Send + Sync {
    /// Backend identifier advertised in `capabilities.engines.tts`.
    fn name(&self) -> &'static str;

    /// Synthesize `text` and return a mono 16-bit WAV byte buffer.
    fn synthesize(&self, text: &str, cfg: &TtsConfig) -> Result<Vec<u8>, AudioError>;

    /// Synthesize incrementally, one WAV buffer per sentence-sized chunk.
    ///
    /// The default implementation splits `text` on sentence boundaries so
    /// callers get audio early; engines may override it.
    fn stream(&self, text: &str, cfg: &TtsConfig) -> Result<Vec<Vec<u8>>, AudioError> {
        let chunks = split_chunks(text);
        if chunks.is_empty() {
            return Err(AudioError("text is empty".into()));
        }
        chunks
            .iter()
            .map(|chunk| self.synthesize(chunk, cfg))
            .collect()
    }
}

/// Operating-system synthesizer (Windows WinRT / macOS NSSpeechSynthesizer /
/// Linux espeak-ng).
pub struct SystemEngine;

impl TtsEngine for SystemEngine {
    fn name(&self) -> &'static str {
        "system"
    }

    fn synthesize(&self, text: &str, cfg: &TtsConfig) -> Result<Vec<u8>, AudioError> {
        let frame = system::synthesize(text, cfg.voice.as_deref(), cfg.sample_rate)?;
        Ok(frame.to_wav())
    }
}

/// Pure-Rust offline model engine (no external weights, no network).
pub struct ModelEngine;

impl TtsEngine for ModelEngine {
    fn name(&self) -> &'static str {
        "model"
    }

    fn synthesize(&self, text: &str, cfg: &TtsConfig) -> Result<Vec<u8>, AudioError> {
        let frame = super::model::ModelEngine.synthesize_frame(text, cfg.sample_rate)?;
        Ok(frame.to_wav())
    }
}

/// Deterministic pure-Rust tone engine retained as a test fixture.
pub struct ToneEngine;

impl TtsEngine for ToneEngine {
    fn name(&self) -> &'static str {
        "tone"
    }

    fn synthesize(&self, text: &str, cfg: &TtsConfig) -> Result<Vec<u8>, AudioError> {
        let frame = super::synthesize_tone_frame(text, cfg.sample_rate)?;
        Ok(frame.to_wav())
    }
}

/// Split text into sentence-sized chunks (punctuation followed by whitespace,
/// a newline, or 160 characters) so decimals like `3.14` stay intact.
fn split_chunks(text: &str) -> Vec<String> {
    let mut out = Vec::new();
    let mut current = String::new();
    let mut chars = text.trim().chars().peekable();
    while let Some(ch) = chars.next() {
        current.push(ch);
        let at_boundary = match ch {
            '\n' => true,
            '.' | '!' | '?' | ';' => chars.peek().map(|c| c.is_whitespace()).unwrap_or(true),
            _ => false,
        };
        if at_boundary || current.chars().count() >= 160 {
            let chunk = current.trim().to_string();
            if !chunk.is_empty() {
                out.push(chunk);
            }
            current.clear();
        }
    }
    let tail = current.trim();
    if !tail.is_empty() {
        out.push(tail.to_string());
    }
    out
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn chunking_splits_on_sentence_boundaries() {
        assert_eq!(split_chunks("Hi. There! "), vec!["Hi.", "There!"]);
        assert_eq!(split_chunks("Pi is 3.14 today."), vec!["Pi is 3.14 today."]);
        assert!(split_chunks("   ").is_empty());
    }
}
