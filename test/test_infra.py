"""Unit tests for the P6 test infrastructure + the GC-P2 real-speech gate.

Covers `test/compare_text.py` (pure-Python) and the `test/run_test.py` harness
(demo mode + real-suite manifest gating with a mocked engine). The run_test
cases need the native lib on the library search path, built through the single entry
(``python3 scripts/build.py build --lang rust --version <v> --strict``), mirroring the
Python wrapper's own constraint — they are skipped when the lib is
absent so CI without a build can still run the pure parts.

The real-suite tests use small fake WAVs (stdlib `wave`, no model) and a mocked
engine, so they only exercise fixture discovery, manifest loading and threshold
enforcement logic — never a real whisper.cpp model.
"""
import math
import os
import struct
import subprocess
import sys
import wave
from pathlib import Path

import pytest

TEST_DIR = Path(__file__).resolve().parent
# Make the Python wrapper importable regardless of cwd (repo-root layout: test/
# is one level below the repo root that holds wrappers/).
_WRAPPER_DIR = TEST_DIR.parent / "wrappers" / "python"
if _WRAPPER_DIR.is_dir() and str(_WRAPPER_DIR) not in sys.path:
    sys.path.insert(0, str(_WRAPPER_DIR))
sys.path.insert(0, str(TEST_DIR))
import compare_text  # noqa: E402


def _have_native_lib():
    try:
        from kylin_audio.kylin_audio import _find_library  # noqa: E402
        _find_library()
        return True
    except Exception:
        return False


def _write_fake_wav(path, secs=0.4, rate=16000, freq=440.0, amp=0.5):
    """Write a tiny 16 kHz 16-bit mono PCM WAV (hermetic tone, no speech).

    A tone (not silence) so the deterministic Demo backend reports its
    `kylin-audio-demo://` transcript for the clip — mirroring gen_fixtures.py.
    """
    n = int(rate * secs)
    frames = b"".join(
        struct.pack("<h", int(amp * math.sin(2 * math.pi * freq * i / rate) * 32767))
        for i in range(n)
    )
    with wave.open(str(path), "w") as w:
        w.setnchannels(1)
        w.setsampwidth(2)
        w.setframerate(rate)
        w.writeframes(frames)


class _FakeResult:
    def __init__(self, text):
        self.fullText = text


class _FakeEngine:
    """Engine stand-in: ignores the WAV bytes, returns a canned transcript."""

    def __init__(self, text):
        self._text = text

    def recognize(self, wav):
        return _FakeResult(self._text)

    def close(self):
        pass


def _patch_engine(monkeypatch, text):
    """Make run_test use _FakeEngine(text) regardless of --model/demo mode."""
    import run_test

    def fake_builder(model_path, language_default="zh"):
        return lambda lang: _FakeEngine(text)

    monkeypatch.setattr(run_test, "_engine_builder", fake_builder)
    return run_test


def test_compare_text_perfect():
    assert compare_text.score("hello world", "hello world") == pytest.approx(1.0)


def test_compare_text_partial():
    assert compare_text.score("hello world done", "hello world") == pytest.approx(0.667, abs=1e-3)


def test_compare_text_case_punct_insensitive():
    # Normalization: case-fold + strip punctuation -> tokens match.
    assert compare_text.score("Hello, World!", "hello world") == pytest.approx(1.0)


def test_compare_text_empty_both():
    assert compare_text.score("", "") == 1.0


def test_compare_text_mismatch_zero():
    assert compare_text.score("a b", "x y z") == pytest.approx(0.0)


def test_compare_text_cjk_char_level():
    # zh has no spaces: CJK chars are scored individually, so punctuation and
    # segmentation differences never zero out an otherwise correct transcript.
    assert compare_text.score("你好世界", "你好,世界。") == pytest.approx(1.0)
    assert compare_text.score("你好世界", "你好") == pytest.approx(0.5)


def test_compare_text_tolerates_insertions():
    # LCS recall: whisper inserting filler tokens must not zero the score
    # (strict positional matching would), but missed reference tokens do.
    assert compare_text.score("a b c", "a x b c") == pytest.approx(1.0)
    assert compare_text.score("hello world", "quick brown hello world") == pytest.approx(1.0)
    assert compare_text.score("the quick brown fox", "the quick dog") == pytest.approx(0.5)


def test_compare_text_rewards_order():
    # LCS is order-aware: a reordered hypothesis scores strictly below 1.0.
    assert compare_text.score("a b c", "c b a") < 1.0


@pytest.mark.skipif(not _have_native_lib(), reason="native lib not built")
def test_run_test_regression_demo(tmp_path):
    # Hermetic demo run: harness discovers fixtures, recognizes, reports PASS.
    fake = tmp_path / "ggml-none.bin"
    fake.write_bytes(b"")  # not used in demo mode; placeholder arg to exercise CLI
    res = subprocess.run(
        [sys.executable, str(TEST_DIR / "run_test.py"), "regression"],
        capture_output=True, text=True, cwd=str(TEST_DIR.parent),
    )
    assert res.returncode == 0, res.stderr
    assert "summary:" in res.stdout
    # Demo transcript prefix surfaces for at least one fixture.
    assert "kylin-audio-demo" in res.stdout


@pytest.mark.skipif(not _have_native_lib(), reason="native lib not built")
def test_run_test_missing_model_rejected():
    res = subprocess.run(
        [sys.executable, str(TEST_DIR / "run_test.py"), "regression", "--model", "/no/such/model.bin"],
        capture_output=True, text=True, cwd=str(TEST_DIR.parent),
    )
    assert res.returncode != 0
    assert "model not found" in res.stderr or "model not found" in res.stdout


# --------------------------- GC-P2 real-speech gate ------------------------

def _make_real_suite(tmp_path, ref="hello world", manifest=None):
    """Create a minimal real-suite layout: <root>/real/{zh_short.wav,.txt}.

    Returns (fixtures_root, model_path). The mocked engine's canned transcript
    is patched separately via _patch_engine.
    """
    root = tmp_path / "fixtures"
    (root / "real").mkdir(parents=True)
    _write_fake_wav(root / "real" / "zh_short.wav")
    (root / "real" / "zh_short.txt").write_text(ref, encoding="utf-8")
    if manifest is not None:
        import json
        (root / "real_manifest.json").write_text(json.dumps(manifest), encoding="utf-8")
    model = tmp_path / "ggml-fake.bin"
    model.write_bytes(b"fake")  # only needs to exist; the engine is mocked
    return root, model


@pytest.mark.skipif(not _have_native_lib(), reason="native lib not built")
def test_load_manifest_parses_thresholds_and_ignores_comments(tmp_path):
    import json
    import run_test  # noqa: E402  (needs native lib at import)

    manifest = tmp_path / "real_manifest.json"
    manifest.write_text(json.dumps({"_comment": "docs", "zh_short": 0.6, "en_multi": 0.5}),
                        encoding="utf-8")
    assert run_test._load_manifest(manifest) == {"zh_short": 0.6, "en_multi": 0.5}
    assert run_test._load_manifest(tmp_path / "absent.json") == {}


@pytest.mark.skipif(not _have_native_lib(), reason="native lib not built")
def test_gate_failures_pure_logic():
    import run_test  # noqa: E402  (needs native lib at import)

    rows = [
        {"stem": "a", "accuracy": 0.55, "min": 0.60},  # breach
        {"stem": "b", "accuracy": 0.90, "min": 0.60},  # pass
        {"stem": "c", "accuracy": None, "min": 0.60},  # demo row -> never gated
        {"stem": "d", "accuracy": 0.10},               # no threshold -> not gated
    ]
    assert [r["stem"] for r in run_test._gate_failures(rows)] == ["a"]


@pytest.mark.skipif(not _have_native_lib(), reason="native lib not built")
def test_real_suite_gate_breach_fails(tmp_path, monkeypatch, capsys):
    run_test = _patch_engine(monkeypatch, "hello wrold")  # 0.5 < 0.6 threshold
    root, model = _make_real_suite(tmp_path, manifest={"zh_short": 0.60})
    rc = run_test.main(["regression", "--suite", "real", "--model", str(model),
                        "--fixtures-dir", str(root)])
    out = capsys.readouterr().out
    assert rc == 1
    assert "FAIL" in out and "below per-fixture threshold" in out


@pytest.mark.skipif(not _have_native_lib(), reason="native lib not built")
def test_real_suite_gate_pass(tmp_path, monkeypatch, capsys):
    run_test = _patch_engine(monkeypatch, "Hello, World!")  # normalizes to 1.0
    root, model = _make_real_suite(tmp_path, manifest={"zh_short": 0.60})
    rc = run_test.main(["regression", "--suite", "real", "--model", str(model),
                        "--fixtures-dir", str(root)])
    out = capsys.readouterr().out
    assert rc == 0
    assert "PASS: real-suite accuracy gate" in out
    assert "min=0.60" in out  # per-fixture threshold surfaced per row


@pytest.mark.skipif(not _have_native_lib(), reason="native lib not built")
def test_real_suite_demo_not_gated(tmp_path):
    # Demo backend (no --model): accuracy is N/A, manifest thresholds are NOT
    # enforced — the hermetic demo path must keep exiting 0.
    root, _model = _make_real_suite(tmp_path, manifest={"zh_short": 0.60})
    res = subprocess.run(
        [sys.executable, str(TEST_DIR / "run_test.py"), "regression",
         "--suite", "real", "--fixtures-dir", str(root)],
        capture_output=True, text=True, cwd=str(TEST_DIR.parent),
    )
    assert res.returncode == 0, res.stderr
    assert "summary:" in res.stdout
    assert "kylin-audio-demo" in res.stdout


@pytest.mark.skipif(not _have_native_lib(), reason="native lib not built")
def test_real_suite_missing_fixtures_hint(tmp_path):
    root = tmp_path / "empty"
    root.mkdir()
    res = subprocess.run(
        [sys.executable, str(TEST_DIR / "run_test.py"), "regression",
         "--suite", "real", "--fixtures-dir", str(root)],
        capture_output=True, text=True, cwd=str(TEST_DIR.parent),
    )
    assert res.returncode == 2
    assert "gen_speech_fixtures.sh" in res.stderr