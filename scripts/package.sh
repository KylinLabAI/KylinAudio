#!/usr/bin/env bash
# package.sh — build the core and stage artifacts into dist/ (single distribution root).
set -euo pipefail

ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
cd "$ROOT"

echo "==> cargo build --release"
cargo build --release

mkdir -p dist/packages/lib dist/packages/include
# Copy the compiled shared library (name varies per OS).
find target/release -maxdepth 1 -type f \( -name 'libkylin_asr.so' -o -name 'libkylin_asr.dylib' -o -name 'kylin_asr.dll' -o -name 'libkylin_asr.a' \) \
  -exec cp -v {} dist/packages/lib/ \;
cp -v core/local/include/kylin_asr.h dist/packages/include/

echo "==> staged into dist/packages/{lib,include}"
ls -la dist/packages/lib dist/packages/include
