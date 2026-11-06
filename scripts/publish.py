#!/usr/bin/env python3
"""Publish KylinAudio artifacts to KylinArtifacts.

This script is now a THIN DELEGATE to `scripts/build.py publish` — the single
publish endpoint mandated by Engine §4.4 / PackageConfig §8. All build, package
and publish logic lives in build.py; this file only forwards arguments so the
historical `python scripts/publish.py` invocation keeps working.

Per the release plan, KylinAudio publishes to the central KylinArtifacts repo
only (route ①): the native cdylib + C header (per platform) and the Python
wheel (platform `any`). The KylinArtifacts tooling directory is resolved by
build.py via KYLINARTIFACTS_DIR / KYLIN_OPC_DIR.

Usage:
  python scripts/publish.py --version v0.1.0-rc1 [--kylinartifacts-dir <dir>]

There is deliberately NO `--dry-run` here: `publish` is the single endpoint and the
caller passes only parameters it accepts, so a dry run is the two explicit build.py
subcommands it would otherwise hide. `--lang` must be EXPLICIT on those (the `all`
default is fatal under `--strict` on a host missing one of the still-probed
toolchains — `cpp`/`dart`, and `swift` under `all`):
  python3 scripts/build.py build   --lang rust,python --version <v> --strict
  python3 scripts/build.py package --lang rust,python --version <v> --strict
"""

import argparse
import sys
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parent.parent
BUILD_SCRIPT = REPO_ROOT / "scripts" / "build.py"


def main():
    parser = argparse.ArgumentParser(
        description="Publish KylinAudio artifacts to KylinArtifacts (delegates to build.py).")
    parser.add_argument("--version", required=True,
                        help="store version — the FULL v-prefixed tag "
                             "(e.g. v0.1.0-rc1), same value ci.yml/release.yml pass")
    parser.add_argument("--kylinartifacts-dir", default=None,
                        help="explicit path to the KylinArtifacts checkout "
                             "(sets KYLINARTIFACTS_DIR for build.py)")
    parser.add_argument("--lang", default=None,
                        help="languages publish may build when build/dist/ is empty "
                             "(default: build.py's own publish default, the producible "
                             "set PUBLISH_LANGS = LANGS minus `swift`)")
    args = parser.parse_args()

    # Only parameters `build.py publish` actually accepts are forwarded.
    cmd = [sys.executable, str(BUILD_SCRIPT), "publish",
           "--version", args.version, "--strict"]
    if args.lang:
        cmd += ["--lang", args.lang]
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
