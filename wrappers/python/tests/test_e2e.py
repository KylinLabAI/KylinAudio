"""E2E tests: drive the real built libkylin_asr via the Python wrapper.

These are the QA-owned E2E cases (see kylin_app draft ta_plan.md). They require
the compiled cdylib staged at dist/packages/lib or target/{release,debug}
(see kylin_asr.kylin_asr._find_library).
"""
import math
import os
import sys

import pytest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
from kylin_asr import Vad, Asr  # noqa: E402


def sine_pcm(sr, seconds, freq, amp):
    n = int(sr * seconds)
    return [int(amp * math.sin(2 * math.pi * freq * i / sr) * 32767) for i in range(n)]


def test_vad_detects_speech():
    sr = 16000
    pcm = [0] * sr + sine_pcm(sr, 1.0, 440.0, 0.5) + [0] * sr
    segs = Vad().detect(pcm, sr)
    assert len(segs) >= 1
    for s, e in segs:
        assert e > s


def test_asr_recognize():
    sr = 16000
    pcm = sine_pcm(sr, 1.0, 440.0, 0.5)
    text, conf = Asr().recognize(pcm, sr)
    assert text
    assert 0.0 <= conf <= 1.0


def test_recognize_stream():
    sr = 16000
    pcm = [0] * sr + sine_pcm(sr, 0.6, 440.0, 0.5) + [0] * (sr // 2)
    text, ts, conf = Asr().recognize_stream(pcm, sr)
    assert text
    assert len(ts) >= 1
    assert 0.0 <= conf <= 1.0
