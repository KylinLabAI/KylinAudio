#!/usr/bin/env python3
"""Build, test, pack and publish KylinASR artifacts to KylinArtifacts.

Per kylinartifacts-adoption-plan.md §P2, publishes three artifacts:
  1. `kylinasr`        — native cdylib + C header, per platform
                         (windows-x64 first; full matrix later via CI)
  2. `kylinasr-py`     — `kylin_asr` Python wheel (platform `any`)
  3. `kylinasr-server` — whisper-compatible FastAPI server source tarball,
                         usable directly as the Docker build context for
                         tools/server/Dockerfile (platform `any`; Docker
                         image builds stay in the consumer's compose)

The KylinArtifacts tooling directory is resolved per plan §3.4:
  --kylinartifacts-dir flag -> $KYLIN_OPC_DIR/KylinArtifacts -> pinned cache.

Usage:
  python scripts/publish.py                    # build + test + pack + publish all
  python scripts/publish.py --only native      # one of: native | py | server
  python scripts/publish.py --dry-run          # build + test + pack, print the
                                               # publish commands without running them
  python scripts/publish.py --skip-tests

Requirements: cargo (Rust toolchain) + cmake + a C compiler + libclang
(whisper-rs's bindgen needs it; on Windows set LIBCLANG_PATH to the directory
containing libclang.dll — e.g. `pip install libclang` and point it at
site-packages/clang/native) for the native build; pip for the wheel;
GITHUB_TOKEN (or an authenticated `gh`) for the publish step; gitee push
credentials in the system git config.
"""

import argparse
import os
import platform as pyplatform
import re
import shutil
import subprocess
import sys
import tarfile
import zipfile
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parent.parent
DIST_DIR = REPO_ROOT / "dist"
PRODUCT_NATIVE = "kylinasr"
PRODUCT_PY = "kylinasr-py"
PRODUCT_SERVER = "kylinasr-server"

# Docker build context for tools/server/Dockerfile (repo-root relative).
SERVER_CONTEXT_ENTRIES = (
    "Cargo.toml",
    "Cargo.lock",
    "core",
    "examples",
    "tools/server",
    "wrappers/python",
)

TAR_EXCLUDE_DIRS = {"target", "__pycache__", ".pytest_cache", ".git"}


def run(cmd, cwd=None):
    cmd = list(cmd)
    if os.name == "nt":
        # Windows: cargo/pip may be .cmd/.exe shims; CreateProcess needs the path.
        resolved = shutil.which(cmd[0])
        if resolved:
            cmd[0] = resolved
    print(f"==> {' '.join(cmd)}")
    result = subprocess.run(cmd, cwd=cwd)
    if result.returncode != 0:
        sys.exit(f"error: command failed (rc={result.returncode}): {' '.join(cmd)}")


def resolve_kyart(cli_dir):
    if cli_dir:
        return Path(cli_dir) / "scripts" / "kyart.py"
    opc = os.environ.get("KYLIN_OPC_DIR")
    if opc:
        candidate = Path(opc).expanduser() / "KylinArtifacts" / "scripts" / "kyart.py"
        if candidate.is_file():
            return candidate
    sys.exit("error: cannot locate KylinArtifacts tooling — set KYLIN_OPC_DIR "
             "or pass --kylinartifacts-dir")


def pyproject_version():
    """PEP 440 package version from wrappers/python/pyproject.toml (no 'v'
    prefix, no tag suffix) — the WHEEL FILENAME's version, kept in sync with
    core/local/Cargo.toml's 0.1.0 by convention."""
    text = (REPO_ROOT / "wrappers" / "python" / "pyproject.toml").read_text(encoding="utf-8")
    m = re.search(r'^version\s*=\s*"([^"]+)"', text, re.MULTILINE)
    if not m:
        sys.exit("error: cannot read version from wrappers/python/pyproject.toml")
    return m.group(1)


def read_version(override=None):
    """Store version = the FULL v-prefixed git tag (e.g. v0.1.0-rc1) — the same
    value ci.yml/release.yml pass as --version. `--version` is authoritative;
    the pyproject.toml fallback only covers untagged day-to-day publishes."""
    if override:
        return override
    return pyproject_version()


def native_platform():
    """Host -> source artifact arch token (x64/arm64). KylinArtifacts publish.py
    canonicalizes the stored manifest platform: amd64/x86_64 aliases are accepted
    as input but always stored as x64 (never store amd64)."""
    machine = pyplatform.machine().lower()
    arch = "arm64" if machine in ("arm64", "aarch64") else "x64"
    if sys.platform.startswith("win"):
        return f"windows-{arch}"
    if sys.platform == "darwin":
        return f"darwin-{arch}"
    return f"linux-{arch}"


def target_dir():
    """Cargo output dir — respects CARGO_TARGET_DIR (shared warm caches)."""
    env = os.environ.get("CARGO_TARGET_DIR")
    return Path(env).expanduser() if env else REPO_ROOT / "target"


def find_cdylib():
    """Locate the built cdylib in target/release (name varies per OS)."""
    names = ("kylin_asr.dll", "libkylin_asr.so", "libkylin_asr.dylib")
    for name in names:
        p = target_dir() / "release" / name
        if p.is_file():
            return p
    sys.exit("error: cdylib not found in target/release (build first)")


def pack_native(version, plat):
    """cargo build --release + stage lib/include -> zip in dist/."""
    run(["cargo", "build", "--release"], cwd=REPO_ROOT)
    cdylib = find_cdylib()
    header = REPO_ROOT / "core" / "local" / "include" / "kylin_asr.h"
    if not header.is_file():
        sys.exit(f"error: header not found: {header}")

    # dist/ is the single distribution root (AGENTS.md).
    lib_dir = DIST_DIR / "packages" / "lib"
    inc_dir = DIST_DIR / "packages" / "include"
    lib_dir.mkdir(parents=True, exist_ok=True)
    inc_dir.mkdir(parents=True, exist_ok=True)
    shutil.copy2(cdylib, lib_dir / cdylib.name)
    shutil.copy2(header, inc_dir / header.name)

    # Zip name mirrors the canonical store asset name when --version is the
    # full v-prefixed tag; the store keys the slot by product+version+platform.
    stem = f"{PRODUCT_NATIVE}-{version}-{plat}"
    zip_path = DIST_DIR / f"{stem}.zip"
    with zipfile.ZipFile(zip_path, "w", zipfile.ZIP_DEFLATED) as zf:
        zf.write(lib_dir / cdylib.name, f"lib/{cdylib.name}")
        zf.write(inc_dir / header.name, "include/kylin_asr.h")
    return zip_path


def pack_py_wheel(py_version):
    """pip wheel --no-deps for wrappers/python -> dist/. The wheel FILENAME
    follows the pyproject/PEP 440 version; the store slot version stays the
    full v-prefixed tag passed to kyart publish."""
    run([sys.executable, "-m", "pip", "wheel", "--no-deps", "--wheel-dir",
         str(DIST_DIR), str(REPO_ROOT / "wrappers" / "python")], cwd=REPO_ROOT)
    whl = DIST_DIR / f"kylin_asr-{py_version}-py3-none-any.whl"
    if not whl.is_file():
        sys.exit(f"error: expected wheel not found: {whl}")
    return whl


def _tar_filter(info):
    name = Path(info.name)
    if any(part in TAR_EXCLUDE_DIRS for part in name.parts):
        return None
    return info


def pack_server_tarball(version):
    """Source tarball usable as the Docker build context for the server image."""
    stem = f"{PRODUCT_SERVER}-{version}"
    tgz_path = DIST_DIR / f"{stem}.tar.gz"
    missing = [e for e in SERVER_CONTEXT_ENTRIES
               if not (REPO_ROOT / e).exists() and e != "Cargo.lock"]
    if missing:
        sys.exit(f"error: server context entries missing: {missing}")
    with tarfile.open(tgz_path, "w:gz") as tf:
        for entry in SERVER_CONTEXT_ENTRIES:
            if not (REPO_ROOT / entry).exists():
                continue  # Cargo.lock is optional
            tf.add(REPO_ROOT / entry, arcname=entry, filter=_tar_filter)
    return tgz_path


def publish(kyart, dry_run, product, version, plat, path):
    cmd = [sys.executable, str(kyart), "publish",
           "--product", product, "--version", version,
           "--platform", plat, "--file", str(path)]
    # Release-type contract (KylinArtifacts publish.py): an -rc version is
    # rejected under the default official type — pass --release-type
    # non-official iff the version ends in -rcN (same rule the CI publish
    # jobs apply, so CI and local publishes stay uniform).
    if re.search(r"-rc\d+$", version):
        cmd += ["--release-type", "non-official"]
    if dry_run:
        print(f"==> dry-run, would run:\n  {' '.join(cmd)}")
        return
    run(cmd)
    print(f"==> published {product} {version} ({plat})")


def main():
    parser = argparse.ArgumentParser(
        description="Publish KylinASR artifacts to KylinArtifacts.")
    parser.add_argument("--only", choices=["native", "py", "server"],
                        help="publish a single artifact instead of all three")
    parser.add_argument("--dry-run", action="store_true",
                        help="build + test + pack only; print the publish commands")
    parser.add_argument("--kylinartifacts-dir", default=None,
                        help="explicit path to the KylinArtifacts checkout")
    parser.add_argument("--skip-tests", action="store_true",
                        help="skip cargo test (build-only mode)")
    parser.add_argument("--version", default=None,
                        help="store version to publish — the FULL v-prefixed tag "
                             "(e.g. v0.1.0-rc1), same value ci.yml passes; "
                             "defaults to wrappers/python/pyproject.toml's version")
    args = parser.parse_args()

    version = read_version(args.version)
    plat = native_platform()
    print(f"==> publishing KylinASR {version} "
          f"(native platform: {plat})")

    targets = [args.only] if args.only else ["native", "py", "server"]

    if not args.skip_tests:
        # Release profile: shares the whisper.cpp build with the artifact build.
        run(["cargo", "test", "--release"], cwd=REPO_ROOT)

    DIST_DIR.mkdir(parents=True, exist_ok=True)
    kyart = resolve_kyart(args.kylinartifacts_dir)

    if "native" in targets:
        zip_path = pack_native(version, plat)
        publish(kyart, args.dry_run, PRODUCT_NATIVE, version, plat, zip_path)
    if "py" in targets:
        whl = pack_py_wheel(pyproject_version())
        publish(kyart, args.dry_run, PRODUCT_PY, version, "any", whl)
    if "server" in targets:
        tgz = pack_server_tarball(version)
        publish(kyart, args.dry_run, PRODUCT_SERVER, version, "any", tgz)

    print(f"==> done: {', '.join(targets)}")


if __name__ == "__main__":
    main()
