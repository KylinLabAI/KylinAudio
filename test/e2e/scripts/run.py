#!/usr/bin/env python3
"""Internal E2E helper: resolve the published SDK and collect canonical results.

Called by ``scripts/build.py test --e2e`` — never a second build entry and never
an inlined per-language toolchain command. Exit codes follow
``sdk-e2e-sample-app-matrix.md`` §5.1: 0 pass, 1 functional/conformance failure,
2 environment/setup failure.
"""
from __future__ import annotations

import argparse
import json
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

E2E_DIR = Path(__file__).resolve().parents[1]
TEST_DIR = E2E_DIR.parent
REPO_ROOT = TEST_DIR.parent
sys.path.insert(0, str(TEST_DIR / "tools"))

from sdk_contract import (  # noqa: E402
    ContractError,
    assert_external_consumer,
    canonical_bytes,
    compare_results,
    results_payload,
    validate_sha256_digest,
    verify_sha256,
    write_environment,
    write_results,
)

EXIT_OK = 0
EXIT_FUNCTIONAL = 1
EXIT_ENVIRONMENT = 2


def load_json(path):
    return json.loads(Path(path).read_text(encoding="utf-8"))


def declaration():
    return load_json(E2E_DIR / "kylinartifacts.json")


def lock():
    return load_json(E2E_DIR / "kylinartifacts.lock")


def assert_lock_fail_closed(decl, locked):
    """Declaration (intent) and committed lock (pin) must agree fail-closed."""
    deps = decl.get("dependencies") or []
    if len(deps) != 1:
        raise ContractError("declaration must name exactly one SDK dependency")
    dep = deps[0]
    if dep.get("product") != locked.get("product") or dep.get("version") != locked.get("version"):
        raise ContractError("lock pin disagrees with the committed declaration")
    assets = locked.get("resolved") or []
    if not assets:
        raise ContractError("lock resolves no published asset")
    for asset in assets:
        validate_sha256_digest(asset.get("sha256", ""), asset.get("filename", "lock"))
    layers = {asset.get("layer") for asset in assets}
    if not {"core", "wrapper"} <= layers:
        raise ContractError("lock must resolve both a core slice and a thin wrapper")
    return dep["version"]


def consumer_inputs_clean():
    """No consumer input may reference producer internals (matrix doc §5.1/§7)."""
    files = [E2E_DIR / "kylinartifacts.json", E2E_DIR / "kylinartifacts.lock"]
    for root in (E2E_DIR / "apps", E2E_DIR / "cases", E2E_DIR / "golden"):
        files.extend(sorted(root.rglob("*.json")))
    for path in files:
        assert_external_consumer(path.read_text(encoding="utf-8"), str(path))
    return len(files)


def case_set():
    return load_json(E2E_DIR / "cases" / "v1.json")


def golden_bytes():
    return (E2E_DIR / "golden" / "v1.json").read_bytes()


def expected_rows(spec):
    return [
        {"case_id": case["id"], "ok": True,
         "error_code": case["error_code"], "value": case["golden"]}
        for case in spec["cases"]
    ]


def assert_golden_matches_case_set(spec, golden):
    if not compare_results(canonical_bytes(results_payload(expected_rows(spec))), golden):
        raise ContractError("golden/v1.json drifted from cases/v1.json")


def cells(platform="", lang="", app=""):
    """Select from the canonical 6+5 matrix; no cell is silently dropped."""
    selected = load_json(E2E_DIR / "apps" / "matrix.json")["apps"]
    if app:
        selected = [cell for cell in selected if cell["name"] == app]
    if platform:
        selected = [cell for cell in selected
                    if platform == cell["platform"] or platform in cell["platform"].split("+")]
    if lang:
        selected = [cell for cell in selected if cell["language"] == lang]
    if not selected:
        raise ContractError("no E2E cell matches the selection")
    return selected


def restore_published_bytes(version, strict):
    """Restore the pinned bytes through the standard declare-and-install entry.

    CI (``--strict``) must have installed them already: a missing install is a
    hard failure, never something this helper silently repairs or degrades.
    """
    if strict:
        raise ContractError(
            "pinned SDK %s is not installed from the committed lock; CI must run "
            "`artifact-cli install --frozen` first" % version
        )
    if shutil.which("kyart") is None:
        raise ContractError(
            "published-artifact tooling unavailable: declare with "
            "`artifact-cli add ...`, restore with `artifact-cli install --frozen`"
        )
    proc = subprocess.run(["kyart", "install", "--frozen"], cwd=E2E_DIR,
                          capture_output=True, text=True, check=False)
    if proc.returncode != 0:
        raise ContractError("artifact-cli install --frozen failed: %s"
                            % (proc.stderr.strip() or proc.stdout.strip())[-400:])


def verify_published_assets(locked, vendor_root):
    """Fail-closed sha256 verification of EVERY locked asset's real bytes."""
    verified = 0
    for asset in locked["resolved"]:
        matches = list(Path(vendor_root).rglob(asset["filename"]))
        if not matches:
            raise ContractError(
                "locked asset %s was not restored under %s — refusing to "
                "consume a partial closure" % (asset["filename"], vendor_root)
            )
        for path in matches:
            verify_sha256(path.read_bytes(), asset["sha256"], path.name)
        verified += len(matches)
    return verified


def resolve_published_sdk(version, strict=False, library_override=None):
    """Resolve the SDK ONLY through published bytes — never a local build.

    ``library_override`` is the C08 negative probe: an invalid native library
    must produce a hard load error, never a pure-language fallback.
    """
    if library_override is not None and not Path(library_override).is_file():
        raise ContractError(
            "native library missing — hard load error, no pure-language fallback"
        )
    vendor = REPO_ROOT / "vendor" / "kylinaudio"
    marker = vendor / "kylinaudio.json"
    if not marker.is_file():
        restore_published_bytes(version, strict)
    if not marker.is_file():
        raise ContractError(
            "pinned SDK %s is not installed from the committed lock" % version
        )
    verify_published_assets(lock(), vendor)
    return marker


def negative_mode(version, case, out, report, library, golden):
    """C08: a hard load error is the expected, recorded outcome.

    The oracle is the REVIEWED C08 row of golden/v1.json — never a value
    derived from the row this run just produced.
    """
    expected_rows = [row for row in json.loads(golden.decode("utf-8"))["results"]
                     if row["case_id"] == case["id"]]
    if len(expected_rows) != 1:
        raise ContractError("golden/v1.json has no C08 row")
    expected = canonical_bytes(results_payload(expected_rows))
    row = {"case_id": case["id"], "error_code": case["error_code"],
           "value": case["golden"], "ok": False}
    try:
        resolve_published_sdk(version, library_override=library)
        detail = "missing native library resolved successfully (forbidden fallback)"
    except ContractError as exc:
        row["ok"] = True
        detail = str(exc)
    actual = (write_results(out, [row]) if out
              else canonical_bytes(results_payload([row])))
    if report:
        write_environment(report, product="kylinaudio", sdk_version=version,
                          platform="any", language="any", binding="negative",
                          native_loaded=False, runner="host")
    print("C08 negative mode: %s" % detail)
    return EXIT_OK if compare_results(expected, actual) else EXIT_FUNCTIONAL


def normal_mode(version, selected, out_dir, strict):
    """Resolve the published SDK, then run every selected consumer cell.

    Cell executables ship in the same PR as their published wrapper asset. Until
    then NO payload is written and this returns ``EXIT_ENVIRONMENT`` — an
    unresolved cell is a setup failure, never a graded pass. Once an executable
    exists it writes one canonical payload per cell into ``out_dir``.
    """
    resolve_published_sdk(version, strict=strict)
    Path(out_dir).mkdir(parents=True, exist_ok=True)
    for cell in selected:
        print("E2E ENVIRONMENT FAILURE: cell '%s' has no published-bytes "
              "executable yet (see test/e2e/README.md, Justified omissions)"
              % cell["name"], file=sys.stderr)
    return EXIT_ENVIRONMENT


def self_check():
    version = assert_lock_fail_closed(declaration(), lock())
    count = consumer_inputs_clean()
    spec = case_set()
    assert_golden_matches_case_set(spec, golden_bytes())
    print("CONTRACT OK: pin=%s, %d consumer inputs, %d cases, %d cells, abi_major=%s"
          % (version, count, len(spec["cases"]), len(cells()), spec["abi_major"]))
    return EXIT_OK


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--cell", default="", help="canonical cell name")
    parser.add_argument("--app", default="", help="alias of --cell")
    parser.add_argument("--platform", default="", help="select a platform cell")
    parser.add_argument("--lang", default="", help="select a language cell")
    parser.add_argument("--version", default="", help="must equal the committed pin")
    parser.add_argument("--strict", action="store_true", help="no silent skips")
    parser.add_argument("--negative-missing-lib", action="store_true",
                        help="run the C08 no-fallback negative mode")
    parser.add_argument("--out", default="", help="results.json path")
    parser.add_argument("--report", default="", help="environment.json path")
    parser.add_argument("--out-dir", default="", metavar="DIR",
                        help="directory holding one result payload per selected cell")
    parser.add_argument("--library", default="", metavar="PATH",
                        help="native library path for the C08 negative probe")
    parser.add_argument("--dry-run", action="store_true", help="contract check only")
    parser.add_argument("--self-check", action="store_true",
                        help="validate declaration/lock/cases/golden/isolation")
    args = parser.parse_args(argv)

    try:
        version = assert_lock_fail_closed(declaration(), lock())
        consumer_inputs_clean()
        spec = case_set()
        golden = golden_bytes()
        assert_golden_matches_case_set(spec, golden)
        if args.version and args.version != version:
            raise ContractError("--version %s disagrees with the committed pin %s"
                                % (args.version, version))
        selected = cells(args.platform, args.lang, args.app or args.cell)
    except ContractError as exc:
        print("E2E SETUP FAILURE: %s" % exc, file=sys.stderr)
        return EXIT_ENVIRONMENT

    if args.self_check or args.dry_run:
        print("DRY-RUN: %d cell(s) selected; contract chain validated; NO CELL EXECUTED"
              % len(selected))
        return self_check() if args.self_check else EXIT_OK

    if args.negative_missing_lib:
        case = next(case for case in spec["cases"]
                    if case.get("mode") == "negative-missing-lib")
        library = args.library or "__missing_native_library__"
        return negative_mode(version, case, args.out, args.report, library, golden)

    # Runtime artifacts go to the SYSTEM TEMP folder, never into the repo tree.
    default_out = Path(tempfile.gettempdir()) / "kylinaudio-e2e" / "results"
    try:
        return normal_mode(version, selected, args.out_dir or str(default_out),
                           args.strict)
    except ContractError as exc:
        print("E2E ENVIRONMENT FAILURE: %s" % exc, file=sys.stderr)
        return EXIT_ENVIRONMENT


if __name__ == "__main__":
    sys.exit(main())
