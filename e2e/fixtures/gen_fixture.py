#!/usr/bin/env python3
"""Canonical shared E2E fixture generator (sdk-wrapper-e2e-plan.md §5.1).

Every E2E sample builds this fixture in-process in its own language; this file is
the reference implementation and the checksum source of truth that any language
implementation must reproduce byte-for-byte:

    16 kHz, mono, 16-bit PCM little-endian
    0.5 s silence + 0.8 s 440 Hz tone + 0.5 s silence

The fixture is generated, never read from a file, so a sample has no data
dependency. `e2e/contract.json` carries the expected sample/byte count and the
sha256 of both the raw PCM and the WAV container.

Usage:
    python e2e/fixtures/gen_fixture.py
    python e2e/fixtures/gen_fixture.py --out "$TEMP/kylin-e2e-fixture.pcm"
    python e2e/fixtures/gen_fixture.py --out "$TEMP/kylin-e2e-fixture.wav" --wav
"""
from __future__ import annotations

import argparse
import hashlib
import io
import json
import math
import struct
import wave

SAMPLE_RATE = 16000
CHANNELS = 1
SAMPLE_WIDTH = 2  # bytes per sample
ENCODING_TAG = 0  # KYLIN_AUDIO_ENCODING_PCM_S16LE
AMPLITUDE = 0.5
SILENCE_SECONDS = 0.5
TONE_SECONDS = 0.8
TONE_HZ = 440.0

SILENCE_SAMPLES = int(SAMPLE_RATE * SILENCE_SECONDS)  # 8000
TONE_SAMPLES = int(SAMPLE_RATE * TONE_SECONDS)  # 12800
TOTAL_SAMPLES = 2 * SILENCE_SAMPLES + TONE_SAMPLES  # 28800
DURATION_MS = int((TOTAL_SAMPLES / SAMPLE_RATE) * 1000)  # 1800


def _clip(value: float) -> int:
    return max(-32768, min(32767, int(value)))


def _tone_samples(count: int = TONE_SAMPLES) -> list:
    return [
        _clip(AMPLITUDE * math.sin(2.0 * math.pi * TONE_HZ * i / SAMPLE_RATE) * 32767)
        for i in range(count)
    ]


def generate_s16le() -> bytes:
    """Return the canonical fixture as raw PCM S16LE bytes."""
    samples = [0] * SILENCE_SAMPLES + _tone_samples() + [0] * SILENCE_SAMPLES
    return b"".join(struct.pack("<h", sample) for sample in samples)


def generate_wav(pcm: bytes = None) -> bytes:
    """Wrap `pcm` (default: canonical) in a canonical RIFF/WAVE container."""
    if pcm is None:
        pcm = generate_s16le()
    buffer = io.BytesIO()
    with wave.open(buffer, "wb") as writer:
        writer.setnchannels(CHANNELS)
        writer.setsampwidth(SAMPLE_WIDTH)
        writer.setframerate(SAMPLE_RATE)
        writer.writeframes(pcm)
    return buffer.getvalue()


def metadata() -> dict:
    """Return the fixture description used by `e2e/contract.json` and tests."""
    pcm = generate_s16le()
    wav = generate_wav(pcm)
    return {
        "sample_rate": SAMPLE_RATE,
        "channels": CHANNELS,
        "encoding": "pcm_s16le",
        "encoding_tag": ENCODING_TAG,
        "amplitude": AMPLITUDE,
        "silence_seconds": SILENCE_SECONDS,
        "tone_hz": TONE_HZ,
        "tone_seconds": TONE_SECONDS,
        "samples": TOTAL_SAMPLES,
        "bytes": len(pcm),
        "duration_ms": DURATION_MS,
        "sha256": hashlib.sha256(pcm).hexdigest(),
        "wav_header_bytes": len(wav) - len(pcm),
        "wav_sha256": hashlib.sha256(wav).hexdigest(),
    }


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description="Generate the shared KylinAudio E2E fixture")
    parser.add_argument(
        "--out",
        help="optional output path (raw PCM, or a WAV container with --wav); "
             "write it outside the repository tree",
    )
    parser.add_argument(
        "--wav",
        action="store_true",
        help="write a WAV container instead of raw PCM (only meaningful with --out)",
    )
    args = parser.parse_args(argv)

    pcm = generate_s16le()
    if args.out:
        payload = generate_wav(pcm) if args.wav else pcm
        with open(args.out, "wb") as handle:
            handle.write(payload)
    print(json.dumps(metadata(), sort_keys=True))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
