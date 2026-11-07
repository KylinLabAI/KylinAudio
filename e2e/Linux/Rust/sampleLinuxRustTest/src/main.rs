//! sampleLinuxRustTest — E2E sample for the Rust wrapper.
//!
//! Implements every case in sdk-wrapper-e2e-plan.md §5.2: the ASR v2 case goes
//! through the `kylin-audio` wrapper crate, the remaining cases bind the same C
//! ABI symbols directly. Emits the JSON-lines contract from `e2e/contract.json`.

use libloading::Library;
use std::ffi::{c_char, c_void, CStr, CString};
use std::os::raw::c_int;
use std::path::{Path, PathBuf};
use sha2::{Digest, Sha256};

const SAMPLE_RATE: i32 = 16000;
const SILENCE: usize = 8000;
const TONE: usize = 12800;
const TOTAL: usize = 28800;
const CASES: [&str; 20] = [
    "ABI-01", "ABI-02", "ABI-03", "ABI-04", "ABI-05",
    "FUNC-01", "FUNC-02", "FUNC-03", "FUNC-04", "FUNC-05", "FUNC-06",
    "FUNC-07", "FUNC-08", "FUNC-09", "FUNC-10", "FUNC-11",
    "ERR-01", "ERR-02", "ERR-03", "LIFE-01",
];
const SYMBOLS: [&str; 32] = [
    "kylin_audio_capabilities", "kylin_audio_probe", "kylin_audio_create",
    "kylin_audio_destroy", "kylin_audio_process", "kylin_audio_process_text",
    "kylin_audio_result_free", "kylin_audio_stream_create", "kylin_audio_stream_destroy",
    "kylin_audio_stream_feed", "kylin_audio_stream_feed_text", "kylin_audio_stream_finalize",
    "kylin_audio_tts_create", "kylin_audio_tts_synthesize",
    "kylin_audio_vad_create", "kylin_audio_vad_destroy", "kylin_audio_vad_detect",
    "kylin_audio_vad_stream_create", "kylin_audio_vad_stream_destroy",
    "kylin_audio_vad_stream_feed",
    "kylin_audio_asr_create", "kylin_audio_asr_destroy", "kylin_audio_asr_recognize",
    "kylin_audio_asr_recognize_stream", "kylin_audio_asr_probe",
    "kylin_audio_asr_recognize_v2", "kylin_audio_asr_stream_create",
    "kylin_audio_asr_stream_destroy", "kylin_audio_asr_stream_feed",
    "kylin_audio_asr_stream_partial", "kylin_audio_asr_stream_finalize",
    "kylin_audio_last_error",
];

#[repr(C)]
struct Buffer {
    data: *const u8,
    bytes: usize,
    sample_rate: u32,
    channels: u16,
    encoding: u32,
}

#[repr(C)]
struct ResultBuf {
    data: *mut u8,
    bytes: usize,
    text: *mut c_char,
    meta_json: *mut c_char,
    sample_rate: u32,
    channels: u16,
    encoding: u32,
}

impl ResultBuf {
    fn zeroed() -> Self {
        ResultBuf {
            data: std::ptr::null_mut(), bytes: 0, text: std::ptr::null_mut(),
            meta_json: std::ptr::null_mut(), sample_rate: 0, channels: 0, encoding: 0,
        }
    }
}

#[repr(C)]
#[derive(Clone, Copy)]
struct Segment {
    text: [c_char; 256],
    start_ms: i64,
    end_ms: i64,
    confidence: f32,
}

impl Segment {
    fn zeroed() -> Self {
        Segment { text: [0; 256], start_ms: 0, end_ms: 0, confidence: 0.0 }
    }
}

fn zero_segments(count: usize) -> Vec<Segment> {
    vec![Segment::zeroed(); count]
}

fn library_name() -> &'static str {
    if cfg!(target_os = "macos") {
        "libkylin_audio.dylib"
    } else if cfg!(target_os = "windows") {
        "kylin_audio.dll"
    } else {
        "libkylin_audio.so"
    }
}

fn repo_root() -> PathBuf {
    Path::new(env!("CARGO_MANIFEST_DIR")).join("..").join("..").join("..").join("..")
}

fn resolve_library() -> Result<(Library, String), String> {
    let name = library_name();
    let build = repo_root().join("build");
    let mut candidates: Vec<PathBuf> = Vec::new();
    if let Ok(value) = std::env::var("KYLINAUDIO_LIB") {
        // An explicit library is exclusive: a wrong path must fail loudly here
        // instead of quietly loading a build-tree copy (e2e/README.md).
        let path = PathBuf::from(&value);
        let path = if path.is_dir() { path.join(name) } else { path };
        return match unsafe { Library::new(&path) } {
            Ok(lib) => Ok((lib, path.to_string_lossy().into_owned())),
            Err(err) => Err(format!("cannot load {}: {}", path.display(), err)),
        };
    }
    for entry in ["darwin-arm64", "darwin-x64", "windows-x64", "linux-x64", "linux-arm64"] {
        for sub in ["bin", "stage/lib", "lib"] {
            candidates.push(build.join(entry).join("release").join(sub).join(name));
        }
    }
    let vendor = repo_root().join("wrappers").join("vendor");
    if vendor.is_dir() {
        if let Ok(entries) = std::fs::read_dir(&vendor) {
            for entry in entries.flatten() {
                candidates.push(entry.path().join(name));
            }
        }
    }
    candidates.push(PathBuf::from(name));
    let mut attempted = String::new();
    for candidate in candidates {
        attempted.push_str(&format!("\n  {}", candidate.display()));
        if let Ok(lib) = unsafe { Library::new(&candidate) } {
            return Ok((lib, candidate.to_string_lossy().into_owned()));
        }
    }
    Err(format!(
        "cannot load {} (attempted:{}) — set KYLINAUDIO_LIB or build the SDK first",
        name, attempted
    ))
}

unsafe fn sym<T: Copy>(lib: &Library, name: &str) -> Result<T, String> {
    let key = CString::new(name).map_err(|e| e.to_string())?;
    lib.get::<T>(key.as_bytes_with_nul())
        .map(|symbol| *symbol)
        .map_err(|_| format!("symbol {} is missing", name))
}

fn cstring(value: &str) -> CString {
    CString::new(value).unwrap()
}

fn c_char_buffer(len: usize) -> Vec<c_char> {
    vec![0; len]
}

fn buffer_text(bytes: &[c_char]) -> String {
    unsafe { CStr::from_ptr(bytes.as_ptr()) }.to_string_lossy().into_owned()
}

fn fixture() -> Vec<i16> {
    let mut pcm = vec![0i16; TOTAL];
    for i in 0..TONE {
        let value = 0.5 * (2.0 * std::f64::consts::PI * 440.0 * i as f64 / SAMPLE_RATE as f64).sin()
            * 32767.0;
        pcm[SILENCE + i] = value as i16;
    }
    pcm
}

fn jstr(value: &str) -> String {
    let mut out = String::from("\"");
    for ch in value.chars() {
        match ch {
            '"' => out.push_str("\\\""),
            '\\' => out.push_str("\\\\"),
            '\n' => out.push_str("\\n"),
            '\r' => out.push_str("\\r"),
            '\t' => out.push_str("\\t"),
            c if (c as u32) < 0x20 => out.push_str(&format!("\\u{:04x}", c as u32)),
            c => out.push(c),
        }
    }
    out.push('"');
    out
}

fn sha256(payload: &[u8]) -> String {
    let digest = Sha256::digest(payload);
    digest.iter().map(|byte| format!("{:02x}", byte)).collect()
}

type CreateFn = unsafe extern "C" fn(*const c_char, *const c_char) -> *mut c_void;
type DestroyFn = unsafe extern "C" fn(*mut c_void);
type ProcessFn = unsafe extern "C" fn(*mut c_void, *const Buffer, *mut ResultBuf) -> c_int;
type ProcessTextFn = unsafe extern "C" fn(*mut c_void, *const c_char, *mut ResultBuf) -> c_int;
type ResultFreeFn = unsafe extern "C" fn(*mut ResultBuf);
type CapabilitiesFn = unsafe extern "C" fn() -> *const c_char;
type ProbeFn = unsafe extern "C" fn(*const c_char) -> c_int;
type BackendProbeFn = unsafe extern "C" fn(c_int) -> c_int;
type LastErrorFn = unsafe extern "C" fn(*mut c_char, c_int) -> c_int;

type VadCreateFn = unsafe extern "C" fn(*const c_char, *const c_char) -> *mut c_void;
type VadDestroyFn = unsafe extern "C" fn(*mut c_void);
type VadDetectFn = unsafe extern "C" fn(*mut c_void, *const i16, c_int, c_int,
                                        *mut i64, *mut i64, c_int) -> c_int;
type VadStreamCreateFn = unsafe extern "C" fn(*const c_char) -> *mut c_void;
type VadStreamDestroyFn = unsafe extern "C" fn(*mut c_void);
type VadStreamFeedFn = unsafe extern "C" fn(*mut c_void, *const i16, c_int, c_int,
                                            *mut i64, *mut i64, c_int) -> c_int;

type AsrCreateFn = unsafe extern "C" fn(*const c_char, *const c_char) -> *mut c_void;
type AsrDestroyFn = unsafe extern "C" fn(*mut c_void);
type AsrRecognizeFn = unsafe extern "C" fn(*mut c_void, *const i16, c_int, c_int,
                                           *mut c_char, c_int, *mut f32) -> c_int;
type AsrStreamFn = unsafe extern "C" fn(*mut c_void, *const i16, c_int, c_int,
                                        *mut c_char, c_int,
                                        *mut i64, c_int, *mut f32) -> c_int;
type AsrV2Fn = unsafe extern "C" fn(*mut c_void, *const i16, c_int, c_int,
                                    *mut c_char, c_int, *mut i64,
                                    *mut Segment, c_int) -> c_int;
type AsrStreamCreateFn = unsafe extern "C" fn(*const c_char, *const c_char) -> *mut c_void;
type AsrStreamDestroyFn = unsafe extern "C" fn(*mut c_void);
type AsrStreamFeedFn = unsafe extern "C" fn(*mut c_void, *const i16, c_int, c_int,
                                            *mut c_char, c_int) -> c_int;
type AsrStreamPartialFn = unsafe extern "C" fn(*mut c_void, *mut c_char, c_int) -> c_int;
type AsrStreamFinalizeFn = unsafe extern "C" fn(*mut c_void, *mut c_char, c_int,
                                                *mut i64, *mut Segment, c_int) -> c_int;

type StreamCreateFn = unsafe extern "C" fn(*const c_char, *const c_char) -> *mut c_void;
type StreamDestroyFn = unsafe extern "C" fn(*mut c_void);
type StreamFeedFn = unsafe extern "C" fn(*mut c_void, *const Buffer, *mut ResultBuf) -> c_int;
type StreamFeedTextFn = unsafe extern "C" fn(*mut c_void, *const c_char, *mut ResultBuf) -> c_int;
type StreamFinalizeFn = unsafe extern "C" fn(*mut c_void, *mut ResultBuf) -> c_int;

type TtsCreateFn = unsafe extern "C" fn(*const c_char) -> *mut c_void;
type TtsSynthesizeFn = unsafe extern "C" fn(*mut c_void, *const c_char, *mut ResultBuf) -> c_int;

struct Api<'a> {
    lib: &'a Library,
    path: String,
}

impl<'a> Api<'a> {
    fn create(&self, capability: &str, config: Option<&str>) -> Result<*mut c_void, String> {
        let function = unsafe { sym::<CreateFn>(self.lib, "kylin_audio_create")? };
        let capability = cstring(capability);
        let config = config.map(cstring);
        let handle = unsafe {
            function(capability.as_ptr(), config.as_ref().map(|c| c.as_ptr()).unwrap_or(std::ptr::null()))
        };
        if handle.is_null() {
            Err(self.last_error())
        } else {
            Ok(handle)
        }
    }

    fn destroy(&self, handle: *mut c_void) {
        if let Ok(function) = unsafe { sym::<DestroyFn>(self.lib, "kylin_audio_destroy") } {
            unsafe { function(handle) };
        }
    }

    fn last_error(&self) -> String {
        let mut buffer = c_char_buffer(4096);
        if let Ok(function) = unsafe { sym::<LastErrorFn>(self.lib, "kylin_audio_last_error") } {
            unsafe { function(buffer.as_mut_ptr(), buffer.len() as c_int) };
        }
        buffer_text(&buffer)
    }

    fn process(&self, handle: *mut c_void, pcm: &[i16], sample_rate: i32) -> Result<ResultBuf, String> {
        let function = unsafe { sym::<ProcessFn>(self.lib, "kylin_audio_process")? };
        let mut output = ResultBuf::zeroed();
        let input = Buffer {
            data: pcm.as_ptr() as *const u8,
            bytes: std::mem::size_of_val(pcm),
            sample_rate: sample_rate as u32,
            channels: 1,
            encoding: 0,
        };
        let rc = unsafe { function(handle, &input, &mut output) };
        if rc != 0 {
            return Err(format!("kylin_audio_process({})", rc));
        }
        Ok(output)
    }
}

fn case_abi01(api: &Api) -> Result<String, String> {
    Ok(format!("{{\"library\":{},\"loaded\":true}}",
               jstr(Path::new(&api.path).file_name().map(|n| n.to_string_lossy()).unwrap_or_default().as_ref())))
}

fn case_abi02(api: &Api) -> Result<String, String> {
    let function = unsafe { sym::<CapabilitiesFn>(api.lib, "kylin_audio_capabilities")? };
    let pointer = unsafe { function() };
    if pointer.is_null() {
        return Err("capabilities returned NULL".into());
    }
    let text = unsafe { CStr::from_ptr(pointer) }.to_string_lossy().into_owned();
    for capability in ["vad", "asr", "tts"] {
        if !text.contains(&format!("\"{capability}\"")) {
            return Err(format!("capabilities manifest is missing {capability}"));
        }
    }
    Ok(format!("{{\"manifest\":{},\"capabilities\":[\"vad\",\"asr\",\"tts\"]}}", jstr(&text)))
}

fn case_abi03(api: &Api) -> Result<String, String> {
    let function = unsafe { sym::<ProbeFn>(api.lib, "kylin_audio_probe")? };
    let tts = cstring("tts");
    let unknown = cstring("bogus");
    let tts_rc = unsafe { function(tts.as_ptr()) };
    let unknown_rc = unsafe { function(unknown.as_ptr()) };
    if tts_rc != 0 || unknown_rc != -2 {
        return Err(format!("probe results changed: tts={tts_rc} unknown={unknown_rc}"));
    }
    Ok(format!("{{\"tts\":{tts_rc},\"unknown\":{unknown_rc}}}"))
}

fn case_abi04(api: &Api) -> Result<String, String> {
    for symbol in SYMBOLS {
        unsafe { sym::<unsafe extern "C" fn()>(api.lib, symbol)? };
    }
    Ok(format!("{{\"resolved\":{},\"missing\":[]}}", SYMBOLS.len()))
}

fn case_abi05(api: &Api) -> Result<String, String> {
    let bogus = cstring("bogus");
    let create = unsafe { sym::<CreateFn>(api.lib, "kylin_audio_create")? };
    let handle = unsafe { create(bogus.as_ptr(), std::ptr::null()) };
    if !handle.is_null() {
        api.destroy(handle);
        return Err("unknown capability created a handle".into());
    }
    let last = unsafe { sym::<LastErrorFn>(api.lib, "kylin_audio_last_error")? };
    let mut first = c_char_buffer(4096);
    unsafe { last(first.as_mut_ptr(), first.len() as c_int) };
    let message = buffer_text(&first);
    let mut second = c_char_buffer(64);
    let rc = unsafe { last(second.as_mut_ptr(), second.len() as c_int) };
    let empty = buffer_text(&second);
    if message.is_empty() || rc != 1 || !empty.is_empty() {
        return Err("last_error did not clear".into());
    }
    Ok(format!("{{\"first\":{},\"second_rc\":{},\"second\":{}}}",
               jstr(&message), rc, jstr(&empty)))
}

fn case_func01(api: &Api, pcm: &[i16]) -> Result<String, String> {
    let create = unsafe { sym::<VadCreateFn>(api.lib, "kylin_audio_vad_create")? };
    let destroy = unsafe { sym::<VadDestroyFn>(api.lib, "kylin_audio_vad_destroy")? };
    let detect = unsafe { sym::<VadDetectFn>(api.lib, "kylin_audio_vad_detect")? };
    let handle = unsafe { create(std::ptr::null(), std::ptr::null()) };
    if handle.is_null() {
        return Err("kylin_audio_vad_create failed".into());
    }
    let mut starts = vec![0i64; 256];
    let mut ends = vec![0i64; 256];
    let count = unsafe { detect(handle, pcm.as_ptr(), pcm.len() as c_int, SAMPLE_RATE,
                                starts.as_mut_ptr(), ends.as_mut_ptr(), 256) };
    unsafe { destroy(handle) };
    if count <= 0 {
        return Err("VAD returned no segment".into());
    }
    let mut previous_end = 0i64;
    let mut pairs = Vec::new();
    for i in 0..count as usize {
        if starts[i] < previous_end || starts[i] >= ends[i] || ends[i] > TOTAL as i64 {
            return Err("bad/non-monotonic segment".into());
        }
        previous_end = ends[i];
        pairs.push(format!("[{},{}]", starts[i], ends[i]));
    }
    Ok(format!("{{\"segments\":[{}],\"count\":{}}}", pairs.join(","), count))
}

fn case_func02(api: &Api, pcm: &[i16]) -> Result<String, String> {
    let create = unsafe { sym::<VadStreamCreateFn>(api.lib, "kylin_audio_vad_stream_create")? };
    let destroy = unsafe { sym::<VadStreamDestroyFn>(api.lib, "kylin_audio_vad_stream_destroy")? };
    let feed = unsafe { sym::<VadStreamFeedFn>(api.lib, "kylin_audio_vad_stream_feed")? };
    let handle = unsafe { create(std::ptr::null()) };
    if handle.is_null() {
        return Err("kylin_audio_vad_stream_create failed".into());
    }
    let mut events = Vec::new();
    for chunk in [&pcm[..SILENCE], &pcm[SILENCE..SILENCE + TONE], &pcm[SILENCE + TONE..]] {
        let mut starts = vec![0i64; 256];
        let mut ends = vec![0i64; 256];
        let count = unsafe { feed(handle, chunk.as_ptr(), chunk.len() as c_int, SAMPLE_RATE,
                                  starts.as_mut_ptr(), ends.as_mut_ptr(), 256) };
        if count < 0 {
            unsafe { destroy(handle) };
            return Err(format!("vad_stream_feed({})", count));
        }
        for i in 0..count as usize {
            events.push((starts[i], ends[i]));
        }
    }
    unsafe { destroy(handle) };
    let mut opened = false;
    let mut closed = false;
    let mut ordered = false;
    let mut previous_start = 0i64;
    for (start, end) in &events {
        if *start < previous_start || (*end != -1 && *end <= *start) {
            return Err("VAD stream events are not monotonic".into());
        }
        previous_start = *start;
        if *end == -1 {
            opened = true;
        }
        if *end > 0 {
            closed = true;
            ordered = ordered || opened;
        }
    }
    if !opened || !closed || !ordered {
        return Err("expected an open segment followed by a closed one".into());
    }
    let rendered: Vec<String> = events.iter().map(|(start, end)| format!("[{start},{end}]"))
        .collect();
    Ok(format!("{{\"events\":[{}],\"open\":true,\"closed\":true}}", rendered.join(",")))
}

fn asr_handle(api: &Api) -> Result<*mut c_void, String> {
    let create = unsafe { sym::<AsrCreateFn>(api.lib, "kylin_audio_asr_create")? };
    let handle = unsafe { create(std::ptr::null(), std::ptr::null()) };
    if handle.is_null() {
        Err("kylin_audio_asr_create failed".into())
    } else {
        Ok(handle)
    }
}

fn destroy_asr(api: &Api, handle: *mut c_void) {
    if let Ok(destroy) = unsafe { sym::<AsrDestroyFn>(api.lib, "kylin_audio_asr_destroy") } {
        unsafe { destroy(handle) };
    }
}

fn case_func03(api: &Api, pcm: &[i16]) -> Result<String, String> {
    let handle = asr_handle(api)?;
    let recognize = unsafe { sym::<AsrRecognizeFn>(api.lib, "kylin_audio_asr_recognize")? };
    let mut text = c_char_buffer(4096);
    let mut confidence = 0f32;
    let rc = unsafe { recognize(handle, pcm.as_ptr(), pcm.len() as c_int, SAMPLE_RATE,
                                text.as_mut_ptr(), text.len() as c_int, &mut confidence) };
    destroy_asr(api, handle);
    if rc != 0 {
        return Err(format!("asr_recognize({})", rc));
    }
    let transcript = buffer_text(&text);
    if !transcript.starts_with("kylin-audio-demo://") {
        return Err("unexpected demo transcript".into());
    }
    Ok(format!("{{\"text\":{},\"confidence\":{:.6}}}", jstr(&transcript), confidence))
}

fn case_func04(api: &Api, pcm: &[i16]) -> Result<String, String> {
    let handle = asr_handle(api)?;
    let function = unsafe { sym::<AsrStreamFn>(api.lib, "kylin_audio_asr_recognize_stream")? };
    let mut text = c_char_buffer(4096);
    let mut timestamps = vec![0i64; 256];
    let mut confidence = 0f32;
    let rc = unsafe { function(handle, pcm.as_ptr(), pcm.len() as c_int, SAMPLE_RATE,
                               text.as_mut_ptr(), text.len() as c_int,
                               timestamps.as_mut_ptr(), 256, &mut confidence) };
    destroy_asr(api, handle);
    if rc != 0 {
        return Err(format!("asr_recognize_stream({})", rc));
    }
    let transcript = buffer_text(&text);
    let count = transcript.split(' ').filter(|part| !part.is_empty()).count();
    if transcript.is_empty() || count == 0 {
        return Err("segmented recognize returned no text/timestamp".into());
    }
    if !(0.0..=1.0).contains(&confidence) {
        return Err("confidence outside [0,1]".into());
    }
    let stamps: Vec<String> = timestamps.iter().take(count).map(|v| v.to_string()).collect();
    Ok(format!("{{\"text\":{},\"timestampsMs\":[{}],\"confidence\":{:.6}}}",
               jstr(&transcript), stamps.join(","), confidence))
}

fn case_func05(_api: &Api, pcm: &[i16]) -> Result<String, String> {
    let engine = kylin_audio::Asr::new(None, None)?;
    let result = engine.recognize_v2(pcm, SAMPLE_RATE, 64)?;
    if result.segments.is_empty() {
        return Err("recognize_v2 returned no segment".into());
    }
    if result.language.is_empty() || result.duration_ms < 0 {
        return Err("recognize_v2 returned a bad language/duration".into());
    }
    if result.segments.len() > 64 {
        return Err("recognize_v2 returned more segments than the capacity".into());
    }
    for segment in &result.segments {
        if segment.text.len() > 256 || segment.start_ms < 0 || segment.end_ms < 0 {
            return Err("recognize_v2 returned a malformed segment".into());
        }
    }
    let payload: Vec<String> = result.segments.iter().map(|segment| format!(
        "{{\"text\":{},\"start_ms\":{},\"end_ms\":{},\"confidence\":{:.6}}}",
        jstr(&segment.text), segment.start_ms, segment.end_ms, segment.confidence
    )).collect();
    Ok(format!(
        "{{\"fullText\":{},\"language\":{},\"durationMs\":{},\"segments\":[{}],\"count\":{}}}",
        jstr(&result.full_text), jstr(&result.language), result.duration_ms,
        payload.join(","), result.segments.len()
    ))
}

fn case_func06(api: &Api, pcm: &[i16]) -> Result<String, String> {
    let create = unsafe { sym::<AsrStreamCreateFn>(api.lib, "kylin_audio_asr_stream_create")? };
    let destroy = unsafe { sym::<AsrStreamDestroyFn>(api.lib, "kylin_audio_asr_stream_destroy")? };
    let feed = unsafe { sym::<AsrStreamFeedFn>(api.lib, "kylin_audio_asr_stream_feed")? };
    let partial = unsafe { sym::<AsrStreamPartialFn>(api.lib, "kylin_audio_asr_stream_partial")? };
    let handle = unsafe { create(std::ptr::null(), std::ptr::null()) };
    if handle.is_null() {
        return Err("kylin_audio_asr_stream_create failed".into());
    }
    let mut text = c_char_buffer(4096);
    unsafe { feed(handle, pcm.as_ptr(), pcm.len() as c_int, SAMPLE_RATE,
                  text.as_mut_ptr(), text.len() as c_int) };
    let mut partial_buffer = c_char_buffer(4096);
    unsafe { partial(handle, partial_buffer.as_mut_ptr(), partial_buffer.len() as c_int) };
    let (first, first_count) = finalize_text(api, handle)?;
    unsafe { feed(handle, pcm.as_ptr(), pcm.len() as c_int, SAMPLE_RATE,
                  text.as_mut_ptr(), text.len() as c_int) };
    let (second, second_count) = finalize_text(api, handle)?;
    unsafe { destroy(handle) };
    if first.is_empty() || second.is_empty() || first != second
        || first_count == 0 || second_count == 0 {
        return Err("stream reuse produced different transcripts".into());
    }
    let partial_text = buffer_text(&partial_buffer);
    if !partial_text.is_empty()
        && !(first.starts_with(&partial_text) || partial_text.starts_with(&first))
    {
        return Err("partial is neither a prefix nor a refinement of the final transcript".into());
    }
    Ok(format!("{{\"partial\":{},\"final\":{},\"segments\":{},\"reused\":true}}",
               jstr(&partial_text), jstr(&first), first_count))
}

fn finalize_text(api: &Api, handle: *mut c_void) -> Result<(String, usize), String> {
    let finalize = unsafe { sym::<AsrStreamFinalizeFn>(api.lib, "kylin_audio_asr_stream_finalize")? };
    let mut language = c_char_buffer(64);
    let mut duration = 0i64;
    let mut segments = zero_segments(64);
    let count = unsafe { finalize(handle, language.as_mut_ptr(), language.len() as c_int,
                                  &mut duration, segments.as_mut_ptr(), 64) };
    if count < 0 || count as usize > 64 {
        return Err(format!("asr_stream_finalize({})", count));
    }
    let text = segments.iter().take(count as usize)
        .map(|segment| buffer_text(&segment.text))
        .collect::<Vec<_>>().join(" ");
    Ok((text, count as usize))
}

fn case_func07(api: &Api) -> Result<String, String> {
    let probe = unsafe { sym::<BackendProbeFn>(api.lib, "kylin_audio_asr_probe")? };
    let local = unsafe { probe(1) };
    let unknown = unsafe { probe(99) };
    if !(0..=1).contains(&local) || unknown != -2 {
        return Err("unexpected backend probes".into());
    }
    Ok(format!("{{\"local\":{},\"unknown\":{}}}", local, unknown))
}

fn tts_wav(api: &Api) -> Result<Vec<u8>, String> {
    let create = unsafe { sym::<TtsCreateFn>(api.lib, "kylin_audio_tts_create")? };
    let synthesize = unsafe { sym::<TtsSynthesizeFn>(api.lib, "kylin_audio_tts_synthesize")? };
    let destroy = unsafe { sym::<DestroyFn>(api.lib, "kylin_audio_destroy")? };
    let free = unsafe { sym::<ResultFreeFn>(api.lib, "kylin_audio_result_free")? };
    let config = cstring("{\"engine\":\"tone\"}");
    let handle = unsafe { create(config.as_ptr()) };
    if handle.is_null() {
        return Err("kylin_audio_tts_create failed".into());
    }
    let text = cstring("hello");
    let mut output = ResultBuf::zeroed();
    let rc = unsafe { synthesize(handle, text.as_ptr(), &mut output) };
    if rc != 0 || output.data.is_null() || output.bytes == 0 {
        unsafe { destroy(handle) };
        return Err(format!("kylin_audio_tts_synthesize({})", rc));
    }
    let wav = unsafe { std::slice::from_raw_parts(output.data, output.bytes) }.to_vec();
    unsafe { free(&mut output) };
    unsafe { destroy(handle) };
    Ok(wav)
}

fn case_func08(api: &Api) -> Result<String, String> {
    let wav = tts_wav(api)?;
    if wav.len() < 4 || &wav[..4] != b"RIFF" {
        return Err("TTS did not return a WAV payload".into());
    }
    Ok(format!(
        "{{\"bytes\":{},\"sha256\":{},\"head\":\"RIFF\",\"sample_rate\":16000,\"channels\":1,\"encoding\":1}}",
        wav.len(), jstr(&sha256(&wav))
    ))
}

fn case_func09(api: &Api, pcm: &[i16]) -> Result<String, String> {
    let vad = api.create("vad", None)?;
    let vad_result = api.process(vad, pcm, SAMPLE_RATE)?;
    let meta = if vad_result.meta_json.is_null() { String::new() }
               else { unsafe { CStr::from_ptr(vad_result.meta_json) }.to_string_lossy().into_owned() };
    free_result(api, vad_result);
    api.destroy(vad);
    let asr = api.create("asr", Some("{\"language\":\"zh\"}"))?;
    let asr_result = api.process(asr, pcm, SAMPLE_RATE)?;
    let text = if asr_result.text.is_null() { String::new() }
               else { unsafe { CStr::from_ptr(asr_result.text) }.to_string_lossy().into_owned() };
    free_result(api, asr_result);
    api.destroy(asr);
    let tts = api.create("tts", Some("{\"engine\":\"tone\"}"))?;
    let process_text = unsafe { sym::<ProcessTextFn>(api.lib, "kylin_audio_process_text")? };
    let hello = cstring("hello");
    let mut tts_result = ResultBuf::zeroed();
    let rc = unsafe { process_text(tts, hello.as_ptr(), &mut tts_result) };
    let tts_bytes = if tts_result.data.is_null() { 0 } else { tts_result.bytes };
    free_result(api, tts_result);
    api.destroy(tts);
    if meta.is_empty() || text.is_empty() || rc != 0 || tts_bytes == 0 {
        return Err("unified dispatch returned incomplete results".into());
    }
    Ok(format!("{{\"vad\":0,\"asr\":0,\"tts\":0,\"asr_text\":{}}}", jstr(&text)))
}

fn free_result(api: &Api, mut result: ResultBuf) {
    if let Ok(free) = unsafe { sym::<ResultFreeFn>(api.lib, "kylin_audio_result_free") } {
        unsafe { free(&mut result) };
    }
}

fn case_func10(api: &Api, pcm: &[i16]) -> Result<String, String> {
    let create = unsafe { sym::<StreamCreateFn>(api.lib, "kylin_audio_stream_create")? };
    let destroy = unsafe { sym::<StreamDestroyFn>(api.lib, "kylin_audio_stream_destroy")? };
    let feed_text = unsafe { sym::<StreamFeedTextFn>(api.lib, "kylin_audio_stream_feed_text")? };
    let feed = unsafe { sym::<StreamFeedFn>(api.lib, "kylin_audio_stream_feed")? };
    let finalize = unsafe { sym::<StreamFinalizeFn>(api.lib, "kylin_audio_stream_finalize")? };

    let tts = unsafe { create(cstring("tts").as_ptr(), cstring("{\"engine\":\"tone\"}").as_ptr()) };
    if tts.is_null() {
        return Err("unified tts stream create failed".into());
    }
    let hello = cstring("hello");
    let mut feed_result = ResultBuf::zeroed();
    let mut final_result = ResultBuf::zeroed();
    let feed_rc = unsafe { feed_text(tts, hello.as_ptr(), &mut feed_result) };
    let final_rc = unsafe { finalize(tts, &mut final_result) };
    let feed_bytes = if feed_result.data.is_null() { 0 } else { feed_result.bytes };
    let final_bytes = if final_result.data.is_null() { 0 } else { final_result.bytes };
    free_result(api, feed_result);
    free_result(api, final_result);
    unsafe { destroy(tts) };

    let config = cstring("{\"language\":\"zh\"}");
    let asr = unsafe { create(cstring("asr").as_ptr(), config.as_ptr()) };
    if asr.is_null() {
        return Err("unified asr stream create failed".into());
    }
    let mut asr_feed = ResultBuf::zeroed();
    let mut asr_final = ResultBuf::zeroed();
    let input = Buffer {
        data: pcm.as_ptr() as *const u8,
        bytes: std::mem::size_of_val(pcm),
        sample_rate: SAMPLE_RATE as u32,
        channels: 1,
        encoding: 0,
    };
    unsafe { feed(asr, &input, &mut asr_feed) };
    unsafe { finalize(asr, &mut asr_final) };
    let asr_feed_text = if asr_feed.text.is_null() { String::new() }
                        else { unsafe { CStr::from_ptr(asr_feed.text) }.to_string_lossy().into_owned() };
    let asr_final_text = if asr_final.text.is_null() { String::new() }
                         else { unsafe { CStr::from_ptr(asr_final.text) }.to_string_lossy().into_owned() };
    free_result(api, asr_feed);
    free_result(api, asr_final);
    unsafe { destroy(asr) };

    if feed_rc != 0 || final_rc < 0 || feed_bytes == 0
        || asr_feed_text.is_empty() || asr_final_text.is_empty() {
        return Err("unified stream returned no payload".into());
    }
    Ok(format!(
        "{{\"tts_feed_bytes\":{},\"tts_final_bytes\":{},\"asr_feed_text\":{},\"asr_final_text\":{}}}",
        feed_bytes, final_bytes, jstr(&asr_feed_text), jstr(&asr_final_text)
    ))
}

fn case_func11(api: &Api) -> Result<String, String> {
    let wav = tts_wav(api)?;
    let samples: Vec<i16> = wav[44..].chunks_exact(2)
        .map(|pair| i16::from_le_bytes([pair[0], pair[1]]))
        .collect();
    let create = unsafe { sym::<VadCreateFn>(api.lib, "kylin_audio_vad_create")? };
    let destroy = unsafe { sym::<VadDestroyFn>(api.lib, "kylin_audio_vad_destroy")? };
    let detect = unsafe { sym::<VadDetectFn>(api.lib, "kylin_audio_vad_detect")? };
    let handle = unsafe { create(std::ptr::null(), std::ptr::null()) };
    if handle.is_null() {
        return Err("kylin_audio_vad_create failed".into());
    }
    let mut starts = vec![0i64; 256];
    let mut ends = vec![0i64; 256];
    let count = unsafe { detect(handle, samples.as_ptr(), samples.len() as c_int, SAMPLE_RATE,
                                starts.as_mut_ptr(), ends.as_mut_ptr(), 256) };
    unsafe { destroy(handle) };
    if count <= 0 {
        return Err("TTS output produced no VAD segment".into());
    }
    Ok(format!("{{\"wav_parsed\":true,\"sample_rate\":16000,\"segments\":{}}}", count))
}

fn case_err01(api: &Api) -> Result<String, String> {
    let create = unsafe { sym::<CreateFn>(api.lib, "kylin_audio_create")? };
    let bogus = cstring("bogus");
    let handle = unsafe { create(bogus.as_ptr(), std::ptr::null()) };
    if !handle.is_null() {
        api.destroy(handle);
        return Err("invalid capability created a handle".into());
    }
    let error = api.last_error();
    if error.is_empty() {
        return Err("expected a surfaced last_error".into());
    }
    Ok(format!("{{\"handle\":false,\"error\":{}}}", jstr(&error)))
}

fn case_err02(api: &Api, pcm: &[i16]) -> Result<String, String> {
    let process = unsafe { sym::<ProcessFn>(api.lib, "kylin_audio_process")? };
    let tts = api.create("tts", Some("{\"engine\":\"tone\"}"))?;
    let mut output = ResultBuf::zeroed();
    let null_rc = unsafe { process(tts, std::ptr::null(), &mut output) };
    api.destroy(tts);

    let asr = asr_handle(api)?;
    let v2 = unsafe { sym::<AsrV2Fn>(api.lib, "kylin_audio_asr_recognize_v2")? };
    let mut language = c_char_buffer(64);
    let mut duration = 0i64;
    let mut segments = zero_segments(4);
    let bad_capacity = unsafe { v2(asr, pcm.as_ptr(), pcm.len() as c_int, SAMPLE_RATE,
                                   language.as_mut_ptr(), language.len() as c_int,
                                   &mut duration, segments.as_mut_ptr(), -1) };
    let usable = unsafe { v2(asr, pcm.as_ptr(), pcm.len() as c_int, SAMPLE_RATE,
                             language.as_mut_ptr(), language.len() as c_int,
                             &mut duration, segments.as_mut_ptr(), 4) };
    destroy_asr(api, asr);
    if null_rc != -2 || bad_capacity != -2 || usable < 0 {
        return Err("unexpected invalid-arg codes".into());
    }
    Ok(format!("{{\"process_null\":{},\"v2_bad_capacity\":{},\"usable\":true}}",
               null_rc, bad_capacity))
}

fn case_err03(api: &Api) -> Result<String, String> {
    api.destroy(std::ptr::null_mut());
    let mut result = ResultBuf::zeroed();
    free_result(api, result);
    result = ResultBuf::zeroed();
    let _ = result;
    Ok("{\"destroy_null\":\"ok\",\"result_free_zeroed\":\"ok\"}".into())
}

fn case_life01(api: &Api, pcm: &[i16]) -> Result<String, String> {
    for _ in 0..100 {
        let vad = api.create("vad", None)?;
        free_result(api, api.process(vad, pcm, SAMPLE_RATE)?);
        api.destroy(vad);
        let asr = api.create("asr", Some("{\"language\":\"zh\"}"))?;
        free_result(api, api.process(asr, pcm, SAMPLE_RATE)?);
        api.destroy(asr);
        let tts = api.create("tts", Some("{\"engine\":\"tone\"}"))?;
        let process_text = unsafe { sym::<ProcessTextFn>(api.lib, "kylin_audio_process_text")? };
        let hello = cstring("hello");
        let mut output = ResultBuf::zeroed();
        unsafe { process_text(tts, hello.as_ptr(), &mut output) };
        free_result(api, output);
        api.destroy(tts);
    }
    if !api.last_error().is_empty() {
        return Err("last_error pending after clean lifecycle".into());
    }
    Ok("{\"iterations\":100,\"capabilities\":[\"vad\",\"asr\",\"tts\"]}".into())
}

fn emit(case: &str, status: &str, detail: &str) {
    println!("{{\"case\":{},\"status\":{},\"detail\":{}}}", jstr(case), jstr(status), detail);
}

fn main() {
    let (library, path) = match resolve_library() {
        Ok(value) => value,
        Err(error) => {
            eprintln!("sampleLinuxRustTest: {}", error);
            std::process::exit(1);
        }
    };
    let api = Api { lib: &library, path };
    let pcm = fixture();
    let mut failed = 0;
    let skipped = 0;
    for case in CASES {
        let outcome = match case {
            "ABI-01" => case_abi01(&api),
            "ABI-02" => case_abi02(&api),
            "ABI-03" => case_abi03(&api),
            "ABI-04" => case_abi04(&api),
            "ABI-05" => case_abi05(&api),
            "FUNC-01" => case_func01(&api, &pcm),
            "FUNC-02" => case_func02(&api, &pcm),
            "FUNC-03" => case_func03(&api, &pcm),
            "FUNC-04" => case_func04(&api, &pcm),
            "FUNC-05" => case_func05(&api, &pcm),
            "FUNC-06" => case_func06(&api, &pcm),
            "FUNC-07" => case_func07(&api),
            "FUNC-08" => case_func08(&api),
            "FUNC-09" => case_func09(&api, &pcm),
            "FUNC-10" => case_func10(&api, &pcm),
            "FUNC-11" => case_func11(&api),
            "ERR-01" => case_err01(&api),
            "ERR-02" => case_err02(&api, &pcm),
            "ERR-03" => case_err03(&api),
            "LIFE-01" => case_life01(&api, &pcm),
            _ => Err("unimplemented case".into()),
        };
        match outcome {
            Ok(detail) => emit(case, "pass", &detail),
            Err(error) => {
                failed += 1;
                emit(case, "fail", &format!("{{\"error\":{}}}", jstr(&error)));
            }
        }
    }
    println!("{{\"ok\":{},\"cases\":{},\"failed\":{},\"skipped\":{}}}",
             failed == 0, CASES.len(), failed, skipped);
    let _ = skipped;
    std::process::exit(if failed == 0 { 0 } else { 1 });
}
