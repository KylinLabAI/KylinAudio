//! Example: use the KylinAudio core directly (no wrapper) on synthetic audio.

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

fn main() {
    let sr = 16000u32;
    let mut pcm = vec![0i16; sr as usize]; // silence
    pcm.extend(sine_pcm(sr, 0.8, 440.0, 0.5)); // speech
    pcm.extend(vec![0i16; sr as usize / 2]); // silence

    let frame = AudioFrame::from_i16(&pcm, sr);

    let vad = Vad::new(VadConfig::default());
    let segs = vad.detect(&frame);
    println!("VAD found {} speech segment(s)", segs.len());
    for s in &segs {
        println!(
            "  segment: [{}.{}s, {}.{}s]",
            s.start_sample / sr as usize,
            (s.start_sample % sr as usize) * 1000 / sr as usize,
            s.end_sample / sr as usize,
            (s.end_sample % sr as usize) * 1000 / sr as usize
        );
    }

    let engine = AsrEngine::new(AsrConfig::default(), DemoAsrModel);
    let utts = engine.recognize(&frame, &segs);
    println!("ASR recognized {} utterance(s):", utts.len());
    for u in &utts {
        println!("  [{}ms] {} (conf={:.2})", u.start_ms, u.text, u.confidence);
    }
}
