//! Thin Rust FFI binding for `libkylin_audio` (KylinAudio C ABI).
//!
//! kylin-sdk-architecture.md §4: a language wrapper contains ZERO recognition
//! logic — it only binds the prebuilt cdylib. There is no dependency on the core
//! source; the binary is resolved at runtime only from the app-owned bundle,
//! the local `build/` tree or the published `vendor/` dir. No system fallback.

use libloading::{Error as LibError, Library, Symbol};
use std::ffi::{c_char, c_void, CStr, CString};
use std::os::raw::c_int;
use std::path::PathBuf;

pub const KYLIN_SEGMENT_TEXT_CAP: usize = 256;

pub const BACKEND_SYSTEM: c_int = 0;
pub const BACKEND_LOCAL: c_int = 1;
pub const BACKEND_CLOUD: c_int = 2;
pub const BACKEND_AVAILABLE: c_int = 0;
pub const BACKEND_UNAVAILABLE: c_int = 1;

#[repr(C)]
#[derive(Clone)]
pub struct KylinSegment {
    pub text: [c_char; KYLIN_SEGMENT_TEXT_CAP],
    pub start_ms: i64,
    pub end_ms: i64,
    pub confidence: f32,
}

/// Full recognition result (KylinAudio `AsrResult`).
#[derive(Clone, Debug, Default)]
pub struct AsrResult {
    pub full_text: String,
    pub language: String,
    pub duration_ms: i64,
    pub segments: Vec<AsrSegmentView>,
}

#[derive(Clone, Debug, Default)]
pub struct AsrSegmentView {
    pub text: String,
    pub start_ms: i64,
    pub end_ms: i64,
    pub confidence: f32,
}

fn lib_name() -> &'static str {
    if cfg!(target_os = "macos") {
        "libkylin_audio.dylib"
    } else if cfg!(target_os = "windows") {
        "kylin_audio.dll"
    } else {
        "libkylin_audio.so"
    }
}

/// Resolve the core binary from the app-owned bundle only.
fn resolve_library() -> Result<Library, String> {
    let name = lib_name();
    let repo = PathBuf::from(env!("CARGO_MANIFEST_DIR"))
        .join("..")
        .join("..");
    let build_root = repo.join("build");
    let mut candidates: Vec<PathBuf> = Vec::new();
    for entry in [
        "darwin-arm64/release",
        "darwin-x64/release",
        "linux-x64/release",
        "linux-arm64/release",
        "windows-x64/release",
    ] {
        for sub in ["bin", "stage/lib", "lib"] {
            candidates.push(build_root.join(entry).join(sub).join(name));
        }
    }
    let vendor = PathBuf::from(env!("CARGO_MANIFEST_DIR"))
        .join("..")
        .join("vendor");
    if vendor.is_dir() {
        if let Ok(entries) = std::fs::read_dir(&vendor) {
            for e in entries.flatten() {
                candidates.push(e.path().join(name));
                candidates.push(e.path().join("lib").join(name));
                candidates.push(e.path().join("bin").join(name));
            }
        }
    }
    for c in &candidates {
        if c.is_file() {
            if let Ok(lib) = unsafe { Library::new(c) } {
                return Ok(lib);
            }
        }
    }
    let searched = candidates.iter()
        .map(|c| c.display().to_string())
        .collect::<Vec<_>>()
        .join("\n  ");
    Err(format!(
        "Could not load app-owned native module {}. Stage it with \
         `python3 scripts/build.py build --lang rust --strict` or \
         `python3 scripts/pull-kylinaudio.py`. Searched:\n  {}\n\
         no system-library fallback is used.",
        name, searched
    ))
}

type CreateFn = unsafe extern "C" fn(*const c_char, *const c_char) -> *mut c_void;
type DestroyFn = unsafe extern "C" fn(*mut c_void);
type RecognizeV2Fn = unsafe extern "C" fn(
    *mut c_void,
    *const i16,
    c_int,
    c_int,
    *mut c_char,
    c_int,
    *mut i64,
    *mut KylinSegment,
    c_int,
) -> c_int;
type LastErrorFn = unsafe extern "C" fn(*mut c_char, c_int) -> c_int;

/// Offline ASR engine binding (`Asr` in the other wrappers).
pub struct Asr {
    lib: Library,
    handle: *mut c_void,
}

impl Asr {
    pub fn new(model_path: Option<&str>, config_json: Option<&str>) -> Result<Self, String> {
        let lib = resolve_library()?;
        let mp = model_path.map(|s| CString::new(s).unwrap());
        let cfg = config_json.map(|s| CString::new(s).unwrap());
        let handle = unsafe {
            let create: Symbol<CreateFn> = lib
                .get(b"kylin_audio_asr_create\0")
                .map_err(|e| format!("kylin_audio_asr_create symbol missing: {}", e))?;
            create(
                mp.as_ref().map(|s| s.as_ptr()).unwrap_or(std::ptr::null()),
                cfg.as_ref().map(|s| s.as_ptr()).unwrap_or(std::ptr::null()),
            )
        };
        if handle.is_null() {
            return Err(format!(
                "kylin_audio_asr_create failed: {}",
                Self::last_error_of(&lib)
            ));
        }
        Ok(Asr { lib, handle })
    }

    fn last_error_of(lib: &Library) -> String {
        let mut buf = vec![0i8; 4096];
        unsafe {
            if let Ok(f) = lib.get::<LastErrorFn>(b"kylin_audio_last_error\0") {
                f(buf.as_mut_ptr(), 4096);
            }
        }
        unsafe { CStr::from_ptr(buf.as_ptr()).to_string_lossy().into_owned() }
    }

    pub fn last_error(&self) -> String {
        Self::last_error_of(&self.lib)
    }

    /// Recognize PCM -> `AsrResult` (KylinAudio v2 contract).
    pub fn recognize_v2(
        &self,
        pcm: &[i16],
        sample_rate: i32,
        max_segments: usize,
    ) -> Result<AsrResult, String> {
        let mut lang = vec![0i8; 64];
        let mut dur: i64 = 0;
        let mut segs = vec![
            KylinSegment {
                text: [0; KYLIN_SEGMENT_TEXT_CAP],
                start_ms: 0,
                end_ms: 0,
                confidence: 0.0,
            };
            max_segments
        ];
        let rc = unsafe {
            let f: Symbol<RecognizeV2Fn> = self
                .lib
                .get(b"kylin_audio_asr_recognize_v2\0")
                .map_err(|e| format!("kylin_audio_asr_recognize_v2 symbol missing: {}", e))?;
            f(
                self.handle,
                pcm.as_ptr(),
                pcm.len() as c_int,
                sample_rate,
                lang.as_mut_ptr(),
                64,
                &mut dur,
                segs.as_mut_ptr(),
                max_segments as c_int,
            )
        };
        if rc < 0 {
            return Err(format!(
                "kylin_audio_asr_recognize_v2 error {}: {}",
                rc,
                self.last_error()
            ));
        }
        let segments: Vec<AsrSegmentView> = segs[..rc as usize]
            .iter()
            .map(|s| AsrSegmentView {
                text: unsafe { CStr::from_ptr(s.text.as_ptr()) }
                    .to_string_lossy()
                    .into_owned(),
                start_ms: s.start_ms,
                end_ms: s.end_ms,
                confidence: s.confidence,
            })
            .collect();
        let full_text = segments
            .iter()
            .map(|s| s.text.clone())
            .collect::<Vec<_>>()
            .join(" ");
        Ok(AsrResult {
            full_text,
            language: unsafe { CStr::from_ptr(lang.as_ptr()) }
                .to_string_lossy()
                .into_owned(),
            duration_ms: dur,
            segments,
        })
    }
}

impl Drop for Asr {
    fn drop(&mut self) {
        unsafe {
            if let Ok(f) = self.lib.get::<DestroyFn>(b"kylin_audio_asr_destroy\0") {
                f(self.handle);
            }
        }
    }
}

// Re-export the load error so consumers can match on it.
pub use libloading::Error as LoadError;
pub fn load_error(e: &LibError) -> String {
    e.to_string()
}

// ----------------------------- Unified capability API -----------------------------

pub const ENCODING_PCM_S16LE: u32 = 0;
pub const ENCODING_WAV: u32 = 1;
pub const ENCODING_UTF8: u32 = 2;

/// `KylinAudioBuffer`: caller-owned PCM/WAV/text bytes plus their format.
#[repr(C)]
#[derive(Clone, Copy)]
pub struct KylinAudioBuffer {
    pub data: *const u8,
    pub bytes: usize,
    pub sample_rate: u32,
    pub channels: u16,
    pub encoding: u32,
}

/// `KylinAudioResult`: zero-initialize, release with `kylin_audio_result_free`.
#[repr(C)]
#[derive(Clone, Copy)]
pub struct KylinAudioResultRaw {
    pub data: *mut u8,
    pub bytes: usize,
    pub text: *mut c_char,
    pub meta_json: *mut c_char,
    pub sample_rate: u32,
    pub channels: u16,
    pub encoding: u32,
}

impl KylinAudioResultRaw {
    fn zeroed() -> Self {
        Self {
            data: std::ptr::null_mut(),
            bytes: 0,
            text: std::ptr::null_mut(),
            meta_json: std::ptr::null_mut(),
            sample_rate: 0,
            channels: 0,
            encoding: ENCODING_PCM_S16LE,
        }
    }
}

/// Decoded `KylinAudioResult` (core buffers already released).
#[derive(Clone, Debug, Default)]
pub struct AudioResult {
    pub data: Vec<u8>,
    pub text: Option<String>,
    pub meta_json: Option<String>,
    pub sample_rate: u32,
    pub channels: u16,
    pub encoding: u32,
}

impl AudioResult {
    /// True when `data` starts with a RIFF/WAVE header.
    pub fn is_wav(&self) -> bool {
        self.data.len() >= 12 && &self.data[0..4] == b"RIFF" && &self.data[8..12] == b"WAVE"
    }
}

type CapabilitiesFn = unsafe extern "C" fn() -> *const c_char;
type ProbeFn = unsafe extern "C" fn(*const c_char) -> c_int;
type Create2Fn = unsafe extern "C" fn(*const c_char, *const c_char) -> *mut c_void;
type ProcessFn =
    unsafe extern "C" fn(*mut c_void, *const KylinAudioBuffer, *mut KylinAudioResultRaw) -> c_int;
type ProcessTextFn =
    unsafe extern "C" fn(*mut c_void, *const c_char, *mut KylinAudioResultRaw) -> c_int;
type ResultFreeFn = unsafe extern "C" fn(*mut KylinAudioResultRaw);
type StreamCreateFn = unsafe extern "C" fn(*const c_char, *const c_char) -> *mut c_void;
type StreamFeedFn =
    unsafe extern "C" fn(*mut c_void, *const KylinAudioBuffer, *mut KylinAudioResultRaw) -> c_int;
type StreamFeedTextFn =
    unsafe extern "C" fn(*mut c_void, *const c_char, *mut KylinAudioResultRaw) -> c_int;
type StreamFinalizeFn = unsafe extern "C" fn(*mut c_void, *mut KylinAudioResultRaw) -> c_int;
type TtsCreateFn = unsafe extern "C" fn(*const c_char) -> *mut c_void;
type TtsSynthesizeFn =
    unsafe extern "C" fn(*mut c_void, *const c_char, *mut KylinAudioResultRaw) -> c_int;

fn symbol<'a, T>(lib: &'a Library, name: &[u8]) -> Result<Symbol<'a, T>, String> {
    unsafe { lib.get(name) }.map_err(|e| {
        format!(
            "{} symbol missing: {}",
            String::from_utf8_lossy(name).trim_end_matches('\0'),
            e
        )
    })
}

fn read_result(lib: &Library, raw: &mut KylinAudioResultRaw) -> AudioResult {
    let data = if !raw.data.is_null() && raw.bytes > 0 {
        unsafe { std::slice::from_raw_parts(raw.data, raw.bytes).to_vec() }
    } else {
        Vec::new()
    };
    let text = if raw.text.is_null() {
        None
    } else {
        Some(
            unsafe { CStr::from_ptr(raw.text) }
                .to_string_lossy()
                .into_owned(),
        )
    };
    let meta_json = if raw.meta_json.is_null() {
        None
    } else {
        Some(
            unsafe { CStr::from_ptr(raw.meta_json) }
                .to_string_lossy()
                .into_owned(),
        )
    };
    let out = AudioResult {
        data,
        text,
        meta_json,
        sample_rate: raw.sample_rate,
        channels: raw.channels,
        encoding: raw.encoding,
    };
    unsafe {
        if let Ok(f) = lib.get::<ResultFreeFn>(b"kylin_audio_result_free\0") {
            f(raw);
        }
    }
    out
}

fn c_buffer(data: &[u8], sample_rate: u32, channels: u16, encoding: u32) -> KylinAudioBuffer {
    KylinAudioBuffer {
        data: if data.is_empty() {
            std::ptr::null()
        } else {
            data.as_ptr()
        },
        bytes: data.len(),
        sample_rate,
        channels,
        encoding,
    }
}

/// Capabilities JSON advertised by the core.
pub fn capabilities() -> Result<String, String> {
    let lib = resolve_library()?;
    unsafe {
        let f: Symbol<CapabilitiesFn> = symbol(&lib, b"kylin_audio_capabilities\0")?;
        let ptr = f();
        if ptr.is_null() {
            return Err("kylin_audio_capabilities returned NULL".to_string());
        }
        Ok(CStr::from_ptr(ptr).to_string_lossy().into_owned())
    }
}

/// Probe one capability: 0 available, 1 unavailable, -2 unknown.
pub fn probe(capability: &str) -> Result<c_int, String> {
    let lib = resolve_library()?;
    let name = CString::new(capability).map_err(|e| e.to_string())?;
    unsafe {
        let f: Symbol<ProbeFn> = symbol(&lib, b"kylin_audio_probe\0")?;
        Ok(f(name.as_ptr()))
    }
}

/// Unified capability handle (`vad` / `asr` / `tts`).
pub struct Audio {
    lib: Library,
    handle: *mut c_void,
}

impl Audio {
    pub fn new(capability: &str, config_json: Option<&str>) -> Result<Self, String> {
        let lib = resolve_library()?;
        let cap = CString::new(capability).map_err(|e| e.to_string())?;
        let cfg = config_json
            .map(CString::new)
            .transpose()
            .map_err(|e| e.to_string())?;
        let handle = unsafe {
            let f: Symbol<Create2Fn> = symbol(&lib, b"kylin_audio_create\0")?;
            f(
                cap.as_ptr(),
                cfg.as_ref().map(|s| s.as_ptr()).unwrap_or(std::ptr::null()),
            )
        };
        if handle.is_null() {
            return Err(format!(
                "kylin_audio_create({}) failed: {}",
                capability,
                Asr::last_error_of(&lib)
            ));
        }
        Ok(Audio { lib, handle })
    }

    pub fn process(
        &self,
        data: &[u8],
        sample_rate: u32,
        channels: u16,
        encoding: u32,
    ) -> Result<AudioResult, String> {
        let input = c_buffer(data, sample_rate, channels, encoding);
        let mut raw = KylinAudioResultRaw::zeroed();
        unsafe {
            let f: Symbol<ProcessFn> = symbol(&self.lib, b"kylin_audio_process\0")?;
            let rc = f(self.handle, &input, &mut raw);
            if rc < 0 {
                return Err(format!(
                    "kylin_audio_process error {}: {}",
                    rc,
                    Asr::last_error_of(&self.lib)
                ));
            }
        }
        Ok(read_result(&self.lib, &mut raw))
    }

    pub fn process_text(&self, text: &str) -> Result<AudioResult, String> {
        let t = CString::new(text).map_err(|e| e.to_string())?;
        let mut raw = KylinAudioResultRaw::zeroed();
        unsafe {
            let f: Symbol<ProcessTextFn> = symbol(&self.lib, b"kylin_audio_process_text\0")?;
            let rc = f(self.handle, t.as_ptr(), &mut raw);
            if rc < 0 {
                return Err(format!(
                    "kylin_audio_process_text error {}: {}",
                    rc,
                    Asr::last_error_of(&self.lib)
                ));
            }
        }
        Ok(read_result(&self.lib, &mut raw))
    }
}

impl Drop for Audio {
    fn drop(&mut self) {
        unsafe {
            if let Ok(f) = self.lib.get::<DestroyFn>(b"kylin_audio_destroy\0") {
                f(self.handle);
            }
        }
    }
}

/// Unified streaming handle: create -> feed -> finalize.
pub struct AudioStream {
    lib: Library,
    stream: *mut c_void,
}

impl AudioStream {
    pub fn new(capability: &str, config_json: Option<&str>) -> Result<Self, String> {
        let lib = resolve_library()?;
        let cap = CString::new(capability).map_err(|e| e.to_string())?;
        let cfg = config_json
            .map(CString::new)
            .transpose()
            .map_err(|e| e.to_string())?;
        let stream = unsafe {
            let f: Symbol<StreamCreateFn> = symbol(&lib, b"kylin_audio_stream_create\0")?;
            f(
                cap.as_ptr(),
                cfg.as_ref().map(|s| s.as_ptr()).unwrap_or(std::ptr::null()),
            )
        };
        if stream.is_null() {
            return Err(format!(
                "kylin_audio_stream_create({}) failed: {}",
                capability,
                Asr::last_error_of(&lib)
            ));
        }
        Ok(AudioStream { lib, stream })
    }

    pub fn feed(
        &self,
        data: &[u8],
        sample_rate: u32,
        channels: u16,
        encoding: u32,
    ) -> Result<AudioResult, String> {
        let input = c_buffer(data, sample_rate, channels, encoding);
        let mut raw = KylinAudioResultRaw::zeroed();
        unsafe {
            let f: Symbol<StreamFeedFn> = symbol(&self.lib, b"kylin_audio_stream_feed\0")?;
            let rc = f(self.stream, &input, &mut raw);
            if rc < 0 {
                return Err(format!(
                    "kylin_audio_stream_feed error {}: {}",
                    rc,
                    Asr::last_error_of(&self.lib)
                ));
            }
        }
        Ok(read_result(&self.lib, &mut raw))
    }

    pub fn feed_text(&self, text: &str) -> Result<AudioResult, String> {
        let t = CString::new(text).map_err(|e| e.to_string())?;
        let mut raw = KylinAudioResultRaw::zeroed();
        unsafe {
            let f: Symbol<StreamFeedTextFn> = symbol(&self.lib, b"kylin_audio_stream_feed_text\0")?;
            let rc = f(self.stream, t.as_ptr(), &mut raw);
            if rc < 0 {
                return Err(format!(
                    "kylin_audio_stream_feed_text error {}: {}",
                    rc,
                    Asr::last_error_of(&self.lib)
                ));
            }
        }
        Ok(read_result(&self.lib, &mut raw))
    }

    pub fn finalize(&self) -> Result<AudioResult, String> {
        let mut raw = KylinAudioResultRaw::zeroed();
        unsafe {
            let f: Symbol<StreamFinalizeFn> = symbol(&self.lib, b"kylin_audio_stream_finalize\0")?;
            let rc = f(self.stream, &mut raw);
            if rc < 0 {
                return Err(format!(
                    "kylin_audio_stream_finalize error {}: {}",
                    rc,
                    Asr::last_error_of(&self.lib)
                ));
            }
        }
        Ok(read_result(&self.lib, &mut raw))
    }
}

impl Drop for AudioStream {
    fn drop(&mut self) {
        unsafe {
            if let Ok(f) = self.lib.get::<DestroyFn>(b"kylin_audio_stream_destroy\0") {
                f(self.stream);
            }
        }
    }
}

/// TTS convenience handle (text in, WAV out).
pub struct Tts {
    lib: Library,
    handle: *mut c_void,
}

impl Tts {
    pub fn new(config_json: Option<&str>) -> Result<Self, String> {
        let lib = resolve_library()?;
        let cfg = config_json
            .map(CString::new)
            .transpose()
            .map_err(|e| e.to_string())?;
        let handle = unsafe {
            let f: Symbol<TtsCreateFn> = symbol(&lib, b"kylin_audio_tts_create\0")?;
            f(cfg.as_ref().map(|s| s.as_ptr()).unwrap_or(std::ptr::null()))
        };
        if handle.is_null() {
            return Err(format!(
                "kylin_audio_tts_create failed: {}",
                Asr::last_error_of(&lib)
            ));
        }
        Ok(Tts { lib, handle })
    }

    pub fn synthesize(&self, text: &str) -> Result<AudioResult, String> {
        let t = CString::new(text).map_err(|e| e.to_string())?;
        let mut raw = KylinAudioResultRaw::zeroed();
        unsafe {
            let f: Symbol<TtsSynthesizeFn> = symbol(&self.lib, b"kylin_audio_tts_synthesize\0")?;
            let rc = f(self.handle, t.as_ptr(), &mut raw);
            if rc < 0 {
                return Err(format!(
                    "kylin_audio_tts_synthesize error {}: {}",
                    rc,
                    Asr::last_error_of(&self.lib)
                ));
            }
        }
        Ok(read_result(&self.lib, &mut raw))
    }
}

impl Drop for Tts {
    fn drop(&mut self) {
        unsafe {
            if let Ok(f) = self.lib.get::<DestroyFn>(b"kylin_audio_destroy\0") {
                f(self.handle);
            }
        }
    }
}
