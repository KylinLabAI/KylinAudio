#!/usr/bin/env bash
# package.sh — thin delegate to scripts/build.py (the single build entry point).
#
# build.py owns all build logic; this wrapper only adds a convenient shell
# entry for local use. Output lands under build/ (the single artifact root),
# never the legacy dist/ (OutputFolder §0).
set -euo pipefail

ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
cd "$ROOT"

# Resolve the host native platform slug (mirrors scripts/build.py host detection).
case "$(uname -s)" in
  Darwin) PLATFORM="darwin-$(uname -m | grep -q arm64 && echo arm64 || echo x64)" ;;
  Linux)  PLATFORM="linux-x64" ;;
  *)      PLATFORM="windows-x64" ;;
esac

VERSION="${1:-}"

# `build` and `package` are TWO subcommands: `package` only collects what `build`
# produced (ScriptContract §2.4), so it must be its own invocation — build.py takes
# exactly one subcommand per call, and `build package …` is an argparse error.
ARGS=(--lang rust,python --platform "$PLATFORM" --allow-cross --strict)
if [ -n "$VERSION" ]; then
  ARGS+=(--version "$VERSION")
fi

python3 scripts/build.py build "${ARGS[@]}"
exec python3 scripts/build.py package "${ARGS[@]}"
