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
    let seg = Segment { start_sample: 0, end_sample: pcm.len() };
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
