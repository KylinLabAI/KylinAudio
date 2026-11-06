#!/usr/bin/env python3
"""KylinAudio Python example — uses the thin ctypes wrapper."""
import math
import os
import sys

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "..", "wrappers", "python"))

from kylin_audio import Asr, TTS, Vad, capabilities, probe


def sine_pcm(sr, seconds, freq, amp):
    n = int(sr * seconds)
    return [int(amp * math.sin(2 * math.pi * freq * i / sr) * 32767) for i in range(n)]


def main():
    sr = 16000
    pcm = [0] * sr + sine_pcm(sr, 0.8, 440.0, 0.5) + [0] * (sr // 2)

    segs = Vad().detect(pcm, sr)
    print("VAD: %d speech segment(s)" % len(segs))

    text, timestamps, conf = Asr().recognize_stream(pcm, sr)
    print("ASR: %r (conf=%.2f, segments=%d)" % (text, conf, len(timestamps)))

    print("capabilities:", capabilities()["capabilities"], "probe(tts)=", probe("tts"))
    wav = TTS(engine="tone").synthesize("KylinAudio speaks offline.")
    print("TTS: %d WAV bytes" % len(wav))


if __name__ == "__main__":
    main()
