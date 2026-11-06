//! KylinAudio end-to-end demo — a desktop egui app that runs
//! `WAV -> VAD -> ASR -> TTS -> WAV` entirely offline and plays the result.
//!
//! This example is a standalone package (excluded from the core workspace) so
//! the SDK build never depends on the GUI toolchain. Build it with:
//!
//!     cargo run --manifest-path examples/e2e_app/Cargo.toml
//!
//! Pick a 16-bit PCM WAV file, optionally edit the TTS text, then press
//! "Run pipeline". No audio data leaves the machine.

use eframe::egui;
use std::path::PathBuf;
use std::time::{SystemTime, UNIX_EPOCH};

use kylin_audio::{
    parse_wav, AsrConfig, AsrEngine, AsrModel, DemoAsrModel, Tts, TtsConfig, TtsEngineKind, Vad,
    VadConfig,
};

struct DemoApp {
    input_path: String,
    tts_text: String,
    log: Vec<String>,
}

impl Default for DemoApp {
    fn default() -> Self {
        DemoApp {
            input_path: String::new(),
            tts_text: "KylinAudio: offline audio in, offline speech out.".to_string(),
            log: vec!["Choose a 16-bit PCM WAV file, then run the pipeline.".to_string()],
        }
    }
}

impl DemoApp {
    fn run_pipeline(&mut self) {
        self.log.clear();
        let path = PathBuf::from(self.input_path.trim());
        if !path.is_file() {
            self.log.push(format!("input WAV not found: {}", path.display()));
            return;
        }
        let bytes = match std::fs::read(&path) {
            Ok(b) => b,
            Err(e) => {
                self.log.push(format!("read failed: {e}"));
                return;
            }
        };
        let frame = match parse_wav(&bytes) {
            Ok(f) => f,
            Err(e) => {
                self.log.push(format!("WAV parse failed: {e}"));
                return;
            }
        };
        self.log
            .push(format!("input: {} samples @ {} Hz", frame.len(), frame.sample_rate));

        let vad = Vad::new(VadConfig::default());
        let segments = vad.detect(&frame);
        self.log.push(format!("vad: {} segment(s)", segments.len()));

        let asr = AsrEngine::new(
            AsrConfig::default(),
            Box::new(DemoAsrModel) as Box<dyn AsrModel>,
        );
        let utts = asr.recognize(&frame, &segments);
        let text = utts
            .iter()
            .map(|u| u.text.as_str())
            .collect::<Vec<_>>()
            .join(" ");
        self.log.push(format!("asr: {:?}", text));

        let tts = Tts::new(TtsConfig {
            engine: TtsEngineKind::Auto,
            voice: None,
            sample_rate: 16000,
        });
        let wav = match tts.synthesize_wav(&self.tts_text) {
            Ok(w) => w,
            Err(e) => {
                self.log.push(format!("tts failed: {e}"));
                return;
            }
        };
        let stamp = SystemTime::now()
            .duration_since(UNIX_EPOCH)
            .map(|d| d.as_millis())
            .unwrap_or(0);
        let out = std::env::temp_dir().join(format!("kylinaudio-e2e-{stamp}.wav"));
        if let Err(e) = std::fs::write(&out, &wav) {
            self.log.push(format!("write failed: {e}"));
            return;
        }
        self.log
            .push(format!("tts: {} bytes -> {}", wav.len(), out.display()));
        play(&out, &mut self.log);
    }
}

fn play(path: &PathBuf, log: &mut Vec<String>) {
    let result = if cfg!(target_os = "windows") {
        std::process::Command::new("powershell")
            .args(["-NoProfile", "-Command"])
            .arg(format!(
                "(New-Object System.Media.SoundPlayer '{}').PlaySync()",
                path.display()
            ))
            .status()
    } else if cfg!(target_os = "macos") {
        std::process::Command::new("afplay").arg(path).status()
    } else {
        std::process::Command::new("aplay").arg(path).status()
    };
    match result {
        Ok(s) if s.success() => log.push("playback: done".to_string()),
        Ok(s) => log.push(format!("playback exited with {s}")),
        Err(e) => log.push(format!("playback unavailable: {e}")),
    }
}

impl eframe::App for DemoApp {
    fn update(&mut self, ctx: &egui::Context, _frame: &mut eframe::Frame) {
        egui::CentralPanel::default().show(ctx, |ui| {
            ui.heading("KylinAudio end-to-end");
            ui.label("WAV -> VAD -> ASR -> TTS -> playback (offline)");
            ui.add(
                egui::TextEdit::singleline(&mut self.input_path)
                    .hint_text("path to a 16-bit PCM WAV"),
            );
            ui.add(egui::TextEdit::multiline(&mut self.tts_text).desired_rows(2));
            if ui.button("Run pipeline").clicked() {
                self.run_pipeline();
            }
            ui.separator();
            for line in &self.log {
                ui.label(line);
            }
        });
    }
}

fn main() -> eframe::Result<()> {
    let options = eframe::NativeOptions::default();
    eframe::run_native(
        "KylinAudio E2E",
        options,
        Box::new(|_cc| Ok(Box::new(DemoApp::default()) as Box<dyn eframe::App>)),
    )
}
