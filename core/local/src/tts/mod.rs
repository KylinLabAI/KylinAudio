//! Text-to-speech engines.
//!
//! Two engine families are provided, both fully offline:
//!
//! * `System` — delegates to the operating system's built-in speech synthesizer
//!   (Windows `System.Speech`, macOS `say`, Linux `espeak-ng`). No network.
//! * `Tone` — a deterministic, dependency-free pure-Rust engine. It renders
//!   text as a sequence of short tones (one per character) so the TTS path is
//!   testable on every host without a speech model. It is a v0.1.0 placeholder
//!   for a trained offline model; the C ABI and result contract are final.
//!
//! Every engine returns a mono 16-bit PCM [`AudioFrame`]; the caller decides
//! whether to wrap it in a WAV container.

use std::path::{Path, PathBuf};
use std::process::Command;
use std::sync::atomic::{AtomicU64, Ordering};
use std::time::{SystemTime, UNIX_EPOCH};

use crate::audio::{encode_wav, parse_wav, AudioError, AudioFrame};

/// Which backend a TTS handle should use.
#[derive(Clone, Copy, Debug, PartialEq, Eq)]
pub enum TtsEngineKind {
    /// System synthesizer when available, otherwise the deterministic tone engine.
    Auto,
    /// Operating-system speech synthesizer (offline, no network).
    System,
    /// Deterministic pure-Rust tone engine.
    Tone,
}

/// TTS configuration.
#[derive(Clone, Debug)]
pub struct TtsConfig {
    pub engine: TtsEngineKind,
    /// Optional voice identifier passed to the system synthesizer.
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
    /// Parse a minimal JSON config: `{"engine":"auto|system|tone","voice":"…",
    /// "sample_rate":16000}`. Unknown fields are ignored.
    pub fn from_json(cfg: Option<&str>) -> Self {
        let mut out = TtsConfig::default();
        let Some(cfg) = cfg else { return out };
        if let Some(v) = crate::json::str_field(cfg, "engine") {
            out.engine = match v.as_str() {
                "system" => TtsEngineKind::System,
                "tone" => TtsEngineKind::Tone,
                _ => TtsEngineKind::Auto,
            };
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
        #[cfg(target_os = "windows")]
        {
            true
        }
        #[cfg(target_os = "macos")]
        {
            Path::new("/usr/bin/say").exists()
        }
        #[cfg(all(unix, not(target_os = "macos")))]
        {
            find_in_path("espeak-ng").is_some() || find_in_path("espeak").is_some()
        }
        #[cfg(not(any(unix, target_os = "windows")))]
        {
            false
        }
    }

    /// Synthesize `text` to mono 16-bit PCM.
    pub fn synthesize(&self, text: &str) -> Result<AudioFrame, AudioError> {
        let text = text.trim();
        if text.is_empty() {
            return Err(AudioError("text is empty".into()));
        }
        match self.config.engine {
            TtsEngineKind::Tone => self.synthesize_tone(text),
            TtsEngineKind::System => self.synthesize_system(text),
            TtsEngineKind::Auto => {
                if Tts::system_available() {
                    self.synthesize_system(text)
                        .or_else(|_| self.synthesize_tone(text))
                } else {
                    self.synthesize_tone(text)
                }
            }
        }
    }

    /// Synthesize directly to a WAV byte buffer.
    pub fn synthesize_wav(&self, text: &str) -> Result<Vec<u8>, AudioError> {
        self.synthesize(text)
            .map(|f| encode_wav(&f.pcm, f.sample_rate))
    }

    fn synthesize_tone(&self, text: &str) -> Result<AudioFrame, AudioError> {
        let sr = self.config.sample_rate.max(8000);
        let mut pcm: Vec<i16> = Vec::new();
        for (i, ch) in text.chars().enumerate() {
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
            let _ = i;
        }
        if pcm.is_empty() {
            return Err(AudioError("text produced no audio".into()));
        }
        Ok(AudioFrame {
            pcm,
            sample_rate: sr,
        })
    }

    fn synthesize_system(&self, text: &str) -> Result<AudioFrame, AudioError> {
        let dir = temp_dir()?;
        std::fs::create_dir_all(&dir)?;
        let stamp = unique_stamp();
        let text_path = dir.join(format!("tts-{stamp}.txt"));
        let out_path = dir.join(format!("tts-{stamp}.wav"));
        std::fs::write(&text_path, text)?;

        let result = system_command(&text_path, &out_path, self.config.voice.as_deref());
        let parsed = result.and_then(|_| {
            let bytes = std::fs::read(&out_path)?;
            parse_wav(&bytes)
        });
        let _ = std::fs::remove_file(&text_path);
        let _ = std::fs::remove_file(&out_path);
        let mut frame = parsed?;
        if frame.sample_rate != self.config.sample_rate {
            frame = frame.resample(self.config.sample_rate);
        }
        if frame.is_empty() {
            return Err(AudioError("system synthesizer produced no audio".into()));
        }
        Ok(frame)
    }
}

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

fn temp_dir() -> Result<PathBuf, AudioError> {
    let dir = std::env::temp_dir().join("kylinaudio-tts");
    Ok(dir)
}

fn unique_stamp() -> String {
    static COUNTER: AtomicU64 = AtomicU64::new(0);
    let n = COUNTER.fetch_add(1, Ordering::Relaxed);
    let nanos = SystemTime::now()
        .duration_since(UNIX_EPOCH)
        .map(|d| d.subsec_nanos())
        .unwrap_or(0);
    format!("{}-{}-{}", std::process::id(), n, nanos)
}

#[cfg(target_os = "windows")]
fn system_command(
    text_path: &Path,
    out_path: &Path,
    voice: Option<&str>,
) -> Result<(), AudioError> {
    let mut script = String::from(
        "Add-Type -AssemblyName System.Speech; \
         $t=[IO.File]::ReadAllText($env:KYLIN_TTS_TEXT, [Text.Encoding]::UTF8); \
         $s=New-Object System.Speech.Synthesis.SpeechSynthesizer; ",
    );
    if let Some(v) = voice {
        let escaped = v.replace('\'', "''");
        script.push_str(&format!("$s.SelectVoice('{}'); ", escaped));
    }
    script.push_str("$s.SetOutputToWaveFile($env:KYLIN_TTS_OUT); $s.Speak($t); $s.Dispose()");
    let status = Command::new("powershell")
        .args([
            "-NoProfile",
            "-NonInteractive",
            "-ExecutionPolicy",
            "Bypass",
            "-Command",
        ])
        .arg(script)
        .env("KYLIN_TTS_TEXT", text_path)
        .env("KYLIN_TTS_OUT", out_path)
        .status()
        .map_err(|e| AudioError(format!("failed to launch PowerShell: {e}")))?;
    if !status.success() {
        return Err(AudioError("System.Speech synthesis failed".into()));
    }
    Ok(())
}

#[cfg(target_os = "macos")]
fn system_command(
    text_path: &Path,
    out_path: &Path,
    voice: Option<&str>,
) -> Result<(), AudioError> {
    let mut cmd = Command::new("/usr/bin/say");
    cmd.arg("-f").arg(text_path);
    cmd.arg("-o").arg(out_path);
    cmd.arg("--data-format=LEI16@16000");
    if let Some(v) = voice {
        cmd.arg("-v").arg(v);
    }
    let status = cmd
        .status()
        .map_err(|e| AudioError(format!("failed to launch say: {e}")))?;
    if !status.success() {
        return Err(AudioError("say synthesis failed".into()));
    }
    Ok(())
}

#[cfg(all(unix, not(target_os = "macos")))]
fn system_command(
    text_path: &Path,
    out_path: &Path,
    voice: Option<&str>,
) -> Result<(), AudioError> {
    let bin = find_in_path("espeak-ng")
        .or_else(|| find_in_path("espeak"))
        .ok_or_else(|| AudioError("neither espeak-ng nor espeak is installed".into()))?;
    let mut cmd = Command::new(bin);
    cmd.arg("-f").arg(text_path);
    cmd.arg("-w").arg(out_path);
    if let Some(v) = voice {
        cmd.arg("-v").arg(v);
    }
    let status = cmd
        .status()
        .map_err(|e| AudioError(format!("failed to launch espeak: {e}")))?;
    if !status.success() {
        return Err(AudioError("espeak synthesis failed".into()));
    }
    Ok(())
}

#[cfg(not(any(unix, target_os = "windows")))]
fn system_command(_: &Path, _: &Path, _: Option<&str>) -> Result<(), AudioError> {
    Err(AudioError("no system synthesizer on this platform".into()))
}

#[cfg(all(unix, not(target_os = "macos")))]
fn find_in_path(bin: &str) -> Option<PathBuf> {
    let path = std::env::var_os("PATH")?;
    for dir in std::env::split_paths(&path) {
        let candidate = dir.join(bin);
        if candidate.is_file() {
            return Some(candidate);
        }
    }
    None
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
    fn empty_text_is_rejected() {
        let tts = Tts::new(TtsConfig {
            engine: TtsEngineKind::Tone,
            ..Default::default()
        });
        assert!(tts.synthesize("   ").is_err());
    }

    #[test]
    fn config_json_is_parsed() {
        let cfg =
            TtsConfig::from_json(Some(r#"{"engine":"tone","voice":"x","sample_rate":22050}"#));
        assert_eq!(cfg.engine, TtsEngineKind::Tone);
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
    fn stream_feed_returns_audio_chunks() {
        let mut stream = TtsStream::new(TtsConfig {
            engine: TtsEngineKind::Tone,
            ..Default::default()
        });
        assert!(!stream.feed("hi").expect("feed").is_empty());
        assert!(stream.finalize().expect("finalize").is_empty());
    }
}
