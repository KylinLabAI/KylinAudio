//! Feature extraction. Produces a compact per-window energy representation that
//! downstream models consume. Real models replace this with log-mel spectrograms;
//! the `AsrModel` trait is the integration point.

/// Per-window normalized energy features in ~[0,1].
///
/// A real implementation would compute an `n_mels`-bin log-mel spectrogram. For the
/// offline, model-free reference path we use windowed log-energy, which is enough to
/// drive `DemoAsrModel` deterministically in CI.
pub fn frame_energy(pcm: &[i16], _sample_rate: u32) -> Vec<f32> {
    let win = 160usize; // ~10ms @16k
    let mut out = Vec::new();
    if pcm.is_empty() {
        return out;
    }
    let mut i = 0;
    while i + win <= pcm.len() {
        out.push(window_log_energy(&pcm[i..i + win]));
        i += win;
    }
    if i < pcm.len() {
        out.push(window_log_energy(&pcm[i..]));
    }
    out
}

fn window_log_energy(w: &[i16]) -> f32 {
    if w.is_empty() {
        return 0.0;
    }
    let sum: f64 = w.iter().map(|&x| (x as f64) * (x as f64)).sum();
    let rms = (sum / w.len() as f64).sqrt();
    let norm = (rms / 32768.0).clamp(0.0, 1.0);
    // Map log-energy from (-inf..0] to [0,1] via a fixed floor.
    let loge = if norm > 0.0 {
        (norm as f64).ln()
    } else {
        -10.0
    };
    ((loge + 10.0) / 10.0).clamp(0.0, 1.0) as f32
}
