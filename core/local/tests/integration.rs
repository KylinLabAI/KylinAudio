//! Integration tests: full VAD → ASR pipeline via the public Rust API.

use kylin_asr::*;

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
/// available. Gated on `KYLINASR_WHISPER_MODEL` (CI downloads `base` via
/// `scripts/fetch_model.sh`); skipped otherwise so the default test suite
/// stays offline and hermetic.
#[test]
fn whisper_backend_runs_full_transcription() {
    let Some(model) = std::env::var("KYLINASR_WHISPER_MODEL").ok() else {
        eprintln!("SKIP: KYLINASR_WHISPER_MODEL not set");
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
