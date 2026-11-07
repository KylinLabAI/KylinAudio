//! Thin Rust FFI binding for `libkylin_audio` (KylinAudio C ABI).
//!
//! kylin-sdk-architecture.md §4: a language wrapper contains ZERO recognition
//! logic — it only binds the prebuilt cdylib. There is no dependency on the core
//! source; the binary is resolved at runtime from `KYLINAUDIO_LIB` -> the local
//! `build/` tree -> the published `vendor/` dir -> the system linker (same order
//! as the other wrappers).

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

/// Resolve the core binary (kylin-sdk-architecture.md §8 consumption order).
fn resolve_library() -> Result<Library, String> {
    let name = lib_name();
    let repo = PathBuf::from(env!("CARGO_MANIFEST_DIR"))
        .join("..")
        .join("..")
        .join("..");
    let build_root = repo.join("build");

    let mut candidates: Vec<PathBuf> = Vec::new();
    if let Ok(ov) = std::env::var("KYLINAUDIO_LIB") {
        candidates.push(PathBuf::from(ov));
    }
    for entry in ["darwin-arm64/release", "darwin-x64/release", "linux-x64/release",
                  "linux-arm64/release", "windows-x64/release"] {
        for sub in ["bin", "stage/lib", "lib"] {
            candidates.push(build_root.join(entry).join(sub).join(name));
        }
    }
    // Published, artifact-cli-pulled binary (Phase 5 / §8).
    let vendor = PathBuf::from(env!("CARGO_MANIFEST_DIR")).join("..").join("vendor");
    if vendor.is_dir() {
        if let Ok(entries) = std::fs::read_dir(&vendor) {
            for e in entries.flatten() {
                candidates.push(e.path().join(name));
            }
        }
    }
    candidates.push(PathBuf::from(name)); // system linker path

    for c in candidates {
        if let Ok(lib) = unsafe { Library::new(&c) } {
            return Ok(lib);
        }
    }
    Err(format!(
        "Could not find {} — build the SDK first \
         (`python3 scripts/build.py build --lang rust --strict`) or set KYLINAUDIO_LIB",
        name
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
            return Err(format!("kylin_audio_asr_create failed: {}", Self::last_error_of(&lib)));
        }
        Ok(Asr { lib, handle })
    }

    fn last_error_of(lib: &Library) -> String {
        let mut buf = vec![0i8; 4096];
        unsafe {
            if let Ok(f) = lib.get::<LastErrorFn>(b"kylin_last_error\0") {
                f(buf.as_mut_ptr(), 4096);
            }
        }
        unsafe { CStr::from_ptr(buf.as_ptr()).to_string_lossy().into_owned() }
    }

    pub fn last_error(&self) -> String {
        Self::last_error_of(&self.lib)
    }

    /// Recognize PCM -> `AsrResult` (KylinAudio v2 contract).
    pub fn recognize_v2(&self, pcm: &[i16], sample_rate: i32, max_segments: usize) -> Result<AsrResult, String> {
        let mut lang = vec![0i8; 64];
        let mut dur: i64 = 0;
        let mut segs = vec![KylinSegment {
            text: [0; KYLIN_SEGMENT_TEXT_CAP],
            start_ms: 0,
            end_ms: 0,
            confidence: 0.0,
        }; max_segments];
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
            return Err(format!("kylin_audio_asr_recognize_v2 error {}: {}", rc, self.last_error()));
        }
        let segments: Vec<AsrSegmentView> = segs[..rc as usize]
            .iter()
            .map(|s| AsrSegmentView {
                text: unsafe { CStr::from_ptr(s.text.as_ptr()) }.to_string_lossy().into_owned(),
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
            language: unsafe { CStr::from_ptr(lang.as_ptr()) }.to_string_lossy().into_owned(),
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
