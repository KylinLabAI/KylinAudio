#!/usr/bin/env python3
"""Regenerate the deterministic TTS regression fixture under ``test/fixtures/tts/``.

The ``tone`` engine is the core's test-only synthesizer: the same text and sample
rate always produce the same frame count, so ``test/test_tts_fixture.py`` can pin
the structure (decodability, sample rate, duration) without pinning platform float
bits.

Requires a built native library — point ``KYLINAUDIO_LIB`` at it, or build first:

    python3 test/fixtures/gen_tts_fixture.py
"""

import io
import json
import sys
import wave
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(REPO_ROOT / "wrappers" / "python"))

import kylin_audio  # noqa: E402

TEXT = "hello world"
SAMPLE_RATE = 16000
CASE = "tts_short"
OUT = Path(__file__).resolve().parent / "tts"


def main():
    OUT.mkdir(parents=True, exist_ok=True)
    wav = kylin_audio.TTS(engine="tone", sample_rate=SAMPLE_RATE).synthesize(TEXT)
    (OUT / (CASE + ".txt")).write_text(TEXT + "\n", encoding="utf-8")
    (OUT / (CASE + ".wav")).write_bytes(wav)
    with wave.open(io.BytesIO(wav), "rb") as f:
        manifest = {
            CASE: {
                "text_file": CASE + ".txt",
                "reference_wav": CASE + ".wav",
                "engine": "tone",
                "sample_rate": f.getframerate(),
                "channels": f.getnchannels(),
                "sample_width": f.getsampwidth(),
                "frames": f.getnframes(),
                "duration_ms": round(f.getnframes() * 1000 / f.getframerate()),
            }
        }
    (OUT / "manifest.json").write_text(
        json.dumps(manifest, indent=2) + "\n", encoding="utf-8"
    )
    print("wrote %s" % (OUT / "manifest.json"))


if __name__ == "__main__":
    main()
