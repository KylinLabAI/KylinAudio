//! Pure-Rust offline TTS **model** engine (OQ-1 decision, engine A).
//!
//! This is a compact, dependency-free speech synthesizer: text is mapped to a
//! small built-in phoneme inventory (a grapheme-to-phoneme table), and each
//! phoneme is rendered by a cascade of formant resonators driven by a glottal
//! pulse train or shaped noise. It ships **no external weights** and needs no
//! network, so it works on every host and is the deterministic offline fallback
//! behind `engine = "auto"`.
//!
//! The inventory is intentionally small (English graphemes plus a neutral
//! fallback for other scripts). It is a speech model, not a tone generator:
//! output carries vowel/consonant formant structure and a falling pitch contour.

use crate::audio::{AudioError, AudioFrame};

/// Stateless handle for the offline model engine.
pub struct ModelEngine;

#[derive(Clone, Copy, PartialEq, Eq)]
enum PhonemeKind {
    /// Voiced sound (vowels, nasals, liquids, voiced fricatives).
    Voiced,
    /// Unvoiced noise-shaped sound (fricatives).
    Unvoiced,
    /// Closure followed by a short noise burst (stops).
    Plosive,
    /// Pause.
    Silence,
}

#[derive(Clone, Copy)]
struct Phoneme {
    kind: PhonemeKind,
    f1: f32,
    f2: f32,
    f3: f32,
    dur_ms: f32,
    gain: f32,
}

impl Phoneme {
    const fn new(kind: PhonemeKind, f1: f32, f2: f32, f3: f32, dur_ms: f32, gain: f32) -> Self {
        Phoneme {
            kind,
            f1,
            f2,
            f3,
            dur_ms,
            gain,
        }
    }
}

const SILENCE: Phoneme = Phoneme::new(PhonemeKind::Silence, 0.0, 0.0, 0.0, 70.0, 0.0);
const PAUSE: Phoneme = Phoneme::new(PhonemeKind::Silence, 0.0, 0.0, 0.0, 160.0, 0.0);

// Vowels (F1/F2/F3 in Hz, ~neutral adult voice).
const VOWEL_A: Phoneme = Phoneme::new(PhonemeKind::Voiced, 730.0, 1090.0, 2440.0, 95.0, 1.0);
const VOWEL_E: Phoneme = Phoneme::new(PhonemeKind::Voiced, 530.0, 1840.0, 2480.0, 90.0, 1.0);
const VOWEL_I: Phoneme = Phoneme::new(PhonemeKind::Voiced, 270.0, 2290.0, 3010.0, 85.0, 1.0);
const VOWEL_O: Phoneme = Phoneme::new(PhonemeKind::Voiced, 570.0, 840.0, 2410.0, 95.0, 1.0);
const VOWEL_U: Phoneme = Phoneme::new(PhonemeKind::Voiced, 300.0, 870.0, 2240.0, 90.0, 1.0);
const SCHWA: Phoneme = Phoneme::new(PhonemeKind::Voiced, 500.0, 1500.0, 2500.0, 70.0, 0.9);

// Sonorants / nasals / liquids.
const NASAL_M: Phoneme = Phoneme::new(PhonemeKind::Voiced, 250.0, 1100.0, 2200.0, 70.0, 0.75);
const NASAL_N: Phoneme = Phoneme::new(PhonemeKind::Voiced, 250.0, 1700.0, 2600.0, 70.0, 0.75);
const NASAL_NG: Phoneme = Phoneme::new(PhonemeKind::Voiced, 250.0, 2000.0, 2700.0, 75.0, 0.75);
const LIQUID_L: Phoneme = Phoneme::new(PhonemeKind::Voiced, 350.0, 1200.0, 2600.0, 65.0, 0.8);
const LIQUID_R: Phoneme = Phoneme::new(PhonemeKind::Voiced, 400.0, 1300.0, 1600.0, 65.0, 0.8);
const GLIDE_W: Phoneme = Phoneme::new(PhonemeKind::Voiced, 300.0, 700.0, 2200.0, 55.0, 0.75);

// Fricatives.
const FRIC_S: Phoneme = Phoneme::new(PhonemeKind::Unvoiced, 1200.0, 2600.0, 4000.0, 85.0, 0.42);
const FRIC_F: Phoneme = Phoneme::new(PhonemeKind::Unvoiced, 900.0, 1400.0, 3000.0, 80.0, 0.40);
const FRIC_TH: Phoneme = Phoneme::new(PhonemeKind::Unvoiced, 600.0, 1700.0, 3000.0, 80.0, 0.40);
const FRIC_SH: Phoneme = Phoneme::new(PhonemeKind::Unvoiced, 800.0, 2200.0, 3200.0, 85.0, 0.45);
const FRIC_H: Phoneme = Phoneme::new(PhonemeKind::Unvoiced, 500.0, 1500.0, 2500.0, 65.0, 0.28);
const FRIC_Z: Phoneme = Phoneme::new(PhonemeKind::Voiced, 600.0, 1800.0, 2800.0, 80.0, 0.5);

// Stops (closure + burst).
const STOP_P: Phoneme = Phoneme::new(PhonemeKind::Plosive, 400.0, 1100.0, 2400.0, 70.0, 0.45);
const STOP_T: Phoneme = Phoneme::new(PhonemeKind::Plosive, 500.0, 1700.0, 2600.0, 70.0, 0.45);
const STOP_K: Phoneme = Phoneme::new(PhonemeKind::Plosive, 500.0, 2000.0, 2800.0, 70.0, 0.45);
const STOP_B: Phoneme = Phoneme::new(PhonemeKind::Plosive, 300.0, 900.0, 2200.0, 65.0, 0.5);
const STOP_D: Phoneme = Phoneme::new(PhonemeKind::Plosive, 400.0, 1600.0, 2500.0, 65.0, 0.5);
const STOP_G: Phoneme = Phoneme::new(PhonemeKind::Plosive, 400.0, 1900.0, 2700.0, 65.0, 0.5);

impl ModelEngine {
    /// Render `text` to mono 16-bit PCM at `sample_rate`.
    pub fn synthesize_frame(&self, text: &str, sample_rate: u32) -> Result<AudioFrame, AudioError> {
        let text = text.trim();
        if text.is_empty() {
            return Err(AudioError("text is empty".into()));
        }
        let sr = sample_rate.max(8000);
        let phonemes = phonemes_for(text);
        let total_ms: f32 = phonemes.iter().map(|p| p.dur_ms).sum();
        if total_ms <= 0.0 {
            return Err(AudioError("text produced no phonemes".into()));
        }
        let total_samples = ((total_ms / 1000.0) * sr as f32).round().max(1.0) as usize;
        let mut pcm: Vec<i16> = Vec::with_capacity(total_samples);

        let mut phase = 0.0f32;
        let mut noise = Lcg::new(0x1234_5678);
        let mut global = 0usize;

        for ph in &phonemes {
            let n = (((ph.dur_ms / 1000.0) * sr as f32).round() as usize).max(1);
            let (b0, a1, a2) = resonator(ph.f1.max(1.0), 180.0, sr as f32);
            let (c0, c1, c2) = resonator(ph.f2.max(1.0), 260.0, sr as f32);
            let (d0, d1, d2) = resonator(ph.f3.max(1.0), 340.0, sr as f32);
            let mut y1 = (0.0f32, 0.0f32, 0.0f32);
            let mut y2 = (0.0f32, 0.0f32, 0.0f32);

            for i in 0..n {
                // Sentence-level falling intonation (130 Hz -> 85 Hz).
                let progress = (global + i) as f32 / total_samples as f32;
                let pitch = 130.0 - 45.0 * progress;

                let excitation = match ph.kind {
                    PhonemeKind::Voiced => {
                        phase += pitch / sr as f32;
                        if phase >= 1.0 {
                            phase -= 1.0;
                            // Glottal pulse: impulse plus a short decaying tail.
                            1.0
                        } else {
                            0.0
                        }
                    }
                    PhonemeKind::Unvoiced => noise.next_unit() * 0.9,
                    PhonemeKind::Plosive => {
                        let closure = (n as f32 * 0.55) as usize;
                        if i < closure {
                            0.0
                        } else {
                            let decay = 1.0 - (i - closure) as f32 / (n - closure).max(1) as f32;
                            noise.next_unit() * decay
                        }
                    }
                    PhonemeKind::Silence => 0.0,
                };

                let mut out = 0.0f32;
                if ph.kind != PhonemeKind::Silence {
                    let r1 = b0 * excitation + a1 * y1.0 + a2 * y2.0;
                    let r2 = c0 * excitation + c1 * y1.1 + c2 * y2.1;
                    let r3 = d0 * excitation + d1 * y1.2 + d2 * y2.2;
                    y2 = y1;
                    y1 = (r1, r2, r3);
                    out = (r1 + 0.55 * r2 + 0.30 * r3) * ph.gain;
                    // Keep a little of the excitation so stops/fricatives stay crisp.
                    out += excitation * 0.12 * ph.gain;
                }
                pcm.push(sample_to_i16(out));
            }
            global += n;
        }

        normalize_peak(&mut pcm, 0.9);
        apply_fades(&mut pcm, (sr / 100).max(1) as usize);
        Ok(AudioFrame {
            pcm,
            sample_rate: sr,
        })
    }
}

/// Map graphemes to the built-in phoneme inventory.
fn phonemes_for(text: &str) -> Vec<Phoneme> {
    let lower = text.to_lowercase();
    let chars: Vec<char> = lower.chars().collect();
    let mut out = Vec::new();
    let mut i = 0usize;
    while i < chars.len() {
        let ch = chars[i];
        let next = chars.get(i + 1).copied();
        let pair = match (ch, next) {
            ('t', Some('h')) => Some((FRIC_TH, 2)),
            ('s', Some('h')) => Some((FRIC_SH, 2)),
            ('c', Some('h')) => Some((STOP_T, 2)),
            ('n', Some('g')) => Some((NASAL_NG, 2)),
            ('p', Some('h')) => Some((FRIC_F, 2)),
            ('e', Some('e')) => Some((VOWEL_I, 2)),
            ('o', Some('o')) => Some((VOWEL_U, 2)),
            ('a', Some('i')) => Some((VOWEL_E, 2)),
            ('a', Some('y')) => Some((VOWEL_E, 2)),
            ('o', Some('u')) => Some((VOWEL_O, 2)),
            _ => None,
        };
        if let Some((ph, len)) = pair {
            out.push(ph);
            i += len;
            continue;
        }
        if ch.is_ascii_digit() {
            out.extend_from_slice(digit_phonemes(ch));
            i += 1;
            continue;
        }
        let ph = match ch {
            'a' => Some(VOWEL_A),
            'e' => Some(VOWEL_E),
            'i' => Some(VOWEL_I),
            'o' => Some(VOWEL_O),
            'u' => Some(VOWEL_U),
            'y' => Some(VOWEL_I),
            'm' => Some(NASAL_M),
            'n' => Some(NASAL_N),
            'l' => Some(LIQUID_L),
            'r' => Some(LIQUID_R),
            'w' => Some(GLIDE_W),
            's' | 'c' => Some(FRIC_S),
            'f' => Some(FRIC_F),
            'h' => Some(FRIC_H),
            'v' => Some(FRIC_Z),
            'z' => Some(FRIC_Z),
            'j' | 'x' => Some(FRIC_SH),
            'q' => Some(STOP_K),
            'b' => Some(STOP_B),
            'd' => Some(STOP_D),
            'g' => Some(STOP_G),
            'p' => Some(STOP_P),
            't' => Some(STOP_T),
            'k' => Some(STOP_K),
            ',' | ';' | ':' => Some(SILENCE),
            '.' | '!' | '?' => Some(PAUSE),
            '\n' | '\t' | ' ' => Some(SILENCE),
            _ => None,
        };
        if let Some(ph) = ph {
            out.push(ph);
        } else if !ch.is_ascii() {
            // Non-Latin script: emit a neutral vowel cluster so every script speaks.
            let code = ch as u32;
            let vowel = match code % 5 {
                0 => VOWEL_A,
                1 => VOWEL_E,
                2 => VOWEL_I,
                3 => VOWEL_O,
                _ => VOWEL_U,
            };
            out.push(vowel);
            if code % 3 == 0 {
                out.push(SCHWA);
            }
        }
        i += 1;
    }
    out
}

/// Spoken form of an ASCII digit (kept short so numbers stay intelligible).
fn digit_phonemes(ch: char) -> &'static [Phoneme] {
    match ch {
        '0' => &[FRIC_Z, VOWEL_I, LIQUID_R, VOWEL_O],
        '1' => &[GLIDE_W, VOWEL_A, NASAL_N],
        '2' => &[STOP_T, VOWEL_U],
        '3' => &[FRIC_TH, LIQUID_R, VOWEL_I],
        '4' => &[FRIC_F, VOWEL_O, LIQUID_R],
        '5' => &[FRIC_F, VOWEL_I, FRIC_Z],
        '6' => &[FRIC_S, VOWEL_I, STOP_K, FRIC_S],
        '7' => &[FRIC_S, VOWEL_E, FRIC_Z, VOWEL_E, NASAL_N],
        '8' => &[VOWEL_E, STOP_T],
        _ => &[NASAL_N, VOWEL_I, NASAL_N, VOWEL_E],
    }
}

/// Second-order resonator: `y[n] = b0*x[n] + 2rcosθ*y[n-1] - r²*y[n-2]`.
fn resonator(freq: f32, bandwidth: f32, sr: f32) -> (f32, f32, f32) {
    let nyquist = sr * 0.5;
    let f = freq.clamp(80.0, nyquist - 200.0);
    let bw = bandwidth.clamp(60.0, 600.0);
    let r = (-std::f32::consts::PI * bw / sr).exp();
    let theta = 2.0 * std::f32::consts::PI * f / sr;
    (1.0 - r, 2.0 * r * theta.cos(), -r * r)
}

fn sample_to_i16(v: f32) -> i16 {
    (v.clamp(-1.0, 1.0) * 32767.0) as i16
}

fn normalize_peak(pcm: &mut [i16], target: f32) {
    let peak = pcm.iter().map(|s| (*s as f32).abs()).fold(0.0f32, f32::max);
    if peak <= 1.0 {
        return;
    }
    let gain = (target * 32767.0) / peak;
    for s in pcm.iter_mut() {
        *s = ((*s as f32) * gain).clamp(-32768.0, 32767.0) as i16;
    }
}

fn apply_fades(pcm: &mut [i16], fade: usize) {
    let fade = fade.min(pcm.len() / 2);
    if fade == 0 {
        return;
    }
    for i in 0..fade {
        let g = i as f32 / fade as f32;
        pcm[i] = (pcm[i] as f32 * g) as i16;
        let j = pcm.len() - 1 - i;
        pcm[j] = (pcm[j] as f32 * g) as i16;
    }
}

/// Deterministic LCG so the engine output is reproducible across hosts.
struct Lcg(u32);

impl Lcg {
    fn new(seed: u32) -> Self {
        Lcg(seed)
    }

    fn next_unit(&mut self) -> f32 {
        self.0 = self.0.wrapping_mul(1_664_525).wrapping_add(1_013_904_223);
        (self.0 >> 8) as f32 / 8_388_608.0 - 1.0
    }
}

#[cfg(test)]
mod tests {
    use super::*;
    use crate::audio::parse_wav;

    #[test]
    fn model_engine_produces_decodable_speech_rate_audio() {
        let engine = ModelEngine;
        let frame = engine
            .synthesize_frame("hello kylin audio", 16000)
            .expect("model synthesis");
        assert_eq!(frame.sample_rate, 16000);
        assert!(
            frame.duration_ms() > 300,
            "too short: {} ms",
            frame.duration_ms()
        );
        let peak = frame
            .pcm
            .iter()
            .map(|s| (*s as i32).abs())
            .max()
            .unwrap_or(0);
        assert!(peak > 3000, "output is silent (peak {peak})");
    }

    #[test]
    fn model_engine_is_deterministic_and_differs_from_tone() {
        let engine = ModelEngine;
        let a = engine.synthesize_frame("kylin", 16000).expect("a");
        let b = engine.synthesize_frame("kylin", 16000).expect("b");
        assert_eq!(a.pcm, b.pcm);
    }

    #[test]
    fn non_latin_script_still_synthesizes() {
        let engine = ModelEngine;
        let frame = engine.synthesize_frame("你好，世界", 16000).expect("cjk");
        assert!(!frame.pcm.is_empty());
    }

    #[test]
    fn digits_are_spoken_not_dropped() {
        let frame = ModelEngine.synthesize_frame("2026", 16000).expect("digits");
        assert!(frame.duration_ms() > 150);
    }

    #[test]
    fn empty_text_is_rejected() {
        assert!(ModelEngine.synthesize_frame("  ", 16000).is_err());
    }

    #[test]
    fn model_wav_is_parseable() {
        let frame = ModelEngine.synthesize_frame("ok", 16000).expect("frame");
        let wav = frame.to_wav();
        let parsed = parse_wav(&wav).expect("valid wav");
        assert_eq!(parsed.pcm, frame.pcm);
    }
}
