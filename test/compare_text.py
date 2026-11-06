#!/usr/bin/env python3
"""compare_text.py — textual similarity for ASR fixtures (P6 / GC-P2).

Normalizes two transcripts and reports an accuracy-like score on [0,1], used by
`../run_test.py` to enforce per-fixture accuracy thresholds (KylinAudio `test/`
`compare_text.py` analogue).

Normalization (token-level, language-tolerant):
  * case-fold (en)
  * collapse whitespace and Unicode full/半角 spaces
  * strip punctuation, quotes, and brackets (so zh 你好世界 == 你好，世界)
  * split CJK characters into single-char tokens (char-level scoring is the zh
    convention; zh has no spaces so word tokens are ill-defined)

Scoring (GC-P2): score = LCS(ref, hyp) / len(ref) — longest-common-subsequence
token recall against the reference. Unlike strict positional matching, this
tolerates the insertions whisper produces (hallucinated filler, extra
punctuation splits) while still rewarding ordered, correct transcription;
missed or mis-recognized reference tokens lower the score 1:1. Extra
hypothesis tokens do not penalize the score (recall-oriented by design: the
gate detects *lost* reference content, not verbosity).

Anything not human-readable text (e.g. the deterministic Demo backend's
`kylin-audio-demo://...` tokens) scores 0 — callers should not enforce a
threshold for the Demo backend, only for a real `--model`.

Usage:
  python3 compare_text.py <reference.txt> <hypothesis.txt>   # prints float score
"""
import re
import sys
import unicodedata

# Punctuation to drop *for scoring* (not necessarily in the transcript itself).
_NONWORD = re.compile(r"[^\w\s\u3040-\u30ff\u4e00-\u9fff]", re.UNICODE)
# CJK (kana + ideographs): split each char into its own token before matching.
_CJK = re.compile(r"([\u3040-\u30ff\u4e00-\u9fff])")


def normalize(text):
    """Lowercase, drop punctuation, char-split CJK -> token list."""
    t = unicodedata.normalize("NFC", text or "")
    t = t.lower()
    t = _NONWORD.sub(" ", t)
    t = _CJK.sub(r" \1 ", t)
    return [w for w in t.split() if w]


def _lcs_len(a, b):
    """Length of the longest common subsequence (O(len(a) * len(b)) DP)."""
    if not a or not b:
        return 0
    prev = [0] * (len(b) + 1)
    for x in a:
        cur = [0]
        for j, y in enumerate(b, 1):
            cur.append(prev[j - 1] + 1 if x == y else max(prev[j], cur[j - 1]))
        prev = cur
    return prev[-1]


def score(ref, hyp):
    """Score [0,1]: LCS token recall of the hypothesis against the reference.

    See module docstring — recall-oriented (denominator len(ref)) so inserted
    hypothesis tokens never zero out an otherwise correct transcription.
    """
    r = normalize(ref)
    h = normalize(hyp)
    if not r and not h:
        return 1.0
    if not r or not h:
        return 0.0
    return _lcs_len(r, h) / len(r)


def main():
    if len(sys.argv) != 3:
        print(__doc__)
        return 2
    with open(sys.argv[1], encoding="utf-8") as f:
        ref = f.read()
    with open(sys.argv[2], encoding="utf-8") as f:
        hyp = f.read()
    print("%.3f" % score(ref, hyp))
    return 0


if __name__ == "__main__":
    sys.exit(main())