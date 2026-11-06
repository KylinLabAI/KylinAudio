#!/usr/bin/env python3
"""Generate deterministic test fixtures for the KylinAudio test infra (P6).

Produces 16-bit mono PCM WAVs at 16 kHz for `{zh,en} x {short,multi}`, each with a
matching `{lang}_{length}.txt` reference annotation (the intended human
transcription, used by `../run_test.py` when a real ASR backend with
``--model`` is configured).

The WAVs are synthetic (silence + tone bursts + silence), so they are fully
hermetic — no network, no real speech, no model download. They exercise the
VAD/ASR plumbing end-to-end; the reference `.txt` documents the *target*
transcript for benchmarking a real model on real speech later.

Run:  python3 test/fixtures/gen_fixtures.py
Outputs into this directory (committed so `run_test.py` is self-contained):
  zh_short.wav / zh_short.txt, en_short.wav / en_short.txt,
  zh_multi.wav / zh_multi.txt, en_multi.wav / en_multi.txt
"""
import math
import os
import struct
import wave

SR = 16000
AMP = 0.5
FREQS = {"zh": 440.0, "en": 523.25}  # A4 / C5 — distinct per lang so audio differs
# Human-readable target transcripts for a real model (informational; the offline
# Demo backend returns deterministic tokens and is benchmarked as a plumbing run).
TRANSCRIPT = {
    "zh_short": "你好世界",
    "en_short": "hello world",
    "zh_multi": "你好世界 测试语音 结束",
    "en_multi": "hello world speech test done",
}


def _clip(x):
    return max(-32768, min(32767, int(x)))


def _tone(secs, freq):
    n = int(SR * secs)
    return [_clip(AMP * math.sin(2 * math.pi * freq * i / SR) * 32767) for i in range(n)]


def write_wav(path, pcm):
    with wave.open(path, "w") as w:
        w.setnchannels(1)
        w.setsampwidth(2)
        w.setframerate(SR)
        w.writeframes(b"".join(struct.pack("<h", s) for s in pcm))


def main():
    out_dir = os.path.dirname(os.path.abspath(__file__))
    for lang in ("zh", "en"):
        freq = FREQS[lang]
        specs = {
            # (filename, silence_s, [ (tone_secs, ...), ... ])
            "short": ("short", 0.5, [(0.8,)]),
            "multi": ("multi", 0.3, [(0.6,), (0.5,), (0.6,)]),
        }
        for length, (lbl, silence_s, tones) in specs.items():
            # silence + each tone burst, separated by 0.2s gaps.
            pcm = []
            pcm += [0] * int(SR * silence_s)
            for i, (tse, ) in enumerate(tones):
                if i > 0:
                    pcm += [0] * int(SR * 0.2)
                pcm += _tone(tse, freq)
            pcm += [0] * int(SR * 0.3)
            stem = "%s_%s" % (lang, lbl)
            write_wav(os.path.join(out_dir, stem + ".wav"), pcm)
            with open(os.path.join(out_dir, stem + ".txt"), "w") as f:
                f.write(TRANSCRIPT[stem] + "\n")
            print("wrote %s.wav (+ %s.txt)  %d samples" % (stem, stem, len(pcm)))


if __name__ == "__main__":
    main()