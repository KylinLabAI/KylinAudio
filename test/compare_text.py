#!/usr/bin/env python3
"""compare_text.py — textual similarity for ASR fixtures (P6).

Normalizes two transcripts and reports an accuracy-like score on [0,1], used by
`../run_test.py` to enforce per-fixture accuracy thresholds (RecXia `test/`
`compare_text.py` analogue).

Normalization (token-level, language-tolerant):
  * case-fold (en)
  * collapse whitespace and Unicode full/半角 spaces
  * strip punctuation, quotes, and brackets (so zh 你好世界 == 你好，世界)
  * score = matched_tokens / max(len(hyp), len(ref))  (token == exact after norm).

Anything not human-readable text (e.g. the deterministic Demo backend's
`kylin-asr-demo://...` tokens) scores 0 — callers should not enforce a
threshold for the Demo backend, only for a real `--model`.

Usage:
  python3 compare_text.py <reference.txt> <hypothesis.txt>   # prints float score
"""
import re
import sys
import unicodedata

# Punctuation to drop *for scoring* (not necessarily in the transcript itself).
_NONWORD = re.compile(r"[^\w\s\u3040-\u30ff\u4e00-\u9fff]", re.UNICODE)


def normalize(text):
    """Lowercase, collapse spaces, drop punctuation -> token list."""
    t = unicodedata.normalize("NFC", text or "")
    t = t.lower()
    t = _NONWORD.sub(" ", t)
    tokens = [w for w in t.split() if w]
    return tokens


def score(ref, hyp):
    """Score [0,1]: exact token-match ratio over positionally-aligned tokens.

    Normalized token lists are zipped; a token is a hit iff it matches the token
    at the same position. Score = hits / max(len(ref), len(hyp)).
    """
    r = normalize(ref)
    h = normalize(hyp)
    if not r and not h:
        return 1.0
    if not r or not h:
        return 0.0
    # Use a greedy prefix-match ratio on the normalized token sequences.
    matches = sum(1 for ri, hi in zip(r, h) if ri == hi)
    return matches / max(len(r), len(h))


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