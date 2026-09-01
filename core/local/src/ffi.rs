//! Stable C ABI for KylinASR.
//!
//! Symbols: `kylin_vad_*` (VAD) and `kylin_asr_*` (ASR + combined pipeline).
//! No Rust type crosses the boundary; all handles are opaque `Box`es and all
//! strings use caller-provided buffers. Breaking any symbol requires an api.md
//! update + version bump (see `binary-distribution.md`).

use std::ffi::{c_char, c_float, c_int, CStr};
use std::ptr;

use crate::asr::{AsrConfig, AsrEngine, AsrModel, DemoAsrModel, Utterance, WhisperCppModel};
use crate::audio::AudioFrame;
use crate::vad::{Vad, VadConfig};

/// Opaque VAD engine handle.
#[repr(C)]
pub struct KylinVadHandle {
    vad: Vad,
}

/// Opaque ASR engine handle. Holds either the deterministic `DemoAsrModel`
/// (no `model_path`) or a real `WhisperCppModel` backend.
#[repr(C)]
pub struct KylinAsrHandle {
    engine: AsrEngine<Box<dyn AsrModel>>,
}

fn opt_str(p: *const c_char) -> Option<String> {
    if p.is_null() {
        return None;
    }
    unsafe { CStr::from_ptr(p).to_str().ok().map(|s| s.to_string()) }
}

/// Minimal JSON parse for `"energy_threshold": <float>` (demo config only).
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

#[no_mangle]
pub extern "C" fn kylin_vad_create(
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

#[no_mangle]
pub extern "C" fn kylin_vad_destroy(h: *mut KylinVadHandle) {
    if !h.is_null() {
        unsafe { drop(Box::from_raw(h)) };
    }
}

#[no_mangle]
pub extern "C" fn kylin_vad_detect(
    h: *mut KylinVadHandle,
    pcm: *const i16,
    num_samples: c_int,
    sample_rate: c_int,
    out_starts: *mut i64,
    out_ends: *mut i64,
    max_segments: c_int,
) -> c_int {
    if h.is_null() || pcm.is_null() || num_samples < 0 || sample_rate <= 0 {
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

/// Minimal JSON extraction helpers for the optional ASR config fields.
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

fn json_u32_field(cfg: &str, key: &str) -> Option<u32> {
    let needle = format!("\"{}\"", key);
    let pos = cfg.find(&needle)?;
    let rest = &cfg[pos + needle.len()..];
    let colon = rest.find(':')?;
    let val = rest[colon + 1..].trim_start();
    let end = val
        .find(|ch: char| !ch.is_ascii_digit())
        .unwrap_or(val.len());
    val[..end].parse::<u32>().ok()
}

// ----------------------------- ASR ---------------------------------------

#[no_mangle]
pub extern "C" fn kylin_asr_create(
    model_path: *const c_char,
    config_json: *const c_char,
) -> *mut KylinAsrHandle {
    let model: Box<dyn AsrModel> = match opt_str(model_path) {
        Some(path) if !path.is_empty() => {
            let (language, n_threads) = match opt_str(config_json) {
                Some(cfg) => (
                    json_str_field(&cfg, "language"),
                    json_u32_field(&cfg, "n_threads").unwrap_or(4),
                ),
                None => (None, 4),
            };
            match WhisperCppModel::new(&path, language.as_deref(), n_threads) {
                Ok(m) => Box::new(m),
                Err(e) => {
                    eprintln!(
                        "kylin_asr_create: failed to load whisper model '{}': {}",
                        path, e
                    );
                    return ptr::null_mut();
                }
            }
        }
        _ => Box::new(DemoAsrModel),
    };
    let engine = AsrEngine::new(AsrConfig::default(), model);
    Box::into_raw(Box::new(KylinAsrHandle { engine }))
}

#[no_mangle]
pub extern "C" fn kylin_asr_destroy(h: *mut KylinAsrHandle) {
    if !h.is_null() {
        unsafe { drop(Box::from_raw(h)) };
    }
}

#[no_mangle]
pub extern "C" fn kylin_asr_recognize(
    h: *mut KylinAsrHandle,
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

#[no_mangle]
pub extern "C" fn kylin_asr_recognize_stream(
    h: *mut KylinAsrHandle,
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
