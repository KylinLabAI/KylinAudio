"""TTS regression fixture: fixed text -> reference audio + duration/rate/decode gates.

The committed `tone` reference pins the structure only — WAV decodability, mono
16-bit sample layout, sample rate and frame count (duration). It deliberately does
not pin waveform bytes: the system engine legitimately differs per host, and the
tone engine's float math is not guaranteed bit-identical across platforms.
"""

import io
import json
import sys
import wave
from pathlib import Path

import pytest

REPO_ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(REPO_ROOT / "wrappers" / "python"))

FIXTURES = Path(__file__).resolve().parent / "fixtures" / "tts"
MANIFEST = json.loads((FIXTURES / "manifest.json").read_text(encoding="utf-8"))

try:
    import kylin_audio
except (ImportError, OSError, RuntimeError) as exc:  # native library not built/pulled
    kylin_audio = None
    SKIP_REASON = str(exc)


def _decode(wav_bytes):
    """Return (channels, sample_width, sample_rate, frames) of a RIFF/WAVE payload."""
    with wave.open(io.BytesIO(wav_bytes), "rb") as f:
        return f.getnchannels(), f.getsampwidth(), f.getframerate(), f.getnframes()


@pytest.mark.parametrize("name", sorted(MANIFEST))
def test_reference_audio_matches_manifest(name):
    """The committed reference is itself a valid, decodable WAV with pinned duration."""
    case = MANIFEST[name]
    channels, width, rate, frames = _decode((FIXTURES / case["reference_wav"]).read_bytes())
    assert (channels, width, rate) == (
        case["channels"], case["sample_width"], case["sample_rate"])
    assert frames == case["frames"]
    assert round(frames * 1000 / rate) == case["duration_ms"]


@pytest.mark.parametrize("name", sorted(MANIFEST))
def test_tone_engine_reproduces_fixture(name):
    """Synthesizing the fixture text reproduces the reference structure and duration."""
    if kylin_audio is None:
        pytest.skip("native library unavailable: %s" % SKIP_REASON)
    case = MANIFEST[name]
    text = (FIXTURES / case["text_file"]).read_text(encoding="utf-8").strip()
    wav = kylin_audio.TTS(engine=case["engine"], sample_rate=case["sample_rate"]).synthesize(text)
    channels, width, rate, frames = _decode(wav)
    assert (channels, width, rate) == (
        case["channels"], case["sample_width"], case["sample_rate"])
    assert frames == case["frames"]
    assert round(frames * 1000 / rate) == case["duration_ms"]
