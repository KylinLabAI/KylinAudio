//! CTC greedy decoding over acoustic-model logits.

/// Greedy CTC decode.
///
/// `logits` is layout `[time][class]`; `blank` is the blank class index. Consecutive
/// repeats and blanks are collapsed, producing the decoded token string and the mean
/// per-step confidence. Real models call this after inference.
pub fn ctc_greedy(logits: &[Vec<f32>], blank: usize) -> (String, f32) {
    let mut out = String::new();
    let mut prev = blank;
    let mut conf_sum = 0.0f32;
    let mut conf_n: u32 = 0;

    for t in logits {
        let (best_idx, best_val) = t
            .iter()
            .enumerate()
            .max_by(|a, b| a.1.partial_cmp(b.1).unwrap())
            .unwrap();
        if best_idx != blank && best_idx != prev {
            if let Some(ch) = char::from_u32(best_idx as u32) {
                out.push(ch);
            }
        }
        prev = best_idx;
        conf_sum += *best_val;
        conf_n += 1;
    }

    let conf = if conf_n > 0 {
        conf_sum / conf_n as f32
    } else {
        0.0
    };
    (out, conf)
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn collapses_blanks_and_repeats() {
        // classes: 0=blank, 1 and 2 are emission classes (mapped to their codepoint)
        let logits = vec![
            vec![0.9, 0.05, 0.05],  // blank
            vec![0.1, 0.8, 0.1],    // class 1
            vec![0.1, 0.85, 0.05],  // class 1 (repeat -> collapsed)
            vec![0.1, 0.05, 0.85],  // class 2
            vec![0.95, 0.03, 0.02], // blank
        ];
        let (s, c) = ctc_greedy(&logits, 0);
        assert_eq!(s, "\u{1}\u{2}");
        assert!(c > 0.0);
    }
}
