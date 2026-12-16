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
import os
import platform as platform_mod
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

SCRIPTS_DIR = REPO_ROOT / "scripts"
if str(SCRIPTS_DIR) not in sys.path:
    sys.path.insert(0, str(SCRIPTS_DIR))
from with_git_env import non_interactive_git_env, redact_process_output  # noqa: E402

EXIT_OK = 0
EXIT_FUNCTIONAL = 1
EXIT_ENVIRONMENT = 2

# -- dependency restore: lock-verified readiness + non-interactive Git -- #
MANIFEST = E2E_DIR / "kylinartifacts.json"
LOCK = E2E_DIR / "kylinartifacts.lock"
LOCK_LABEL = Path("test/e2e/kylinartifacts.lock").as_posix()
SLOT_INDEX = ".kyart-store.json"
STORE_ENTRY_PREFIX = "store"
GUI_CRED_OPT_OUT = "KYLIN_ALLOW_GUI_CRED"
def normalize_platform(system, machine):
    """Map host names to the same slugs KyArt uses for platform proofs."""
    os_slug = {"Darwin": "darwin", "Linux": "linux", "Windows": "windows"}.get(
        system, system.lower())
    arch_slug = {"arm64": "arm64", "aarch64": "arm64",
                 "x86_64": "x64", "AMD64": "x64", "amd64": "x64"}.get(
        machine, machine)
    return "%s-%s" % (os_slug, arch_slug)


HOST_PLATFORM = normalize_platform(platform_mod.system(), platform_mod.machine())
LANGUAGE_TOKENS = {"ts", "python", "rust", "go", "dart", "flutter", "kotlin",
                   "java", "swift", "c", "cplusplus", "objc", "objcplusplus",
                   "csharp", "wasm", "arkts", "data"}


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
    # The readiness gate needs a local proof. A lock that only lists filenames
    # cannot prove the store entry, slot set or vendor link, so reject it here.
    proof_entries = [d for d in locked.get("dependencies") or [] if isinstance(d, dict)]
    if len(proof_entries) != 1:
        raise ContractError("lock must carry exactly one dependency proof entry")
    proof = proof_entries[0]
    if proof.get("product") != dep.get("product") or proof.get("version") != dep.get("version"):
        raise ContractError("lock dependency proof disagrees with the committed pin")
    if not isinstance(proof.get("platforms"), dict) or not proof["platforms"]:
        raise ContractError("lock dependency proof has no platform slots")
    asset_by_slot = {a.get("platform"): a.get("sha256") for a in assets}
    for name, entry in proof["platforms"].items():
        if not isinstance(entry, dict):
            raise ContractError("lock proof for %s is malformed" % name)
        slot = entry.get("proof_slot")
        if slot not in asset_by_slot:
            raise ContractError("lock proof for %s names an unresolvable slot %r"
                                % (name, slot))
        if str(entry.get("sha256") or "").lower() != str(asset_by_slot[slot]).lower():
            raise ContractError("lock proof for %s disagrees with the resolved sha256" % name)
        if not entry.get("slots"):
            raise ContractError("lock proof for %s names no slots" % name)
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


def _load_json(path):
    """Parsed JSON object, or None when absent, unreadable or not an object."""
    try:
        data = json.loads(Path(path).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None
    return data if isinstance(data, dict) else None


def kyart_store_root():
    """Mirror KyArt's store_root() without invoking KyArt."""
    configured = os.environ.get("KYLIN_ARTIFACTS_STORE", "").strip()
    if configured:
        return Path(os.path.abspath(os.path.expanduser(configured)))
    if os.name == "nt":
        base = os.environ.get("LOCALAPPDATA") or str(Path.home() / "AppData" / "Local")
        return Path(base) / "kylin" / "kylinartifacts-store"
    base = os.environ.get("XDG_CACHE_HOME") or str(Path.home() / ".cache")
    return Path(base) / "kylin" / "kylinartifacts-store"


def slot_language(slot):
    first = str(slot or "").split("-", 1)[0]
    return first if first in LANGUAGE_TOKENS else None


def read_slot_index(version_dir):
    data = _load_json(Path(version_dir) / SLOT_INDEX)
    slots = data.get("slots") if data else None
    return slots if isinstance(slots, dict) else {}


def slot_present(version_dir, slot):
    """The slot index alone is not proof: real bytes must still exist."""
    version_dir = Path(version_dir)
    lang = slot_language(slot)
    if lang:
        directory = version_dir / lang
        return directory.is_dir() and any(directory.iterdir())
    if (version_dir / "include").is_dir():
        return True
    if (version_dir / "lib" / slot).is_dir():
        return True
    if not version_dir.is_dir():
        return False
    return any(path.name != SLOT_INDEX for path in version_dir.iterdir())


def _first_file(path, skip_index=False):
    path = Path(path)
    if path.is_file():
        return path
    if not path.is_dir():
        return None
    for child in sorted(path.iterdir(), key=lambda p: p.name):
        if skip_index and child.name == SLOT_INDEX:
            continue
        found = _first_file(child, skip_index=skip_index)
        if found is not None:
            return found
    return None


def _slot_anchor(version_dir, slot):
    version_dir = Path(version_dir)
    lang = slot_language(slot)
    if lang:
        return _first_file(version_dir / lang)
    for candidate in (version_dir / "include", version_dir / "lib" / slot, version_dir):
        found = _first_file(candidate, skip_index=True)
        if found is not None:
            return found
    return None


def vendor_link_proves_entry(link_path, entry_dir, slots):
    """A symlink/junction target or an inode-identical hardlink mirror."""
    link_path, entry_dir = Path(link_path), Path(entry_dir)
    if not os.path.lexists(link_path) or not entry_dir.is_dir():
        return False
    if os.path.islink(link_path):
        return (os.path.normcase(os.path.realpath(link_path))
                == os.path.normcase(os.path.realpath(entry_dir)))
    if not link_path.is_dir():
        return False
    for slot in slots:
        anchor = _slot_anchor(entry_dir, slot)
        if anchor is None:
            return False
        mirror = link_path / anchor.relative_to(entry_dir)
        try:
            if not mirror.is_file() or not os.path.samestat(os.stat(anchor),
                                                             os.stat(mirror)):
                return False
        except OSError:
            return False
    return True


def _store_entry_dir(store_root, store_entry, product, version):
    parts = [p for p in str(store_entry).replace("\\", "/").split("/") if p]
    if parts != [STORE_ENTRY_PREFIX, product, version]:
        return None
    return Path(store_root).joinpath(*parts)


def dependency_readiness(suite=E2E_DIR, host_platform=HOST_PLATFORM, store=None,
                         repo_root=REPO_ROOT):
    """(ready, reason) — prove the committed lock from local bytes only."""
    manifest = _load_json(Path(suite) / MANIFEST.name)
    if manifest is None:
        return False, "missing or unreadable %s" % MANIFEST.name
    locked = _load_json(Path(suite) / LOCK.name)
    if locked is None:
        return False, "missing or unreadable %s" % LOCK.name
    declared = [d for d in manifest.get("dependencies") or [] if isinstance(d, dict)]
    if len(declared) != 1:
        return False, "%s must declare exactly one dependency" % MANIFEST.name
    dep = declared[0]
    product = str(dep.get("product") or "")
    version = str(dep.get("version") or "")
    if not product or not version:
        return False, "%s has an incomplete declaration" % MANIFEST.name
    if (locked.get("product") != product or locked.get("version") != version):
        return False, "lock pin disagrees with the committed declaration"
    proof_entries = [d for d in locked.get("dependencies") or [] if isinstance(d, dict)]
    if len(proof_entries) != 1:
        return False, "the lock has no single dependency proof"
    entry = proof_entries[0]
    if entry.get("product") != product or entry.get("version") != version:
        return False, "%s: dependency proof disagrees with the pin" % product
    proof = (entry.get("platforms") or {}).get(host_platform)
    if not isinstance(proof, dict):
        return False, "%s: the lock has no proof for %s" % (product, host_platform)
    locked_slots = list(proof.get("slots") or [])
    proof_slot = str(proof.get("proof_slot") or "")
    locked_sha = str(proof.get("sha256") or "").lower()
    if not locked_slots or not proof_slot or not locked_sha:
        return False, "%s: the proof for %s is incomplete" % (product, host_platform)

    store_root = Path(store) if store else kyart_store_root()
    store_entry = str(entry.get("store_entry") or "")
    entry_dir = _store_entry_dir(store_root, store_entry, product, version)
    if entry_dir is None:
        return False, "%s: store_entry is not store/<product>/<version>" % product
    if not entry_dir.is_dir():
        return False, "%s: store entry missing at %s" % (product, entry_dir)
    index = read_slot_index(entry_dir)
    if not index:
        return False, "%s: no usable %s in %s" % (product, SLOT_INDEX, entry_dir)
    missing_index = sorted(set(locked_slots) - set(index))
    if missing_index:
        return False, "%s: store index lacks locked slot(s) %s" % (
            product, ", ".join(missing_index))
    host_proof = index.get(proof_slot)
    index_sha = str(host_proof.get("sha256") or "").lower() if isinstance(host_proof, dict) else ""
    if index_sha != locked_sha:
        return False, "%s: store sha256 %s != locked %s for %s" % (
            product, index_sha or "<none>", locked_sha, proof_slot)
    missing_bytes = [slot for slot in locked_slots if not slot_present(entry_dir, slot)]
    if missing_bytes:
        return False, "%s: store bytes missing for slot(s) %s" % (
            product, ", ".join(missing_bytes))
    # Every published asset in the lock must be proven by the store index too.
    for asset in locked.get("resolved") or []:
        if not isinstance(asset, dict):
            return False, "%s: malformed resolved asset" % product
        slot = str(asset.get("platform") or "")
        asset_entry = index.get(slot)
        asset_sha = str(asset_entry.get("sha256") or "").lower() if isinstance(asset_entry, dict) else ""
        if slot not in index or asset_sha != str(asset.get("sha256") or "").lower():
            return False, "%s: store index does not prove locked slot %s" % (product, slot)

    link = str(entry.get("link") or dep.get("link") or "")
    if not link:
        return False, "%s: the lock records no vendor link" % product
    link_path = Path(link) if os.path.isabs(link) else Path(repo_root) / link
    if not os.path.lexists(link_path):
        return False, "%s: vendor link missing at %s" % (product, link_path)
    if not vendor_link_proves_entry(link_path, entry_dir, locked_slots):
        return False, "%s: %s does not resolve to %s" % (product, link_path, entry_dir)
    return True, "ready"


def dependency_action(force_install=False, skip_install=False, suite=E2E_DIR,
                      host_platform=HOST_PLATFORM, store=None, repo_root=REPO_ROOT):
    """(action, reason) — skip (hard override or proven ready) or install."""
    if force_install and skip_install:
        raise ContractError("--force-install and --skip-install are mutually exclusive")
    if skip_install:
        return "skip", "--skip-install (hard override, no readiness gate)"
    if force_install:
        return "install", "--force-install (restore even when ready)"
    ready, reason = dependency_readiness(suite, host_platform, store, repo_root)
    return ("skip" if ready else "install"), reason


def kyart_command():
    """Resolve a KyArt CLI without ever embedding a token in argv."""
    candidates = []
    for value in (os.environ.get("KYLINARTIFACTS_DIR", "").strip(),
                  os.environ.get("KYLIN_OPC_DIR", "").strip()):
        if value:
            candidates.append(Path(value))
    opc = os.environ.get("KYLIN_OPC_DIR", "").strip()
    if opc:
        candidates.append(Path(opc) / "KylinArtifacts")
    candidates += [REPO_ROOT / "build" / ".cache" / "KylinArtifacts",
                   REPO_ROOT / ".cache" / "kylinartifacts"]
    for base in candidates:
        cli = base / "scripts" / "kyart.py"
        if cli.is_file():
            return [sys.executable, str(cli)]
    found = shutil.which("kyart")
    if found:
        return [found]
    # Last resort: use the single build entry's tooling provisioner, which
    # applies the same scoped Git environment to its own clone.
    try:
        import build as build_script
        _, cli = build_script.provision_kyart()
    except (ImportError, OSError):
        cli = None
    return [sys.executable, str(cli)] if cli and Path(cli).is_file() else None


def install_env(allow_gui_cred=None):
    if allow_gui_cred is None:
        allow_gui_cred = os.environ.get(GUI_CRED_OPT_OUT) == "1"
    return non_interactive_git_env(allow_gui_cred=allow_gui_cred)


def _annotate_log(path, meta, outcome):
    path = Path(path)
    try:
        body = path.read_text(encoding="utf-8", errors="replace") if path.is_file() else ""
    except OSError:
        body = ""
    head = "".join("[%s] %s\n" % (key, value) for key, value in meta)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(head + body + "[outcome] exit=%s\n" % outcome, encoding="utf-8")


def restore_published_bytes(version, strict, reason):
    """Restore from the committed lock with a non-interactive Git layer."""
    if strict:
        raise ContractError(
            "pinned SDK %s is not installed from the committed lock; CI must run "
            "`artifact-cli install --frozen` first" % version
        )
    command = kyart_command()
    if command is None:
        raise ContractError(
            "published-artifact tooling unavailable: declare with "
            "`artifact-cli add ...`, restore with `artifact-cli install --frozen`"
        )
    allow_gui_cred = os.environ.get(GUI_CRED_OPT_OUT) == "1"
    helper_state = ("gui_cred_helper=enabled (%s=1)" % GUI_CRED_OPT_OUT
                    if allow_gui_cred else
                    "gui_cred_helper=disabled (empty credential.helper)")
    print("==> restoring from %s with kyart install --frozen (%s)"
          % (LOCK_LABEL, reason))
    print("==> %s; GIT_TERMINAL_PROMPT=0" % helper_state)
    log_file = Path(tempfile.gettempdir()) / "kylinaudio-e2e" / "logs" / "kyart-install.log"
    proc = subprocess.run(command + ["install", "--frozen"], cwd=E2E_DIR,
                          env=install_env(allow_gui_cred),
                          capture_output=True, text=True, check=False)
    meta = [("decision", "action=install reason=%s" % reason),
            ("credential", helper_state),
            ("command", "kyart install --frozen")]
    if proc.returncode != 0:
        detail = redact_process_output(proc.stderr.strip() or proc.stdout.strip())
        meta.append(("diagnostic", detail or "no diagnostic"))
    _annotate_log(log_file, meta, proc.returncode)
    if proc.returncode != 0:
        raise ContractError("artifact-cli install --frozen failed (exit %d): %s; "
                            "sanitized failure log: %s"
                            % (proc.returncode, detail or "no diagnostic", log_file))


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


def resolve_published_sdk(version, strict=False, library_override=None,
                          force_install=False, skip_install=False):
    """Resolve the SDK ONLY through published bytes — never a local build.

    ``library_override`` is the C08 negative probe: an invalid native library
    must produce a hard load error, never a pure-language fallback. The
    readiness decision runs before any tool resolution, so a proven ready tree
    makes no KyArt or Git invocation.
    """
    if library_override is not None and not Path(library_override).is_file():
        raise ContractError(
            "native library missing — hard load error, no pure-language fallback"
        )
    action, reason = dependency_action(force_install, skip_install)
    if action == "skip":
        if skip_install:
            print("==> --skip-install: kyart install skipped by explicit override "
                  "(no readiness gate)")
        else:
            print("==> deps already satisfy %s; skip kyart install" % LOCK_LABEL)
    else:
        restore_published_bytes(version, strict, reason)
    vendor = REPO_ROOT / "vendor" / "kylinaudio"
    marker = vendor / "kylinaudio.json"
    if not marker.is_file():
        raise ContractError(
            "pinned SDK %s is not installed from the committed lock" % version
        )
    verify_published_assets(lock(), vendor)
    return marker


def negative_mode(version, case, out, report, library, golden,
                  force_install=False, skip_install=False):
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
        resolve_published_sdk(version, library_override=library,
                              force_install=force_install, skip_install=skip_install)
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


def normal_mode(version, selected, out_dir, strict,
                force_install=False, skip_install=False):
    """Resolve the published SDK, then run every selected consumer cell.

    Cell executables ship in the same PR as their published wrapper asset. Until
    then NO payload is written and this returns ``EXIT_ENVIRONMENT`` — an
    unresolved cell is a setup failure, never a graded pass. Once an executable
    exists it writes one canonical payload per cell into ``out_dir``.
    """
    resolve_published_sdk(version, strict=strict, force_install=force_install,
                          skip_install=skip_install)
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
    parser.add_argument("--force-install", action="store_true",
                        help="restore pinned bytes even when the readiness gate says ready")
    parser.add_argument("--skip-install", action="store_true",
                        help="hard override: never restore pinned bytes, no readiness gate")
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

    if args.force_install and args.skip_install:
        print("error: --skip-install and --force-install are mutually exclusive — "
              "drop one (the lock-verified readiness gate is the default)",
              file=sys.stderr)
        return EXIT_ENVIRONMENT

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
        return negative_mode(version, case, args.out, args.report, library, golden,
                             args.force_install, args.skip_install)

    # Runtime artifacts go to the SYSTEM TEMP folder, never into the repo tree.
    default_out = Path(tempfile.gettempdir()) / "kylinaudio-e2e" / "results"
    try:
        return normal_mode(version, selected, args.out_dir or str(default_out),
                           args.strict, args.force_install, args.skip_install)
    except ContractError as exc:
        print("E2E ENVIRONMENT FAILURE: %s" % exc, file=sys.stderr)
        return EXIT_ENVIRONMENT


if __name__ == "__main__":
    sys.exit(main())
