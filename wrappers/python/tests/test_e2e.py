"""E2E tests: drive the real built libkylin_audio via the Python wrapper.

These are the QA-owned E2E cases (see kylin_app draft ta_plan.md). They require
a compiled cdylib — build one with `python3 scripts/build.py build --lang rust …`
(staged at build/<platform>/<config>/{bin,lib,stage/lib}) or point the loader at a
published one through the `KYLINAUDIO_DIR` / `KYLINAUDIO_LIB` env contract
(see kylin_audio.kylin_audio._find_library).
"""
import math
import os
import sys

import pytest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
from kylin_audio import AsrResult, Vad, Asr, probe  # noqa: E402
from kylin_audio import BACKEND_LOCAL, BACKEND_SYSTEM, BACKEND_CLOUD  # noqa: E402
from kylin_audio import BACKEND_AVAILABLE, BACKEND_UNAVAILABLE  # noqa: E402


def sine_pcm(sr, seconds, freq, amp):
    n = int(sr * seconds)
    return [int(amp * math.sin(2 * math.pi * freq * i / sr) * 32767) for i in range(n)]


def test_probe_privacy_first_defaults():
    # Privacy-first: local is available; system/cloud are not (P2 contract).
    assert probe(BACKEND_LOCAL) == BACKEND_AVAILABLE
    assert probe(BACKEND_SYSTEM) == BACKEND_UNAVAILABLE
    assert probe(BACKEND_CLOUD) == BACKEND_UNAVAILABLE


def test_recognize_v2_returns_asr_result_shape():
    sr = 16000
    pcm = [0] * sr + sine_pcm(sr, 0.6, 440.0, 0.5) + [0] * (sr // 2)
    res = Asr().recognize_v2(pcm, sr)
    assert isinstance(res, AsrResult)
    assert res.fullText
    assert res.language  # "zh"/"en"/"auto"
    assert res.durationMs > 0
    assert len(res.segments) >= 1
    for s in res.segments:
        assert s.text
        assert 0 <= s.start_ms <= s.end_ms
        assert 0.0 <= s.confidence <= 1.0
    # fullText is re-joined from segments (KylinAudio semantics).
    assert res.fullText == " ".join(s.text for s in res.segments)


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
