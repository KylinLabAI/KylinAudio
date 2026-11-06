"""Tests for the high-level Python facades (P3).

Covers:
  * `WhisperASR` — KylinAudio `transcribe(bytes) -> str`
  * `CloudAsrProvider` — opt-in HTTP provider (whisper `/inference` contract),
    imported from `kylin_audio.extras` (kept out of the thin wrapper).

The real-model `transcribe` E2E is skipped unless `KYLIN_AUDIO_MODEL` points at a
downloaded ggml model (see `scripts/fetch_model.sh`).
"""
import io
import json
import math
import os
import struct
import sys
import wave
import urllib.error

import pytest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
from kylin_audio import (  # noqa: E402
    AsrResult,
    AsrSegment,
    WhisperASR,
    parse_wav_bytes,
)
from kylin_audio.extras import CloudAsrProvider  # noqa: E402
import kylin_audio.kylin_audio as kylin_audio  # noqa: E402
import kylin_audio.extras as kylin_extras  # noqa: E402

MODEL = os.environ.get("KYLIN_AUDIO_MODEL", "")
needs_model = pytest.mark.skipif(
    not MODEL or not os.path.exists(MODEL),
    reason="set KYLIN_AUDIO_MODEL to a ggml model path to run real-model tests",
)


def sine_pcm(sr, seconds, freq, amp):
    n = int(sr * seconds)
    return [int(amp * math.sin(2 * math.pi * freq * i / sr) * 32767) for i in range(n)]


def build_wav_bytes(sample_rate, pcm):
    buf = io.BytesIO()
    with wave.open(buf, "wb") as w:
        w.setnchannels(1)
        w.setsampwidth(2)
        w.setframerate(sample_rate)
        w.writeframes(b"".join(struct.pack("<h", s) for s in pcm))
    return buf.getvalue()


# ------------------------------ WhisperASR -------------------------------

def test_whisper_asr_unknown_model_size_falls_back_to_base():
    asr = WhisperASR(model_size="not-a-model")
    assert asr.model_size == "base"
    assert asr.language == "zh"
    assert asr.vad_filter is True


def test_whisper_asr_model_size_from_env(monkeypatch):
    monkeypatch.setenv("WHISPER_MODEL", "small")
    asr = WhisperASR(model_size="")
    assert asr.model_size == "small"


def test_whisper_asr_explicit_model_path_wins(monkeypatch, tmp_path):
    fake = tmp_path / "fake.bin"
    fake.write_bytes(b"not really a model")
    asr = WhisperASR(model_size="tiny", model_path=str(fake))
    assert asr._resolve_model_path() == str(fake)


def test_whisper_asr_missing_default_model_raises_hint():
    # No model is committed to the repo, so the SDK-convention path must raise
    # a FileNotFoundError with a fetch hint (not a crash or silent demo).
    asr = WhisperASR(model_size="base")
    with pytest.raises(FileNotFoundError, match="fetch_model.sh"):
        asr._resolve_model_path()


def test_whisper_asr_config_json_includes_language():
    assert WhisperASR(language="zh")._config() == '{"language": "zh"}'
    assert WhisperASR(language="auto")._config() is None
    assert WhisperASR(config_json='{"n_threads": 2}')._config() == '{"n_threads": 2}'


def test_parse_wav_bytes_roundtrip():
    sr = 16000
    pcm = [0] * 100 + sine_pcm(sr, 0.1, 440.0, 0.5)[:100]
    out_sr, out_pcm = parse_wav_bytes(build_wav_bytes(sr, pcm))
    assert out_sr == sr
    assert out_pcm == pcm


def test_parse_wav_bytes_rejects_non_wav():
    with pytest.raises(ValueError):
        parse_wav_bytes(b"NOTWAVE" + b"\x00" * 32)


def test_parse_wav_bytes_rejects_short_fmt_chunk():
    # A 12-byte PCM header (no fmt extension) must raise ValueError, not
    # struct.error.
    wav = b"RIFF\x10\x00\x00\x00WAVE" + b"fmt \x0c\x00\x00\x00" + b"\x01\x00\x01\x00"
    with pytest.raises(ValueError):
        parse_wav_bytes(wav)


def test_parse_wav_bytes_rejects_truncated_data_chunk():
    # data chunk declares more bytes than remain -> clean ValueError.
    wav = build_wav_bytes(16000, [0, 0])  # 2 samples = 4-byte data chunk
    assert b"data\x04\x00\x00\x00" in wav
    bad = wav.replace(b"data\x04\x00\x00\x00", b"data\x64\x00\x00\x00")
    with pytest.raises(ValueError):
        parse_wav_bytes(bad)


@needs_model
def test_whisper_asr_transcribe_bytes_returns_str():
    # KylinAudio ASREngine contract: bytes in, transcript string out.
    sr = 16000
    pcm = [0] * sr + sine_pcm(sr, 0.6, 440.0, 0.5) + [0] * (sr // 2)
    wav = build_wav_bytes(sr, pcm)
    asr = WhisperASR(model_size="base", language="zh", vad_filter=True, model_path=MODEL)
    text = asr.transcribe(wav)
    assert isinstance(text, str)
    assert text, "real model should transcribe a tone clip"


@needs_model
def test_whisper_asr_vad_filter_off_still_transcribes():
    sr = 16000
    pcm = [0] * sr + sine_pcm(sr, 0.6, 440.0, 0.5) + [0] * (sr // 2)
    asr = WhisperASR(model_size="base", language="zh", vad_filter=False, model_path=MODEL)
    assert isinstance(asr.transcribe(build_wav_bytes(sr, pcm)), str)


# ------------------------- D3: injectable engines -------------------------

class _FakeEngine(kylin_audio.AsrEngine):
    """Deterministic engine stub — no audio parsing, no native model."""

    def __init__(self, text="fake transcript"):
        self.text = text
        self.closed = False
        self.calls = 0

    def transcribe(self, audio):
        self.calls += 1
        return self.text

    def recognize(self, audio):
        self.calls += 1
        return AsrResult(
            fullText=self.text,
            language="zh",
            durationMs=1000,
            segments=[AsrSegment(text=self.text, start_ms=0, end_ms=1000, confidence=1.0)],
        )

    def close(self):
        self.closed = True


def test_whisper_asr_injected_engine_bypasses_model_resolution():
    # D3: an injected engine wins — no model file is needed and no resolution runs.
    fake = _FakeEngine("你好世界")
    asr = WhisperASR(model_size="base", engine=fake)  # default base model absent
    try:
        assert asr.transcribe(b"not even a wav") == "你好世界"
        res = asr.recognize(b"not even a wav")
        assert res.fullText == "你好世界"
        assert res.segments and res.segments[0].text == "你好世界"
        assert fake.calls == 2
    finally:
        asr.close()
    assert fake.closed is True


def test_whisper_cpp_engine_demo_transcribe_and_recognize():
    # model_path=None -> deterministic Demo backend (no weights, hermetic).
    sr = 16000
    wav = build_wav_bytes(sr, [0] * sr + sine_pcm(sr, 0.5, 440.0, 0.5) + [0] * (sr // 2))
    engine = kylin_audio.WhisperCppEngine()
    try:
        text = engine.transcribe(wav)
        assert text.startswith("kylin-audio-demo://tokens/")
        res = engine.recognize(wav)
        assert res.fullText.startswith("kylin-audio-demo://tokens/")
        assert res.durationMs > 0
        assert res.segments and res.segments[0].text
        assert 0.0 <= res.segments[0].confidence <= 1.0
    finally:
        engine.close()


def test_faster_whisper_engine_reports_missing_dependency():
    try:
        import faster_whisper  # noqa: F401
    except ImportError:
        engine = kylin_extras.FasterWhisperEngine()
        try:
            with pytest.raises(RuntimeError, match="faster-whisper"):
                engine.transcribe(build_wav_bytes(16000, [0] * 160))
        finally:
            engine.close()
        return
    pytest.skip("faster-whisper installed; missing-dependency guard not exercisable")


# ---------------------------- CloudAsrProvider ----------------------------

class _FakeResp:
    def __init__(self, payload=None, status=200):
        self._payload = payload or {}
        self.status = status

    def __enter__(self):
        return self

    def __exit__(self, *a):
        return False

    def read(self):
        if self.status != 200:
            return b"server error"
        return json.dumps(self._payload).encode("utf-8")


def test_cloud_provider_requires_endpoint():
    with pytest.raises(RuntimeError):
        CloudAsrProvider().recognize("x.wav")


def test_cloud_provider_unavailable_when_unconfigured():
    assert CloudAsrProvider().is_available() is False


def test_cloud_provider_health_check(monkeypatch):
    calls = {}

    def fake_urlopen(url, timeout=None):
        calls["url"] = url
        calls["timeout"] = timeout
        return _FakeResp()

    monkeypatch.setattr("urllib.request.urlopen", fake_urlopen)
    assert CloudAsrProvider(endpoint="http://asr.example.com/").is_available() is True
    assert calls["url"] == "http://asr.example.com/health"


def test_cloud_provider_recognize_parses_verbose_json(monkeypatch):
    captured = {}
    payload = {
        "text": "你好世界",
        "language": "zh",
        "duration": 1.25,
        "segments": [
            {"start": 0.1, "end": 1.25, "text": "你好世界", "confidence": 0.93},
        ],
    }

    def fake_urlopen(req, timeout=None):
        captured["url"] = req.full_url
        captured["method"] = req.get_method()
        captured["auth"] = req.get_header("Authorization")
        # urllib stores the wire header as "Content-type" internally.
        captured["ct"] = req.headers.get("Content-type")
        captured["body"] = req.data
        return _FakeResp(payload)

    monkeypatch.setattr("urllib.request.urlopen", fake_urlopen)
    tmp = "/tmp/fake_input.wav"
    with open(tmp, "wb") as f:
        f.write(b"RIFF")
    try:
        res = CloudAsrProvider(
            endpoint="http://asr.example.com/", api_key="secret", language="zh"
        ).recognize(tmp)
    finally:
        os.unlink(tmp)

    assert captured["url"] == "http://asr.example.com/inference"
    assert captured["method"] == "POST"
    assert captured["auth"] == "Bearer secret"
    assert "multipart/form-data" in captured["ct"]
    assert b'name="language"' in captured["body"]
    assert b'name="file"' in captured["body"]
    assert b'response_format=verbose_json' not in captured["body"]  # field, not inline

    assert isinstance(res, AsrResult)
    assert res.fullText == "你好世界"
    assert res.language == "zh"
    assert res.durationMs == 1250
    assert len(res.segments) == 1
    assert res.segments[0].start_ms == 100
    assert res.segments[0].end_ms == 1250
    assert res.segments[0].confidence == 0.93


def test_cloud_provider_http_error_raises_runtime_error(monkeypatch):
    def fake_urlopen(req, timeout=None):
        raise urllib.error.HTTPError(
            "http://x/inference", 500, "Internal Server Error", None, None
        )

    monkeypatch.setattr("urllib.request.urlopen", fake_urlopen)
    tmp = "/tmp/fake_input2.wav"
    with open(tmp, "wb") as f:
        f.write(b"RIFF")
    try:
        with pytest.raises(RuntimeError, match="Cloud ASR failed"):
            CloudAsrProvider(endpoint="http://asr.example.com/").recognize(tmp)
    finally:
        os.unlink(tmp)


def test_build_multipart_escapes_disposition_values():
    # Quotes / CR / LF in a *filename* must not break out of Content-Disposition.
    # Field *values* stay raw (they are body content, not headers).
    body, ct = kylin_extras._build_multipart(
        [("language", 'zh"x')],
        [("file", 'a"b\r\nc.wav', b"DATA")],
        "BOUND",
    )
    assert ct == "multipart/form-data; boundary=BOUND"
    assert b'name="language"' in body
    assert b"\r\n\r\nzh\"x\r\n" in body  # value raw in body
    assert b'filename="a\\"b%0D%0Ac.wav"' in body
    assert b"\r\nc.wav" not in body  # raw CRLF neutralized

