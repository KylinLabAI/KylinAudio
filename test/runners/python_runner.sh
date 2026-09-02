#!/usr/bin/env bash
# python_runner.sh — thin wrapper over the shared `../run_test.py` harness (P6).
#
# The canonical per-platform runner for the Python stack. It just delegates so
# that tooling (CI, local) has ONE entry point; accuracy logic lives in
# `../run_test.py` / `../compare_text.py`, not here.
#
# Usage:
#   bash runners/python_runner.sh <mode> [run_test.py args...]   # e.g. regression
set -euo pipefail
cd "$(dirname "$0")/.."
exec python3 run_test.py "$@"