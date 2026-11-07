//! KylinAudio end-to-end demo — a small egui app that drives the **C ABI**
//! (`kylin_audio_*`) exactly like an external consumer, with three capability
//! panels (VAD / ASR / TTS), capability discovery, and a streaming lifecycle
//! walkthrough. Everything runs offline.
//!
//! The package has no Rust dependency on `core/`: `build.rs` resolves a
//! `libkylin_audio` binary (KYLINAUDIO_LIB → vendor/ → kylinartifacts.json →
//! build/) and links it through the stable C surface.
//!
//!     cargo run --manifest-path examples/e2e_app/Cargo.toml
//!
//! Pick a 16-bit PCM WAV, then run the VAD / ASR panels; the TTS panel writes a
//! synthesized WAV into the system temp folder. No audio data leaves the machine.

#[cfg(has_kylinaudio_lib)]
mod ffi {
    use std::ffi::{CStr, CString};
    use std::os::raw::{c_char, c_int};

    #[repr(C)]
    pub struct KylinAudioHandle {
        _private: [u8; 0],
    }
    #[repr(C)]
    pub struct KylinAudioStream {
        _private: [u8; 0],
    }

    /// `KylinAudioBuffer` — see `core/local/include/kylin_audio.h`.
    #[repr(C)]
    pub struct KylinAudioBuffer {
        pub data: *const u8,
        pub bytes: usize,
        pub sample_rate: u32,
        pub channels: u16,
        pub encoding: u32,
    }

    /// `KylinAudioResult` — zero-initialize, then release via `result_free`.
    #[repr(C)]
    pub struct KylinAudioResult {
        pub data: *mut u8,
        pub bytes: usize,
        pub text: *mut c_char,
        pub meta_json: *mut c_char,
        pub sample_rate: u32,
        pub channels: u16,
        pub encoding: u32,
    }

    impl Default for KylinAudioResult {
        fn default() -> Self {
            KylinAudioResult {
                data: std::ptr::null_mut(),
                bytes: 0,
                text: std::ptr::null_mut(),
                meta_json: std::ptr::null_mut(),
                sample_rate: 0,
                channels: 0,
                encoding: 0,
            }
        }
    }

    pub const ENCODING_WAV: u32 = 1;

    extern "C" {
        pub fn kylin_audio_capabilities() -> *const c_char;
        pub fn kylin_audio_probe(capability: *const c_char) -> c_int;
        pub fn kylin_audio_create(
            capability: *const c_char,
            config_json: *const c_char,
        ) -> *mut KylinAudioHandle;
        pub fn kylin_audio_destroy(h: *mut KylinAudioHandle);
        pub fn kylin_audio_process(
            h: *mut KylinAudioHandle,
            input: *const KylinAudioBuffer,
            out: *mut KylinAudioResult,
        ) -> c_int;
        pub fn kylin_audio_process_text(
            h: *mut KylinAudioHandle,
            text: *const c_char,
            out: *mut KylinAudioResult,
        ) -> c_int;
        pub fn kylin_audio_result_free(result: *mut KylinAudioResult);
        pub fn kylin_audio_stream_create(
            capability: *const c_char,
            config_json: *const c_char,
        ) -> *mut KylinAudioStream;
        pub fn kylin_audio_stream_destroy(h: *mut KylinAudioStream);
        pub fn kylin_audio_stream_feed(
            h: *mut KylinAudioStream,
            input: *const KylinAudioBuffer,
            out: *mut KylinAudioResult,
        ) -> c_int;
        pub fn kylin_audio_stream_feed_text(
            h: *mut KylinAudioStream,
            text: *const c_char,
            out: *mut KylinAudioResult,
        ) -> c_int;
        pub fn kylin_audio_stream_finalize(
            h: *mut KylinAudioStream,
            out: *mut KylinAudioResult,
        ) -> c_int;
        pub fn kylin_audio_last_error(out: *mut c_char, cap: c_int) -> c_int;
    }

    pub fn capabilities_json() -> String {
        unsafe { cstr(kylin_audio_capabilities()) }
    }

    pub fn probe(capability: &str) -> i32 {
        let cap = CString::new(capability).expect("capability name");
        unsafe { kylin_audio_probe(cap.as_ptr()) }
    }

    pub fn last_error() -> String {
        let mut buf = vec![0u8; 1024];
        unsafe {
            kylin_audio_last_error(buf.as_mut_ptr() as *mut c_char, buf.len() as c_int);
            cstr(buf.as_ptr() as *const c_char)
        }
    }

    pub(crate) unsafe fn cstr(ptr: *const c_char) -> String {
        if ptr.is_null() {
            String::new()
        } else {
            CStr::from_ptr(ptr).to_string_lossy().into_owned()
        }
    }
}

#[cfg(has_kylinaudio_lib)]
mod pipeline {
    use super::ffi::*;
    use std::ffi::CString;

    const VAD_CONFIG: &str = r#"{"energy_threshold":0.02}"#;
    const ASR_CONFIG: &str = "{}";
    const TTS_CONFIG: &str = r#"{"engine":"auto","sample_rate":16000}"#;

    fn cstring(value: &str) -> CString {
        CString::new(value).expect("no interior NUL")
    }

    fn with_handle<T>(
        capability: &str,
        config: &str,
        f: impl FnOnce(*mut KylinAudioHandle) -> T,
    ) -> Result<T, String> {
        let cap = cstring(capability);
        let cfg = cstring(config);
        let handle = unsafe { kylin_audio_create(cap.as_ptr(), cfg.as_ptr()) };
        if handle.is_null() {
            return Err(format!("create({capability}) failed: {}", last_error()));
        }
        let out = std::panic::catch_unwind(std::panic::AssertUnwindSafe(|| f(handle)));
        unsafe { kylin_audio_destroy(handle) };
        out.map_err(|_| "pipeline panicked".to_string())
    }

    /// VAD over a WAV container: returns the engine's `meta_json`.
    pub fn vad(wav: &[u8]) -> Result<String, String> {
        let input = KylinAudioBuffer {
            data: wav.as_ptr(),
            bytes: wav.len(),
            sample_rate: 0,
            channels: 0,
            encoding: ENCODING_WAV,
        };
        with_handle("vad", VAD_CONFIG, |h| {
            let mut out = KylinAudioResult::default();
            let rc = unsafe { kylin_audio_process(h, &input, &mut out) };
            let meta = unsafe { cstr(out.meta_json) };
            unsafe { kylin_audio_result_free(&mut out) };
            if rc == 0 {
                Ok(meta)
            } else {
                Err(format!("vad process failed ({rc}): {}", last_error()))
            }
        })?
    }

    /// ASR over a WAV container: returns `text` and `meta_json`.
    pub fn asr(wav: &[u8]) -> Result<(String, String), String> {
        let input = KylinAudioBuffer {
            data: wav.as_ptr(),
            bytes: wav.len(),
            sample_rate: 0,
            channels: 0,
            encoding: ENCODING_WAV,
        };
        with_handle("asr", ASR_CONFIG, |h| {
            let mut out = KylinAudioResult::default();
            let rc = unsafe { kylin_audio_process(h, &input, &mut out) };
            let text = unsafe { cstr(out.text) };
            let meta = unsafe { cstr(out.meta_json) };
            unsafe { kylin_audio_result_free(&mut out) };
            if rc == 0 {
                Ok((text, meta))
            } else {
                Err(format!("asr process failed ({rc}): {}", last_error()))
            }
        })?
    }

    /// Whole-buffer TTS: returns the synthesized WAV bytes.
    pub fn tts(text: &str) -> Result<Vec<u8>, String> {
        with_handle("tts", TTS_CONFIG, |h| {
            let mut out = KylinAudioResult::default();
            let c_text = cstring(text);
            let rc = unsafe { kylin_audio_process_text(h, c_text.as_ptr(), &mut out) };
            let bytes = if out.data.is_null() || out.bytes == 0 {
                Vec::new()
            } else {
                unsafe { std::slice::from_raw_parts(out.data, out.bytes) }.to_vec()
            };
            unsafe { kylin_audio_result_free(&mut out) };
            if rc == 0 && !bytes.is_empty() {
                Ok(bytes)
            } else {
                Err(format!("tts failed ({rc}): {}", last_error()))
            }
        })?
    }

    /// Streaming TTS lifecycle: create → feed (2 chunks) → finalize.
    /// Returns the chunk byte counts and the final WAV size.
    pub fn tts_stream(parts: &[&str]) -> Result<Vec<usize>, String> {
        let cap = cstring("tts");
        let cfg = cstring(r#"{"engine":"tone"}"#);
        let stream = unsafe { kylin_audio_stream_create(cap.as_ptr(), cfg.as_ptr()) };
        if stream.is_null() {
            return Err(format!("stream_create(tts) failed: {}", last_error()));
        }
        let mut chunk_sizes = Vec::new();
        let mut failure = None;
        for part in parts {
            let mut out = KylinAudioResult::default();
            let c_text = cstring(part);
            let rc = unsafe { kylin_audio_stream_feed_text(stream, c_text.as_ptr(), &mut out) };
            chunk_sizes.push(out.bytes);
            unsafe { kylin_audio_result_free(&mut out) };
            if rc != 0 {
                failure = Some(format!("stream feed failed ({rc}): {}", last_error()));
                break;
            }
        }
        if failure.is_none() {
            let mut out = KylinAudioResult::default();
            let rc = unsafe { kylin_audio_stream_finalize(stream, &mut out) };
            if rc != 0 {
                failure = Some(format!("stream finalize failed ({rc}): {}", last_error()));
            }
            chunk_sizes.push(out.bytes);
            unsafe { kylin_audio_result_free(&mut out) };
        }
        unsafe { kylin_audio_stream_destroy(stream) };
        match failure {
            Some(err) => Err(err),
            None => Ok(chunk_sizes),
        }
    }
}

#[cfg(not(has_kylinaudio_lib))]
fn main() {
    eprintln!(
        "libkylin_audio not found. Build the core first:\n  \
         python3 scripts/build.py build --lang rust --version v0.1.0\n\
         or set KYLINAUDIO_LIB to a published library."
    );
}

#[cfg(has_kylinaudio_lib)]
fn main() -> eframe::Result<()> {
    let options = eframe::NativeOptions::default();
    eframe::run_native(
        "KylinAudio E2E (C ABI)",
        options,
        Box::new(|_cc| Ok(Box::new(app::DemoApp::default()) as Box<dyn eframe::App>)),
    )
}

#[cfg(has_kylinaudio_lib)]
mod app {
    use super::pipeline;
    use eframe::egui;
    use std::time::{SystemTime, UNIX_EPOCH};

    use crate::ffi;

    #[derive(Clone, Copy, PartialEq, Eq)]
    enum StreamState {
        Idle,
        Streaming,
        Finalized,
    }

    impl StreamState {
        fn label(self) -> &'static str {
            match self {
                StreamState::Idle => "idle",
                StreamState::Streaming => "streaming",
                StreamState::Finalized => "finalized",
            }
        }
    }

    pub struct DemoApp {
        wav_path: String,
        tts_text: String,
        capabilities: String,
        probes: Vec<(String, i32)>,
        vad_log: Vec<String>,
        asr_text: String,
        asr_meta: String,
        tts_log: Vec<String>,
        stream_state: StreamState,
        stream_log: Vec<String>,
    }

    impl Default for DemoApp {
        fn default() -> Self {
            let mut app = DemoApp {
                wav_path: String::new(),
                tts_text: "KylinAudio: offline audio in, offline speech out.".to_string(),
                capabilities: String::new(),
                probes: Vec::new(),
                vad_log: Vec::new(),
                asr_text: String::new(),
                asr_meta: String::new(),
                tts_log: Vec::new(),
                stream_state: StreamState::Idle,
                stream_log: Vec::new(),
            };
            app.refresh_capabilities();
            app
        }
    }

    impl DemoApp {
        fn refresh_capabilities(&mut self) {
            self.capabilities = ffi::capabilities_json();
            self.probes = ["vad", "asr", "tts"]
                .iter()
                .map(|cap| (cap.to_string(), ffi::probe(cap)))
                .collect();
        }

        fn read_wav(&self) -> Result<Vec<u8>, String> {
            let path = self.wav_path.trim();
            if path.is_empty() {
                return Err("enter a WAV path first".to_string());
            }
            std::fs::read(path).map_err(|e| format!("read {path}: {e}"))
        }

        fn run_vad(&mut self) {
            self.vad_log.clear();
            match self.read_wav().and_then(|wav| pipeline::vad(&wav)) {
                Ok(meta) => self.vad_log.push(format!("meta_json: {meta}")),
                Err(e) => self.vad_log.push(e),
            }
        }

        fn run_asr(&mut self) {
            self.asr_text.clear();
            self.asr_meta.clear();
            match self.read_wav().and_then(|wav| pipeline::asr(&wav)) {
                Ok((text, meta)) => {
                    self.asr_text = text;
                    self.asr_meta = meta;
                }
                Err(e) => self.asr_meta = e,
            }
        }

        fn run_tts(&mut self) {
            self.tts_log.clear();
            match pipeline::tts(&self.tts_text) {
                Ok(wav) => {
                    let stamp = SystemTime::now()
                        .duration_since(UNIX_EPOCH)
                        .map(|d| d.as_millis())
                        .unwrap_or(0);
                    let out = std::env::temp_dir().join(format!("kylinaudio-e2e-{stamp}.wav"));
                    match std::fs::write(&out, &wav) {
                        Ok(()) => self
                            .tts_log
                            .push(format!("{} bytes -> {}", wav.len(), out.display())),
                        Err(e) => self.tts_log.push(format!("write failed: {e}")),
                    }
                }
                Err(e) => self.tts_log.push(e),
            }
        }

        fn start_stream(&mut self) {
            self.stream_state = StreamState::Streaming;
            self.stream_log
                .push("stream created; feeding two text chunks".to_string());
        }

        fn finish_stream(&mut self) {
            let parts = ["Kylin", "Audio"];
            match pipeline::tts_stream(&parts) {
                Ok(sizes) => {
                    self.stream_state = StreamState::Finalized;
                    let total: usize = sizes.iter().sum();
                    self.stream_log.push(format!(
                        "chunk bytes {sizes:?} (total {total}); final state {}",
                        self.stream_state.label()
                    ));
                }
                Err(e) => {
                    self.stream_state = StreamState::Idle;
                    self.stream_log.push(e);
                }
            }
        }

        fn reset_stream(&mut self) {
            self.stream_state = StreamState::Idle;
            self.stream_log.clear();
        }
    }

    impl eframe::App for DemoApp {
        fn update(&mut self, ctx: &egui::Context, _frame: &mut eframe::Frame) {
            egui::TopBottomPanel::top("capabilities").show(ctx, |ui| {
                ui.horizontal(|ui| {
                    ui.heading("KylinAudio E2E — C ABI");
                    if ui.button("Refresh capabilities").clicked() {
                        self.refresh_capabilities();
                    }
                });
                ui.monospace(&self.capabilities);
                ui.horizontal(|ui| {
                    for (cap, rc) in &self.probes {
                        let verdict = match rc {
                            0 => "available",
                            1 => "unavailable",
                            _ => "unknown",
                        };
                        ui.label(format!("probe {cap} = {rc} ({verdict})"));
                    }
                });
            });

            egui::CentralPanel::default().show(ctx, |ui| {
                ui.horizontal(|ui| {
                    ui.label("WAV:");
                    ui.add(
                        egui::TextEdit::singleline(&mut self.wav_path)
                            .hint_text("path to a 16-bit PCM WAV"),
                    );
                });
                ui.add_space(6.0);

                ui.group(|ui| {
                    ui.heading("1 · VAD");
                    if ui.button("Detect segments").clicked() {
                        self.run_vad();
                    }
                    for line in &self.vad_log {
                        ui.monospace(line);
                    }
                });

                ui.group(|ui| {
                    ui.heading("2 · ASR");
                    if ui.button("Recognize").clicked() {
                        self.run_asr();
                    }
                    if !self.asr_text.is_empty() {
                        ui.monospace(format!("text: {}", self.asr_text));
                    }
                    if !self.asr_meta.is_empty() {
                        ui.monospace(format!("meta: {}", self.asr_meta));
                    }
                });

                ui.group(|ui| {
                    ui.heading("3 · TTS");
                    ui.add(egui::TextEdit::multiline(&mut self.tts_text).desired_rows(2));
                    if ui.button("Synthesize").clicked() {
                        self.run_tts();
                    }
                    for line in &self.tts_log {
                        ui.monospace(line);
                    }
                });

                ui.group(|ui| {
                    ui.heading("Streaming lifecycle");
                    ui.label(format!("state: {}", self.stream_state.label()));
                    ui.horizontal(|ui| {
                        if ui.button("Start").clicked() {
                            self.start_stream();
                        }
                        if ui.button("Feed + finalize").clicked() {
                            self.finish_stream();
                        }
                        if ui.button("Reset").clicked() {
                            self.reset_stream();
                        }
                    });
                    for line in &self.stream_log {
                        ui.monospace(line);
                    }
                });
            });
        }
    }
}

#[cfg(all(test, has_kylinaudio_lib))]
mod tests {
    use super::ffi::{self, *};
    use std::ffi::CString;

    fn cstring(value: &str) -> CString {
        CString::new(value).expect("no interior NUL")
    }

    #[test]
    fn capabilities_advertise_and_probe_the_three_capabilities() {
        let json = ffi::capabilities_json();
        for cap in ["vad", "asr", "tts"] {
            assert!(json.contains(&format!("\"{cap}\"")), "missing {cap} in {json}");
        }
        for cap in ["vad", "asr", "tts"] {
            let rc = ffi::probe(cap);
            assert!(rc == 0 || rc == 1, "probe({cap}) returned {rc}");
        }
        assert_eq!(ffi::probe("emotion"), -2);
    }

    #[test]
    fn handle_lifecycle_create_and_destroy() {
        let cap = cstring("tts");
        let cfg = cstring(r#"{"engine":"tone"}"#);
        let handle = unsafe { kylin_audio_create(cap.as_ptr(), cfg.as_ptr()) };
        assert!(!handle.is_null(), "create failed: {}", ffi::last_error());
        unsafe { kylin_audio_destroy(handle) };
        // NULL destroy is a documented no-op.
        unsafe { kylin_audio_destroy(std::ptr::null_mut()) };
    }

    #[test]
    fn streaming_lifecycle_from_idle_to_finalized() {
        let cap = cstring("tts");
        let cfg = cstring(r#"{"engine":"tone"}"#);
        let stream = unsafe { kylin_audio_stream_create(cap.as_ptr(), cfg.as_ptr()) };
        assert!(!stream.is_null(), "stream_create failed: {}", ffi::last_error());

        let part = cstring("Kylin");
        let mut out = KylinAudioResult::default();
        let feed_rc = unsafe { kylin_audio_stream_feed_text(stream, part.as_ptr(), &mut out) };
        assert_eq!(feed_rc, 0, "feed failed: {}", ffi::last_error());
        let fed_bytes = out.bytes;
        if fed_bytes > 0 {
            assert_eq!(out.encoding, ENCODING_WAV);
            assert!(!out.data.is_null());
        }
        unsafe { kylin_audio_result_free(&mut out) };

        let mut final_out = KylinAudioResult::default();
        let rc = unsafe { kylin_audio_stream_finalize(stream, &mut final_out) };
        assert_eq!(rc, 0, "finalize failed: {}", ffi::last_error());
        // The streaming contract may emit audio on feed, on finalize, or both;
        // the lifecycle guarantee is that the run as a whole produced a WAV.
        assert!(
            fed_bytes + final_out.bytes > 0,
            "streaming lifecycle produced no WAV bytes"
        );
        if final_out.bytes > 0 {
            assert_eq!(final_out.encoding, ENCODING_WAV);
            assert!(!final_out.data.is_null());
        }
        unsafe { kylin_audio_result_free(&mut final_out) };
        unsafe { kylin_audio_stream_destroy(stream) };
    }
}
