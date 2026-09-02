#!/usr/bin/env bash
# Fetch whisper.cpp ggml models into <repo>/models/whisper/ with SHA256 verification.
#
# Model files are intentionally NOT committed to git (see .gitignore).
# Usage:
#   ./scripts/fetch_model.sh base        # download ggml-base.bin (default)
#   ./scripts/fetch_model.sh tiny
#   ./scripts/fetch_model.sh large-v3
set -euo pipefail

MODEL="${1:-base}"
ROOT="$(cd "$(dirname "$0")/.." && pwd)"
OUT_DIR="$ROOT/models/whisper"
BASE_URL="https://huggingface.co/ggerganov/whisper.cpp/resolve/main"

# size -> filename:sha256 (verified against huggingface.co/ggerganov/whisper.cpp).
# A plain case (no bash 4 associative arrays) so stock macOS bash 3.2 works too.
entry=""
case "$MODEL" in
  tiny)     entry="ggml-tiny.bin:be07e048e1e599ad46341c8d2a135645097a538221678b7acdd1b1919c6e1b21" ;;
  base)     entry="ggml-base.bin:60ed5bc3dd14eea856493d334349b405782ddcaf0028d4b5df4088345fba2efe" ;;
  small)    entry="ggml-small.bin:1be3a9b2063867b937e64e2ec7483364a79917e157fa98c5d94b5c1fffea987b" ;;
  medium)   entry="ggml-medium.bin:6c14d5adee5f86394037b4e4e8b59f1673b6cee10e3cf0b11bbdbee79c156208" ;;
  large-v3) entry="ggml-large-v3.bin:64d182b440b98d5203c4f9bd541544d84c605196c4f7b845dfa11fb23594d1e2" ;;
esac
if [ -z "$entry" ]; then
  echo "Unknown model '$MODEL'. Supported: tiny base small medium large-v3" >&2
  exit 2
fi
FILENAME="${entry%%:*}"
SHA256="${entry##*:}"

mkdir -p "$OUT_DIR"
DEST="$OUT_DIR/$FILENAME"

echo "Fetching $FILENAME -> $DEST"
curl -fL --retry 3 -o "$DEST" "$BASE_URL/$FILENAME"

echo "Verifying SHA256..."
ok=0
if command -v sha256sum >/dev/null 2>&1; then
  (cd "$OUT_DIR" && echo "$SHA256  $FILENAME" | sha256sum -c -) || ok=1
else
  (cd "$OUT_DIR" && echo "$SHA256  $FILENAME" | shasum -a 256 -c -) || ok=1
fi
if [ "$ok" -ne 0 ]; then
  echo "SHA256 mismatch for $FILENAME — download aborted." >&2
  rm -f "$DEST"
  exit 1
fi
echo "OK: $DEST"
