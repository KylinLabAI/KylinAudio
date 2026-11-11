"""Unified capability contract tests (VAD / ASR / TTS / DSP utilities)."""
import io
import math
import struct
import wave

import pytest

import kylin_audio as ka


def test_capabilities_manifest_lists_the_compiled_capabilities():
    caps = ka.capabilities()
    assert {
        "vad",
        "asr",
        "tts",
        "resample",
        "convert",
        "probe",
        "level",
        "trim",
        "denoise",
        "agc",
    } <= set(caps["capabilities"])
    assert "resample" in caps["engines"]
    assert "convert" in caps["engines"]
    assert "probe" in caps["engines"]
    assert "level" in caps["engines"]
    assert "trim" in caps["engines"]
    assert "denoise" in caps["engines"]
    assert "agc" in caps["engines"]
    assert "pcm_s16le" in caps["encodings"]


def test_resample_capability_changes_the_sample_rate():
    audio = ka.Audio("resample", {"target_sample_rate": 8000})
    result = audio.process(b"\x00\x00" * 1600, sample_rate=16000)
    assert result.encoding == ka.ENCODING_WAV
    assert result.sample_rate == 8000
    with wave.open(io.BytesIO(result.data), "rb") as f:
        assert f.getframerate() == 8000
        assert f.getnframes() == 800


def test_resample_capability_rejects_unknown_config():
    with pytest.raises(RuntimeError):
        ka.Audio("resample", {"target_sample_rate": 8000, "bogus": 1})


def test_convert_capability_wraps_pcm_in_a_wav_container():
    audio = ka.Audio("convert", {"target_encoding": "wav"})
    result = audio.process(b"\x00\x00\x01\x00\xff\xff\x00\x00", sample_rate=16000)
    assert result.encoding == ka.ENCODING_WAV
    assert result.sample_rate == 16000
    with wave.open(io.BytesIO(result.data), "rb") as f:
        assert f.getframerate() == 16000
        assert f.getnframes() == 4


def test_convert_capability_unwraps_wav_to_pcm():
    pcm = [1, 2, 3, 4]
    audio = ka.Audio("convert", {"target_encoding": "pcm_s16le"})
    result = audio.process(ka.to_wav(pcm, 8000), encoding=ka.ENCODING_WAV)
    assert result.encoding == ka.ENCODING_PCM_S16LE
    assert result.data == struct.pack("<4h", *pcm)


def test_convert_capability_rejects_invalid_config():
    with pytest.raises(RuntimeError):
        ka.Audio("convert", {})
    with pytest.raises(RuntimeError):
        ka.Audio("convert", {"target_encoding": "mp3"})
    with pytest.raises(RuntimeError):
        ka.Audio("convert", {"target_encoding": "wav", "bogus": 1})


def test_probe_capability_reports_format_without_audio():
    audio = ka.Audio("probe", {})
    result = audio.process(b"\x00\x00" * 1600, sample_rate=16000)
    assert result.data == b""
    assert result.sample_rate == 16000
    assert result.meta["decodable"] is True
    assert result.meta["frames"] == 1600
    assert result.meta["duration_ms"] == 100
    assert result.meta["encoding"] == "pcm_s16le"
    assert result.meta["bytes"] == 3200


def test_probe_capability_rejects_unknown_config():
    with pytest.raises(RuntimeError):
        ka.Audio("probe", {"bogus": 1})


def test_level_capability_measures_a_full_scale_sine():
    samples = [
        int(round(32767 * math.sin(2 * math.pi * 440 * i / 16000))) for i in range(1600)
    ]
    audio = ka.Audio("level", {})
    result = audio.process(struct.pack("<1600h", *samples), sample_rate=16000)
    assert result.data == b""
    assert abs(result.meta["peak_dbfs"]) < 0.01
    assert abs(result.meta["rms_dbfs"] + 3.01) < 0.1
    assert result.meta["clipping_ratio"] < 1.0
    assert result.meta["silent"] is False


def test_level_capability_flags_silence_and_clipping():
    audio = ka.Audio("level", {})
    silence = audio.process(b"\x00\x00" * 800, sample_rate=16000)
    assert silence.meta["silent"] is True
    assert silence.meta["peak_dbfs"] == -120.0
    square = struct.pack("<4h", 32767, -32767, 32767, -32767)
    clipped = audio.process(square, sample_rate=16000)
    assert clipped.meta["clipping_samples"] == 4
    assert clipped.meta["clipping_ratio"] == 1.0


def test_level_capability_rejects_unknown_config():
    with pytest.raises(RuntimeError):
        ka.Audio("level", {"window": 256})


def test_trim_capability_cuts_leading_and_trailing_silence():
    tone = [
        int(round(0.5 * 32767 * math.sin(2 * math.pi * 440 * i / 16000)))
        for i in range(8000)
    ]
    pcm = [0] * 8000 + tone + [0] * 8000
    audio = ka.Audio("trim", {"pad_ms": 0})
    result = audio.process(struct.pack("<%dh" % len(pcm), *pcm), sample_rate=16000)
    assert result.encoding == ka.ENCODING_PCM_S16LE
    assert abs(len(result.data) // 2 - 8000) <= 640
    assert result.meta["silent"] is False
    assert result.meta["original_ms"] == 1500
    assert abs(result.meta["trimmed_ms"] - 500) <= 40


def test_trim_capability_marks_all_silence_as_silent():
    audio = ka.Audio("trim", {})
    result = audio.process(b"\x00\x00" * 8000, sample_rate=16000)
    assert result.data == b""
    assert result.meta["silent"] is True
    assert result.meta["start_sample"] == 0
    assert result.meta["end_sample"] == 0


def test_trim_capability_rejects_invalid_config():
    with pytest.raises(RuntimeError):
        ka.Audio("trim", {"energy_threshold": 2.0})
    with pytest.raises(RuntimeError):
        ka.Audio("trim", {"pad_ms": 20000})
    with pytest.raises(RuntimeError):
        ka.Audio("trim", {"mode": "fast"})


def test_denoise_capability_preserves_length_and_reports_meta():
    pcm = [int(round(6000 * math.sin(2 * math.pi * 440 * i / 16000))) for i in range(16000)]
    audio = ka.Audio("denoise", {})
    result = audio.process(struct.pack("<%dh" % len(pcm), *pcm), sample_rate=16000)
    assert result.encoding == ka.ENCODING_WAV
    with wave.open(io.BytesIO(result.data), "rb") as f:
        assert f.getframerate() == 16000
        assert f.getnframes() == len(pcm)
    assert result.meta["input_samples"] == len(pcm)
    assert result.meta["output_samples"] == len(pcm)
    assert result.meta["fft_size"] > 0
    assert 0 < result.meta["hop_samples"] <= result.meta["fft_size"]
    assert result.meta["silent"] is False
    # `min_gain_db` is the smallest gain actually applied; the configured floor
    # is only its lower bound.
    assert -40.0 <= result.meta["min_gain_db"] <= 0.0
    assert -40.0 <= result.meta["mean_gain_db"] <= 0.0


def test_denoise_capability_honours_pcm_output():
    pcm = [100, -100, 200, -200] * 400
    audio = ka.Audio("denoise", {"output_encoding": "pcm_s16le"})
    result = audio.process(struct.pack("<%dh" % len(pcm), *pcm), sample_rate=16000)
    assert result.encoding == ka.ENCODING_PCM_S16LE
    assert len(result.data) == 2 * len(pcm)


def test_denoise_capability_handles_empty_input():
    audio = ka.Audio("denoise", {"output_encoding": "pcm_s16le"})
    result = audio.process(b"", sample_rate=16000)
    assert result.data == b""
    assert result.meta["input_samples"] == 0
    assert result.meta["output_samples"] == 0
    assert result.meta["silent"] is True


def test_denoise_capability_rejects_invalid_config():
    with pytest.raises(RuntimeError):
        ka.Audio("denoise", {"gain_floor_db": 5.0})
    with pytest.raises(RuntimeError):
        ka.Audio("denoise", {"noise_window_ms": 10})
    with pytest.raises(RuntimeError):
        ka.Audio("denoise", {"output_encoding": "mp3"})
    with pytest.raises(RuntimeError):
        ka.Audio("denoise", {"mode": "fast"})


def test_denoise_capability_improves_synthetic_snr():
    import random

    rng = random.Random(20261111)
    rate = 16000
    clean = [
        int(round(8000 * math.sin(2 * math.pi * 440 * i / rate))) for i in range(rate)
    ]
    noise = [rng.uniform(-1.0, 1.0) for _ in clean]
    signal_power = sum(c * c for c in clean) / len(clean)
    noise_power = sum(n * n for n in noise) / len(noise)
    scale = math.sqrt(signal_power / noise_power)
    noisy = [
        max(-32768, min(32767, int(round(c + n * scale))))
        for c, n in zip(clean, noise)
    ]

    def snr(reference, test):
        signal = sum(c * c for c in reference)
        error = sum((t - c) ** 2 for c, t in zip(reference, test))
        return float("inf") if error == 0 else 10 * math.log10(signal / error)

    audio = ka.Audio("denoise", {"output_encoding": "pcm_s16le"})
    result = audio.process(struct.pack("<%dh" % len(noisy), *noisy), sample_rate=rate)
    denoised = list(struct.unpack("<%dh" % (len(result.data) // 2), result.data))
    assert len(denoised) == len(noisy)
    assert snr(clean, denoised) > snr(clean, noisy) + 2.0


def test_agc_capability_preserves_length_and_reports_meta():
    pcm = [int(round(3000 * math.sin(2 * math.pi * 440 * i / 16000))) for i in range(16000)]
    audio = ka.Audio("agc", {})
    result = audio.process(struct.pack("<%dh" % len(pcm), *pcm), sample_rate=16000)
    assert result.encoding == ka.ENCODING_WAV
    with wave.open(io.BytesIO(result.data), "rb") as f:
        assert f.getframerate() == 16000
        assert f.getnframes() == len(pcm)
    assert result.meta["input_samples"] == len(pcm)
    assert result.meta["output_samples"] == len(pcm)
    assert result.meta["silent"] is False
    assert result.meta["target_dbfs"] == -20.0
    # Default caps are -12 dB (cut) and +20 dB (boost).
    assert -12.0 <= result.meta["gain_min_db"] <= result.meta["gain_max_db"] <= 20.0


def test_agc_capability_brings_a_quiet_tone_to_the_target():
    rate = 16000
    pcm = [int(round(0.03 * 32767 * math.sin(2 * math.pi * 440 * i / rate))) for i in range(rate)]
    audio = ka.Audio("agc", {"output_encoding": "pcm_s16le"})
    result = audio.process(struct.pack("<%dh" % len(pcm), *pcm), sample_rate=rate)
    out = list(struct.unpack("<%dh" % (len(result.data) // 2), result.data))
    settled = out[-4000:]
    rms = math.sqrt(sum(s * s for s in settled) / len(settled)) / 32768.0
    level_dbfs = 20 * math.log10(rms)
    assert abs(level_dbfs + 20.0) < 1.5, level_dbfs
    assert result.meta["gain_max_db"] > 5.0


def test_agc_capability_passes_silence_through_at_unity_gain():
    audio = ka.Audio("agc", {"output_encoding": "pcm_s16le"})
    result = audio.process(b"\x00\x00" * 1600, sample_rate=16000)
    assert result.data == b"\x00\x00" * 1600
    assert result.meta["silent"] is True
    assert abs(result.meta["gain_max_db"]) < 0.01


def test_agc_capability_handles_empty_input():
    audio = ka.Audio("agc", {"output_encoding": "pcm_s16le"})
    result = audio.process(b"", sample_rate=16000)
    assert result.data == b""
    assert result.meta["input_samples"] == 0
    assert result.meta["output_samples"] == 0
    assert result.meta["silent"] is True


def test_agc_capability_rejects_invalid_config():
    with pytest.raises(RuntimeError):
        ka.Audio("agc", {"target_dbfs": 0.0})
    with pytest.raises(RuntimeError):
        ka.Audio("agc", {"attack_ms": 0})
    with pytest.raises(RuntimeError):
        ka.Audio("agc", {"output_encoding": "mp3"})
    with pytest.raises(RuntimeError):
        ka.Audio("agc", {"mode": "fast"})


def test_probe_capabilities():
    assert ka.probe("vad") is True
    assert ka.probe("asr") is True
    assert ka.probe("tts") is True
    assert ka.probe("resample") is True
    assert ka.probe("convert") is True
    assert ka.probe("probe") is True
    assert ka.probe("level") is True
    assert ka.probe("trim") is True
    assert ka.probe("denoise") is True
    assert ka.probe("agc") is True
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
