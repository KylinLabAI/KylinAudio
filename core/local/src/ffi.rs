//! Stable C ABI for KylinASR.
//!
//! Symbols: `kylin_vad_*` (VAD) and `kylin_asr_*` (ASR + combined pipeline).
//! No Rust type crosses the boundary; all handles are opaque `Box`es and all
//! strings use caller-provided buffers. Breaking any symbol requires an api.md
//! update + version bump (see `binary-distribution.md`).

use std::ffi::{c_char, c_float, c_int, CStr};
use std::ptr;

use crate::asr::{
    backend_status, AsrConfig, AsrEngine, AsrModel, BackendKind, DemoAsrModel, Utterance,
    WhisperCppModel,
};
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

/// A single recognized segment (RecXia `AsrSegment`), returned by
/// `kylin_asr_recognize_v2`. Caller-provided fixed-size text buffer.
#[repr(C)]
#[derive(Clone, Copy)]
pub struct KylinSegment {
    pub text: [c_char; KYLIN_SEGMENT_TEXT_CAP],
    pub start_ms: i64,
    pub end_ms: i64,
    pub confidence: c_float,
}

pub const KYLIN_SEGMENT_TEXT_CAP: usize = 256;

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

fn json_f32_field(cfg: &str, key: &str) -> Option<f32> {
    let needle = format!("\"{}\"", key);
    let pos = cfg.find(&needle)?;
    let rest = &cfg[pos + needle.len()..];
    let colon = rest.find(':')?;
    let val = rest[colon + 1..].trim_start();
    let end = val
        .find(|ch: char| !ch.is_ascii_digit() && ch != '.')
        .unwrap_or(val.len());
    val[..end].parse::<f32>().ok()
}

/// Parse `"preferred": ["local", "cloud"]` into an ordered `BackendKind` chain.
/// Unknown names are skipped; an absent/empty array yields `None`.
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

#[no_mangle]
pub extern "C" fn kylin_asr_create(
    model_path: *const c_char,
    config_json: *const c_char,
) -> *mut KylinAsrHandle {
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
    let mut config = AsrConfig {
        language: language.clone(),
        min_confidence,
        ..AsrConfig::default()
    };
    if let Some(p) = preferred {
        config.preferred = p;
    }
    let engine = AsrEngine::new(config, model);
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

/// Backend availability (RecXia `availability()`), per `BackendKind`.
/// `backend` is a `KYLIN_BACKEND_*` value; returns `BackendStatus` as `int`,
/// or -2 for an invalid kind.
#[no_mangle]
pub extern "C" fn kylin_asr_probe(backend: c_int) -> c_int {
    match BackendKind::from_i32(backend) {
        Some(kind) => backend_status(kind) as c_int,
        None => -2,
    }
}

/// V2 recognize (RecXia `AsrResult` contract): VAD -> recognize each segment,
/// returning `language`, total `duration_ms`, and a caller-provided
/// `KylinSegment` array. Segments below `config.min_confidence` are filtered.
/// Returns the number of segments written (>= 0), -1 if the language was
/// truncated, -2 on invalid arguments.
#[no_mangle]
pub extern "C" fn kylin_asr_recognize_v2(
    h: *mut KylinAsrHandle,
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

#[cfg(test)]
mod tests {
    use super::*;
    use crate::asr::BackendStatus;

    fn demo_handle() -> *mut KylinAsrHandle {
        let model: Box<dyn AsrModel> = Box::new(DemoAsrModel);
        let engine = AsrEngine::new(AsrConfig::default(), model);
        Box::into_raw(Box::new(KylinAsrHandle { engine }))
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
            kylin_asr_probe(BackendKind::Local as c_int),
            BackendStatus::Available as c_int
        );
        assert_eq!(
            kylin_asr_probe(BackendKind::System as c_int),
            BackendStatus::Unavailable as c_int
        );
        assert_eq!(
            kylin_asr_probe(BackendKind::Cloud as c_int),
            BackendStatus::Unavailable as c_int
        );
        assert_eq!(kylin_asr_probe(99), -2);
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
        let n = kylin_asr_recognize_v2(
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
        let h = Box::into_raw(Box::new(KylinAsrHandle { engine }));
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
        let n = kylin_asr_recognize_v2(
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
        let n = kylin_asr_recognize_v2(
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
        let bad = kylin_asr_recognize_v2(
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
}
