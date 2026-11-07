//! Integration tests: full VAD → ASR pipeline via the public Rust API.

// These tests exercise every capability at once, so a pruned
// (`--feature vad,tts`) test build compiles this target empty instead of failing.
#![cfg(all(feature = "vad", feature = "asr", feature = "tts"))]

use kylin_audio::*;

fn sine_pcm(sr: u32, seconds: f32, freq: f32, amp: f32) -> Vec<i16> {
    let n = (sr as f32 * seconds) as usize;
    (0..n)
        .map(|i| {
            let t = i as f32 / sr as f32;
            (amp * (2.0 * std::f32::consts::PI * freq * t).sin() * 32767.0) as i16
        })
        .collect()
}

#[test]
fn vad_finds_speech_in_tone() {
    let sr = 16000u32;
    let mut pcm = vec![0i16; sr as usize]; // 1s silence
    pcm.extend(sine_pcm(sr, 1.0, 440.0, 0.5)); // 1s tone
    pcm.extend(vec![0i16; sr as usize]); // 1s silence
    let frame = AudioFrame::from_i16(&pcm, sr);
    let vad = Vad::new(VadConfig::default());
    let segs = vad.detect(&frame);
    assert!(!segs.is_empty(), "expected at least one speech segment");
    for s in &segs {
        assert!(s.end_sample > s.start_sample);
    }
}

#[test]
fn asr_recognize_returns_text_and_confidence() {
    let sr = 16000u32;
    let pcm = sine_pcm(sr, 1.0, 440.0, 0.5);
    let frame = AudioFrame::from_i16(&pcm, sr);
    let engine = AsrEngine::new(AsrConfig::default(), DemoAsrModel);
    let seg = Segment {
        start_sample: 0,
        end_sample: pcm.len(),
    };
    let utt = engine.recognize_segment(&frame, &seg);
    assert!(!utt.text.is_empty());
    assert!((0.0..=1.0).contains(&utt.confidence));
}

#[test]
fn full_pipeline_stream_aligns_utterances_and_segments() {
    let sr = 16000u32;
    let mut pcm = vec![0i16; sr as usize];
    pcm.extend(sine_pcm(sr, 0.6, 440.0, 0.5));
    pcm.extend(vec![0i16; sr as usize / 2]);
    let frame = AudioFrame::from_i16(&pcm, sr);
    let engine = AsrEngine::new(AsrConfig::default(), DemoAsrModel);
    let segs = engine.vad().detect(&frame);
    let utts = engine.recognize(&frame, &segs);
    assert_eq!(utts.len(), segs.len());
    for u in &utts {
        assert!(!u.text.is_empty());
    }
}

/// P1 smoke: run the real whisper.cpp backend end-to-end when a model is
/// available. Gated on `KYLINAUDIO_WHISPER_MODEL` (CI downloads `base` via
/// `scripts/fetch_model.sh`); skipped otherwise so the default test suite
/// stays offline and hermetic.
#[test]
fn whisper_backend_runs_full_transcription() {
    let Some(model) = std::env::var("KYLINAUDIO_WHISPER_MODEL").ok() else {
        eprintln!("SKIP: KYLINAUDIO_WHISPER_MODEL not set");
        return;
    };
    let m = WhisperCppModel::new(&model, Some("zh"), 4).expect("load whisper model");
    let sr = 16000u32;
    let pcm = sine_pcm(sr, 1.0, 440.0, 0.5);
    let (text, conf) = m.recognize_pcm(&pcm, sr);
    assert!(
        !text.is_empty(),
        "whisper backend returned empty text for non-silent input"
    );
    assert!(
        (0.0..=1.0).contains(&conf),
        "confidence out of range: {conf}"
    );
    // whisper always returns a full pipeline result for a valid model + audio.
    assert!(text.len() < pcm.len());
}

/// P2: the privacy-first default chain is `[Local]` only — never an automatic
/// cloud fallback — and `Local` is the only currently-available backend.
#[test]
fn backend_probe_and_default_chain() {
    let cfg = AsrConfig::default();
    assert_eq!(
        cfg.preferred,
        vec![BackendKind::Local],
        "privacy-first default chain must be [Local] with no cloud fallback"
    );
    assert_eq!(cfg.active_backend(), Some(BackendKind::Local));
    assert_eq!(backend_status(BackendKind::Local), BackendStatus::Available);
    assert_eq!(
        backend_status(BackendKind::System),
        BackendStatus::Unavailable
    );
    assert_eq!(
        backend_status(BackendKind::Cloud),
        BackendStatus::Unavailable
    );

    // A chain starting with an unavailable provider falls through to Local.
    let cfg2 = AsrConfig {
        preferred: vec![BackendKind::System, BackendKind::Cloud, BackendKind::Local],
        ..AsrConfig::default()
    };
    assert_eq!(cfg2.active_backend(), Some(BackendKind::Local));
}

/// P2: `min_confidence` filters low-confidence segments out of the result.
#[test]
fn min_confidence_filters_low_confidence() {
    let sr = 16000u32;
    let pcm = sine_pcm(sr, 1.0, 440.0, 0.5);
    let frame = AudioFrame::from_i16(&pcm, sr);

    // Keep everything (default).
    let engine = AsrEngine::new(AsrConfig::default(), DemoAsrModel);
    let segs = engine.vad().detect(&frame);
    let utts_all = engine.recognize(&frame, &segs);
    assert!(!utts_all.is_empty());

    // Filter everything (Demo confidence is < 1.0).
    let engine_strict = AsrEngine::new(
        AsrConfig {
            min_confidence: 1.0,
            ..AsrConfig::default()
        },
        DemoAsrModel,
    );
    let utts_none = engine_strict.recognize(&frame, &segs);
    assert!(
        utts_none.is_empty(),
        "min_confidence=1.0 must filter all Demo segments"
    );
}

/// P2: `Utterance` carries an `end_ms` (KylinAudio `AsrSegment.endSec` contract).
#[test]
fn utterance_reports_end_ms() {
    let sr = 16000u32;
    let pcm = sine_pcm(sr, 1.0, 440.0, 0.5);
    let frame = AudioFrame::from_i16(&pcm, sr);
    let engine = AsrEngine::new(AsrConfig::default(), DemoAsrModel);
    let seg = Segment {
        start_sample: 0,
        end_sample: pcm.len(),
    };
    let utt = engine.recognize_segment(&frame, &seg);
    assert!(utt.end_ms >= utt.start_ms);
    assert_eq!(utt.end_ms, (pcm.len() as u64 * 1000) / sr as u64);
}

/// P2: `language()` reports the configured recognizer language ("auto" unset).
#[test]
fn language_reports_configured_or_auto() {
    let engine = AsrEngine::new(AsrConfig::default(), DemoAsrModel);
    assert_eq!(engine.language(), "auto");
    let engine_zh = AsrEngine::new(
        AsrConfig {
            language: Some("zh".to_string()),
            ..AsrConfig::default()
        },
        DemoAsrModel,
    );
    assert_eq!(engine_zh.language(), "zh");
}

// ----------------------------- P4 streaming ------------------------------

/// P4: streaming is chunk-invariant — feeding in small chunks (PlaybackCapture
/// 1024-frame blocks) produces the same finalize result as feeding the whole
/// buffer at once, and partials fire before finalize.
#[test]
fn stream_finalize_is_chunk_invariant() {
    let sr = 16000u32;
    let mut pcm = vec![0i16; sr as usize / 2];
    pcm.extend(sine_pcm(sr, 1.0, 440.0, 0.5));
    pcm.extend(vec![0i16; sr as usize / 2]);

    // Whole-buffer feed + finalize.
    let mut whole = WhisperStream::new("", StreamConfig::default()).unwrap();
    whole.feed(&pcm, sr);
    let whole_res = whole.finalize();

    // Chunked feed (1024-sample blocks) + finalize.
    let mut chunked = WhisperStream::new("", StreamConfig::default()).unwrap();
    let mut saw_partial = false;
    for chunk in pcm.chunks(1024) {
        let (partial, _conf) = chunked.feed(chunk, sr);
        if !partial.is_empty() {
            saw_partial = true;
        }
    }
    assert!(saw_partial, "expected at least one partial before finalize");
    let chunked_res = chunked.finalize();

    assert_eq!(whole_res.full_text(), chunked_res.full_text());
    assert_eq!(whole_res.segments.len(), chunked_res.segments.len());
    assert!(
        chunked_res
            .full_text()
            .starts_with("kylin-audio-demo-stream://tokens/"),
        "unexpected demo stream text: {:?}",
        chunked_res.full_text()
    );
}

/// P4: a stream can be reused — after finalize, feeding new audio starts a
/// fresh utterance (the old buffer is cleared).
#[test]
fn stream_finalize_resets_for_reuse() {
    let sr = 16000u32;
    let mut stream = WhisperStream::new("", StreamConfig::default()).unwrap();
    let first = sine_pcm(sr, 0.8, 440.0, 0.5);
    stream.feed(&first, sr);
    let r1 = stream.finalize();
    assert!(!r1.full_text().is_empty());

    // Finalize cleared the buffer; a second utterance produces its own result.
    let second = sine_pcm(sr, 0.6, 440.0, 0.5);
    stream.feed(&second, sr);
    let r2 = stream.finalize();
    assert!(!r2.full_text().is_empty());
    assert_eq!(
        r2.duration_ms,
        (second.len() as u64 * 1000) / sr as u64,
        "second utterance must reflect only the newly-fed audio"
    );
}

/// P4 regression: partials refresh on the fixed hop only. A sub-hop chunk fed
/// after a run must NOT re-run the recognizer (that would grow the demo token
/// count and change the partial text); a new full hop must refresh it.
#[test]
fn stream_partial_refreshes_on_hop_only() {
    let sr = 16000u32;
    let mut stream = WhisperStream::new("", StreamConfig::default()).unwrap();
    // Default hop = 480 ms = 7680 samples at 16 kHz.
    let hop = (480 * sr as usize) / 1000;

    // First chunk reaches the hop -> run -> partial becomes non-empty.
    let full_hop = sine_pcm(sr, (hop as f32 + 400.0) / sr as f32, 440.0, 0.5);
    let (p1, _) = stream.feed(&full_hop, sr);
    assert!(!p1.is_empty(), "first hop must produce a partial");

    // A sub-hop chunk of active audio must NOT re-run; re-running would grow
    // the token count and change the text.
    let sub_hop = sine_pcm(sr, 2000.0 / sr as f32, 440.0, 0.5);
    let (p2, _) = stream.feed(&sub_hop, sr);
    assert_eq!(p2, p1, "sub-hop feed must not refresh the partial");

    // After another full hop the partial refreshes (more audio -> more tokens).
    let (p3, _) = stream.feed(&full_hop, sr);
    assert_ne!(p3, p1, "a new hop must refresh the partial");

    let _ = stream.finalize();
}

/// P4: the online VAD stream detects the same speech region as the batch Vad.
#[test]
fn vad_stream_online_matches_batch_segments() {
    let sr = 16000u32;
    let mut pcm = vec![0i16; sr as usize / 2];
    pcm.extend(sine_pcm(sr, 1.0, 440.0, 0.5));
    pcm.extend(vec![0i16; sr as usize / 2]);

    let frame = AudioFrame::from_i16(&pcm, sr);
    let batch = Vad::new(VadConfig::default()).detect(&frame);
    assert!(!batch.is_empty());

    let mut online = VadStream::new(VadConfig::default());
    let mut events = Vec::new();
    for chunk in pcm.chunks(1024) {
        events.extend(online.feed(chunk, sr));
    }
    let closed: Vec<_> = events
        .iter()
        .filter(|e| e.end_sample >= 0)
        .copied()
        .collect();
    assert!(
        !closed.is_empty(),
        "online VAD must report a speech event: {events:?}"
    );
    // The online span must overlap the batch-detected speech region.
    let first = closed[0];
    let batch_start = batch[0].start_sample as i64;
    let batch_end = batch.last().unwrap().end_sample as i64;
    assert!(
        first.start_sample < batch_end && first.end_sample > batch_start,
        "online span [{}, {}] must overlap batch [{batch_start}, {batch_end}]",
        first.start_sample,
        first.end_sample
    );
}
