//! Stable C ABI for KylinAudio.
//!
//! Symbols: `kylin_audio_vad_*` (VAD) and `kylin_audio_*` (ASR + combined pipeline).
//! No Rust type crosses the boundary; all handles are opaque `Box`es and all
//! strings use caller-provided buffers. Breaking any symbol requires an api.md
//! update + version bump (see `binary-distribution.md`).

use std::cell::RefCell;
#[cfg(feature = "asr")]
use std::ffi::c_float;
use std::ffi::{c_char, c_int, CStr, CString};
use std::ptr;
use std::sync::OnceLock;

#[cfg(feature = "asr")]
use crate::asr::{
    backend_status, AsrConfig, AsrEngine, AsrModel, BackendKind, DemoAsrModel, StreamConfig,
    Utterance, WhisperCppModel, WhisperStream,
};
#[cfg(feature = "tts")]
use crate::audio::parse_wav;
#[cfg(any(feature = "vad", feature = "asr"))]
use crate::audio::AudioFrame;
use crate::audio::{capabilities_json_cached, registry, AudioBuffer, AudioEncoding, AudioResult};
#[cfg(feature = "agc")]
use crate::process::agc::Agc;
#[cfg(feature = "convert")]
use crate::process::convert::Convert;
#[cfg(feature = "denoise")]
use crate::process::denoise::Denoise;
#[cfg(feature = "level")]
use crate::process::level::Level;
#[cfg(feature = "probe")]
use crate::process::probe::Probe;
#[cfg(feature = "resample")]
use crate::process::resample::Resample;
#[cfg(feature = "trim")]
use crate::process::trim::Trim;
#[cfg(feature = "tts")]
use crate::tts::{Tts, TtsConfig, TtsStream};
#[cfg(feature = "vad")]
use crate::vad::{Vad, VadConfig, VadStream};

// Per-thread buffer holding the most recent error detail (KylinAudio detailed
// error interface, kylin-sdk-architecture.md §2.2). Wrappers read it via
// `kylin_audio_last_error` after a function returns an error code, then it is cleared.
thread_local! {
    static LAST_ERROR: RefCell<Option<String>> = RefCell::new(None);
}

fn set_last_error(msg: String) {
    LAST_ERROR.with(|e| *e.borrow_mut() = Some(msg));
}

/// Opaque VAD engine handle.
#[cfg(feature = "vad")]
#[repr(C)]
pub struct KylinVadHandle {
    vad: Vad,
}

/// Opaque ASR engine handle. Holds either the deterministic `DemoAsrModel`
/// (no `model_path`) or a real `WhisperCppModel` backend.
#[cfg(feature = "asr")]
#[repr(C)]
pub struct KylinAudioAsrHandle {
    engine: AsrEngine<Box<dyn AsrModel>>,
}

/// A single recognized segment (KylinAudio `AsrSegment`), returned by
/// `kylin_audio_asr_recognize_v2`. Caller-provided fixed-size text buffer.
#[cfg(feature = "asr")]
#[repr(C)]
#[derive(Clone, Copy)]
pub struct KylinSegment {
    pub text: [c_char; KYLIN_SEGMENT_TEXT_CAP],
    pub start_ms: i64,
    pub end_ms: i64,
    pub confidence: c_float,
}

#[cfg(feature = "asr")]
pub const KYLIN_SEGMENT_TEXT_CAP: usize = 256;

fn opt_str(p: *const c_char) -> Option<String> {
    if p.is_null() {
        return None;
    }
    unsafe { CStr::from_ptr(p).to_str().ok().map(|s| s.to_string()) }
}

/// Minimal JSON parse for `"energy_threshold": <float>` (demo config only).
#[cfg(feature = "vad")]
fn parse_energy(cfg: Option<&str>) -> f32 {
    const KEY: &str = "\"energy_threshold\"";
    if let Some(c) = cfg {
        if let Some(pos) = c.find(KEY) {
            let rest = &c[pos + KEY.len()..];
            if let Some(colon) = rest.find(':') {
                let val = &rest[colon + 1..];
                let end = val
                    .find(|ch: char| !ch.is_ascii_digit() && ch != '.')
                    .unwrap_or(val.len());
                if let Ok(f) = val[..end].parse::<f32>() {
                    return f.clamp(0.0, 1.0);
                }
            }
        }
    }
    0.02
}

/// Write `s` into `out` (capacity `cap`) with a NUL terminator. Returns 0 on
/// success, -2 if `out` is null/zero-capacity, -1 if truncated.
unsafe fn write_cstr(out: *mut c_char, cap: c_int, s: &str) -> c_int {
    if out.is_null() || cap <= 0 {
        return -2;
    }
    let cap = cap as usize;
    let bytes = s.as_bytes();
    let n = bytes.len().min(cap - 1);
    ptr::copy_nonoverlapping(bytes.as_ptr(), out as *mut u8, n);
    *out.add(n) = 0;
    if n < bytes.len() {
        -1
    } else {
        0
    }
}

// ----------------------------- VAD ---------------------------------------

#[cfg(feature = "vad")]
#[no_mangle]
pub extern "C" fn kylin_audio_vad_create(
    model_path: *const c_char,
    config_json: *const c_char,
) -> *mut KylinVadHandle {
    let _ = opt_str(model_path); // demo detector ignores model weights
    let thr = parse_energy(opt_str(config_json).as_deref());
    let vad = Vad::new(VadConfig {
        energy_threshold: thr,
        ..Default::default()
    });
    Box::into_raw(Box::new(KylinVadHandle { vad }))
}

#[cfg(feature = "vad")]
#[no_mangle]
pub extern "C" fn kylin_audio_vad_destroy(h: *mut KylinVadHandle) {
    if !h.is_null() {
        unsafe { drop(Box::from_raw(h)) };
    }
}

#[cfg(feature = "vad")]
#[no_mangle]
pub extern "C" fn kylin_audio_vad_detect(
    h: *mut KylinVadHandle,
    pcm: *const i16,
    num_samples: c_int,
    sample_rate: c_int,
    out_starts: *mut i64,
    out_ends: *mut i64,
    max_segments: c_int,
) -> c_int {
    if h.is_null() || pcm.is_null() || num_samples < 0 || sample_rate <= 0 || max_segments < 0 {
        return -2;
    }
    let vad = unsafe { &(*h).vad };
    let slice = unsafe { std::slice::from_raw_parts(pcm, num_samples as usize) };
    let frame = AudioFrame::from_i16(slice, sample_rate as u32);
    let segs = vad.detect(&frame);
    let max = max_segments as usize;
    let n = segs.len().min(max);
    if !out_starts.is_null() && !out_ends.is_null() {
        for (i, s) in segs.iter().take(n).enumerate() {
            unsafe {
                *out_starts.add(i) = s.start_sample as i64;
                *out_ends.add(i) = s.end_sample as i64;
            }
        }
    }
    segs.len() as c_int
}

/// Opaque online-VAD handle (frame-level speech start/end events).
#[cfg(feature = "vad")]
#[repr(C)]
pub struct KylinVadStreamHandle {
    vad: VadStream,
}

#[cfg(feature = "vad")]
#[no_mangle]
pub extern "C" fn kylin_audio_vad_stream_create(
    config_json: *const c_char,
) -> *mut KylinVadStreamHandle {
    let thr = parse_energy(opt_str(config_json).as_deref());
    let vad = VadStream::new(VadConfig {
        energy_threshold: thr,
        ..Default::default()
    });
    Box::into_raw(Box::new(KylinVadStreamHandle { vad }))
}

#[cfg(feature = "vad")]
#[no_mangle]
pub extern "C" fn kylin_audio_vad_stream_destroy(h: *mut KylinVadStreamHandle) {
    if !h.is_null() {
        unsafe { drop(Box::from_raw(h)) };
    }
}

/// Feed a PCM chunk to the online VAD. Emits speech start/end events as
/// `(start_sample, end_sample)` pairs; an in-progress segment is reported with
/// `end_sample == -1`. Returns the number of events written (capped by
/// `max_events`), or -2 on invalid arguments.
#[cfg(feature = "vad")]
#[no_mangle]
pub extern "C" fn kylin_audio_vad_stream_feed(
    h: *mut KylinVadStreamHandle,
    pcm: *const i16,
    num_samples: c_int,
    sample_rate: c_int,
    out_starts: *mut i64,
    out_ends: *mut i64,
    max_events: c_int,
) -> c_int {
    if h.is_null() || pcm.is_null() || num_samples < 0 || sample_rate <= 0 || max_events < 0 {
        return -2;
    }
    let vad = unsafe { &mut (*h).vad };
    let slice = unsafe { std::slice::from_raw_parts(pcm, num_samples as usize) };
    let events = vad.feed(slice, sample_rate as u32);
    let max = max_events as usize;
    let n = events.len().min(max);
    if !out_starts.is_null() && !out_ends.is_null() {
        for (i, e) in events.iter().take(n).enumerate() {
            unsafe {
                *out_starts.add(i) = e.start_sample;
                *out_ends.add(i) = e.end_sample;
            }
        }
    }
    n as c_int
}

/// Minimal JSON extraction helpers for the optional ASR config fields.
#[cfg(feature = "asr")]
fn json_str_field(cfg: &str, key: &str) -> Option<String> {
    let needle = format!("\"{}\"", key);
    let pos = cfg.find(&needle)?;
    let rest = &cfg[pos + needle.len()..];
    let colon = rest.find(':')?;
    let trimmed = rest[colon + 1..].trim_start();
    if trimmed.starts_with('"') {
        let inner = &trimmed[1..];
        let end = inner.find('"')?;
        let raw = &inner[..end];
        if raw.is_empty() {
            None
        } else {
            Some(raw.to_string())
        }
    } else {
        None
    }
}

#[cfg(feature = "asr")]
use crate::json::{f32_field as json_f32_field, u32_field as json_u32_field};

/// Parse `"preferred": ["local", "cloud"]` into an ordered `BackendKind` chain.
/// Unknown names are skipped; an absent/empty array yields `None`.
#[cfg(feature = "asr")]
fn json_preferred_field(cfg: &str) -> Option<Vec<BackendKind>> {
    let needle = "\"preferred\"";
    let pos = cfg.find(needle)?;
    let rest = &cfg[pos + needle.len()..];
    let lb = rest.find('[')?;
    let rb = rest[lb + 1..].find(']')? + lb + 1;
    let arr = &rest[lb + 1..rb];
    let mut out = Vec::new();
    for name in arr.split(',') {
        match name.trim().trim_matches('"') {
            "system" => out.push(BackendKind::System),
            "local" => out.push(BackendKind::Local),
            "cloud" => out.push(BackendKind::Cloud),
            _ => {}
        }
    }
    if out.is_empty() {
        None
    } else {
        Some(out)
    }
}

// ----------------------------- ASR ---------------------------------------

#[cfg(feature = "asr")]
#[no_mangle]
pub extern "C" fn kylin_audio_asr_create(
    model_path: *const c_char,
    config_json: *const c_char,
) -> *mut KylinAudioAsrHandle {
    let cfg = opt_str(config_json);
    let language = cfg.as_deref().and_then(|c| json_str_field(c, "language"));
    let n_threads = cfg
        .as_deref()
        .and_then(|c| json_u32_field(c, "n_threads"))
        .unwrap_or(4);
    let min_confidence = cfg
        .as_deref()
        .and_then(|c| json_f32_field(c, "min_confidence"))
        .unwrap_or(0.0)
        .clamp(0.0, 1.0);
    let preferred = cfg.as_deref().and_then(json_preferred_field);

    let model: Box<dyn AsrModel> = match opt_str(model_path) {
        Some(path) if !path.is_empty() => {
            match WhisperCppModel::new(&path, language.as_deref(), n_threads) {
                Ok(m) => Box::new(m),
                Err(e) => {
                    let msg = format!(
                        "kylin_audio_asr_create: failed to load whisper model '{}': {}",
                        path, e
                    );
                    eprintln!("{}", msg);
                    set_last_error(msg);
                    return ptr::null_mut();
                }
            }
        }
        _ => Box::new(DemoAsrModel),
    };
    let mut config = AsrConfig {
        language: language.clone(),
        min_confidence,
        ..AsrConfig::default()
    };
    if let Some(p) = preferred {
        config.preferred = p;
    }
    let engine = AsrEngine::new(config, model);
    Box::into_raw(Box::new(KylinAudioAsrHandle { engine }))
}

#[cfg(feature = "asr")]
#[no_mangle]
pub extern "C" fn kylin_audio_asr_destroy(h: *mut KylinAudioAsrHandle) {
    if !h.is_null() {
        unsafe { drop(Box::from_raw(h)) };
    }
}

#[cfg(feature = "asr")]
#[no_mangle]
pub extern "C" fn kylin_audio_asr_recognize(
    h: *mut KylinAudioAsrHandle,
    pcm: *const i16,
    num_samples: c_int,
    sample_rate: c_int,
    out_text: *mut c_char,
    text_capacity: c_int,
    out_conf: *mut c_float,
) -> c_int {
    if h.is_null() || pcm.is_null() || num_samples < 0 || sample_rate <= 0 {
        return -2;
    }
    let engine = unsafe { &(*h).engine };
    let slice = unsafe { std::slice::from_raw_parts(pcm, num_samples as usize) };
    let frame = AudioFrame::from_i16(slice, sample_rate as u32);
    let seg = crate::vad::Segment {
        start_sample: 0,
        end_sample: slice.len(),
    };
    let utt = engine.recognize_segment(&frame, &seg);
    let code = unsafe { write_cstr(out_text, text_capacity, &utt.text) };
    if code != 0 {
        return code;
    }
    if !out_conf.is_null() {
        unsafe { *out_conf = utt.confidence };
    }
    0
}

#[cfg(feature = "asr")]
#[no_mangle]
pub extern "C" fn kylin_audio_asr_recognize_stream(
    h: *mut KylinAudioAsrHandle,
    pcm: *const i16,
    num_samples: c_int,
    sample_rate: c_int,
    out_text: *mut c_char,
    text_capacity: c_int,
    timestamps_ms: *mut i64,
    max_segments: c_int,
    out_conf: *mut c_float,
) -> c_int {
    if h.is_null() || pcm.is_null() || num_samples < 0 || sample_rate <= 0 {
        return -2;
    }
    let engine = unsafe { &(*h).engine };
    let slice = unsafe { std::slice::from_raw_parts(pcm, num_samples as usize) };
    let frame = AudioFrame::from_i16(slice, sample_rate as u32);
    let segs = engine.vad().detect(&frame);
    let utts: Vec<Utterance> = engine.recognize(&frame, &segs);
    let mut text = String::new();
    let mut conf_sum = 0.0f32;
    let max = max_segments as usize;
    for (i, u) in utts.iter().enumerate() {
        if i > 0 {
            text.push(' ');
        }
        text.push_str(&u.text);
        conf_sum += u.confidence;
        if !timestamps_ms.is_null() && i < max {
            unsafe { *timestamps_ms.add(i) = u.start_ms as i64 };
        }
    }
    let code = unsafe { write_cstr(out_text, text_capacity, &text) };
    if code != 0 {
        return code;
    }
    if !out_conf.is_null() {
        unsafe {
            *out_conf = if utts.is_empty() {
                0.0
            } else {
                conf_sum / utts.len() as f32
            };
        }
    }
    0
}

/// Backend availability (KylinAudio `availability()`), per `BackendKind`.
/// `backend` is a `KYLIN_BACKEND_*` value; returns `BackendStatus` as `int`,
/// or -2 for an invalid kind.
#[cfg(feature = "asr")]
#[no_mangle]
pub extern "C" fn kylin_audio_asr_probe(backend: c_int) -> c_int {
    match BackendKind::from_i32(backend) {
        Some(kind) => backend_status(kind) as c_int,
        None => -2,
    }
}

/// V2 recognize (KylinAudio `AsrResult` contract): VAD -> recognize each segment,
/// returning `language`, total `duration_ms`, and a caller-provided
/// `KylinSegment` array. Segments below `config.min_confidence` are filtered.
/// Returns the number of segments written (>= 0), -1 if the language was
/// truncated, -2 on invalid arguments.
#[cfg(feature = "asr")]
#[no_mangle]
pub extern "C" fn kylin_audio_asr_recognize_v2(
    h: *mut KylinAudioAsrHandle,
    pcm: *const i16,
    num_samples: c_int,
    sample_rate: c_int,
    out_language: *mut c_char,
    language_capacity: c_int,
    out_duration_ms: *mut i64,
    segments: *mut KylinSegment,
    max_segments: c_int,
) -> c_int {
    if h.is_null() || pcm.is_null() || num_samples < 0 || sample_rate <= 0 || max_segments < 0 {
        return -2;
    }
    let engine = unsafe { &(*h).engine };
    let slice = unsafe { std::slice::from_raw_parts(pcm, num_samples as usize) };
    let frame = AudioFrame::from_i16(slice, sample_rate as u32);
    let segs = engine.vad().detect(&frame);
    let utts: Vec<Utterance> = engine.recognize(&frame, &segs);

    // Write `language` first so a truncation error aborts before any output
    // buffer is mutated (clean error contract).
    if !out_language.is_null() {
        let code = unsafe { write_cstr(out_language, language_capacity, engine.language()) };
        if code != 0 {
            return code;
        }
    }
    let duration_ms = slice.len() as u64 * 1000 / frame.sample_rate as u64;
    if !out_duration_ms.is_null() {
        unsafe { *out_duration_ms = duration_ms as i64 };
    }

    let max = max_segments as usize;
    let n = utts.len().min(max);
    if !segments.is_null() {
        for (i, u) in utts.iter().take(n).enumerate() {
            let seg = unsafe { &mut *segments.add(i) };
            // Truncate at a UTF-8 char boundary so `text` stays valid UTF-8.
            let mut nbytes = u.text.len().min(KYLIN_SEGMENT_TEXT_CAP - 1);
            while nbytes > 0 && !u.text.is_char_boundary(nbytes) {
                nbytes -= 1;
            }
            unsafe {
                ptr::copy_nonoverlapping(u.text.as_ptr(), seg.text.as_mut_ptr() as *mut u8, nbytes);
                *seg.text.as_mut_ptr().add(nbytes) = 0;
            }
            seg.start_ms = u.start_ms as i64;
            seg.end_ms = u.end_ms as i64;
            seg.confidence = u.confidence;
        }
    }
    n as c_int
}

// ----------------------------- Streaming ASR ------------------------------

/// Opaque incremental recognizer handle (P4: true streaming).
#[cfg(feature = "asr")]
#[repr(C)]
pub struct KylinAudioAsrStreamHandle {
    stream: WhisperStream,
}

#[cfg(feature = "asr")]
fn stream_config(cfg: Option<&str>) -> StreamConfig {
    let language = cfg.and_then(|c| json_str_field(c, "language"));
    let n_threads = cfg
        .and_then(|c| json_u32_field(c, "n_threads"))
        .unwrap_or(4);
    let hop_ms = cfg.and_then(|c| json_u32_field(c, "hop_ms")).unwrap_or(480);
    StreamConfig {
        language,
        n_threads,
        hop_ms,
    }
}

/// Create an incremental recognizer. `model_path` NULL/empty selects the
/// deterministic Demo stream (no weights); otherwise loads a whisper.cpp ggml
/// model. `config_json` supports {"language","n_threads","hop_ms"}.
#[cfg(feature = "asr")]
#[no_mangle]
pub extern "C" fn kylin_audio_asr_stream_create(
    model_path: *const c_char,
    config_json: *const c_char,
) -> *mut KylinAudioAsrStreamHandle {
    let path = opt_str(model_path).unwrap_or_default();
    let config = stream_config(opt_str(config_json).as_deref());
    match WhisperStream::new(&path, config) {
        Ok(stream) => Box::into_raw(Box::new(KylinAudioAsrStreamHandle { stream })),
        Err(e) => {
            let msg = format!(
                "kylin_audio_asr_stream_create: failed to load whisper model '{}': {}",
                path, e
            );
            eprintln!("{}", msg);
            set_last_error(msg);
            ptr::null_mut()
        }
    }
}

#[cfg(feature = "asr")]
#[no_mangle]
pub extern "C" fn kylin_audio_asr_stream_destroy(h: *mut KylinAudioAsrStreamHandle) {
    if !h.is_null() {
        unsafe { drop(Box::from_raw(h)) };
    }
}

/// Feed a PCM chunk. Writes the current partial transcript into `out_text`
/// (refreshed when `hop_ms` of new audio has accumulated). Returns 0 on
/// success, -2 on invalid arguments.
#[cfg(feature = "asr")]
#[no_mangle]
pub extern "C" fn kylin_audio_asr_stream_feed(
    h: *mut KylinAudioAsrStreamHandle,
    pcm: *const i16,
    num_samples: c_int,
    sample_rate: c_int,
    out_text: *mut c_char,
    text_capacity: c_int,
) -> c_int {
    if h.is_null() || pcm.is_null() || num_samples < 0 || sample_rate <= 0 {
        return -2;
    }
    let stream = unsafe { &mut (*h).stream };
    let slice = unsafe { std::slice::from_raw_parts(pcm, num_samples as usize) };
    let (text, _conf) = stream.feed(slice, sample_rate as u32);
    unsafe { write_cstr(out_text, text_capacity, &text) }
}

/// Force a partial refresh without feeding audio. Writes the current partial
/// transcript into `out_text`. Returns 0 on success, -2 on invalid arguments.
#[cfg(feature = "asr")]
#[no_mangle]
pub extern "C" fn kylin_audio_asr_stream_partial(
    h: *mut KylinAudioAsrStreamHandle,
    out_text: *mut c_char,
    text_capacity: c_int,
) -> c_int {
    if h.is_null() {
        return -2;
    }
    let stream = unsafe { &mut (*h).stream };
    let (text, _conf) = stream.partial();
    unsafe { write_cstr(out_text, text_capacity, &text) }
}

/// Finalize the stream: returns the final segments (KylinAudio `AsrSegment`
/// shape) and resets the stream for reuse. Same contract as
/// `kylin_audio_asr_recognize_v2`: returns the number of segments written (>= 0),
/// -1 if the language was truncated, -2 on invalid arguments.
#[cfg(feature = "asr")]
#[no_mangle]
pub extern "C" fn kylin_audio_asr_stream_finalize(
    h: *mut KylinAudioAsrStreamHandle,
    out_language: *mut c_char,
    language_capacity: c_int,
    out_duration_ms: *mut i64,
    segments: *mut KylinSegment,
    max_segments: c_int,
) -> c_int {
    if h.is_null() || max_segments < 0 {
        return -2;
    }
    let stream = unsafe { &mut (*h).stream };
    let result = stream.finalize();

    if !out_language.is_null() {
        let code = unsafe { write_cstr(out_language, language_capacity, &result.language) };
        if code != 0 {
            return code;
        }
    }
    if !out_duration_ms.is_null() {
        unsafe { *out_duration_ms = result.duration_ms as i64 };
    }

    let max = max_segments as usize;
    let n = result.segments.len().min(max);
    if !segments.is_null() {
        for (i, seg) in result.segments.iter().take(n).enumerate() {
            let out = unsafe { &mut *segments.add(i) };
            let mut nbytes = seg.text.len().min(KYLIN_SEGMENT_TEXT_CAP - 1);
            while nbytes > 0 && !seg.text.is_char_boundary(nbytes) {
                nbytes -= 1;
            }
            unsafe {
                ptr::copy_nonoverlapping(
                    seg.text.as_ptr(),
                    out.text.as_mut_ptr() as *mut u8,
                    nbytes,
                );
                *out.text.as_mut_ptr().add(nbytes) = 0;
            }
            out.start_ms = seg.start_ms as i64;
            out.end_ms = seg.end_ms as i64;
            out.confidence = seg.confidence;
        }
    }
    n as c_int
}

/// Retrieve the last error message (KylinAudio detailed-error interface, §2.2).
///
/// Writes the most recent error into `out` (capacity `cap`) and clears it.
/// Returns 0 on success (message present), -1 if truncated, -2 if `out` is
/// null/zero-capacity, or 1 if there was no pending error (writes an empty
/// string). Call this immediately after any function returns an error code.
#[no_mangle]
pub extern "C" fn kylin_audio_last_error(out: *mut c_char, cap: c_int) -> c_int {
    let msg = LAST_ERROR.with(|e| e.borrow_mut().take());
    match msg {
        Some(m) => unsafe { write_cstr(out, cap, &m) },
        None => {
            unsafe {
                write_cstr(out, cap, "");
            }
            1
        }
    }
}

/// Deprecated compatibility alias for [`kylin_audio_last_error`].
///
/// Published consumers bind `kylin_last_error`; the C ABI is the stable
/// contract, so the old spelling keeps working.
#[no_mangle]
pub extern "C" fn kylin_last_error(out: *mut c_char, cap: c_int) -> c_int {
    kylin_audio_last_error(out, cap)
}

// =========================================================================
// Unified capability API (KylinAudio §2)
// =========================================================================
//
// Every capability — `vad`, `asr`, `tts` and the DSP utilities (`resample`,
// `convert`, `probe`, `level`, `trim`, `denoise`, `agc`) —
// is reached through one handle type, one input buffer type and one result
// type. Typed convenience entry points (`kylin_audio_asr_*`,
// `kylin_audio_vad_*`, `kylin_audio_tts_*`) remain available for callers that
// prefer them; both paths share the same core.

/// Input buffer crossing the C boundary.
#[repr(C)]
#[derive(Clone, Copy)]
pub struct KylinAudioBuffer {
    /// Raw bytes: PCM, WAV container, or UTF-8 text (see `encoding`).
    pub data: *const u8,
    pub bytes: usize,
    /// Declared sample rate for raw PCM (0 = derive / default 16 kHz).
    pub sample_rate: u32,
    /// Declared channel count (0 = derive / mono).
    pub channels: u16,
    /// 0 = PCM S16LE, 1 = WAV, 2 = UTF-8 text.
    pub encoding: u32,
}

/// Result buffer crossing the C boundary. Zero-initialize before the call and
/// release with [`kylin_audio_result_free`].
#[repr(C)]
#[derive(Clone, Copy)]
pub struct KylinAudioResult {
    /// Audio output (WAV bytes for TTS; NULL when the capability produces no audio).
    pub data: *mut u8,
    pub bytes: usize,
    /// Recognized / synthesized text, NUL-terminated (may be NULL).
    pub text: *mut c_char,
    /// Structured metadata as JSON, NUL-terminated (may be NULL).
    pub meta_json: *mut c_char,
    pub sample_rate: u32,
    pub channels: u16,
    /// Encoding of `data`: 0 = PCM S16LE, 1 = WAV, 2 = UTF-8 text.
    pub encoding: u32,
}

/// Which capability a unified handle drives.
///
/// A variant exists only when its cargo feature is compiled in, so
/// `kylin_audio_create("asr", …)` fails as an unknown capability in a
/// `--feature vad,tts` build (capability-roadmap §3).
#[derive(Clone, Copy, Debug, PartialEq, Eq)]
pub enum Capability {
    #[cfg(feature = "vad")]
    Vad,
    #[cfg(feature = "asr")]
    Asr,
    #[cfg(feature = "tts")]
    Tts,
    #[cfg(feature = "resample")]
    Resample,
    #[cfg(feature = "convert")]
    Convert,
    #[cfg(feature = "probe")]
    Probe,
    #[cfg(feature = "level")]
    Level,
    #[cfg(feature = "trim")]
    Trim,
    #[cfg(feature = "denoise")]
    Denoise,
    #[cfg(feature = "agc")]
    Agc,
}

impl Capability {
    fn parse(name: &str) -> Option<Capability> {
        match name {
            #[cfg(feature = "vad")]
            "vad" => Some(Capability::Vad),
            #[cfg(feature = "asr")]
            "asr" => Some(Capability::Asr),
            #[cfg(feature = "tts")]
            "tts" => Some(Capability::Tts),
            #[cfg(feature = "resample")]
            "resample" => Some(Capability::Resample),
            #[cfg(feature = "convert")]
            "convert" => Some(Capability::Convert),
            #[cfg(feature = "probe")]
            "probe" => Some(Capability::Probe),
            #[cfg(feature = "level")]
            "level" => Some(Capability::Level),
            #[cfg(feature = "trim")]
            "trim" => Some(Capability::Trim),
            #[cfg(feature = "denoise")]
            "denoise" => Some(Capability::Denoise),
            #[cfg(feature = "agc")]
            "agc" => Some(Capability::Agc),
            _ => None,
        }
    }

    /// Canonical name used in diagnostics (streaming rejection messages).
    #[cfg(any(
        feature = "resample",
        feature = "convert",
        feature = "probe",
        feature = "level",
        feature = "trim",
        feature = "denoise",
        feature = "agc"
    ))]
    fn name(self) -> &'static str {
        match self {
            #[cfg(feature = "vad")]
            Capability::Vad => "vad",
            #[cfg(feature = "asr")]
            Capability::Asr => "asr",
            #[cfg(feature = "tts")]
            Capability::Tts => "tts",
            #[cfg(feature = "resample")]
            Capability::Resample => "resample",
            #[cfg(feature = "convert")]
            Capability::Convert => "convert",
            #[cfg(feature = "probe")]
            Capability::Probe => "probe",
            #[cfg(feature = "level")]
            Capability::Level => "level",
            #[cfg(feature = "trim")]
            Capability::Trim => "trim",
            #[cfg(feature = "denoise")]
            Capability::Denoise => "denoise",
            #[cfg(feature = "agc")]
            Capability::Agc => "agc",
        }
    }
}

/// Engine behind a unified handle.
pub enum UnifiedEngine {
    #[cfg(feature = "vad")]
    Vad(Vad),
    #[cfg(feature = "asr")]
    Asr(AsrEngine<Box<dyn AsrModel>>),
    #[cfg(feature = "tts")]
    Tts(Tts),
    #[cfg(feature = "resample")]
    Resample(Resample),
    #[cfg(feature = "convert")]
    Convert(Convert),
    #[cfg(feature = "probe")]
    Probe(Probe),
    #[cfg(feature = "level")]
    Level(Level),
    #[cfg(feature = "trim")]
    Trim(Trim),
    #[cfg(feature = "denoise")]
    Denoise(Denoise),
    #[cfg(feature = "agc")]
    Agc(Agc),
}

/// Opaque unified handle (`kylin_audio_create`).
#[repr(C)]
pub struct KylinAudioHandle {
    engine: UnifiedEngine,
}

fn reset_result(out: &mut KylinAudioResult) {
    out.data = ptr::null_mut();
    out.bytes = 0;
    out.text = ptr::null_mut();
    out.meta_json = ptr::null_mut();
    out.sample_rate = 0;
    out.channels = 0;
    out.encoding = 0;
}

fn set_result_text(field: &mut *mut c_char, s: &str) {
    let c = CString::new(s).unwrap_or_else(|_| CString::new("").expect("empty CString"));
    *field = c.into_raw();
}

/// Copy a core [`AudioResult`] into the C result struct (the only conversion
/// point; capability code never fills the C struct directly).
fn apply_result(out: &mut KylinAudioResult, result: AudioResult) {
    reset_result(out);
    if let Some(text) = result.text.as_deref() {
        set_result_text(&mut out.text, text);
    }
    if let Some(meta) = result.meta_json.as_deref() {
        set_result_text(&mut out.meta_json, meta);
    }
    out.sample_rate = result.sample_rate;
    out.channels = result.channels;
    out.encoding = result.encoding.as_u32();
    if !result.data.is_empty() {
        let boxed = result.data.into_boxed_slice();
        out.bytes = boxed.len();
        out.data = Box::into_raw(boxed) as *mut u8;
    }
}

/// Build a TTS result carrying WAV output. The sample rate is read back from
/// the WAV header because engines may clamp the configured rate.
#[cfg(feature = "tts")]
fn tts_result(wav: Vec<u8>, configured_rate: u32) -> AudioResult {
    let rate = parse_wav(&wav)
        .map(|f| f.sample_rate)
        .unwrap_or(configured_rate);
    AudioResult::with_audio(wav, rate, AudioEncoding::Wav)
}

fn fail(msg: impl Into<String>) -> c_int {
    set_last_error(msg.into());
    -1
}

unsafe fn buffer_from(input: *const KylinAudioBuffer) -> Option<AudioBuffer> {
    if input.is_null() {
        return None;
    }
    let b = &*input;
    if b.bytes > 0 && b.data.is_null() {
        return None;
    }
    let encoding = AudioEncoding::from_u32(b.encoding)?;
    let data = if b.bytes == 0 {
        Vec::new()
    } else {
        std::slice::from_raw_parts(b.data, b.bytes).to_vec()
    };
    Some(AudioBuffer {
        data,
        sample_rate: b.sample_rate,
        channels: b.channels,
        encoding,
    })
}

#[cfg(feature = "vad")]
fn segments_meta(segs: &[(usize, usize)]) -> String {
    let items: Vec<String> = segs
        .iter()
        .map(|(s, e)| format!("{{\"start_sample\":{s},\"end_sample\":{e}}}"))
        .collect();
    format!("{{\"segments\":[{}]}}", items.join(","))
}

#[cfg(feature = "asr")]
fn utt_meta(language: &str, duration_ms: u64, utts: &[Utterance]) -> String {
    let items: Vec<String> = utts
        .iter()
        .map(|u| {
            format!(
                "{{\"text\":{},\"start_ms\":{},\"end_ms\":{},\"confidence\":{:.4}}}",
                json_escape(&u.text),
                u.start_ms,
                u.end_ms,
                u.confidence
            )
        })
        .collect();
    format!(
        "{{\"language\":{},\"duration_ms\":{},\"segments\":[{}]}}",
        json_escape(language),
        duration_ms,
        items.join(",")
    )
}

#[cfg(feature = "asr")]
fn json_escape(s: &str) -> String {
    let mut out = String::with_capacity(s.len() + 2);
    out.push('"');
    for ch in s.chars() {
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

#[cfg(feature = "asr")]
fn make_asr_engine(
    model_path: Option<String>,
    cfg: Option<&str>,
) -> Result<AsrEngine<Box<dyn AsrModel>>, String> {
    let language = cfg.and_then(|c| json_str_field(c, "language"));
    let n_threads = cfg
        .and_then(|c| json_u32_field(c, "n_threads"))
        .unwrap_or(4);
    let min_confidence = cfg
        .and_then(|c| json_f32_field(c, "min_confidence"))
        .unwrap_or(0.0)
        .clamp(0.0, 1.0);
    let preferred = cfg.and_then(json_preferred_field);
    let model: Box<dyn AsrModel> = match model_path {
        Some(path) if !path.is_empty() => {
            let m = WhisperCppModel::new(&path, language.as_deref(), n_threads)
                .map_err(|e| format!("failed to load whisper model '{}': {}", path, e))?;
            Box::new(m)
        }
        _ => Box::new(DemoAsrModel),
    };
    let mut config = AsrConfig {
        language,
        min_confidence,
        ..AsrConfig::default()
    };
    if let Some(p) = preferred {
        config.preferred = p;
    }
    Ok(AsrEngine::new(config, model))
}

/// Capabilities JSON built from the core capability registry
/// (`{"capabilities":[...],"engines":{...},...}`). The returned pointer is
/// valid for the lifetime of the process.
#[no_mangle]
pub extern "C" fn kylin_audio_capabilities() -> *const c_char {
    static CAPS: OnceLock<CString> = OnceLock::new();
    CAPS.get_or_init(|| {
        CString::new(capabilities_json_cached()).expect("capabilities JSON is NUL-free")
    })
    .as_ptr()
}

/// Probe a capability: 0 = available, 1 = unavailable, -2 = unknown capability.
#[no_mangle]
pub extern "C" fn kylin_audio_probe(capability: *const c_char) -> c_int {
    let Some(name) = opt_str(capability) else {
        return -2;
    };
    if !registry::is_known(&name) {
        return -2;
    }
    // Every advertised capability has at least one offline backend: VAD uses
    // `energy`, ASR falls back to `demo`, TTS to the pure-Rust `model`, and the
    // DSP utilities (`resample`, `convert`, `probe`, `level`, `trim`, `denoise`,
    // `agc`) are pure computation (`builtin`).
    0
}

/// Create a unified handle for `capability`
/// ("vad" / "asr" / "tts" / "resample" / "convert" / "probe" / "level" /
/// "trim" / "denoise" / "agc").
///
/// `config_json` is a flat option object: ASR accepts `model_path`, `language`,
/// `n_threads`, `min_confidence`, `preferred`; VAD accepts `energy_threshold`;
/// TTS accepts `engine` (`auto|system|model|tone`), `voice`, `sample_rate`;
/// `resample` accepts `target_sample_rate` (required, 8000..=384000) and
/// `output_encoding` (`wav` default / `pcm_s16le`); `convert` requires
/// `target_encoding` (`wav` / `pcm_s16le`); `probe` and `level` take no options
/// (`{}`); `trim` accepts `energy_threshold` and `pad_ms` (both optional);
/// `denoise` accepts `gain_floor_db`, `noise_window_ms` and `output_encoding`;
/// `agc` accepts `target_dbfs`, `attack_ms`, `release_ms`, `max_gain_db`,
/// `max_cut_db` and `output_encoding`.
/// Unknown fields fail instead of being ignored. Returns NULL on failure (read
/// `kylin_audio_last_error`).
#[no_mangle]
pub extern "C" fn kylin_audio_create(
    capability: *const c_char,
    config_json: *const c_char,
) -> *mut KylinAudioHandle {
    let Some(name) = opt_str(capability) else {
        set_last_error("kylin_audio_create: capability is required".into());
        return ptr::null_mut();
    };
    let cfg = opt_str(config_json);
    let engine = match Capability::parse(&name) {
        None => {
            set_last_error(format!("kylin_audio_create: unknown capability '{}'", name));
            return ptr::null_mut();
        }
        #[cfg(feature = "vad")]
        Some(Capability::Vad) => UnifiedEngine::Vad(Vad::new(VadConfig {
            energy_threshold: parse_energy(cfg.as_deref()),
            ..Default::default()
        })),
        #[cfg(feature = "asr")]
        Some(Capability::Asr) => {
            let model_path = cfg.as_deref().and_then(|c| json_str_field(c, "model_path"));
            match make_asr_engine(model_path, cfg.as_deref()) {
                Ok(engine) => UnifiedEngine::Asr(engine),
                Err(e) => {
                    let msg = format!("kylin_audio_create: {}", e);
                    eprintln!("{}", msg);
                    set_last_error(msg);
                    return ptr::null_mut();
                }
            }
        }
        #[cfg(feature = "tts")]
        Some(Capability::Tts) => UnifiedEngine::Tts(Tts::from_json(cfg.as_deref())),
        #[cfg(feature = "resample")]
        Some(Capability::Resample) => match Resample::from_json(cfg.as_deref()) {
            Ok(engine) => UnifiedEngine::Resample(engine),
            Err(e) => {
                let msg = format!("kylin_audio_create: {e}");
                eprintln!("{}", msg);
                set_last_error(msg);
                return ptr::null_mut();
            }
        },
        #[cfg(feature = "convert")]
        Some(Capability::Convert) => match Convert::from_json(cfg.as_deref()) {
            Ok(engine) => UnifiedEngine::Convert(engine),
            Err(e) => {
                let msg = format!("kylin_audio_create: {e}");
                eprintln!("{}", msg);
                set_last_error(msg);
                return ptr::null_mut();
            }
        },
        #[cfg(feature = "probe")]
        Some(Capability::Probe) => match Probe::from_json(cfg.as_deref()) {
            Ok(engine) => UnifiedEngine::Probe(engine),
            Err(e) => {
                let msg = format!("kylin_audio_create: {e}");
                eprintln!("{}", msg);
                set_last_error(msg);
                return ptr::null_mut();
            }
        },
        #[cfg(feature = "level")]
        Some(Capability::Level) => match Level::from_json(cfg.as_deref()) {
            Ok(engine) => UnifiedEngine::Level(engine),
            Err(e) => {
                let msg = format!("kylin_audio_create: {e}");
                eprintln!("{}", msg);
                set_last_error(msg);
                return ptr::null_mut();
            }
        },
        #[cfg(feature = "trim")]
        Some(Capability::Trim) => match Trim::from_json(cfg.as_deref()) {
            Ok(engine) => UnifiedEngine::Trim(engine),
            Err(e) => {
                let msg = format!("kylin_audio_create: {e}");
                eprintln!("{}", msg);
                set_last_error(msg);
                return ptr::null_mut();
            }
        },
        #[cfg(feature = "denoise")]
        Some(Capability::Denoise) => match Denoise::from_json(cfg.as_deref()) {
            Ok(engine) => UnifiedEngine::Denoise(engine),
            Err(e) => {
                let msg = format!("kylin_audio_create: {e}");
                eprintln!("{}", msg);
                set_last_error(msg);
                return ptr::null_mut();
            }
        },
        #[cfg(feature = "agc")]
        Some(Capability::Agc) => match Agc::from_json(cfg.as_deref()) {
            Ok(engine) => UnifiedEngine::Agc(engine),
            Err(e) => {
                let msg = format!("kylin_audio_create: {e}");
                eprintln!("{}", msg);
                set_last_error(msg);
                return ptr::null_mut();
            }
        },
    };
    Box::into_raw(Box::new(KylinAudioHandle { engine }))
}

/// Destroy a unified handle (`NULL` is a no-op).
#[no_mangle]
pub extern "C" fn kylin_audio_destroy(h: *mut KylinAudioHandle) {
    if !h.is_null() {
        unsafe { drop(Box::from_raw(h)) };
    }
}

/// Process one buffer with the capability behind `h`.
///
/// * `vad` -> `meta_json` with sample-index segments.
/// * `asr` -> `text` + `meta_json` (language, duration, segments).
/// * `tts` -> `data` holds WAV bytes (`encoding = 1`); input must be UTF-8 text.
/// * `resample` -> `data` holds the resampled audio (`encoding` follows the
///   configured `output_encoding`); `meta_json` reports input/output rates.
/// * `convert` -> `data` holds the re-containerized audio (`encoding` follows
///   the configured `target_encoding`); `meta_json` reports byte counts.
/// * `probe` -> no audio; `meta_json` reports `{decodable, sample_rate,
///   channels, frames, duration_ms, encoding, bytes}`.
/// * `level` -> no audio; `meta_json` reports `{peak_dbfs, rms_dbfs,
///   true_peak_dbfs, clipping_samples, clipping_ratio, dc_offset, silent}`.
/// * `trim` -> `data` holds the kept span in the input's container
///   (`encoding` follows it); `meta_json` reports `{start_sample, end_sample,
///   original_ms, trimmed_ms, removed_ms, silent}`.
/// * `denoise` -> `data` holds the denoised audio (`encoding` follows the
///   configured `output_encoding`); `meta_json` reports sample counts, frame
///   count, mean/min gain and `silent`.
/// * `agc` -> `data` holds the level-controlled audio (`encoding` follows the
///   configured `output_encoding`); `meta_json` reports sample counts, the
///   applied configuration, input/output RMS and the applied gain range.
///
/// Returns 0 on success, -1 on processing failure, -2 on invalid arguments.
#[no_mangle]
pub extern "C" fn kylin_audio_process(
    h: *mut KylinAudioHandle,
    input: *const KylinAudioBuffer,
    out: *mut KylinAudioResult,
) -> c_int {
    if h.is_null() || input.is_null() || out.is_null() {
        return -2;
    }
    let out_ref = unsafe { &mut *out };
    reset_result(out_ref);
    let Some(buf) = (unsafe { buffer_from(input) }) else {
        return fail("kylin_audio_process: invalid input buffer");
    };
    let engine = unsafe { &mut (*h).engine };
    match engine {
        #[cfg(feature = "vad")]
        UnifiedEngine::Vad(vad) => {
            let frame = match buf.decode_pcm() {
                Ok(f) => f,
                Err(e) => return fail(format!("vad: {}", e)),
            };
            let segs = vad.detect(&frame);
            let pairs: Vec<(usize, usize)> = segs
                .iter()
                .map(|s| (s.start_sample, s.end_sample))
                .collect();
            apply_result(out_ref, AudioResult::with_meta(segments_meta(&pairs)));
            0
        }
        #[cfg(feature = "asr")]
        UnifiedEngine::Asr(engine) => {
            let frame = match buf.decode_pcm() {
                Ok(f) => f,
                Err(e) => return fail(format!("asr: {}", e)),
            };
            let segs = engine.vad().detect(&frame);
            let utts = engine.recognize(&frame, &segs);
            let text = utts
                .iter()
                .map(|u| u.text.as_str())
                .collect::<Vec<_>>()
                .join(" ");
            let meta = utt_meta(engine.language(), frame.duration_ms(), &utts);
            let mut result = AudioResult::with_text(text, Some(meta));
            result.sample_rate = frame.sample_rate;
            apply_result(out_ref, result);
            0
        }
        #[cfg(feature = "tts")]
        UnifiedEngine::Tts(tts) => {
            if buf.encoding != AudioEncoding::Utf8Text {
                return fail("tts: input encoding must be utf8 text (2)");
            }
            let text = match buf.decode_text() {
                Ok(t) => t,
                Err(e) => return fail(format!("tts: {}", e)),
            };
            match tts.synthesize_wav(&text) {
                Ok(wav) => {
                    apply_result(out_ref, tts_result(wav, tts.config.sample_rate));
                    0
                }
                Err(e) => fail(format!("tts: {}", e)),
            }
        }
        #[cfg(feature = "resample")]
        UnifiedEngine::Resample(resample) => match resample.process(&buf) {
            Ok(result) => {
                apply_result(out_ref, result);
                0
            }
            Err(e) => fail(format!("resample: {}", e)),
        },
        #[cfg(feature = "convert")]
        UnifiedEngine::Convert(convert) => match convert.process(&buf) {
            Ok(result) => {
                apply_result(out_ref, result);
                0
            }
            Err(e) => fail(format!("convert: {}", e)),
        },
        #[cfg(feature = "probe")]
        UnifiedEngine::Probe(probe) => match probe.process(&buf) {
            Ok(result) => {
                apply_result(out_ref, result);
                0
            }
            Err(e) => fail(format!("probe: {}", e)),
        },
        #[cfg(feature = "level")]
        UnifiedEngine::Level(level) => match level.process(&buf) {
            Ok(result) => {
                apply_result(out_ref, result);
                0
            }
            Err(e) => fail(format!("level: {}", e)),
        },
        #[cfg(feature = "trim")]
        UnifiedEngine::Trim(trim) => match trim.process(&buf) {
            Ok(result) => {
                apply_result(out_ref, result);
                0
            }
            Err(e) => fail(format!("trim: {}", e)),
        },
        #[cfg(feature = "denoise")]
        UnifiedEngine::Denoise(denoise) => match denoise.process(&buf) {
            Ok(result) => {
                apply_result(out_ref, result);
                0
            }
            Err(e) => fail(format!("denoise: {}", e)),
        },
        #[cfg(feature = "agc")]
        UnifiedEngine::Agc(agc) => match agc.process(&buf) {
            Ok(result) => {
                apply_result(out_ref, result);
                0
            }
            Err(e) => fail(format!("agc: {}", e)),
        },
    }
}

/// Synthesize `text` with a TTS handle (`kylin_audio_process` shorthand).
#[no_mangle]
pub extern "C" fn kylin_audio_process_text(
    h: *mut KylinAudioHandle,
    text: *const c_char,
    out: *mut KylinAudioResult,
) -> c_int {
    if h.is_null() || text.is_null() || out.is_null() {
        return -2;
    }
    let out_ref = unsafe { &mut *out };
    reset_result(out_ref);
    match unsafe { &mut (*h).engine } {
        #[cfg(feature = "tts")]
        UnifiedEngine::Tts(tts) => {
            let Some(text) = opt_str(text) else {
                return fail("kylin_audio_process_text: text is not valid UTF-8");
            };
            match tts.synthesize_wav(&text) {
                Ok(wav) => {
                    apply_result(out_ref, tts_result(wav, tts.config.sample_rate));
                    0
                }
                Err(e) => fail(format!("tts: {}", e)),
            }
        }
        #[allow(unreachable_patterns)] // only unreachable when `tts` is the sole capability
        _ => fail("kylin_audio_process_text: handle is not a tts capability"),
    }
}

/// Release every buffer owned by a [`KylinAudioResult`] and reset it.
#[no_mangle]
pub extern "C" fn kylin_audio_result_free(result: *mut KylinAudioResult) {
    if result.is_null() {
        return;
    }
    let r = unsafe { &mut *result };
    if !r.data.is_null() && r.bytes > 0 {
        // Data is owned as `Box<[u8]>` (see `apply_result`), not `Vec<u8>`.
        unsafe {
            drop(Box::from_raw(std::ptr::slice_from_raw_parts_mut(
                r.data, r.bytes,
            )))
        };
    }
    if !r.text.is_null() {
        unsafe { drop(CString::from_raw(r.text)) };
    }
    if !r.meta_json.is_null() {
        unsafe { drop(CString::from_raw(r.meta_json)) };
    }
    reset_result(r);
}

// ----------------------------- Unified streaming --------------------------

/// Stream state behind a unified streaming handle.
pub enum UnifiedStream {
    #[cfg(feature = "vad")]
    Vad(VadStream),
    #[cfg(feature = "asr")]
    Asr(WhisperStream),
    #[cfg(feature = "tts")]
    Tts(TtsStream),
    /// A build with only non-streaming capabilities (`resample`, `convert`,
    /// `probe`, `level`, `trim`, `denoise`, `agc`) never creates a streaming
    /// handle; this variant keeps the match exhaustive instead of leaving an
    /// uninhabited enum behind the C ABI.
    #[cfg(not(any(feature = "vad", feature = "asr", feature = "tts")))]
    Unsupported,
}

/// Opaque unified streaming handle (`kylin_audio_stream_create`).
#[repr(C)]
pub struct KylinAudioStream {
    stream: UnifiedStream,
}

/// Create a streaming handle for `capability` ("vad" / "asr" / "tts").
///
/// Capabilities without a streaming mode (`resample`, `convert`, `probe`,
/// `level`, `trim`, `denoise`, `agc`) are rejected explicitly instead of silently
/// falling back to whole-buffer processing.
#[no_mangle]
pub extern "C" fn kylin_audio_stream_create(
    capability: *const c_char,
    config_json: *const c_char,
) -> *mut KylinAudioStream {
    let Some(name) = opt_str(capability) else {
        set_last_error("kylin_audio_stream_create: capability is required".into());
        return ptr::null_mut();
    };
    let cfg = opt_str(config_json);
    // Consulted by the streaming arms; a DSP-only build reads it below.
    let _ = &cfg;
    let stream = match Capability::parse(&name) {
        None => {
            set_last_error(format!(
                "kylin_audio_stream_create: unknown capability '{}'",
                name
            ));
            return ptr::null_mut();
        }
        #[cfg(feature = "vad")]
        Some(Capability::Vad) => UnifiedStream::Vad(VadStream::new(VadConfig {
            energy_threshold: parse_energy(cfg.as_deref()),
            ..Default::default()
        })),
        #[cfg(feature = "asr")]
        Some(Capability::Asr) => {
            let model_path = cfg
                .as_deref()
                .and_then(|c| json_str_field(c, "model_path"))
                .unwrap_or_default();
            match WhisperStream::new(&model_path, stream_config(cfg.as_deref())) {
                Ok(s) => UnifiedStream::Asr(s),
                Err(e) => {
                    let msg = format!("kylin_audio_stream_create: {}", e);
                    eprintln!("{}", msg);
                    set_last_error(msg);
                    return ptr::null_mut();
                }
            }
        }
        #[cfg(feature = "tts")]
        Some(Capability::Tts) => {
            UnifiedStream::Tts(TtsStream::new(TtsConfig::from_json(cfg.as_deref())))
        }
        #[cfg(any(
            feature = "resample",
            feature = "convert",
            feature = "probe",
            feature = "level",
            feature = "trim",
            feature = "denoise",
            feature = "agc"
        ))]
        Some(capability) => {
            let msg = format!(
                "kylin_audio_stream_create: capability '{}' does not support streaming",
                capability.name()
            );
            eprintln!("{}", msg);
            set_last_error(msg);
            return ptr::null_mut();
        }
    };
    // A build with only non-streaming capabilities diverges in every match arm
    // above; this expression is live for builds that do create streams.
    #[allow(unreachable_code)]
    Box::into_raw(Box::new(KylinAudioStream { stream }))
}

#[no_mangle]
pub extern "C" fn kylin_audio_stream_destroy(h: *mut KylinAudioStream) {
    if !h.is_null() {
        unsafe { drop(Box::from_raw(h)) };
    }
}

/// Feed one chunk. For `tts`, `input` must carry UTF-8 text (`encoding = 2`).
/// Returns 0 on success, -1 on failure, -2 on invalid arguments.
#[no_mangle]
pub extern "C" fn kylin_audio_stream_feed(
    h: *mut KylinAudioStream,
    input: *const KylinAudioBuffer,
    out: *mut KylinAudioResult,
) -> c_int {
    if h.is_null() || input.is_null() || out.is_null() {
        return -2;
    }
    let out_ref = unsafe { &mut *out };
    reset_result(out_ref);
    let Some(buf) = (unsafe { buffer_from(input) }) else {
        return fail("kylin_audio_stream_feed: invalid input buffer");
    };
    match unsafe { &mut (*h).stream } {
        #[cfg(feature = "vad")]
        UnifiedStream::Vad(vad) => {
            let frame = match buf.decode_pcm() {
                Ok(f) => f,
                Err(e) => return fail(format!("vad stream: {}", e)),
            };
            let events = vad.feed(&frame.pcm, frame.sample_rate);
            apply_result(out_ref, AudioResult::with_meta(vad_events_meta(&events)));
            0
        }
        #[cfg(feature = "asr")]
        UnifiedStream::Asr(stream) => {
            let frame = match buf.decode_pcm() {
                Ok(f) => f,
                Err(e) => return fail(format!("asr stream: {}", e)),
            };
            let (text, _conf) = stream.feed(&frame.pcm, frame.sample_rate);
            let mut result = AudioResult::with_text(text, None);
            result.sample_rate = frame.sample_rate;
            apply_result(out_ref, result);
            0
        }
        #[cfg(feature = "tts")]
        UnifiedStream::Tts(stream) => {
            if buf.encoding != AudioEncoding::Utf8Text {
                return fail("tts stream: input encoding must be utf8 text (2)");
            }
            let text = match buf.decode_text() {
                Ok(t) => t,
                Err(e) => return fail(format!("tts stream: {}", e)),
            };
            match stream.feed(&text) {
                Ok(wav) => {
                    apply_result(out_ref, tts_result(wav, stream.sample_rate()));
                    0
                }
                Err(e) => fail(format!("tts stream: {}", e)),
            }
        }
        #[cfg(not(any(feature = "vad", feature = "asr", feature = "tts")))]
        UnifiedStream::Unsupported => {
            let _ = &buf;
            fail("kylin_audio_stream_feed: this build has no streaming capability")
        }
    }
}

#[cfg(feature = "vad")]
fn vad_events_meta(events: &[crate::vad::VadEvent]) -> String {
    let items: Vec<String> = events
        .iter()
        .map(|e| {
            format!(
                "{{\"start_sample\":{},\"end_sample\":{}}}",
                e.start_sample, e.end_sample
            )
        })
        .collect();
    format!("{{\"events\":[{}]}}", items.join(","))
}

/// Feed UTF-8 text to a streaming TTS handle.
#[no_mangle]
pub extern "C" fn kylin_audio_stream_feed_text(
    h: *mut KylinAudioStream,
    text: *const c_char,
    out: *mut KylinAudioResult,
) -> c_int {
    if h.is_null() || text.is_null() || out.is_null() {
        return -2;
    }
    let out_ref = unsafe { &mut *out };
    reset_result(out_ref);
    match unsafe { &mut (*h).stream } {
        #[cfg(feature = "tts")]
        UnifiedStream::Tts(stream) => {
            let Some(text) = opt_str(text) else {
                return fail("kylin_audio_stream_feed_text: invalid UTF-8");
            };
            match stream.feed(&text) {
                Ok(wav) => {
                    apply_result(out_ref, tts_result(wav, stream.sample_rate()));
                    0
                }
                Err(e) => fail(format!("tts stream: {}", e)),
            }
        }
        #[allow(unreachable_patterns)] // only unreachable when `tts` is the sole capability
        _ => fail("kylin_audio_stream_feed_text: handle is not a tts capability"),
    }
}

/// Finalize the stream and return the final result.
#[no_mangle]
pub extern "C" fn kylin_audio_stream_finalize(
    h: *mut KylinAudioStream,
    out: *mut KylinAudioResult,
) -> c_int {
    if h.is_null() || out.is_null() {
        return -2;
    }
    let out_ref = unsafe { &mut *out };
    reset_result(out_ref);
    match unsafe { &mut (*h).stream } {
        #[cfg(feature = "vad")]
        UnifiedStream::Vad(_) => 0,
        #[cfg(feature = "asr")]
        UnifiedStream::Asr(stream) => {
            let result = stream.finalize();
            let utts: Vec<Utterance> = result
                .segments
                .iter()
                .map(|s| Utterance {
                    text: s.text.clone(),
                    confidence: s.confidence,
                    start_ms: s.start_ms as u64,
                    end_ms: s.end_ms as u64,
                })
                .collect();
            let text = utts
                .iter()
                .map(|u| u.text.as_str())
                .collect::<Vec<_>>()
                .join(" ");
            let meta = utt_meta(&result.language, result.duration_ms, &utts);
            apply_result(out_ref, AudioResult::with_text(text, Some(meta)));
            0
        }
        #[cfg(feature = "tts")]
        UnifiedStream::Tts(stream) => match stream.finalize() {
            Ok(wav) => {
                apply_result(out_ref, tts_result(wav, stream.sample_rate()));
                0
            }
            Err(e) => fail(format!("tts stream: {}", e)),
        },
        #[cfg(not(any(feature = "vad", feature = "asr", feature = "tts")))]
        UnifiedStream::Unsupported => {
            fail("kylin_audio_stream_finalize: this build has no streaming capability")
        }
    }
}

/// Convenience TTS handle (`kylin_audio_create("tts", ...)`).
#[cfg(feature = "tts")]
#[no_mangle]
pub extern "C" fn kylin_audio_tts_create(config_json: *const c_char) -> *mut KylinAudioHandle {
    let cfg = opt_str(config_json);
    Box::into_raw(Box::new(KylinAudioHandle {
        engine: UnifiedEngine::Tts(Tts::from_json(cfg.as_deref())),
    }))
}

/// Convenience TTS synthesis (`kylin_audio_process_text`).
#[cfg(feature = "tts")]
#[no_mangle]
pub extern "C" fn kylin_audio_tts_synthesize(
    h: *mut KylinAudioHandle,
    text: *const c_char,
    out: *mut KylinAudioResult,
) -> c_int {
    kylin_audio_process_text(h, text, out)
}

#[cfg(all(test, feature = "vad", feature = "asr", feature = "tts"))]
mod tests {
    use super::*;
    use crate::asr::BackendStatus;

    fn demo_handle() -> *mut KylinAudioAsrHandle {
        let model: Box<dyn AsrModel> = Box::new(DemoAsrModel);
        let engine = AsrEngine::new(AsrConfig::default(), model);
        Box::into_raw(Box::new(KylinAudioAsrHandle { engine }))
    }

    fn tone_pcm(sr: u32, seconds: f32, freq: f32, amp: f32) -> Vec<i16> {
        let n = (sr as f32 * seconds) as usize;
        (0..n)
            .map(|i| {
                let t = i as f32 / sr as f32;
                (amp * (2.0 * std::f32::consts::PI * freq * t).sin() * 32767.0) as i16
            })
            .collect()
    }

    #[test]
    fn probe_reports_local_available_system_cloud_unavailable() {
        assert_eq!(
            kylin_audio_asr_probe(BackendKind::Local as c_int),
            BackendStatus::Available as c_int
        );
        assert_eq!(
            kylin_audio_asr_probe(BackendKind::System as c_int),
            BackendStatus::Unavailable as c_int
        );
        assert_eq!(
            kylin_audio_asr_probe(BackendKind::Cloud as c_int),
            BackendStatus::Unavailable as c_int
        );
        assert_eq!(kylin_audio_asr_probe(99), -2);
    }

    #[test]
    fn recognize_v2_returns_language_duration_and_segments() {
        let h = demo_handle();
        let sr = 16000u32;
        let mut pcm = vec![0i16; sr as usize / 2];
        pcm.extend(tone_pcm(sr, 0.5, 440.0, 0.5));
        pcm.extend(vec![0i16; sr as usize / 2]);
        let mut lang = [0i8; 16];
        let mut dur: i64 = 0;
        let mut segs = [KylinSegment {
            text: [0; KYLIN_SEGMENT_TEXT_CAP],
            start_ms: 0,
            end_ms: 0,
            confidence: 0.0,
        }; 8];
        let n = kylin_audio_asr_recognize_v2(
            h,
            pcm.as_ptr(),
            pcm.len() as c_int,
            sr as c_int,
            lang.as_mut_ptr(),
            lang.len() as c_int,
            &mut dur,
            segs.as_mut_ptr(),
            segs.len() as c_int,
        );
        assert!(n > 0, "expected at least one segment, got {n}");
        assert!(dur > 0, "duration_ms must be positive");
        let lang_str = unsafe { CStr::from_ptr(lang.as_ptr()) }
            .to_str()
            .unwrap()
            .to_string();
        assert!(!lang_str.is_empty());
        for i in 0..n as usize {
            let text = unsafe { CStr::from_ptr(segs[i].text.as_ptr()) }
                .to_str()
                .unwrap()
                .to_string();
            assert!(!text.is_empty(), "segment {i} must have non-empty text");
            assert!(segs[i].end_ms >= segs[i].start_ms);
            assert!((0.0..=1.0).contains(&segs[i].confidence));
        }
        unsafe { drop(Box::from_raw(h)) };
    }

    #[test]
    fn recognize_v2_filters_below_min_confidence() {
        let model: Box<dyn AsrModel> = Box::new(DemoAsrModel);
        let config = AsrConfig {
            min_confidence: 1.0, // keep nothing (Demo confidence is < 1.0)
            ..AsrConfig::default()
        };
        let engine = AsrEngine::new(config, model);
        let h = Box::into_raw(Box::new(KylinAudioAsrHandle { engine }));
        let sr = 16000u32;
        let pcm = tone_pcm(sr, 1.0, 440.0, 0.5);
        let mut lang = [0i8; 16];
        let mut dur: i64 = 0;
        let mut segs = [KylinSegment {
            text: [0; KYLIN_SEGMENT_TEXT_CAP],
            start_ms: 0,
            end_ms: 0,
            confidence: 0.0,
        }; 8];
        let n = kylin_audio_asr_recognize_v2(
            h,
            pcm.as_ptr(),
            pcm.len() as c_int,
            sr as c_int,
            lang.as_mut_ptr(),
            lang.len() as c_int,
            &mut dur,
            segs.as_mut_ptr(),
            segs.len() as c_int,
        );
        assert_eq!(
            n, 0,
            "all segments should be filtered by min_confidence=1.0"
        );
        unsafe { drop(Box::from_raw(h)) };
    }

    /// Regression: the return value must be the number of segments *written*
    /// (capped by `max_segments`), never the internal count.
    #[test]
    fn recognize_v2_caps_return_at_max_segments() {
        let h = demo_handle();
        let sr = 16000u32;
        // Three isolated tones -> at least 3 VAD segments.
        let mut pcm = Vec::new();
        for _ in 0..3 {
            pcm.extend(vec![0i16; sr as usize / 4]);
            pcm.extend(tone_pcm(sr, 0.4, 440.0, 0.5));
        }
        let mut lang = [0i8; 16];
        let mut dur: i64 = 0;
        let mut segs = [KylinSegment {
            text: [0; KYLIN_SEGMENT_TEXT_CAP],
            start_ms: 0,
            end_ms: 0,
            confidence: 0.0,
        }; 8];
        let n = kylin_audio_asr_recognize_v2(
            h,
            pcm.as_ptr(),
            pcm.len() as c_int,
            sr as c_int,
            lang.as_mut_ptr(),
            lang.len() as c_int,
            &mut dur,
            segs.as_mut_ptr(),
            1, // max_segments = 1
        );
        assert_eq!(n, 1, "return must equal segments written (capped at max)");
        let text0 = unsafe { CStr::from_ptr(segs[0].text.as_ptr()) }
            .to_str()
            .unwrap();
        assert!(!text0.is_empty());

        // Negative max_segments is rejected (no buffer overflow).
        let bad = kylin_audio_asr_recognize_v2(
            h,
            pcm.as_ptr(),
            pcm.len() as c_int,
            sr as c_int,
            lang.as_mut_ptr(),
            lang.len() as c_int,
            &mut dur,
            segs.as_mut_ptr(),
            -1,
        );
        assert_eq!(bad, -2);
        unsafe { drop(Box::from_raw(h)) };
    }

    // ----------------------------- P4 streaming --------------------------

    /// P4: the online VAD stream emits speech start/end events through the C
    /// ABI when fed silence + tone + silence.
    #[test]
    fn vad_stream_feed_emits_speech_events() {
        let h = kylin_audio_vad_stream_create(ptr::null());
        assert!(!h.is_null());
        let sr = 16000u32;
        let mut pcm = vec![0i16; sr as usize / 2];
        pcm.extend(tone_pcm(sr, 1.0, 440.0, 0.5));
        pcm.extend(vec![0i16; sr as usize / 2]);
        let max = 32usize;
        let mut starts = vec![0i64; max];
        let mut ends = vec![0i64; max];
        let mut total = 0;
        for chunk in pcm.chunks(1024) {
            let n = kylin_audio_vad_stream_feed(
                h,
                chunk.as_ptr(),
                chunk.len() as c_int,
                sr as c_int,
                starts.as_mut_ptr(),
                ends.as_mut_ptr(),
                max as c_int,
            );
            assert!(n >= 0, "feed returned error {n}");
            total += n;
        }
        assert!(total > 0, "expected at least one VAD stream event");
        assert!(
            starts.iter().take(total as usize).any(|&s| s >= 0),
            "expected a non-negative speech start"
        );
        unsafe { drop(Box::from_raw(h)) };
    }

    /// P4: a Demo stream (no model) returns partial transcripts after the hop
    /// and a final segment list on finalize, matching the batch path.
    #[test]
    fn stream_demo_partials_and_finalize() {
        let h = kylin_audio_asr_stream_create(ptr::null(), ptr::null());
        assert!(!h.is_null());
        let sr = 16000u32;
        let pcm = tone_pcm(sr, 1.0, 440.0, 0.5);

        // Feed the whole buffer (>= default 480ms hop) -> partial should fire.
        let mut partial_buf = [0i8; 512];
        let rc = kylin_audio_asr_stream_feed(
            h,
            pcm.as_ptr(),
            pcm.len() as c_int,
            sr as c_int,
            partial_buf.as_mut_ptr(),
            partial_buf.len() as c_int,
        );
        assert_eq!(rc, 0, "stream_feed returned {rc}");
        let partial = unsafe { CStr::from_ptr(partial_buf.as_ptr()) }
            .to_str()
            .unwrap()
            .to_string();
        assert!(
            partial.starts_with("kylin-audio-demo-stream://tokens/"),
            "unexpected partial: {partial:?}"
        );

        // Finalize -> one segment with text, language and duration.
        let mut lang = [0i8; 16];
        let mut dur: i64 = 0;
        let mut segs = [KylinSegment {
            text: [0; KYLIN_SEGMENT_TEXT_CAP],
            start_ms: 0,
            end_ms: 0,
            confidence: 0.0,
        }; 8];
        let n = kylin_audio_asr_stream_finalize(
            h,
            lang.as_mut_ptr(),
            lang.len() as c_int,
            &mut dur,
            segs.as_mut_ptr(),
            segs.len() as c_int,
        );
        assert!(n > 0, "finalize returned no segments: {n}");
        assert!(dur > 0);
        let lang_str = unsafe { CStr::from_ptr(lang.as_ptr()) }.to_str().unwrap();
        assert!(!lang_str.is_empty());
        for i in 0..n as usize {
            let text = unsafe { CStr::from_ptr(segs[i].text.as_ptr()) }
                .to_str()
                .unwrap()
                .to_string();
            assert!(!text.is_empty());
            assert!(segs[i].end_ms >= segs[i].start_ms);
        }
        unsafe { drop(Box::from_raw(h)) };
    }

    /// P4: streaming FFI symbols reject invalid arguments (-2), never crash.
    #[test]
    fn stream_symbols_reject_bad_args() {
        let mut buf = [0i8; 64];
        assert_eq!(
            kylin_audio_asr_stream_feed(
                ptr::null_mut(),
                ptr::null(),
                0,
                16000,
                buf.as_mut_ptr(),
                64
            ),
            -2
        );
        assert_eq!(
            kylin_audio_asr_stream_partial(ptr::null_mut(), buf.as_mut_ptr(), 64),
            -2
        );
        let mut lang = [0i8; 16];
        let mut dur: i64 = 0;
        assert_eq!(
            kylin_audio_asr_stream_finalize(
                ptr::null_mut(),
                lang.as_mut_ptr(),
                lang.len() as c_int,
                &mut dur,
                ptr::null_mut(),
                0
            ),
            -2
        );
        let h = kylin_audio_vad_stream_create(ptr::null());
        assert!(!h.is_null());
        assert_eq!(
            kylin_audio_vad_stream_feed(
                h,
                ptr::null(),
                0,
                16000,
                ptr::null_mut(),
                ptr::null_mut(),
                0
            ),
            -2
        );
        unsafe { drop(Box::from_raw(h)) };
    }
}

#[cfg(all(test, feature = "resample"))]
mod resample_tests {
    use super::*;

    fn last_error_text() -> String {
        let mut buf = [0 as c_char; 256];
        kylin_audio_last_error(buf.as_mut_ptr(), buf.len() as c_int);
        unsafe { CStr::from_ptr(buf.as_ptr()) }
            .to_string_lossy()
            .into_owned()
    }

    #[test]
    fn unified_handle_resamples_through_the_c_abi() {
        let cap = CString::new("resample").expect("capability");
        let cfg = CString::new(r#"{"target_sample_rate":8000,"output_encoding":"pcm_s16le"}"#)
            .expect("config");
        let h = kylin_audio_create(cap.as_ptr(), cfg.as_ptr());
        assert!(!h.is_null(), "create failed: {}", last_error_text());

        let pcm = vec![1i16; 1600];
        let bytes: Vec<u8> = pcm.iter().flat_map(|s| s.to_le_bytes()).collect();
        let input = KylinAudioBuffer {
            data: bytes.as_ptr(),
            bytes: bytes.len(),
            sample_rate: 16000,
            channels: 1,
            encoding: 0,
        };
        let mut out = KylinAudioResult {
            data: ptr::null_mut(),
            bytes: 0,
            text: ptr::null_mut(),
            meta_json: ptr::null_mut(),
            sample_rate: 0,
            channels: 0,
            encoding: 0,
        };
        assert_eq!(kylin_audio_process(h, &input, &mut out), 0);
        assert_eq!(out.bytes, 800 * 2);
        assert_eq!(out.sample_rate, 8000);
        assert_eq!(out.encoding, 0);
        assert!(!out.meta_json.is_null());
        kylin_audio_result_free(&mut out);
        kylin_audio_destroy(h);
    }

    #[test]
    fn unknown_config_field_fails_creation_with_a_clear_error() {
        let cap = CString::new("resample").expect("capability");
        let cfg = CString::new(r#"{"target_sample_rate":16000,"mode":"fast"}"#).expect("config");
        let h = kylin_audio_create(cap.as_ptr(), cfg.as_ptr());
        assert!(h.is_null());
        let msg = last_error_text();
        assert!(
            msg.contains("unknown config field 'mode'"),
            "unexpected error: {msg}"
        );
    }

    #[test]
    fn missing_required_config_field_fails_creation() {
        let cap = CString::new("resample").expect("capability");
        let cfg = CString::new("{}").expect("config");
        let h = kylin_audio_create(cap.as_ptr(), cfg.as_ptr());
        assert!(h.is_null());
        let msg = last_error_text();
        assert!(
            msg.contains("'target_sample_rate' is required"),
            "unexpected error: {msg}"
        );
    }

    #[test]
    fn streaming_is_rejected_explicitly() {
        let cap = CString::new("resample").expect("capability");
        let cfg = CString::new(r#"{"target_sample_rate":16000}"#).expect("config");
        let stream = kylin_audio_stream_create(cap.as_ptr(), cfg.as_ptr());
        assert!(stream.is_null());
        let msg = last_error_text();
        assert!(
            msg.contains("capability 'resample' does not support streaming"),
            "unexpected error: {msg}"
        );
    }
}

#[cfg(all(test, feature = "convert"))]
mod convert_tests {
    use super::*;

    fn last_error_text() -> String {
        let mut buf = [0 as c_char; 256];
        kylin_audio_last_error(buf.as_mut_ptr(), buf.len() as c_int);
        unsafe { CStr::from_ptr(buf.as_ptr()) }
            .to_string_lossy()
            .into_owned()
    }

    fn empty_result() -> KylinAudioResult {
        KylinAudioResult {
            data: ptr::null_mut(),
            bytes: 0,
            text: ptr::null_mut(),
            meta_json: ptr::null_mut(),
            sample_rate: 0,
            channels: 0,
            encoding: 0,
        }
    }

    #[test]
    fn unified_handle_converts_pcm_to_wav_through_the_c_abi() {
        let cap = CString::new("convert").expect("capability");
        let cfg = CString::new(r#"{"target_encoding":"wav"}"#).expect("config");
        let h = kylin_audio_create(cap.as_ptr(), cfg.as_ptr());
        assert!(!h.is_null(), "create failed: {}", last_error_text());

        let pcm = [0i16, 100, -100, 32000];
        let bytes: Vec<u8> = pcm.iter().flat_map(|s| s.to_le_bytes()).collect();
        let input = KylinAudioBuffer {
            data: bytes.as_ptr(),
            bytes: bytes.len(),
            sample_rate: 16000,
            channels: 1,
            encoding: 0,
        };
        let mut out = empty_result();
        assert_eq!(kylin_audio_process(h, &input, &mut out), 0);
        assert_eq!(out.encoding, 1);
        assert_eq!(out.sample_rate, 16000);
        assert!(out.bytes >= 44);
        let data = unsafe { std::slice::from_raw_parts(out.data, out.bytes) };
        assert_eq!(&data[0..4], b"RIFF");
        assert!(!out.meta_json.is_null());
        let meta = unsafe { CStr::from_ptr(out.meta_json) }
            .to_string_lossy()
            .into_owned();
        assert!(meta.contains("\"output_encoding\":\"wav\""));
        kylin_audio_result_free(&mut out);
        kylin_audio_destroy(h);
    }

    #[test]
    fn missing_target_encoding_fails_creation_with_a_clear_error() {
        let cap = CString::new("convert").expect("capability");
        let cfg = CString::new("{}").expect("config");
        let h = kylin_audio_create(cap.as_ptr(), cfg.as_ptr());
        assert!(h.is_null());
        let msg = last_error_text();
        assert!(
            msg.contains("'target_encoding' is required"),
            "unexpected error: {msg}"
        );
    }

    #[test]
    fn unknown_config_field_fails_creation_with_a_clear_error() {
        let cap = CString::new("convert").expect("capability");
        let cfg = CString::new(r#"{"target_encoding":"wav","rate":8000}"#).expect("config");
        let h = kylin_audio_create(cap.as_ptr(), cfg.as_ptr());
        assert!(h.is_null());
        let msg = last_error_text();
        assert!(
            msg.contains("unknown config field 'rate'"),
            "unexpected error: {msg}"
        );
    }

    #[test]
    fn streaming_is_rejected_with_the_capability_name() {
        let cap = CString::new("convert").expect("capability");
        let cfg = CString::new(r#"{"target_encoding":"wav"}"#).expect("config");
        let stream = kylin_audio_stream_create(cap.as_ptr(), cfg.as_ptr());
        assert!(stream.is_null());
        let msg = last_error_text();
        assert!(
            msg.contains("capability 'convert' does not support streaming"),
            "unexpected error: {msg}"
        );
    }
}

#[cfg(all(test, feature = "probe"))]
mod probe_tests {
    use super::*;

    fn last_error_text() -> String {
        let mut buf = [0 as c_char; 256];
        kylin_audio_last_error(buf.as_mut_ptr(), buf.len() as c_int);
        unsafe { CStr::from_ptr(buf.as_ptr()) }
            .to_string_lossy()
            .into_owned()
    }

    fn empty_result() -> KylinAudioResult {
        KylinAudioResult {
            data: ptr::null_mut(),
            bytes: 0,
            text: ptr::null_mut(),
            meta_json: ptr::null_mut(),
            sample_rate: 0,
            channels: 0,
            encoding: 0,
        }
    }

    #[test]
    fn unified_handle_probes_pcm_through_the_c_abi() {
        let cap = CString::new("probe").expect("capability");
        let cfg = CString::new("{}").expect("config");
        let h = kylin_audio_create(cap.as_ptr(), cfg.as_ptr());
        assert!(!h.is_null(), "create failed: {}", last_error_text());

        let pcm = vec![0u8; 3200];
        let input = KylinAudioBuffer {
            data: pcm.as_ptr(),
            bytes: pcm.len(),
            sample_rate: 16000,
            channels: 1,
            encoding: 0,
        };
        let mut out = empty_result();
        assert_eq!(kylin_audio_process(h, &input, &mut out), 0);
        assert!(out.data.is_null());
        assert_eq!(out.bytes, 0);
        assert_eq!(out.sample_rate, 16000);
        assert_eq!(out.channels, 1);
        let meta = unsafe { CStr::from_ptr(out.meta_json) }
            .to_string_lossy()
            .into_owned();
        assert!(meta.contains("\"decodable\":true"));
        assert!(meta.contains("\"frames\":1600"));
        assert!(meta.contains("\"duration_ms\":100"));
        assert!(meta.contains("\"encoding\":\"pcm_s16le\""));
        assert!(meta.contains("\"bytes\":3200"));
        kylin_audio_result_free(&mut out);
        kylin_audio_destroy(h);
    }

    #[test]
    fn unknown_config_field_fails_creation_with_a_clear_error() {
        let cap = CString::new("probe").expect("capability");
        let cfg = CString::new(r#"{"mode":"fast"}"#).expect("config");
        let h = kylin_audio_create(cap.as_ptr(), cfg.as_ptr());
        assert!(h.is_null());
        let msg = last_error_text();
        assert!(
            msg.contains("unknown config field 'mode'"),
            "unexpected error: {msg}"
        );
    }

    #[test]
    fn corrupt_wav_fails_with_a_capability_prefixed_error() {
        let cap = CString::new("probe").expect("capability");
        let cfg = CString::new("{}").expect("config");
        let h = kylin_audio_create(cap.as_ptr(), cfg.as_ptr());
        assert!(!h.is_null());
        let data = b"RIFF\x10\x00\x00\x00WAVE".to_vec();
        let input = KylinAudioBuffer {
            data: data.as_ptr(),
            bytes: data.len(),
            sample_rate: 0,
            channels: 1,
            encoding: 1,
        };
        let mut out = empty_result();
        assert_eq!(kylin_audio_process(h, &input, &mut out), -1);
        let msg = last_error_text();
        assert!(msg.contains("probe:"), "unexpected error: {msg}");
        assert!(msg.contains("malformed WAV"), "unexpected error: {msg}");
        kylin_audio_destroy(h);
    }

    #[test]
    fn streaming_is_rejected_with_the_capability_name() {
        let cap = CString::new("probe").expect("capability");
        let cfg = CString::new("{}").expect("config");
        let stream = kylin_audio_stream_create(cap.as_ptr(), cfg.as_ptr());
        assert!(stream.is_null());
        let msg = last_error_text();
        assert!(
            msg.contains("capability 'probe' does not support streaming"),
            "unexpected error: {msg}"
        );
    }
}

#[cfg(all(test, feature = "level"))]
mod level_tests {
    use super::*;

    fn last_error_text() -> String {
        let mut buf = [0 as c_char; 256];
        kylin_audio_last_error(buf.as_mut_ptr(), buf.len() as c_int);
        unsafe { CStr::from_ptr(buf.as_ptr()) }
            .to_string_lossy()
            .into_owned()
    }

    fn empty_result() -> KylinAudioResult {
        KylinAudioResult {
            data: ptr::null_mut(),
            bytes: 0,
            text: ptr::null_mut(),
            meta_json: ptr::null_mut(),
            sample_rate: 0,
            channels: 0,
            encoding: 0,
        }
    }

    #[test]
    fn unified_handle_measures_levels_through_the_c_abi() {
        let cap = CString::new("level").expect("capability");
        let cfg = CString::new("{}").expect("config");
        let h = kylin_audio_create(cap.as_ptr(), cfg.as_ptr());
        assert!(!h.is_null(), "create failed: {}", last_error_text());

        let pcm: Vec<u8> = (0..1600i32)
            .map(|i| {
                let phase = 2.0 * std::f64::consts::PI * 440.0 * f64::from(i) / 16000.0;
                (32767.0 * phase.sin()).round() as i16
            })
            .flat_map(|s| s.to_le_bytes())
            .collect();
        let input = KylinAudioBuffer {
            data: pcm.as_ptr(),
            bytes: pcm.len(),
            sample_rate: 16000,
            channels: 1,
            encoding: 0,
        };
        let mut out = empty_result();
        assert_eq!(kylin_audio_process(h, &input, &mut out), 0);
        assert!(out.data.is_null());
        assert_eq!(out.bytes, 0);
        assert_eq!(out.sample_rate, 16000);
        let meta = unsafe { CStr::from_ptr(out.meta_json) }
            .to_string_lossy()
            .into_owned();
        assert!(meta.contains("\"peak_dbfs\":"), "{meta}");
        assert!(meta.contains("\"rms_dbfs\":"), "{meta}");
        assert!(meta.contains("\"true_peak_dbfs\":"), "{meta}");
        assert!(meta.contains("\"clipping_samples\":"), "{meta}");
        assert!(meta.contains("\"clipping_ratio\":"), "{meta}");
        assert!(meta.contains("\"dc_offset\":"), "{meta}");
        assert!(meta.contains("\"silent\":false"), "{meta}");
        kylin_audio_result_free(&mut out);
        kylin_audio_destroy(h);
    }

    #[test]
    fn unknown_config_field_fails_creation_with_a_clear_error() {
        let cap = CString::new("level").expect("capability");
        let cfg = CString::new(r#"{"window":256}"#).expect("config");
        let h = kylin_audio_create(cap.as_ptr(), cfg.as_ptr());
        assert!(h.is_null());
        let msg = last_error_text();
        assert!(
            msg.contains("unknown config field 'window'"),
            "unexpected error: {msg}"
        );
    }

    #[test]
    fn non_object_config_fails_creation_with_a_clear_error() {
        let cap = CString::new("level").expect("capability");
        let cfg = CString::new("[]").expect("config");
        let h = kylin_audio_create(cap.as_ptr(), cfg.as_ptr());
        assert!(h.is_null());
        let msg = last_error_text();
        assert!(
            msg.contains("config must be an empty object"),
            "unexpected error: {msg}"
        );
    }

    #[test]
    fn text_input_fails_with_a_capability_prefixed_error() {
        let cap = CString::new("level").expect("capability");
        let cfg = CString::new("{}").expect("config");
        let h = kylin_audio_create(cap.as_ptr(), cfg.as_ptr());
        assert!(!h.is_null());
        let text = b"hello".to_vec();
        let input = KylinAudioBuffer {
            data: text.as_ptr(),
            bytes: text.len(),
            sample_rate: 16000,
            channels: 1,
            encoding: 2,
        };
        let mut out = empty_result();
        assert_eq!(kylin_audio_process(h, &input, &mut out), -1);
        let msg = last_error_text();
        assert!(msg.contains("level:"), "unexpected error: {msg}");
        kylin_audio_destroy(h);
    }

    #[test]
    fn streaming_is_rejected_with_the_capability_name() {
        let cap = CString::new("level").expect("capability");
        let cfg = CString::new("{}").expect("config");
        let stream = kylin_audio_stream_create(cap.as_ptr(), cfg.as_ptr());
        assert!(stream.is_null());
        let msg = last_error_text();
        assert!(
            msg.contains("capability 'level' does not support streaming"),
            "unexpected error: {msg}"
        );
    }
}

#[cfg(all(test, feature = "trim"))]
mod trim_tests {
    use super::*;

    fn last_error_text() -> String {
        let mut buf = [0 as c_char; 256];
        kylin_audio_last_error(buf.as_mut_ptr(), buf.len() as c_int);
        unsafe { CStr::from_ptr(buf.as_ptr()) }
            .to_string_lossy()
            .into_owned()
    }

    fn empty_result() -> KylinAudioResult {
        KylinAudioResult {
            data: ptr::null_mut(),
            bytes: 0,
            text: ptr::null_mut(),
            meta_json: ptr::null_mut(),
            sample_rate: 0,
            channels: 0,
            encoding: 0,
        }
    }

    /// 0.5 s silence + 0.5 s tone + 0.5 s silence at 16 kHz, as PCM S16LE.
    fn silence_tone_silence_bytes() -> Vec<u8> {
        let sr = 16000usize;
        let mut pcm = vec![0i16; sr / 2];
        pcm.extend((0..sr / 2).map(|i| {
            let phase = 2.0 * std::f64::consts::PI * 440.0 * i as f64 / 16000.0;
            (0.5 * 32767.0 * phase.sin()).round() as i16
        }));
        pcm.extend(vec![0i16; sr / 2]);
        pcm.iter().flat_map(|s| s.to_le_bytes()).collect()
    }

    #[test]
    fn unified_handle_trims_silence_through_the_c_abi() {
        let cap = CString::new("trim").expect("capability");
        let cfg = CString::new(r#"{"pad_ms":0}"#).expect("config");
        let h = kylin_audio_create(cap.as_ptr(), cfg.as_ptr());
        assert!(!h.is_null(), "create failed: {}", last_error_text());

        let pcm = silence_tone_silence_bytes();
        let input = KylinAudioBuffer {
            data: pcm.as_ptr(),
            bytes: pcm.len(),
            sample_rate: 16000,
            channels: 1,
            encoding: 0,
        };
        let mut out = empty_result();
        assert_eq!(kylin_audio_process(h, &input, &mut out), 0);
        assert!(!out.data.is_null());
        assert_eq!(out.sample_rate, 16000);
        assert_eq!(out.channels, 1);
        assert_eq!(out.encoding, 0);
        // ~0.5 s of tone kept, one VAD frame (20 ms) of slack per side.
        let kept = out.bytes / 2;
        assert!(
            (kept as i64 - 8000).abs() <= 640,
            "kept {kept} samples, expected ~8000"
        );
        let meta = unsafe { CStr::from_ptr(out.meta_json) }
            .to_string_lossy()
            .into_owned();
        assert!(meta.contains("\"start_sample\":"), "{meta}");
        assert!(meta.contains("\"end_sample\":"), "{meta}");
        assert!(meta.contains("\"original_ms\":1500"), "{meta}");
        assert!(meta.contains("\"silent\":false"), "{meta}");
        kylin_audio_result_free(&mut out);
        kylin_audio_destroy(h);
    }

    #[test]
    fn invalid_config_fails_creation_with_a_prefixed_error() {
        let cap = CString::new("trim").expect("capability");
        let cfg = CString::new(r#"{"energy_threshold":2.0}"#).expect("config");
        let h = kylin_audio_create(cap.as_ptr(), cfg.as_ptr());
        assert!(h.is_null());
        let msg = last_error_text();
        assert!(
            msg.contains("trim: 'energy_threshold' must be within 0.0..=1.0"),
            "unexpected error: {msg}"
        );
    }

    #[test]
    fn streaming_is_rejected_with_the_capability_name() {
        let cap = CString::new("trim").expect("capability");
        let cfg = CString::new("{}").expect("config");
        let stream = kylin_audio_stream_create(cap.as_ptr(), cfg.as_ptr());
        assert!(stream.is_null());
        let msg = last_error_text();
        assert!(
            msg.contains("capability 'trim' does not support streaming"),
            "unexpected error: {msg}"
        );
    }
}

#[cfg(all(test, feature = "denoise"))]
mod denoise_tests {
    use super::*;

    fn last_error_text() -> String {
        let mut buf = [0 as c_char; 256];
        kylin_audio_last_error(buf.as_mut_ptr(), buf.len() as c_int);
        unsafe { CStr::from_ptr(buf.as_ptr()) }
            .to_string_lossy()
            .into_owned()
    }

    fn empty_result() -> KylinAudioResult {
        KylinAudioResult {
            data: ptr::null_mut(),
            bytes: 0,
            text: ptr::null_mut(),
            meta_json: ptr::null_mut(),
            sample_rate: 0,
            channels: 0,
            encoding: 0,
        }
    }

    /// 0.5 s of a 440 Hz tone at 16 kHz, as PCM S16LE.
    fn tone_bytes() -> Vec<u8> {
        (0..8000)
            .flat_map(|i| {
                let phase = 2.0 * std::f64::consts::PI * 440.0 * i as f64 / 16000.0;
                ((0.5 * 32767.0 * phase.sin()).round() as i16).to_le_bytes()
            })
            .collect()
    }

    #[test]
    fn unified_handle_denoises_through_the_c_abi() {
        let cap = CString::new("denoise").expect("capability");
        let cfg = CString::new(r#"{"gain_floor_db":-12.0}"#).expect("config");
        let h = kylin_audio_create(cap.as_ptr(), cfg.as_ptr());
        assert!(!h.is_null(), "create failed: {}", last_error_text());

        let pcm = tone_bytes();
        let input = KylinAudioBuffer {
            data: pcm.as_ptr(),
            bytes: pcm.len(),
            sample_rate: 16000,
            channels: 1,
            encoding: 0,
        };
        let mut out = empty_result();
        assert_eq!(kylin_audio_process(h, &input, &mut out), 0);
        assert!(!out.data.is_null());
        // Default `output_encoding` is WAV: 44-byte header plus the same samples.
        assert_eq!(out.bytes, pcm.len() + 44);
        assert_eq!(out.sample_rate, 16000);
        assert_eq!(out.channels, 1);
        assert_eq!(out.encoding, 1);
        let meta = unsafe { CStr::from_ptr(out.meta_json) }
            .to_string_lossy()
            .into_owned();
        assert!(meta.contains("\"input_samples\":8000"), "{meta}");
        assert!(meta.contains("\"output_samples\":8000"), "{meta}");
        assert!(meta.contains("\"silent\":false"), "{meta}");
        assert!(meta.contains("\"min_gain_db\":"), "{meta}");
        kylin_audio_result_free(&mut out);
        kylin_audio_destroy(h);
    }

    #[test]
    fn invalid_config_fails_creation_with_a_prefixed_error() {
        let cap = CString::new("denoise").expect("capability");
        let cfg = CString::new(r#"{"gain_floor_db":5}"#).expect("config");
        let h = kylin_audio_create(cap.as_ptr(), cfg.as_ptr());
        assert!(h.is_null());
        let msg = last_error_text();
        assert!(
            msg.contains("denoise: 'gain_floor_db' must be within -40..=0.0"),
            "unexpected error: {msg}"
        );
    }

    #[test]
    fn streaming_is_rejected_with_the_capability_name() {
        let cap = CString::new("denoise").expect("capability");
        let cfg = CString::new("{}").expect("config");
        let stream = kylin_audio_stream_create(cap.as_ptr(), cfg.as_ptr());
        assert!(stream.is_null());
        let msg = last_error_text();
        assert!(
            msg.contains("capability 'denoise' does not support streaming"),
            "unexpected error: {msg}"
        );
    }
}

#[cfg(all(test, feature = "agc"))]
mod agc_tests {
    use super::*;

    fn last_error_text() -> String {
        let mut buf = [0 as c_char; 256];
        kylin_audio_last_error(buf.as_mut_ptr(), buf.len() as c_int);
        unsafe { CStr::from_ptr(buf.as_ptr()) }
            .to_string_lossy()
            .into_owned()
    }

    fn empty_result() -> KylinAudioResult {
        KylinAudioResult {
            data: ptr::null_mut(),
            bytes: 0,
            text: ptr::null_mut(),
            meta_json: ptr::null_mut(),
            sample_rate: 0,
            channels: 0,
            encoding: 0,
        }
    }

    /// 0.5 s of a quiet 1 kHz tone at 16 kHz, as PCM S16LE.
    fn tone_bytes() -> Vec<u8> {
        (0..8000)
            .flat_map(|i| {
                let phase = 2.0 * std::f64::consts::PI * 1000.0 * i as f64 / 16000.0;
                ((0.03 * 32767.0 * phase.sin()).round() as i16).to_le_bytes()
            })
            .collect()
    }

    #[test]
    fn unified_handle_levels_through_the_c_abi() {
        let cap = CString::new("agc").expect("capability");
        let cfg = CString::new(r#"{"target_dbfs":-20.0}"#).expect("config");
        let h = kylin_audio_create(cap.as_ptr(), cfg.as_ptr());
        assert!(!h.is_null(), "create failed: {}", last_error_text());

        let pcm = tone_bytes();
        let input = KylinAudioBuffer {
            data: pcm.as_ptr(),
            bytes: pcm.len(),
            sample_rate: 16000,
            channels: 1,
            encoding: 0,
        };
        let mut out = empty_result();
        assert_eq!(kylin_audio_process(h, &input, &mut out), 0);
        assert!(!out.data.is_null());
        // Default `output_encoding` is WAV: 44-byte header plus the same samples.
        assert_eq!(out.bytes, pcm.len() + 44);
        assert_eq!(out.sample_rate, 16000);
        assert_eq!(out.channels, 1);
        assert_eq!(out.encoding, 1);
        let meta = unsafe { CStr::from_ptr(out.meta_json) }
            .to_string_lossy()
            .into_owned();
        assert!(meta.contains("\"input_samples\":8000"), "{meta}");
        assert!(meta.contains("\"target_dbfs\":-20.0000"), "{meta}");
        assert!(meta.contains("\"output_rms_dbfs\":"), "{meta}");
        assert!(meta.contains("\"gain_max_db\":"), "{meta}");
        assert!(meta.contains("\"silent\":false"), "{meta}");
        kylin_audio_result_free(&mut out);
        kylin_audio_destroy(h);
    }

    #[test]
    fn invalid_config_fails_creation_with_a_prefixed_error() {
        let cap = CString::new("agc").expect("capability");
        let cfg = CString::new(r#"{"target_dbfs":0}"#).expect("config");
        let h = kylin_audio_create(cap.as_ptr(), cfg.as_ptr());
        assert!(h.is_null());
        let msg = last_error_text();
        assert!(
            msg.contains("agc: 'target_dbfs' must be within -60..=-3"),
            "unexpected error: {msg}"
        );
    }

    #[test]
    fn streaming_is_rejected_with_the_capability_name() {
        let cap = CString::new("agc").expect("capability");
        let cfg = CString::new("{}").expect("config");
        let stream = kylin_audio_stream_create(cap.as_ptr(), cfg.as_ptr());
        assert!(stream.is_null());
        let msg = last_error_text();
        assert!(
            msg.contains("capability 'agc' does not support streaming"),
            "unexpected error: {msg}"
        );
    }
}
