"""Integration guards: the E2E subtree really is a strict external consumer and
the in-package manifest survives a producer -> consumer round-trip."""
from __future__ import annotations

import importlib.util
import json
import re
import subprocess
import sys
from pathlib import Path

import pytest

REPO_ROOT = Path(__file__).resolve().parents[2]
E2E_DIR = REPO_ROOT / "test" / "e2e"
sys.path.insert(0, str(REPO_ROOT / "test" / "tools"))
import sdk_contract as contract  # noqa: E402


def _load(path):
    return json.loads(Path(path).read_text(encoding="utf-8"))


def _import(name, path):
    spec = importlib.util.spec_from_file_location(name, path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


RUN = _import("e2e_run_integration", E2E_DIR / "scripts" / "run.py")
BUILD = _import("kylin_build_integration", REPO_ROOT / "scripts" / "build.py")


def test_committed_declaration_and_lock_agree_fail_closed():
    decl = RUN.declaration()
    lock = RUN.lock()
    assert RUN.assert_lock_fail_closed(decl, lock) == "v0.1.0"

    drifted = dict(lock, version="v0.1.1")
    with pytest.raises(contract.ContractError):
        RUN.assert_lock_fail_closed(decl, drifted)

    no_digest = dict(lock, resolved=[dict(lock["resolved"][0], sha256="")])
    with pytest.raises(contract.ContractError):
        RUN.assert_lock_fail_closed(decl, no_digest)

    no_wrapper = dict(lock, resolved=[lock["resolved"][1]])
    with pytest.raises(contract.ContractError):
        RUN.assert_lock_fail_closed(decl, no_wrapper)

    with pytest.raises(contract.ContractError):
        RUN.assert_lock_fail_closed({"dependencies": []}, lock)


def test_lock_digests_are_real_sha256_values_and_verify_fail_closed():
    for asset in RUN.lock()["resolved"]:
        digest = contract.validate_sha256_digest(asset["sha256"], asset["filename"])
        assert len(digest) == 64
    data = b"published-bytes"
    with pytest.raises(contract.ContractError):
        contract.verify_sha256(data, RUN.lock()["resolved"][0]["sha256"])
    contract.verify_sha256(data, contract.sha256_bytes(data))


def test_consumer_inputs_contain_no_producer_internal_references():
    files = [E2E_DIR / "kylinartifacts.json", E2E_DIR / "kylinartifacts.lock"]
    for root in ("apps", "cases", "golden"):
        files.extend(sorted((E2E_DIR / root).rglob("*.json")))
    assert len(files) >= 5
    # Independent of the helper's own regex, so this cannot pass tautologically.
    forbidden = re.compile(
        r"(?:core|wrappers|third_party|build|include)/|kylin_audio\.h|"
        r"KYLINAUDIO_(?:LIB|DIR)", re.I)
    for path in files:
        text = path.read_text(encoding="utf-8")
        assert not forbidden.search(text), "producer reference in %s" % path
    assert RUN.consumer_inputs_clean() == len(files)


def test_e2e_subtree_commits_no_vendor_bytes_or_native_libraries():
    bad = [p for p in E2E_DIR.rglob("*")
           if p.is_file() and (p.suffix in {".dll", ".so", ".dylib", ".a", ".wasm", ".whl"}
                               or "vendor" in p.parts)]
    assert bad == []
    assert (E2E_DIR / "kylinartifacts.json").is_file()
    assert (E2E_DIR / "kylinartifacts.lock").is_file()


def test_matrix_covers_eleven_cells_six_platforms_and_eleven_languages():
    apps = RUN.cells()
    assert len(apps) == 11
    assert sum(1 for a in apps if a["axis"] == "platform-primary") == 6
    assert sum(1 for a in apps if a["axis"] == "language-primary") == 5
    assert {a["language"] for a in apps} == {
        "go", "node", "cpp", "swift", "kotlin", "arkts", "python",
        "rust", "java", "dart", "js-lite",
    }
    platforms = {p for a in apps for p in a["platform"].split("+")}
    assert {"windows-x64", "darwin-arm64", "linux-x64", "ios-arm64",
            "android-arm64", "ohos-arm64"} <= platforms
    assert any(a["binding"] == "wasm" and "headless-browser" in a["runner"] for a in apps)
    assert RUN.cells(app="sampleWinGoTest")[0]["language"] == "go"
    with pytest.raises(contract.ContractError):
        RUN.cells(app="sampleNoSuchTest")


def test_product_manifest_round_trip_is_additive_only(tmp_path):
    staging = tmp_path / "stage"
    (staging / "wrappers").mkdir(parents=True)
    payload = (staging / "wrappers" / "glue.py")
    payload.write_bytes(b"# thin binding only\n")
    BUILD.write_product_metadata(staging, "python-any", "v0.1.0")

    manifest_path = staging / "kylinaudio.json"
    doc = _load(manifest_path)
    assert doc["product"] == "kylinaudio"
    assert doc["version"] == "v0.1.0"
    assert doc["platforms"] == ["python-any"]
    assert any(entry["path"] == "wrappers/glue.py" for entry in doc["files"])
    for entry in doc["files"]:
        contract.verify_sha256((staging / entry["path"]).read_bytes(),
                               entry["sha256"], entry["path"])

    # A future producer adds a field; an older consumer must keep it verbatim.
    doc["future_field"] = {"kept": True}
    raw = json.dumps(doc).encode("utf-8")
    consumed = contract.read_additive_manifest(raw)
    assert consumed["future_field"] == {"kept": True}
    assert consumed["files"] == doc["files"]


def test_package_size_guard_is_wired_into_the_single_entry(tmp_path, monkeypatch):
    """Deleting the `_assert_asset_sizes(collected)` call in cmd_package must
    make this test fail — a spy, not just a direct helper call."""
    from types import SimpleNamespace
    from unittest import mock

    asset = tmp_path / "pkg" / "asset.zip"
    asset.parent.mkdir(parents=True)
    asset.write_bytes(b"0123456789")
    with mock.patch.object(BUILD, "_assert_asset_sizes") as spy, \
            mock.patch.object(BUILD, "resolve_platform", return_value="windows-x64"), \
            mock.patch.object(BUILD, "resolve_version", return_value="v0.1.0"), \
            mock.patch.object(BUILD, "ensure_layout", return_value=tmp_path), \
            mock.patch.object(BUILD, "DIST_ROOT", tmp_path / "dist"), \
            mock.patch.object(BUILD, "copy2"), \
            mock.patch.object(BUILD, "_assert_thin"), \
            mock.patch.object(BUILD, "assert_complete"):
        args = SimpleNamespace(platform="auto", allow_cross=False, version="v0.1.0",
                               config="release", strict=False, lang="all")
        assert BUILD.cmd_package(args) == 0
        spy.assert_called_once()
        assert any(p.name == "asset.zip" for p in spy.call_args[0][0])

    monkeypatch.setattr(contract, "MAX_ASSET_BYTES", 4)
    with pytest.raises(contract.ContractError):
        BUILD._assert_asset_sizes([asset])


def test_empty_asset_set_does_not_require_the_test_tree(monkeypatch):
    """The guard must not crash a source-only checkout when there is nothing
    to check (review round 1, finding 1)."""
    import builtins
    real_import = builtins.__import__

    def guard_import(name, *args, **kwargs):
        if name == "sdk_contract":
            raise AssertionError("sdk_contract imported for an empty asset set")
        return real_import(name, *args, **kwargs)

    monkeypatch.setattr(builtins, "__import__", guard_import)
    BUILD._assert_asset_sizes([])


def test_published_asset_verification_is_fail_closed(tmp_path):
    """Real downloaded bytes are sha256-verified against the committed lock."""
    locked = {"resolved": [{"filename": "a.zip",
                            "sha256": contract.sha256_bytes(b"bytes")}]}
    (tmp_path / "a.zip").write_bytes(b"bytes")
    assert RUN.verify_published_assets(locked, tmp_path) == 1
    (tmp_path / "a.zip").write_bytes(b"tampered")
    with pytest.raises(contract.ContractError):
        RUN.verify_published_assets(locked, tmp_path)
    with pytest.raises(contract.ContractError):
        RUN.verify_published_assets(locked, tmp_path / "empty")
    # A PARTIAL closure must fail too: two locked assets, only one restored.
    (tmp_path / "a.zip").write_bytes(b"bytes")
    two = {"resolved": [
        {"filename": "a.zip", "sha256": contract.sha256_bytes(b"bytes")},
        {"filename": "b.zip", "sha256": contract.sha256_bytes(b"more")},
    ]}
    with pytest.raises(contract.ContractError, match="partial closure"):
        RUN.verify_published_assets(two, tmp_path)
    (tmp_path / "a.zip").write_bytes(b"bytes")
    (tmp_path / "b.zip").write_bytes(b"more")
    assert RUN.verify_published_assets(two, tmp_path) == 2


def test_e2e_result_dir_is_cleaned_before_each_run(tmp_path, monkeypatch):
    """A stale payload from a previous run must never be graded as fresh."""
    from types import SimpleNamespace
    from unittest import mock

    result_dir = tmp_path / "build" / "e2e" / "results"
    result_dir.mkdir(parents=True)
    (result_dir / "stale.json").write_bytes(b"stale")
    (result_dir / "sample.environment.json").write_bytes(b"environment")
    golden = E2E_DIR / "golden" / "v1.json"
    calls = []

    def fake_run(cmd, cwd=None, **kwargs):
        calls.append([str(part) for part in cmd])
        if any("run.py" in str(part) for part in cmd):
            (result_dir / "fresh.json").write_bytes(golden.read_bytes())
        return None

    monkeypatch.setattr(BUILD, "BUILD_ROOT", tmp_path / "build")
    monkeypatch.setattr(BUILD, "DRY_RUN", False)
    args = SimpleNamespace(platform="auto", lang="all", app="",
                           version="v0.1.0", strict=True, dry_run=False)
    with mock.patch.object(BUILD, "run", side_effect=fake_run):
        assert BUILD.run_e2e(args, build_only=False) == 0
    assert not (result_dir / "stale.json").exists()
    assert any("fresh.json" in part for part in calls[-1])
    assert not any("stale.json" in part for part in calls[-1])
    assert not any(".environment.json" in part for part in calls[-1])


def test_compare_helper_cli_is_byte_identical():
    proc = subprocess.run(
        [sys.executable, str(E2E_DIR / "scripts" / "compare.py"),
         "--golden", str(E2E_DIR / "golden" / "v1.json"),
         "--results", str(E2E_DIR / "golden" / "v1.json"), "--strict"],
        capture_output=True, text=True, cwd=REPO_ROOT)
    assert proc.returncode == 0, proc.stderr
    assert "CONFORMANCE OK" in proc.stdout


def test_run_helper_reports_unresolved_published_bytes_as_environment_failure():
    # --strict refuses to self-restore, so this test never reaches the network.
    assert RUN.main(["--version", "v0.1.0", "--strict",
                     "--app", "sampleWinGoTest"]) == RUN.EXIT_ENVIRONMENT
    # A pin that disagrees with the committed lock is a setup failure, never a pass.
    assert RUN.main(["--version", "v9.9.9"]) == RUN.EXIT_ENVIRONMENT


def test_module_contract_is_complete_and_env_free():
    spec = importlib.util.spec_from_file_location(
        "module_contract", REPO_ROOT / "scripts" / "module_contract.py")
    modules = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(modules)
    doc = modules.load_contract()
    required = [
        "id", "platform_slices", "binding", "native_file",
        "dev_materialization_path", "build_stage_path", "install_path",
        "runtime_resolver", "integrity_proof",
    ]
    assert doc["modules"]
    for entry in doc["modules"]:
        for field in required:
            assert entry.get(field) not in (None, "", []), (entry.get("id"), field)
        for slug in entry.get("platform_slices", []):
            assert modules.native_file(slug, entry["id"]), (entry.get("id"), slug)
        assert not re.search(r"/usr/lib|/usr/local/lib|System32|system linker",
                             " ".join(str(entry.get(f)) for f in required), re.I)
    assert {"KYLINAUDIO_DIR", "KYLINAUDIO_LIB", "KYLINAUDIO_LIB_DIR",
            "DYLD_LIBRARY_PATH", "LD_LIBRARY_PATH", "NODE_PATH"} <= set(
        doc["environment_policy"]["forbidden_module_locators"])
    # Dependency facts live only in kylinartifacts.json / kylinartifacts.lock.
    declared_versions = {
        str(dep.get("version", "")).strip()
        for dep in _load(REPO_ROOT / "kylinartifacts.json").get("dependencies", [])
        if isinstance(dep, dict)
    }
    assert "version" not in doc
    for entry in doc["modules"]:
        for field in ("version_pin", "version", "artifact_version"):
            assert str(entry.get(field, "")).strip() not in declared_versions, \
                (entry.get("id"), field)
    version = modules.declared_version()
    assert version in declared_versions
    assert any(version in candidate.parts for candidate in
               modules.bundle_candidates(root=REPO_ROOT, platform_slug="windows-x64"))
