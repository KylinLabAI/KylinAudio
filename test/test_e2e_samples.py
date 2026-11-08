"""Guards for the cross-language E2E samples (sdk-wrapper-e2e-plan.md §4–§5).

Static checks pin the seven desktop language cells for every shipped desktop
platform (`e2e/<Mac|Win|Linux>/<Lang>/sample<Platform><Lang>Test`): layout,
build manifests, the shared 20-case id set, and no hard-coded repository paths.
The Python sample is executed against the built core and its stdout is validated
with `e2e/e2e_contract.py`; when no native library is staged the run skips.
The parity computation lives in `test/conformance/run.py` and is unit-tested here
with synthetic per-language details so divergence detection is verified without
needing every language toolchain on the host. Phase 2 also covers the two
artifact-consumption modes (local build tree vs `kyart pull`) and proves that a
wrong `KYLINAUDIO_LIB` fails loudly instead of reporting green.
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
# plan §6.1 desktop runners: (platform flag, directory component). `any` is the
# host-independent js-lite (emscripten wasm) cell.
PLATFORMS = {"mac": "Mac", "win": "Win", "linux": "Linux", "any": "Any"}
DESKTOP_PLATFORMS = {"mac", "win", "linux"}
# lang -> (directory lang component, entry source relative to the sample dir).
# `{platform}` is the capitalised directory component.
SAMPLES = {
    "cpp": ("Cpp", "main.cpp"),
    "rust": ("Rust", os.path.join("src", "main.rs")),
    "python": ("Python", "sample.py"),
    "go": ("Go", "main.go"),
    "node": ("Node", "index.js"),
    "java": ("Java", os.path.join("src", "main", "java", "com", "kylin", "e2e",
                                 "Sample{platform}JavaTest.java")),
    "kotlin": ("Kotlin", os.path.join("src", "main", "kotlin", "com", "kylin", "e2e",
                                     "Sample{platform}KotlinTest.kt")),
    "dart": ("Dart", os.path.join("bin", "main.dart")),
    "swift": ("Swift", os.path.join("Sources", "sampleMacSwiftTest", "main.swift")),
    "js-lite": ("JsLite", "runner.mjs"),
}
# Languages that only exist on one kind of cell (plan §3: Swift is macOS-only;
# js-lite is a WASM cell, so it belongs to `any` and no desktop platform).
PLATFORM_APPLICABILITY = {"swift": {"mac"}, "js-lite": {"any"}}
# Build manifests required per language (Python and js-lite need none).
MANIFESTS = {
    "cpp": "CMakeLists.txt",
    "rust": "Cargo.toml",
    "python": None,
    "go": "go.mod",
    "node": "package.json",
    "java": "build.gradle.kts",
    "kotlin": "build.gradle.kts",
    "dart": "pubspec.yaml",
    "swift": "Package.swift",
    "js-lite": None,
}
CODE_SUFFIXES = {".py", ".rs", ".go", ".js", ".mjs", ".java", ".kt", ".cpp", ".kts", ".txt",
                 ".mod", ".json", ".dart", ".swift", ".yaml", ".modulemap", ".h"}


def _applies(platform, lang):
    return platform in PLATFORM_APPLICABILITY.get(lang, DESKTOP_PLATFORMS)


def _sample_dir(platform, lang):
    platform_component, lang_component = PLATFORMS[platform], SAMPLES[lang][0]
    return E2E_DIR / platform_component / lang_component / (
        "sample%s%sTest" % (platform_component, lang_component))


def _entry(platform, lang):
    platform_component = PLATFORMS[platform]
    return SAMPLES[lang][1].format(platform=platform_component)


def _load_harness():
    spec = importlib.util.spec_from_file_location("conformance_run", HARNESS_PATH)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


# ------------------------------- static layout -------------------------------


@pytest.mark.parametrize("platform", sorted(PLATFORMS))
@pytest.mark.parametrize("lang", sorted(SAMPLES))
def test_sample_directory_name_and_entry(platform, lang):
    if not _applies(platform, lang):
        pytest.skip("%s is not a %s cell" % (lang, platform))
    sample = _sample_dir(platform, lang)
    assert sample.is_dir(), "missing sample directory: %s" % sample
    assert sample.name == "sample%s%sTest" % (PLATFORMS[platform], SAMPLES[lang][0])
    assert (sample / _entry(platform, lang)).is_file(), "missing entry source"
    assert (sample / "README.md").is_file(), "missing sample README"


@pytest.mark.parametrize("platform", sorted(PLATFORMS))
@pytest.mark.parametrize("lang", sorted(SAMPLES))
def test_sample_declares_every_case(platform, lang):
    if not _applies(platform, lang):
        pytest.skip("%s is not a %s cell" % (lang, platform))
    source = (_sample_dir(platform, lang) / _entry(platform, lang)).read_text(encoding="utf-8")
    missing = [case for case in CASES if case not in source]
    assert missing == [], "sample does not declare %s" % missing


@pytest.mark.parametrize("platform", sorted(PLATFORMS))
@pytest.mark.parametrize("lang", sorted(MANIFESTS))
def test_sample_build_manifest(platform, lang):
    if not _applies(platform, lang):
        pytest.skip("%s is not a %s cell" % (lang, platform))
    manifest = MANIFESTS[lang]
    if manifest is None:
        return
    assert (_sample_dir(platform, lang) / manifest).is_file(), "missing %s" % manifest


def test_samples_do_not_hard_code_repository_paths():
    offenders = []
    # Toolchain outputs (`build/`, `.gradle/`, target dirs) are generated, gitignored,
    # and legitimately record the checkout path; the rule is about checked-in sources.
    generated = {"build", ".gradle", "target", "node_modules", "vendor"}
    for platform_dir in PLATFORMS.values():
        for path in sorted((E2E_DIR / platform_dir).rglob("*")):
            if not path.is_file() or path.suffix not in CODE_SUFFIXES:
                continue
            if generated.intersection(path.relative_to(E2E_DIR / platform_dir).parts):
                continue
            text = path.read_text(encoding="utf-8", errors="replace")
            for marker in ("C:\\Users\\", "/Users/", "/home/", "KylinAudio-wt-"):
                if marker in text:
                    offenders.append("%s contains %r" % (path.relative_to(REPO_ROOT), marker))
    assert offenders == []


def test_macos_swift_header_copy_matches_the_core():
    """The Swift cell vendors the public header; the copy must not drift."""
    copied = (E2E_DIR / "Mac" / "Swift" / "sampleMacSwiftTest" / "Sources"
              / "CKylinAudio" / "include" / "kylin_audio.h")
    core = REPO_ROOT / "core" / "local" / "include" / "kylin_audio.h"
    assert copied.is_file(), "missing vendored header: %s" % copied
    assert copied.read_bytes() == core.read_bytes(), (
        "e2e/Mac/Swift/.../kylin_audio.h drifted from core/local/include/kylin_audio.h")


def test_harness_registers_desktop_runners_per_platform():
    harness = _load_harness()
    assert harness.DESKTOP_SAMPLE_LANGS == (
        "cpp", "rust", "python", "go", "node", "java", "kotlin", "dart")
    assert harness.PLATFORM_SAMPLE_LANGS["win"] == harness.DESKTOP_SAMPLE_LANGS
    assert harness.PLATFORM_SAMPLE_LANGS["linux"] == harness.DESKTOP_SAMPLE_LANGS
    assert harness.PLATFORM_SAMPLE_LANGS["mac"] == (
        harness.DESKTOP_SAMPLE_LANGS + ("swift",))
    # js-lite is the host-independent WASM cell: `any` only, never a desktop row.
    assert harness.PLATFORM_SAMPLE_LANGS["any"] == ("js-lite",)
    for platform, platform_component in PLATFORMS.items():
        for lang in harness.PLATFORM_SAMPLE_LANGS[platform]:
            assert harness._sample_path(platform, lang).endswith(
                "sample%s%sTest" % (platform_component, harness.LANG_DIRS[lang]))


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


def _detail_error(message="kylin_audio_create: unknown capability 'bogus'"):
    return {"handle": False, "error": message}


def _passed_run(v2=None, wav=None, case_ids=("FUNC-05", "FUNC-08"), error=None):
    records = []
    if "FUNC-05" in case_ids:
        records.append({"case": "FUNC-05", "status": "pass", "detail": v2 or _detail_v2()})
    if "FUNC-08" in case_ids:
        records.append({"case": "FUNC-08", "status": "pass", "detail": wav or _detail_wav()})
    if "ERR-01" in case_ids:
        records.append({"case": "ERR-01", "status": "pass",
                        "detail": error or _detail_error()})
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
    # PARITY-04 needs an ERR-01 record in at least two languages; these runs
    # carry only FUNC-05/FUNC-08, so it is a visible skip, never a pass.
    assert parity["PARITY-04"]["status"] == "skip"
    assert "ERR-01" in parity["PARITY-04"]["reason"]


def test_parity_04_passes_when_error_strings_match():
    harness = _load_harness()
    parity = _parity_by_case(harness.compute_parity({
        "python": _passed_run(case_ids=("FUNC-05", "FUNC-08", "ERR-01")),
        "node": _passed_run(case_ids=("FUNC-05", "FUNC-08", "ERR-01")),
    }))
    assert parity["PARITY-04"]["status"] == "pass", parity["PARITY-04"]
    assert parity["PARITY-04"]["detail"]["languages"] == ["node", "python"]
    assert "unknown capability" in parity["PARITY-04"]["detail"]["error"]


def test_parity_04_fails_when_a_wrapper_rewords_the_error():
    harness = _load_harness()
    parity = _parity_by_case(harness.compute_parity({
        "python": _passed_run(case_ids=("FUNC-05", "FUNC-08", "ERR-01")),
        "node": _passed_run(case_ids=("FUNC-05", "FUNC-08", "ERR-01"),
                            error=_detail_error("kaput: bogus")),
    }))
    assert parity["PARITY-04"]["status"] == "fail"
    assert "kaput: bogus" in parity["PARITY-04"]["detail"]["error"]


def test_parity_04_fails_on_an_empty_error_string():
    harness = _load_harness()
    parity = _parity_by_case(harness.compute_parity({
        "python": _passed_run(case_ids=("FUNC-05", "FUNC-08", "ERR-01")),
        "node": _passed_run(case_ids=("FUNC-05", "FUNC-08", "ERR-01"),
                            error=_detail_error("   ")),
    }))
    assert parity["PARITY-04"]["status"] == "fail"
    assert "empty error string" in parity["PARITY-04"]["detail"]["error"]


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


def _host_platform():
    return {"darwin": "mac", "win32": "win"}.get(sys.platform, "linux")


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


@pytest.mark.parametrize("platform", sorted(PLATFORMS))
def test_python_sample_stream_matches_contract(platform):
    # The Python sample resolves the host library name (ctypes cannot load a
    # foreign `.dll`/`.so`), so only the host cell can run here; the other
    # platforms are executed by their own CI runners.
    if platform != _host_platform():
        pytest.skip("cell runs only on its own platform (%s)" % platform)
    library = _find_staged_library()
    if not library:
        pytest.skip("no staged libkylin_audio (set KYLINAUDIO_LIB or build first)")
    sample = _sample_dir(platform, "python") / "sample.py"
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


# -------------------------- artifact consumption modes --------------------------


def test_pulled_artifact_mode_resolves_vendor_checkout(monkeypatch, tmp_path):
    harness = _load_harness()
    monkeypatch.delenv("KYLINAUDIO_LIB", raising=False)
    # The fallback `vendor/kylinaudio` checkout lives under the repo root; point it
    # at an empty dir so a real pull on a developer machine cannot mask the assertions.
    monkeypatch.setattr(harness, "REPO_ROOT", str(tmp_path / "repo"))
    monkeypatch.setenv("KYLINAUDIO_DIR", str(tmp_path))
    assert harness._resolve_library("win", artifact="pulled") == ""
    (tmp_path / "lib").mkdir()
    pulled = tmp_path / "lib" / "kylin_audio.dll"
    pulled.write_bytes(b"")
    assert harness._resolve_library("win", artifact="pulled") == str(pulled)


def test_pulled_artifact_mode_does_not_fall_back_to_build_tree(monkeypatch, tmp_path):
    harness = _load_harness()
    monkeypatch.delenv("KYLINAUDIO_LIB", raising=False)
    monkeypatch.delenv("KYLINAUDIO_DIR", raising=False)
    # The pulled mode only inspects vendor/kylinaudio; with an empty vendor dir
    # it must report "missing" instead of silently using build/.
    monkeypatch.setattr(harness, "REPO_ROOT", str(tmp_path))
    assert harness._resolve_library("win", artifact="pulled") == ""


def test_explicit_library_wins(monkeypatch, tmp_path):
    harness = _load_harness()
    monkeypatch.delenv("KYLINAUDIO_LIB", raising=False)
    package = tmp_path / "kylin_audio.dll"
    package.write_bytes(b"")
    assert harness._resolve_library("win", artifact="pulled", library=str(package)) == str(package)


def test_wrong_library_path_fails_loudly():
    sample = _sample_dir("win", "python") / "sample.py"
    bogus = REPO_ROOT / "build" / "does-not-exist" / "kylin_audio.dll"
    env = dict(os.environ, KYLINAUDIO_LIB=str(bogus))
    result = subprocess.run([sys.executable, str(sample)], cwd=str(sample.parent),
                            env=env, capture_output=True, text=True, timeout=300,
                            check=False)
    records, summary, problems = e2e_contract.validate_stream(result.stdout)
    assert problems == [], "a wrong library must still emit a valid contract stream"
    assert summary is not None and summary["ok"] is False
    assert summary["failed"] >= 1, summary
    abi01 = next(record for record in records if record["case"] == "ABI-01")
    assert abi01["status"] == "fail"
    assert result.returncode != 0, "a wrong KYLINAUDIO_LIB must exit non-zero"
    assert str(bogus) in (abi01["detail"].get("error") or "")


@pytest.mark.parametrize("platform", sorted(PLATFORMS))
@pytest.mark.parametrize("lang", ["cpp", "rust", "go", "node", "dart"])
def test_native_samples_treat_explicit_library_as_exclusive(platform, lang):
    """A wrong KYLINAUDIO_LIB must never fall through to the build tree.

    Harness-level resolution already refuses to fall back, but each sample
    resolves the library itself; a sample that kept the build-tree candidates
    after an explicit path could load a stale library and report a green run
    for the wrong artifact. The exclusive branch is the invariant this guards.
    """
    if not _applies(platform, lang):
        pytest.skip("%s is not a %s cell" % (lang, platform))
    source = (_sample_dir(platform, lang) / _entry(platform, lang)).read_text(encoding="utf-8")
    marker = "explicit library is exclusive"
    assert marker in source, "%s/%s lost the exclusive KYLINAUDIO_LIB branch" % (platform, lang)
