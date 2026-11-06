#!/usr/bin/env python3
"""Consume the `kylinaudio` Kylin SDK binary in this repo via kyart (artifact-cli).

This is the consumer-side script the `consume-kylin-sdk` skill wraps. It is the
only place this repo hard-codes the product name; devs and CI run this script,
never `kyart` flags by hand. It:

  1. Resolves the KylinArtifacts CLI (`kyart`, the contract name `artifact-cli`).
     Resolution order (no package-manager install): --kylinartifacts-dir >
     KYLINARTIFACTS_DIR > $KYLIN_OPC_DIR/KylinArtifacts > auto-provision
     (one-off `git clone --depth 1` of the central repo into <repo>/.cache).
  2. Ensures the dependency is declared in the repo's `kylinartifacts.json`
     (schema_version + dependencies), so the intent is committed. Only DIRECT
     dependencies belong there — the closure comes from the packages themselves.
  3. Installs it: `kyart install` (non-frozen, per-platform) for dev, or
     `kyart install --frozen` under --frozen (single-platform CI: strict). The
     install resolves the whole dependency CLOSURE: each package declares its own
     runtime requirements in its in-package `<product>.json` (`dependencies`), and
     `kylinartifacts.lock` records the closure (each entry direct / transitive).
  4. Prints the env contract (e.g. `export KYLINAUDIO_DIR=...`) for the loader.

Verification (sha256, fail-closed) is built into kyart; the consumer never
re-implements it. Deterministic and cross-platform (Python 3 stdlib only).
Run from the repo root.
"""
import argparse
import json
import os
import shutil
import subprocess
import sys
from pathlib import Path

# GitHub-hosted CI runners reach GitHub reliably; gitee can be blocked there.
# Mirror the publish job's `KYLINARTIFACTS_REPO` default (KylinLabAI/KylinArtifacts).
KYLINARTIFACTS_REPO = "https://github.com/KylinLabAI/KylinArtifacts.git"
MANIFEST_SCHEMA_VERSION = "1.0.0"

# PRODUCT is the only hard-coded value (the product slug). VERSION is intentionally
# left as None so the repo's committed kylinartifacts.json owns the pin — the skill
# forbids hard-coded version defaults in the pull wrapper (a repo would otherwise
# silently freeze on an old rc). Pass --version to override the manifest's pin.
PRODUCT = "kylinaudio"
VERSION = None
LINK_DIR = Path("vendor") / "kylinaudio"  # DEFAULT_LINK_DIR in kyart is "vendor"


def log(msg):
    print("[pull-kylinaudio] " + str(msg), file=sys.stderr)


def resolve_kyart(explicit_dir):
    """Return the path to scripts/kyart.py or None."""
    candidates = []
    if explicit_dir:
        candidates.append(Path(explicit_dir))
    env = os.environ.get("KYLINARTIFACTS_DIR", "").strip()
    if env:
        candidates.append(Path(env))
    opc = os.environ.get("KYLIN_OPC_DIR", "").strip()
    if opc:
        candidates.append(Path(opc) / "KylinArtifacts")
    for base in candidates:
        cli = base / "scripts" / "kyart.py"
        if cli.is_file():
            return cli
    # Auto-provision into <repo>/.cache/kylinartifacts.
    dest = Path.cwd() / ".cache" / "kylinartifacts"
    cli = dest / "scripts" / "kyart.py"
    if cli.is_file():
        return cli
    if not shutil.which("git"):
        return None
    dest.parent.mkdir(parents=True, exist_ok=True)
    log("provisioning KylinArtifacts tooling -> %s" % dest)
    r = subprocess.run(
        ["git", "clone", "--depth", "1", KYLINARTIFACTS_REPO, str(dest)],
        capture_output=True, text=True, check=False)
    if r.returncode != 0:
        log("git clone failed: " + (r.stderr or "").strip())
        return None
    return cli if cli.is_file() else None


def ensure_manifest(repo_root, product, version):
    """Ensure the DIRECT dependency is declared in kylinartifacts.json.

    Only direct dependencies are declared here; `kyart install` then resolves the
    rest of the closure from each package's own in-package `<product>.json`.

    The manifest owns the version: this function only guarantees the product entry
    exists. It never downgrades or overwrites an existing pin — when `version` is
    None (the default), any present version is left untouched; only an explicit
    --version overrides it. This keeps the script free of hard-coded version
    defaults, per the consume-kylin-sdk skill.
    """
    path = repo_root / "kylinartifacts.json"
    data = {"schema_version": MANIFEST_SCHEMA_VERSION, "dependencies": []}
    if path.is_file():
        try:
            data = json.loads(path.read_text(encoding="utf-8"))
        except ValueError:
            log("WARNING: %s is not valid JSON; leaving it untouched" % path)
            return
        if not isinstance(data.get("dependencies"), list):
            data["dependencies"] = []
        if "schema_version" not in data:
            data["schema_version"] = MANIFEST_SCHEMA_VERSION
    for d in data["dependencies"]:
        if isinstance(d, dict) and d.get("product") == product:
            # The committed manifest is the source of truth (version / link /
            # languages). Leave it COMPLETELY alone -- this script must never
            # re-declare it, or a stale pin here silently overrides the repo and
            # breaks the build once that release is gone.
            log("keeping the committed declaration for %s in %s" % (product, path))
            return
    # Not declared yet: add it WITHOUT a version, so kyart resolves the latest
    # published release instead of an inherited pin.
    data["dependencies"].append({"product": product})
    path.write_text(json.dumps(data, indent=2, ensure_ascii=False) + "\n",
                    encoding="utf-8")
    log("declared %s in %s" % (product, path))


def env_var_for(product):
    """KYLINAUDIO_DIR-style contract name from a product slug."""
    return (product.replace("-", "").upper() + "_DIR")


def main():
    ap = argparse.ArgumentParser(description="Consume the kylinaudio Kylin SDK binary via kyart.")
    ap.add_argument("--product", default=PRODUCT)
    ap.add_argument("--version", default=VERSION)
    ap.add_argument("--kylinartifacts-dir")
    ap.add_argument("--frozen", action="store_true",
                    help="CI: run `kyart install --frozen` (strict, lock-pinned)")
    args = ap.parse_args()

    repo_root = Path.cwd()
    kyart = resolve_kyart(args.kylinartifacts_dir)
    if kyart is None:
        log("ERROR: KylinArtifacts CLI (kyart) not found. Set --kylinartifacts-dir, "
            "KYLINARTIFACTS_DIR, or KYLIN_OPC_DIR; git is required to auto-provision.")
        return 2

    ensure_manifest(repo_root, args.product, args.version)

    # `install` reads the committed kylinartifacts.json, pulls + links the pinned
    # package into vendor/kylinaudio/ (DEFAULT_LINK_DIR = "vendor"), and writes the
    # lock. NON-frozen on purpose: a single committed lock records one host platform,
    # so `--frozen` would link THAT platform's binary on every runner (a silently
    # wrong arch rather than an error). Non-frozen resolves
    # each host's own arch and still verifies sha256 (fail-closed, built into kyart).
    if args.frozen:
        cmd = [sys.executable, str(kyart), "install", "--frozen"]
    else:
        cmd = [sys.executable, str(kyart), "install"]
    log("running: " + " ".join(cmd))
    r = subprocess.run(cmd, check=False)
    if r.returncode != 0:
        log("ERROR: kyart failed (exit %d)" % r.returncode)
        return r.returncode

    contract = env_var_for(args.product)
    link = Path(LINK_DIR)
    log("binary ready at %s — load it via: export %s=%s" % (link, contract, link))
    print("export %s=%s" % (contract, link.resolve()))
    return 0


if __name__ == "__main__":
    sys.exit(main())
