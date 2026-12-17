"""Unit guards for the SDK standards contracts. Fully isolated, no network/I/O
outside the system temp folder (test-automation-guide.md §3)."""
from __future__ import annotations

import importlib.util
import json
import subprocess
import sys
from pathlib import Path

import pytest

REPO_ROOT = Path(__file__).resolve().parents[2]
E2E_DIR = REPO_ROOT / "test" / "e2e"
sys.path.insert(0, str(REPO_ROOT / "test" / "tools"))
sys.path.insert(0, str(REPO_ROOT / "scripts"))
import sdk_contract as contract  # noqa: E402
import module_contract as modules  # noqa: E402


def _load(path):
    return json.loads(Path(path).read_text(encoding="utf-8"))


def _import(name, path):
    spec = importlib.util.spec_from_file_location(name, path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


RUN = _import("e2e_run", E2E_DIR / "scripts" / "run.py")
COMPARE = _import("e2e_compare", E2E_DIR / "scripts" / "compare.py")


def test_case_set_is_small_versioned_and_has_fixed_goldens():
    spec = _load(E2E_DIR / "cases" / "v1.json")
    ids = [case["id"] for case in spec["cases"]]
    assert ids == ["C%02d" % n for n in range(1, 10)]
    assert spec["abi_major"] == 1
    assert spec["pinned_version"] == "v0.1.0"
    for case in spec["cases"]:
        assert "golden" in case and "error_code" in case, case["id"]
        assert case["golden"] is not None
    negative = [case for case in spec["cases"] if case.get("mode") == "negative-missing-lib"]
    assert [case["id"] for case in negative] == ["C08"]


def test_golden_payload_is_canonical_and_matches_the_case_set():
    spec = _load(E2E_DIR / "cases" / "v1.json")
    rows = [{"case_id": case["id"], "ok": True,
             "error_code": case["error_code"], "value": case["golden"]}
            for case in spec["cases"]]
    expected = contract.canonical_bytes(contract.results_payload(rows))
    actual = (E2E_DIR / "golden" / "v1.json").read_bytes()
    assert contract.compare_results(expected, actual)
    assert actual.endswith(b"\n")
    assert b"\r" not in actual
    assert b"timestamp" not in actual and b"runner" not in actual


def test_compare_gate_is_byte_identical_and_rejects_uncanonical_input(tmp_path):
    golden = E2E_DIR / "golden" / "v1.json"
    assert COMPARE.compare(golden, [golden]) == COMPARE.EXIT_OK

    tampered = tmp_path / "tampered.json"
    tampered.write_bytes(golden.read_bytes().replace(b"two_handles_ok", b"two_handles_KO"))
    assert COMPARE.compare(golden, [tampered]) == COMPARE.EXIT_MISMATCH

    uncanonical = tmp_path / "uncanonical.json"
    uncanonical.write_text(json.dumps({"results": []}, indent=2), encoding="utf-8")
    assert COMPARE.compare(golden, [uncanonical]) == COMPARE.EXIT_MISMATCH

    no_results = tmp_path / "no_results.json"
    no_results.write_bytes(contract.canonical_bytes({"status": "ok"}))
    assert COMPARE.compare(golden, [no_results]) == COMPARE.EXIT_MISMATCH


def test_results_and_environment_reports_are_separate(tmp_path):
    row = {"case_id": "C01", "ok": True, "error_code": 0, "value": "v0.1.0"}
    results = tmp_path / "results.json"
    report = tmp_path / "environment.json"
    contract.write_results(results, [row])
    contract.write_environment(report, product="kylinaudio", sdk_version="v0.1.0",
                               platform="windows-x64", language="python",
                               binding="ctypes", native_loaded=True, runner="host")
    payload = results.read_bytes()
    env = _load(report)
    assert payload == contract.canonical_bytes(contract.results_payload([row]))
    assert env["native_loaded"] is True
    assert "native_loaded" not in payload.decode("utf-8")
    assert "runner" not in payload.decode("utf-8")
    with pytest.raises(contract.ContractError):
        contract.write_environment(report, unexpected_field=1)
    with pytest.raises(contract.ContractError):
        contract.write_results(results, [{"case_id": "C01"}])


def test_external_consumer_guard_fails_closed():
    contract.assert_external_consumer("artifact-cli install --frozen")
    for bad in ("../../core/local/anything", "wrappers/python/kylin_audio.py",
                "#include <kylin_audio.h>", "third_party/whisper.cpp",
                "build/windows-x64/release/bin"):
        with pytest.raises(contract.ContractError):
            contract.assert_external_consumer(bad, "bad.json")


def test_sha256_verification_is_fail_closed():
    data = b"published-bytes"
    digest = contract.sha256_bytes(data)
    contract.verify_sha256(data, digest)
    contract.verify_sha256(data, digest.upper())
    for bad in ("", "deadbeef", "z" * 64, contract.sha256_bytes(b"other")):
        with pytest.raises(contract.ContractError):
            contract.verify_sha256(data, bad)
    with pytest.raises(contract.ContractError):
        contract.validate_sha256_digest("not-a-digest", "lock")


def test_additive_manifest_reader_preserves_unknown_fields():
    raw = json.dumps({"product": "kylinaudio", "version": "v0.1.0",
                      "platforms": ["python-any"], "files": [],
                      "future_field": {"kept": True}}).encode("utf-8")
    doc = contract.read_additive_manifest(raw)
    assert doc["future_field"] == {"kept": True}
    assert doc["product"] == "kylinaudio" and doc["version"] == "v0.1.0"
    with pytest.raises(contract.ContractError):
        contract.read_additive_manifest(b'{"version":"v0.1.0"}')
    with pytest.raises(contract.ContractError):
        contract.read_additive_manifest(b"[]")


def test_single_asset_size_guard(tmp_path, monkeypatch):
    assert contract.MAX_ASSET_BYTES == 2 * 1024 * 1024 * 1024
    asset = tmp_path / "asset.zip"
    asset.write_bytes(b"0123456789")
    contract.assert_asset_size(asset)
    monkeypatch.setattr(contract, "MAX_ASSET_BYTES", 4)
    with pytest.raises(contract.ContractError):
        contract.assert_asset_size(asset)


def test_gitattributes_protects_canonical_payload_line_endings():
    attributes = (REPO_ROOT / ".gitattributes").read_text(encoding="utf-8")
    assert "test/e2e/*.json -text" in attributes
    assert "test/e2e/**/*.json -text" in attributes
    proc = subprocess.run(
        ["git", "check-attr", "text", "--", "test/e2e/golden/v1.json"],
        capture_output=True, text=True, cwd=REPO_ROOT, check=True)
    assert "unset" in proc.stdout, proc.stdout


def test_c_abi_header_declares_version_threading_and_length():
    header = (REPO_ROOT / "core" / "local" / "include" / "kylin_audio.h").read_text(encoding="utf-8")
    assert "#define KYLIN_AUDIO_ABI_VERSION_MAJOR 1" in header
    assert "EXPLICIT BYTE LENGTH" in header
    assert "Threading / handle Send semantics" in header
    assert "kylin_audio_capabilities" in header
    assert "kylin_audio_last_error" in header
    assert _load(E2E_DIR / "cases" / "v1.json")["abi_major"] == 1
    swift_copy = (REPO_ROOT / "e2e" / "Mac" / "Swift" / "sampleMacSwiftTest" /
                  "Sources" / "CKylinAudio" / "include" / "kylin_audio.h")
    assert swift_copy.read_bytes() == (REPO_ROOT / "core" / "local" / "include" /
                                      "kylin_audio.h").read_bytes()


def test_build_entry_exposes_e2e_on_existing_subcommands():
    for subcommand in ("build", "test"):
        out = subprocess.run(
            [sys.executable, str(REPO_ROOT / "scripts" / "build.py"), subcommand, "--help"],
            capture_output=True, text=True, cwd=REPO_ROOT, check=True).stdout
        assert "--e2e" in out and "--app" in out
    out = subprocess.run(
        [sys.executable, str(REPO_ROOT / "scripts" / "build.py"),
         "test", "--e2e", "--dry-run"],
        capture_output=True, text=True, cwd=REPO_ROOT, check=True).stdout
    assert "run.py" in out and "--dry-run" in out


def test_negative_missing_library_mode_records_a_hard_error(tmp_path):
    out = tmp_path / "results.json"
    report = tmp_path / "environment.json"
    library = tmp_path / "missing_native.dll"   # deliberately does not exist
    assert RUN.main(["--version", "v0.1.0", "--negative-missing-lib",
                     "--library", str(library),
                     "--out", str(out), "--report", str(report)]) == RUN.EXIT_OK
    # Independent oracle: the REVIEWED C08 row from the golden file, not a value
    # derived from the row this run produced.
    golden_rows = _load(E2E_DIR / "golden" / "v1.json")["results"]
    expected = contract.canonical_bytes(contract.results_payload(
        [row for row in golden_rows if row["case_id"] == "C08"]))
    assert out.read_bytes() == expected
    assert _load(report)["native_loaded"] is False


def test_compare_gate_rejects_empty_and_invalid_goldens(tmp_path):
    golden = E2E_DIR / "golden" / "v1.json"
    assert COMPARE.compare(golden, [], strict=True) == COMPARE.EXIT_MISMATCH
    broken = tmp_path / "golden.json"
    broken.write_text("{not json", encoding="utf-8")
    assert COMPARE.compare(broken, [golden]) == COMPARE.EXIT_MISMATCH
    no_results = tmp_path / "no_results.json"
    no_results.write_bytes(contract.canonical_bytes({"status": "ok"}))
    assert COMPARE.compare(no_results, [golden]) == COMPARE.EXIT_MISMATCH
    assert COMPARE.compare(golden, [golden, golden],
                           strict=True) == COMPARE.EXIT_MISMATCH


def test_contract_self_check_is_green():
    assert RUN.main(["--self-check"]) == RUN.EXIT_OK


def test_module_locator_env_is_ignored_and_explicit_path_is_exclusive(monkeypatch, tmp_path):
    bundle_root = tmp_path / "bundle"
    bundle_root.mkdir()
    env_lib = tmp_path / "env" / "kylin_audio.dll"
    env_lib.parent.mkdir()
    env_lib.write_bytes(b"")
    monkeypatch.setenv("KYLINAUDIO_LIB", str(env_lib))
    monkeypatch.setenv("NODE_PATH", str(tmp_path))

    with pytest.raises(modules.ContractError) as exc:
        modules.resolve_library(root=bundle_root, platform_slug="windows-x64")
    assert str(env_lib) not in str(exc.value), "resolver used KYLINAUDIO_LIB"

    explicit = tmp_path / "explicit.dll"
    explicit.write_bytes(b"")
    assert modules.resolve_library(explicit_path=explicit, root=bundle_root,
                                   platform_slug="windows-x64") == explicit.resolve()

    missing = tmp_path / "missing.dll"
    with pytest.raises(modules.ContractError) as exc:
        modules.resolve_library(explicit_path=missing, root=bundle_root,
                                platform_slug="windows-x64")
    assert str(missing) in str(exc.value)


def test_declared_version_comes_from_manifest_not_a_contract_copy(tmp_path, monkeypatch):
    monkeypatch.setattr(modules, "REPO_ROOT", tmp_path)
    (tmp_path / "kylinartifacts.json").write_text(
        json.dumps({"dependencies": [{"product": "kylinaudio", "version": "v9.9.9"}]}),
        encoding="utf-8")
    assert modules.declared_version("kylinaudio") == "v9.9.9"
    assert "version" not in modules.load_contract()


def test_e2e_app_rpath_covers_resolved_staged_and_adjacent_layouts():
    source = (REPO_ROOT / "examples" / "e2e_app" / "build.rs").read_text(encoding="utf-8")
    assert "let dir = lib.parent()" in source
    assert '-Wl,-rpath,{}", dir.display()' in source, \
        "resolved app-owned dir is not an rpath"
    assert '"$ORIGIN"' in source and '"$ORIGIN/../lib"' in source
    assert '"@loader_path"' in source and '"@loader_path/../lib"' in source


def test_cpp_example_rpath_matches_resolved_module_directory():
    source = (REPO_ROOT / "scripts" / "build.py").read_text(encoding="utf-8")
    assert '"-Wl,-rpath," + str(lib.parent)' in source, \
        "cpp example lost the resolved app-owned rpath"
    assert '"$ORIGIN/../lib"' in source and '"@loader_path/../lib"' in source


def test_ios_native_file_matches_xcframework_install_path():
    module = modules.get_module("kylinaudio-core")
    native = modules.native_file("ios-arm64")
    assert native == "libkylin_audio.a"
    assert "KylinAudio.xcframework/ios-arm64/" + native in module["install_path"]
    assert "static link" in module["runtime_resolver"]


def test_go_wrapper_links_exact_app_owned_module_paths():
    source = (REPO_ROOT / "wrappers" / "go" / "kylin_audio.go").read_text(encoding="utf-8")
    assert "-lkylin_audio" not in source, "bare -l name permits a system fallback"
    for slug in ("linux-x64", "linux-arm64", "darwin-x64", "darwin-arm64", "windows-x64"):
        assert slug in source, "%s has no explicit module path" % slug
    for directive in ("#cgo linux,amd64 LDFLAGS:", "#cgo linux,arm64 LDFLAGS:",
                      "#cgo darwin,amd64 LDFLAGS:", "#cgo darwin,arm64 LDFLAGS:",
                      "#cgo windows,amd64 LDFLAGS:"):
        assert directive in source
    # cdylibs are staged in stage/lib; lib/ only holds static libraries.
    assert "release/stage/lib/libkylin_audio.so" in source
    assert "release/stage/lib/libkylin_audio.dylib" in source
    assert "release/lib/libkylin_audio.so" not in source
    assert "release/lib/libkylin_audio.dylib" not in source
