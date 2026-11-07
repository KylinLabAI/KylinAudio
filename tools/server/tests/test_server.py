"""Tests for the KylinAudio whisper-compatible HTTP server (P5).

Hermetic: the server runs with no `KYLINAUDIO_WHISPER_MODEL` -> the deterministic Demo
engine (no weights), so the suite needs no model download. The test WAVs are
already 16 kHz mono 16-bit PCM, so no ffmpeg is required either.
"""
import io
import math
import struct
import sys
import wave
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))  # tools/server
import asr_server  # noqa: E402

from fastapi.testclient import TestClient  # noqa: E402


@pytest.fixture(scope="module")
def client():
    with TestClient(asr_server.app) as c:
        yield c


def build_wav_bytes(sample_rate, pcm):
    buf = io.BytesIO()
    with wave.open(buf, "wb") as w:
        w.setnchannels(1)
        w.setsampwidth(2)
        w.setframerate(sample_rate)
        w.writeframes(b"".join(struct.pack("<h", s) for s in pcm))
    return buf.getvalue()


def sine_pcm(sr, seconds, freq, amp):
    n = int(sr * seconds)
    return [int(amp * math.sin(2 * math.pi * freq * i / sr) * 32767) for i in range(n)]


def _tone_wav():
    sr = 16000
    return build_wav_bytes(sr, [0] * sr + sine_pcm(sr, 0.5, 440.0, 0.5) + [0] * (sr // 2))


def test_health(client):
    r = client.get("/health")
    assert r.status_code == 200
    body = r.json()
    assert body["status"] == "ok"
    # Model status: which backend is being served (demo when no model set).
    assert body["model"] == "demo"


def test_inference_demo_verbose_json(client):
    r = client.post(
        "/inference",
        files={"file": ("tone.wav", _tone_wav(), "audio/wav")},
        data={"language": "zh", "response_format": "verbose_json"},
    )
    assert r.status_code == 200, r.text
    body = r.json()
    # Deterministic Demo backend -> recognizable transcript prefix.
    assert body["text"].startswith("kylin-audio-demo")
    assert body["language"]
    assert isinstance(body["duration"], float) and body["duration"] > 0
    assert body["segments"] and body["segments"][0]["text"]
    seg = body["segments"][0]
    assert 0.0 <= seg["start"] <= seg["end"]


def test_inference_oversized_upload_returns_413(client, monkeypatch):
    # Shrink the cap for the test so we don't allocate a huge buffer.
    monkeypatch.setattr(asr_server, "_MAX_UPLOAD_BYTES", 1024)
    r = client.post(
        "/inference",
        files={"file": ("big.wav", b"x" * 4096, "audio/wav")},
    )
    assert r.status_code == 413
    assert "too large" in r.json()["error"].lower()


def test_inference_missing_file_returns_400(client):
    r = client.post("/inference", data={"language": "zh"})
    assert r.status_code == 400
    assert "file" in r.json()["error"].lower()


def test_inference_bad_audio_returns_415(client):
    # Not a WAV and (likely) undecodable -> 415 from normalization.
    r = client.post(
        "/inference",
        files={"file": ("bad.mp3", b"this is not audio data at all", "audio/mpeg")},
    )
    assert r.status_code == 415
    assert r.json()["error"]


def test_inference_unsupported_language_returns_400(client):
    # An unvalidated language string would grow the engine cache unboundedly
    # (each distinct value triggers a full model load) — must be rejected.
    r = client.post(
        "/inference",
        files={"file": ("tone.wav", _tone_wav(), "audio/wav")},
        data={"language": "zz"},
    )
    assert r.status_code == 400
    assert "unsupported language" in r.json()["error"].lower()


def test_engine_failure_returns_503(client, monkeypatch):
    # Engine construction failure (e.g. unloadable model) -> 503, not a crash.
    def _boom(_language):
        raise RuntimeError("simulated engine failure")

    monkeypatch.setattr(asr_server, "_build_engine", _boom)
    monkeypatch.setattr(asr_server, "_ENGINES", {})  # drop cached engines
    r = client.post(
        "/inference",
        files={"file": ("tone.wav", _tone_wav(), "audio/wav")},
        data={"language": "zh"},
    )
    assert r.status_code == 503
    assert "unavailable" in r.json()["error"].lower()


def test_per_language_engines_are_cached_separately():
    zh = asr_server.get_engine("zh")
    en = asr_server.get_engine("en")
    assert zh is asr_server.get_engine("zh")
    assert zh is not en
