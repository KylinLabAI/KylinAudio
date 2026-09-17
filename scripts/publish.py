#!/usr/bin/env python3
"""Publish KylinASR artifacts to KylinArtifacts.

This script is now a THIN DELEGATE to `scripts/build.py publish` — the single
publish endpoint mandated by Engine §4.4 / PackageConfig §8. All build, package
and publish logic lives in build.py; this file only forwards arguments so the
historical `python scripts/publish.py` invocation keeps working.

Per the release plan, KylinASR publishes to the central KylinArtifacts repo
only (route ①): the native cdylib + C header (per platform) and the Python
wheel (platform `any`). The KylinArtifacts tooling directory is resolved by
build.py via KYLINARTIFACTS_DIR / KYLIN_OPC_DIR.

Usage:
  python scripts/publish.py --version v0.1.0-rc1 [--dry-run]
"""

import argparse
import sys
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parent.parent
BUILD_SCRIPT = REPO_ROOT / "scripts" / "build.py"


def main():
    parser = argparse.ArgumentParser(
        description="Publish KylinASR artifacts to KylinArtifacts (delegates to build.py).")
    parser.add_argument("--version", required=True,
                        help="store version — the FULL v-prefixed tag "
                             "(e.g. v0.1.0-rc1), same value ci.yml/release.yml pass")
    parser.add_argument("--kylinartifacts-dir", default=None,
                        help="explicit path to the KylinArtifacts checkout "
                             "(sets KYLINARTIFACTS_DIR for build.py)")
    parser.add_argument("--dry-run", action="store_true",
                        help="forwarded to build.py (build + package, no publish)")
    args = parser.parse_args()

    cmd = [sys.executable, str(BUILD_SCRIPT), "publish",
           "--version", args.version, "--strict"]
    if args.dry_run:
        cmd.append("--dry-run")
    if args.kylinartifacts_dir:
        # build.py reads KYLINARTIFACTS_DIR from the environment.
        import os
        os.environ["KYLINARTIFACTS_DIR"] = str(
            Path(args.kylinartifacts_dir).expanduser().resolve())

    print("==> delegating to scripts/build.py publish (single publish endpoint)")
    return sys.exit(subprocess_run(cmd))


def subprocess_run(cmd):
    import subprocess
    return subprocess.run(cmd, cwd=str(REPO_ROOT)).returncode


if __name__ == "__main__":
    main()
