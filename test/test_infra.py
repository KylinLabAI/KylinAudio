"""Unit tests for the P6 test infrastructure.

Covers `test/compare_text.py` (pure-Python) and the `test/run_test.py` harness
(demo mode). The run_test cases need the native lib on the library search path
(``cargo build --release``), mirroring the Python wrapper's own constraint — they
are skipped when the lib is absent so CI without a build can still run the pure
parts.
"""
import os
import subprocess
import sys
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
        from kylin_asr.kylin_asr import _find_library  # noqa: E402
        _find_library()
        return True
    except Exception:
        return False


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
    assert "kylin-asr-demo" in res.stdout


@pytest.mark.skipif(not _have_native_lib(), reason="native lib not built")
def test_run_test_missing_model_rejected():
    res = subprocess.run(
        [sys.executable, str(TEST_DIR / "run_test.py"), "regression", "--model", "/no/such/model.bin"],
        capture_output=True, text=True, cwd=str(TEST_DIR.parent),
    )
    assert res.returncode != 0
    assert "model not found" in res.stderr or "model not found" in res.stdout