//! Text-to-speech engines.
//!
//! Three engine families are provided, all fully offline:
//!
//! * `System` — delegates to the operating system's built-in speech synthesizer
//!   (Windows WinRT `SpeechSynthesizer`, macOS `NSSpeechSynthesizer`, Linux
//!   `espeak-ng`). No network.
//! * `Model` — a compact pure-Rust offline speech model (built-in phoneme
//!   inventory + formant synthesis, no external weights). This is the offline
//!   fallback that `auto` selects when no system synthesizer is available.
//! * `Tone` — a deterministic tone generator kept only as a test fixture.
//!
//! **`auto` fallback semantics are explicit:** `system` when
//! [`Tts::system_available`] probes true, otherwise `model`. `tone` is never
//! selected implicitly.

pub mod engine;
pub mod model;
pub mod system;

use crate::audio::{parse_wav, AudioError, AudioFrame};

pub use engine::{ModelEngine, SystemEngine, ToneEngine, TtsEngine};

/// Which backend a TTS handle should use.
#[derive(Clone, Copy, Debug, PartialEq, Eq)]
pub enum TtsEngineKind {
    /// System synthesizer when the host probe succeeds, otherwise the offline model.
    Auto,
    /// Operating-system speech synthesizer (offline, no network).
    System,
    /// Pure-Rust offline speech model (no external weights).
    Model,
    /// Deterministic pure-Rust tone engine (test fixture only).
    Tone,
}

impl TtsEngineKind {
    /// Parse the `engine` config value.
    pub fn parse(value: &str) -> Self {
        match value {
            "system" => TtsEngineKind::System,
            "model" => TtsEngineKind::Model,
            "tone" => TtsEngineKind::Tone,
            _ => TtsEngineKind::Auto,
        }
    }
}

/// TTS configuration.
#[derive(Clone, Debug)]
pub struct TtsConfig {
    pub engine: TtsEngineKind,
    /// Optional voice identifier passed to the selected engine.
    pub voice: Option<String>,
    /// Output sample rate (Hz).
    pub sample_rate: u32,
}

impl Default for TtsConfig {
    fn default() -> Self {
        TtsConfig {
            engine: TtsEngineKind::Auto,
            voice: None,
            sample_rate: 16000,
        }
    }
}

impl TtsConfig {
    /// Parse a minimal JSON config:
    /// `{"engine":"auto|system|model|tone","voice":"…","sample_rate":16000}`.
    /// Unknown fields are ignored.
    pub fn from_json(cfg: Option<&str>) -> Self {
        let mut out = TtsConfig::default();
        let Some(cfg) = cfg else { return out };
        if let Some(v) = crate::json::str_field(cfg, "engine") {
            out.engine = TtsEngineKind::parse(&v);
        }
        if let Some(v) = crate::json::str_field(cfg, "voice") {
            if !v.is_empty() {
                out.voice = Some(v);
            }
        }
        if let Some(v) = crate::json::u32_field(cfg, "sample_rate") {
            if v > 0 {
                out.sample_rate = v;
            }
        }
        out
    }
}

/// Text-to-speech engine handle.
pub struct Tts {
    pub config: TtsConfig,
}

impl Tts {
    pub fn new(config: TtsConfig) -> Self {
        Tts { config }
    }

    /// Create from JSON config.
    pub fn from_json(cfg: Option<&str>) -> Self {
        Tts::new(TtsConfig::from_json(cfg))
    }

    /// Whether a usable system synthesizer exists on this host.
    pub fn system_available() -> bool {
        system::available()
    }

    /// Resolve `auto` to a concrete engine kind.
    pub fn resolved_kind(&self) -> TtsEngineKind {
        match self.config.engine {
            TtsEngineKind::Auto => {
                if Tts::system_available() {
                    TtsEngineKind::System
                } else {
                    TtsEngineKind::Model
                }
            }
            kind => kind,
        }
    }

    /// The concrete engine backing this handle.
    pub fn engine(&self) -> &'static dyn TtsEngine {
        match self.resolved_kind() {
            TtsEngineKind::System => &SYSTEM_ENGINE,
            TtsEngineKind::Model => &MODEL_ENGINE,
            TtsEngineKind::Tone => &TONE_ENGINE,
            TtsEngineKind::Auto => unreachable!("resolved_kind never returns Auto"),
        }
    }

    /// Synthesize `text` to mono 16-bit PCM.
    pub fn synthesize(&self, text: &str) -> Result<AudioFrame, AudioError> {
        let wav = self.synthesize_wav(text)?;
        parse_wav(&wav)
    }

    /// Synthesize directly to a WAV byte buffer.
    pub fn synthesize_wav(&self, text: &str) -> Result<Vec<u8>, AudioError> {
        let text = text.trim();
        if text.is_empty() {
            return Err(AudioError("text is empty".into()));
        }
        let kind = self.resolved_kind();
        match self.engine().synthesize(text, &self.config) {
            Ok(wav) => Ok(wav),
            // `auto` falls back at runtime when the system engine is selected
            // but fails (missing voice, timeout, no audio device).
            Err(err)
                if self.config.engine == TtsEngineKind::Auto && kind == TtsEngineKind::System =>
            {
                MODEL_ENGINE.synthesize(text, &self.config).map_err(|_| err)
            }
            Err(err) => Err(err),
        }
    }

    /// Synthesize sentence-sized WAV chunks for progressive playback.
    pub fn synthesize_stream(&self, text: &str) -> Result<Vec<Vec<u8>>, AudioError> {
        let text = text.trim();
        if text.is_empty() {
            return Err(AudioError("text is empty".into()));
        }
        let kind = self.resolved_kind();
        match self.engine().stream(text, &self.config) {
            Ok(chunks) => Ok(chunks),
            Err(err)
                if self.config.engine == TtsEngineKind::Auto && kind == TtsEngineKind::System =>
            {
                MODEL_ENGINE.stream(text, &self.config).map_err(|_| err)
            }
            Err(err) => Err(err),
        }
    }
}

static SYSTEM_ENGINE: SystemEngine = SystemEngine;
static MODEL_ENGINE: ModelEngine = ModelEngine;
static TONE_ENGINE: ToneEngine = ToneEngine;

/// Feeding text to a streaming TTS handle: each feed synthesizes the appended
/// text so callers receive audio incrementally.
pub struct TtsStream {
    tts: Tts,
    pending: String,
}

impl TtsStream {
    pub fn new(config: TtsConfig) -> Self {
        TtsStream {
            tts: Tts::new(config),
            pending: String::new(),
        }
    }

    /// Configured output sample rate for feed()/finalize() WAV chunks.
    pub fn sample_rate(&self) -> u32 {
        self.tts.config.sample_rate
    }

    /// Append text and synthesize it. Returns the WAV bytes for this chunk.
    pub fn feed(&mut self, text: &str) -> Result<Vec<u8>, AudioError> {
        if text.is_empty() {
            return Ok(Vec::new());
        }
        self.pending.push_str(text);
        let chunk = std::mem::take(&mut self.pending);
        self.tts.synthesize_wav(&chunk)
    }

    /// Flush any pending text (currently empty because `feed` is synchronous).
    pub fn finalize(&mut self) -> Result<Vec<u8>, AudioError> {
        if self.pending.is_empty() {
            Ok(Vec::new())
        } else {
            let pending = std::mem::take(&mut self.pending);
            self.tts.synthesize_wav(&pending)
        }
    }
}

/// Deterministic tone fixture (one pitch-bending tone per character).
pub(crate) fn synthesize_tone_frame(
    text: &str,
    sample_rate: u32,
) -> Result<AudioFrame, AudioError> {
    let sr = sample_rate.max(8000);
    let mut pcm: Vec<i16> = Vec::new();
    for ch in text.chars() {
        if ch.is_whitespace() {
            pcm.extend(std::iter::repeat(0).take((sr as usize / 20).max(1)));
            continue;
        }
        // Deterministic per-character pitch in a speech-like range.
        let code = ch as u32;
        let freq = 300.0 + ((code % 97) as f32 / 97.0) * 900.0;
        let dur = (sr as f32
            * if ch.is_ascii_punctuation() {
                0.05
            } else {
                0.07
            })
        .round() as usize;
        let fade = (sr as f32 * 0.008).round() as usize;
        for n in 0..dur {
            let t = n as f32 / sr as f32;
            let mut amp = (2.0 * std::f32::consts::PI * freq * t).sin();
            // Simple attack/decay envelope so adjacent tones are audible.
            if n < fade {
                amp *= n as f32 / fade as f32;
            } else if dur.saturating_sub(n) < fade {
                amp *= dur.saturating_sub(n) as f32 / fade as f32;
            }
            pcm.push((amp * 0.35 * 32767.0) as i16);
        }
        // Short gap between characters.
        pcm.extend(std::iter::repeat(0).take((sr as usize / 100).max(1)));
    }
    if pcm.is_empty() {
        return Err(AudioError("text produced no audio".into()));
    }
    Ok(AudioFrame {
        pcm,
        sample_rate: sr,
    })
}

#[cfg(test)]
mod tests {
    use super::*;
    use crate::audio::parse_wav;

    #[test]
    fn tone_engine_produces_playable_wav() {
        let tts = Tts::new(TtsConfig {
            engine: TtsEngineKind::Tone,
            sample_rate: 16000,
            ..Default::default()
        });
        let wav = tts.synthesize_wav("hello world").expect("tone synthesis");
        let frame = parse_wav(&wav).expect("valid wav");
        assert!(!frame.pcm.is_empty());
        assert!(frame.duration_ms() > 0);
        assert_eq!(frame.sample_rate, 16000);
    }

    #[test]
    fn model_engine_is_the_explicit_offline_backend() {
        let tts = Tts::new(TtsConfig {
            engine: TtsEngineKind::Model,
            sample_rate: 16000,
            ..Default::default()
        });
        assert_eq!(tts.engine().name(), "model");
        let frame = tts.synthesize("kylin audio").expect("model synthesis");
        assert!(!frame.is_empty());
        assert_eq!(frame.sample_rate, 16000);
    }

    #[test]
    fn auto_never_resolves_to_the_tone_fixture() {
        let tts = Tts::new(TtsConfig::default());
        let kind = tts.resolved_kind();
        assert_eq!(
            kind,
            if Tts::system_available() {
                TtsEngineKind::System
            } else {
                TtsEngineKind::Model
            }
        );
        assert_ne!(tts.engine().name(), "tone");
    }

    #[test]
    fn empty_text_is_rejected() {
        let tts = Tts::new(TtsConfig {
            engine: TtsEngineKind::Tone,
            ..Default::default()
        });
        assert!(tts.synthesize("   ").is_err());
        assert!(tts.synthesize_wav("   ").is_err());
        assert!(tts.synthesize_stream("   ").is_err());
    }

    #[test]
    fn config_json_is_parsed() {
        let cfg = TtsConfig::from_json(Some(
            r#"{"engine":"model","voice":"x","sample_rate":22050}"#,
        ));
        assert_eq!(cfg.engine, TtsEngineKind::Model);
        assert_eq!(cfg.voice.as_deref(), Some("x"));
        assert_eq!(cfg.sample_rate, 22050);
    }

    #[test]
    fn system_engine_works_when_available() {
        if !Tts::system_available() {
            return;
        }
        let tts = Tts::new(TtsConfig {
            engine: TtsEngineKind::System,
            sample_rate: 16000,
            ..Default::default()
        });
        match tts.synthesize("hello") {
            Ok(frame) => assert!(!frame.pcm.is_empty()),
            Err(e) => panic!("system synthesis failed: {e}"),
        }
    }

    #[test]
    fn stream_returns_one_chunk_per_sentence() {
        let tts = Tts::new(TtsConfig {
            engine: TtsEngineKind::Model,
            ..Default::default()
        });
        let chunks = tts.synthesize_stream("One. Two!").expect("stream");
        assert_eq!(chunks.len(), 2);
        for chunk in chunks {
            assert!(parse_wav(&chunk).is_ok());
        }
    }

    #[test]
    fn stream_feed_returns_audio_chunks() {
        let mut stream = TtsStream::new(TtsConfig {
            engine: TtsEngineKind::Tone,
            ..Default::default()
        });
        assert!(!stream.feed("hi").expect("feed").is_empty());
        assert!(stream.finalize().expect("finalize").is_empty());
    }
}
