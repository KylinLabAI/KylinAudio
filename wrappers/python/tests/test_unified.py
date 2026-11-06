"""Unified capability contract tests (VAD / ASR / TTS)."""
import struct
import wave
import io

import pytest

import kylin_audio as ka


def test_capabilities_manifest_lists_all_three():
    caps = ka.capabilities()
    assert set(caps["capabilities"]) == {"vad", "asr", "tts"}
    assert "pcm_s16le" in caps["encodings"]


def test_probe_capabilities():
    assert ka.probe("vad") is True
    assert ka.probe("asr") is True
    assert ka.probe("tts") is True
    with pytest.raises(ValueError):
        ka.probe("nope")


def test_tts_tone_produces_playable_wav():
    tts = ka.TTS(engine="tone", sample_rate=16000)
    wav = tts.synthesize("hello world")
    assert wav[:4] == b"RIFF" and wav[8:12] == b"WAVE"
    with wave.open(io.BytesIO(wav), "rb") as f:
        assert f.getframerate() == 16000
        assert f.getnchannels() == 1
        assert f.getnframes() > 0


def test_unified_process_tts_returns_wav_bytes():
    audio = ka.Audio("tts", {"engine": "tone"})
    result = audio.process("hi", encoding=ka.ENCODING_UTF8)
    assert result.encoding == ka.ENCODING_WAV
    assert result.is_audio
    assert result.to_wav() == result.data


def test_unified_asr_demo_returns_text_and_meta():
    audio = ka.Audio("asr")
    pcm = [0] * 16000
    result = audio.process(pcm, encoding=ka.ENCODING_PCM_S16LE, sample_rate=16000)
    assert isinstance(result.text, str)
    assert "language" in result.meta


def test_unified_vad_returns_segments_meta():
    audio = ka.Audio("vad")
    pcm = [0] * 16000
    result = audio.process(pcm, encoding=ka.ENCODING_PCM_S16LE, sample_rate=16000)
    assert "segments" in result.meta


def test_streaming_tts_feed_and_finalize():
    stream = ka.AudioStream("tts", {"engine": "tone"})
    chunk = stream.feed_text("stream")
    assert chunk.encoding == ka.ENCODING_WAV
    assert chunk.data
    assert stream.finalize().data == b""


def test_resample_and_to_wav_roundtrip():
    pcm = [0, 100, -100, 32767]
    wav = ka.to_wav(pcm, 16000)
    sr, parsed = ka.parse_wav_bytes(wav)
    assert sr == 16000
    assert parsed == pcm
    assert len(ka.resample(pcm * 4000, 16000, 8000)) == 8000
