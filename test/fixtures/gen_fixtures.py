#!/usr/bin/env python3
"""Generate deterministic synthetic PCM fixtures for offline E2E tests.

Produces 16-bit mono PCM at 16 kHz: silence + tone + silence, so VAD/ASR can be
exercised with zero network and zero model download.
"""
import math
import os
import struct
import wave

OUT = os.path.join(os.path.dirname(__file__), "speech_16k.wav")
SR = 16000


def write_wav(path, pcm):
    with wave.open(path, "w") as w:
        w.setnchannels(1)
        w.setsampwidth(2)
        w.setframerate(SR)
        w.writeframes(b"".join(struct.pack("<h", x) for x in pcm))


def main():
    silence = [0] * SR
    tone = [
        int(0.5 * math.sin(2 * math.pi * 440.0 * i / SR) * 32767)
        for i in range(int(SR * 0.8))
    ]
    pcm = silence + tone + [0] * (SR // 2)
    write_wav(OUT, [max(-32768, min(32767, x)) for x in pcm])
    print("wrote", OUT, "(%d samples)" % len(pcm))


if __name__ == "__main__":
    main()
