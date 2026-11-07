"""Guards for the Phase 1 cross-language E2E samples (sdk-wrapper-e2e-plan.md §4–§5).

Static checks pin the seven `e2e/Mac/<Lang>/sampleMac<Lang>Test` cells (layout,
build manifests, the shared 20-case id set, no hard-coded repository paths).
The Python sample is executed against the built core and its stdout is validated
with `e2e/e2e_contract.py`; when no native library is staged the run skips.
The parity computation lives in `test/conformance/run.py` and is unit-tested here
with synthetic per-language details so divergence detection is verified without
needing every language toolchain on the host.
"""
from __future__ import annotations

import importlib.util
import os
import subprocess
import sys
from pathlib import Path

import pytest

REPO_ROOT = Path(__file__).resolve().parents[1]
E2E_DIR = REPO_ROOT / "e2e"
MAC_DIR = E2E_DIR / "Mac"
HARNESS_PATH = REPO_ROOT / "test" / "conformance" / "run.py"
if str(E2E_DIR) not in sys.path:
    sys.path.insert(0, str(E2E_DIR))

import e2e_contract  # noqa: E402

CASES = [
    "ABI-01", "ABI-02", "ABI-03", "ABI-04", "ABI-05",
    "FUNC-01", "FUNC-02", "FUNC-03", "FUNC-04", "FUNC-05", "FUNC-06",
    "FUNC-07", "FUNC-08", "FUNC-09", "FUNC-10", "FUNC-11",
    "ERR-01", "ERR-02", "ERR-03",
    "LIFE-01",
]
# lang -> (directory lang component, entry source relative to the sample dir)
SAMPLES = {
    "cpp": ("Cpp", "main.cpp"),
    "rust": ("Rust", os.path.join("src", "main.rs")),
    "python": ("Python", "sample.py"),
    "go": ("Go", "main.go"),
    "node": ("Node", "index.js"),
    "java": ("Java", os.path.join("src", "main", "java", "com", "kylin", "e2e",
                                 "SampleMacJavaTest.java")),
    "kotlin": ("Kotlin", os.path.join("src", "main", "kotlin", "com", "kylin", "e2e",
                                     "SampleMacKotlinTest.kt")),
}
# Build manifests required per language (Python needs none).
MANIFESTS = {
    "cpp": "CMakeLists.txt",
    "rust": "Cargo.toml",
    "python": None,
    "go": "go.mod",
    "node": "package.json",
    "java": "build.gradle.kts",
    "kotlin": "build.gradle.kts",
}
CODE_SUFFIXES = {".py", ".rs", ".go", ".js", ".java", ".kt", ".cpp", ".kts", ".txt", ".mod", ".json"}


def _sample_dir(lang):
    lang_component, _entry = SAMPLES[lang]
    return MAC_DIR / lang_component / ("sampleMac%sTest" % lang_component)


def _load_harness():
    spec = importlib.util.spec_from_file_location("conformance_run", HARNESS_PATH)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


# ------------------------------- static layout -------------------------------


@pytest.mark.parametrize("lang", sorted(SAMPLES))
def test_sample_directory_name_and_entry(lang):
    sample = _sample_dir(lang)
    assert sample.is_dir(), "missing sample directory: %s" % sample
    assert sample.name == "sampleMac%sTest" % SAMPLES[lang][0]
    assert (sample / SAMPLES[lang][1]).is_file(), "missing entry source"
    assert (sample / "README.md").is_file(), "missing sample README"


@pytest.mark.parametrize("lang", sorted(SAMPLES))
def test_sample_declares_every_case(lang):
    source = (_sample_dir(lang) / SAMPLES[lang][1]).read_text(encoding="utf-8")
    missing = [case for case in CASES if case not in source]
    assert missing == [], "sample does not declare %s" % missing


@pytest.mark.parametrize("lang", sorted(MANIFESTS))
def test_sample_build_manifest(lang):
    manifest = MANIFESTS[lang]
    if manifest is None:
        return
    assert (_sample_dir(lang) / manifest).is_file(), "missing %s" % manifest


def test_samples_do_not_hard_code_repository_paths():
    offenders = []
    for path in sorted(MAC_DIR.rglob("*")):
        if not path.is_file() or path.suffix not in CODE_SUFFIXES:
            continue
        text = path.read_text(encoding="utf-8", errors="replace")
        for marker in ("C:\\Users\\", "/Users/", "/home/", "KylinAudio-wt-"):
            if marker in text:
                offenders.append("%s contains %r" % (path.relative_to(REPO_ROOT), marker))
    assert offenders == []


def test_harness_registers_seven_desktop_runners():
    harness = _load_harness()
    assert harness.SAMPLE_LANGS == ("cpp", "rust", "python", "go", "node", "java", "kotlin")
    for lang in harness.SAMPLE_LANGS:
        assert harness._sample_path("mac", lang).endswith(
            "sampleMac%sTest" % harness.LANG_DIRS[lang])


# ------------------------------ parity computation -----------------------------


def _detail_v2(full_text="kylin-audio-demo://tokens/80", language="zh"):
    return {
        "fullText": full_text,
        "language": language,
        "durationMs": 1800,
        "segments": [{"text": "hello", "start_ms": 7840, "end_ms": 20800,
                      "confidence": 0.9}],
        "count": 1,
    }


def _detail_wav(sha="4b033be42b262848aae792e6eb94d32b86349c0bdad2d29a15ece5527dc963cd"):
    return {"bytes": 12844, "sha256": sha, "head": "RIFF", "sample_rate": 16000,
            "channels": 1, "encoding": 1}


def _passed_run(v2=None, wav=None, case_ids=("FUNC-05", "FUNC-08")):
    records = []
    if "FUNC-05" in case_ids:
        records.append({"case": "FUNC-05", "status": "pass", "detail": v2 or _detail_v2()})
    if "FUNC-08" in case_ids:
        records.append({"case": "FUNC-08", "status": "pass", "detail": wav or _detail_wav()})
    return {"records": records, "summary": {"ok": True}, "problems": []}


def _parity_by_case(records):
    return {record["case"]: record for record in records}


def test_parity_passes_for_identical_languages():
    harness = _load_harness()
    parity = _parity_by_case(harness.compute_parity({
        "java": _passed_run(), "python": _passed_run(), "rust": _passed_run(),
    }))
    for case in ("PARITY-01", "PARITY-02", "PARITY-03"):
        assert parity[case]["status"] == "pass", parity[case]
        assert parity[case]["detail"]["languages"] == ["java", "python", "rust"]
    assert parity["PARITY-04"]["status"] == "skip"


def test_parity_skips_below_two_languages():
    harness = _load_harness()
    parity = _parity_by_case(harness.compute_parity({"python": _passed_run()}))
    for case in ("PARITY-01", "PARITY-02", "PARITY-03"):
        assert parity[case]["status"] == "skip"
        assert ">= 2 languages" in parity[case]["reason"]


def test_parity_detects_asr_divergence():
    harness = _load_harness()
    parity = _parity_by_case(harness.compute_parity({
        "python": _passed_run(),
        "rust": _passed_run(v2=_detail_v2(full_text="kylin-audio-demo://other")),
    }))
    assert parity["PARITY-01"]["status"] == "fail"
    assert "fullText" in parity["PARITY-01"]["detail"]["error"]


def test_parity_detects_segment_text_divergence():
    harness = _load_harness()
    changed = _detail_v2()
    changed["segments"] = [dict(changed["segments"][0], text="different")]
    parity = _parity_by_case(harness.compute_parity({
        "python": _passed_run(),
        "rust": _passed_run(v2=changed),
    }))
    assert parity["PARITY-01"]["status"] == "fail"
    assert "text differs" in parity["PARITY-01"]["detail"]["error"]


def test_parity_detects_tts_byte_divergence():
    harness = _load_harness()
    parity = _parity_by_case(harness.compute_parity({
        "python": _passed_run(),
        "java": _passed_run(wav=_detail_wav(sha="0" * 64)),
    }))
    assert parity["PARITY-02"]["status"] == "fail"
    assert "sha256" in parity["PARITY-02"]["detail"]["error"]


def test_parity_detects_shape_divergence():
    harness = _load_harness()
    renamed = _detail_v2()
    renamed["full_text"] = renamed.pop("fullText")
    parity = _parity_by_case(harness.compute_parity({
        "python": _passed_run(),
        "kotlin": _passed_run(v2=renamed),
    }))
    assert parity["PARITY-03"]["status"] == "fail"
    assert "keys" in parity["PARITY-03"]["detail"]["error"]


def test_parity_ignores_languages_whose_stream_failed():
    harness = _load_harness()
    failed = {"records": [], "summary": {"ok": False}, "problems": ["boom"]}
    parity = _parity_by_case(harness.compute_parity({
        "python": _passed_run(), "rust": failed,
    }))
    assert parity["PARITY-01"]["status"] == "skip"


def test_parity_tolerances_are_declared():
    harness = _load_harness()
    assert harness.PARITY_MS_TOLERANCE == 1
    assert harness.PARITY_CONF_TOLERANCE == 0.01


# ----------------------------- python sample execution ---------------------------


def _host_library_name():
    if sys.platform == "darwin":
        return "libkylin_audio.dylib"
    if sys.platform == "win32":
        return "kylin_audio.dll"
    return "libkylin_audio.so"


def _find_staged_library():
    value = os.environ.get("KYLINAUDIO_LIB", "")
    if value:
        return value
    name = _host_library_name()
    build = REPO_ROOT / "build"
    if build.is_dir():
        for entry in sorted(build.iterdir()):
            for sub in ("bin", os.path.join("stage", "lib"), "lib"):
                candidate = entry / "release" / sub / name
                if candidate.is_file():
                    return str(candidate)
    return ""


def test_python_sample_stream_matches_contract():
    library = _find_staged_library()
    if not library:
        pytest.skip("no staged libkylin_audio (set KYLINAUDIO_LIB or build first)")
    sample = _sample_dir("python") / "sample.py"
    env = dict(os.environ, KYLINAUDIO_LIB=library)
    result = subprocess.run([sys.executable, str(sample)], cwd=str(sample.parent),
                            env=env, capture_output=True, text=True, timeout=300,
                            check=False)
    records, summary, problems = e2e_contract.validate_stream(result.stdout)
    diagnostics = result.stderr.strip().splitlines()[-6:]
    assert problems == [], "contract violations: %s\nstderr: %s" % (problems, diagnostics)
    assert summary is not None and summary["ok"] is True, (summary, diagnostics)
    assert result.returncode == 0
    assert [record["case"] for record in records] == CASES
