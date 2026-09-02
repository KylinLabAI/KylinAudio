#!/usr/bin/env bash
# gen_speech_fixtures.sh — real-speech fixtures via macOS TTS (GC-P2).
#
# Synthesizes 4 utterances ({zh,en} x {short,multi}) with macOS `say`, converts
# them to 16 kHz / 16-bit / mono WAV (afconvert, ffmpeg fallback) and writes the
# reference .txt (exact TTS source text) next to each WAV into real/.
#
# Unlike gen_fixtures.py (synthetic tones, hermetic), these WAVs contain real
# speech so a real whisper.cpp model can be scored against the transcripts by
# `test/run_test.py regression --suite real --model <ggml>` with the per-fixture
# thresholds in test/fixtures/real_manifest.json.
#
# Committed artifacts: real/*.wav + real/*.txt (kept small, < 500 KB each).
# Intermediates (.aiff) go to the system temp folder only.
#
# Written for the stock macOS bash 3.2 (no associative arrays) + `say`.
# Run:  bash test/fixtures/gen_speech_fixtures.sh   (macOS; `say` required)
set -euo pipefail

DIR="$(cd "$(dirname "$0")" && pwd)"
OUT_DIR="$DIR/real"
TMP_DIR="$(mktemp -d "${TMPDIR:-/tmp}/kylin_speech.XXXXXX")"
trap 'rm -rf "$TMP_DIR"' EXIT

MAX_BYTES=$((500 * 1024))  # keep committed fixtures small (< 500 KB each)

# Preferred voices per language (first installed wins; check `say -v ?`).
ZH_VOICES="Tingting Mei-Jia Sinji"
EN_VOICES="Samantha Karen Moira"

# Utterances: stem|lang|text (text = exact reference transcript, one per line).
UTTERANCES="zh_short|zh|你好世界欢迎收听
en_short|en|the quick brown fox jumps over the lazy dog
zh_multi|zh|今天天气很好。我们一起去公园散步吧。晚上再一起吃一顿火锅。
en_multi|en|Speech recognition turns audio into text. The model runs fully offline on device. Every word stays private."

pick_voice() { # pick_voice <lang> — echo the first installed voice, or fail
  lang="$1"
  if [ "$lang" = "zh" ]; then voices="$ZH_VOICES"; prefix="zh"; else voices="$EN_VOICES"; prefix="en"; fi
  installed="$(say -v '?' 2>/dev/null || true)"
  for v in $voices; do
    if printf '%s\n' "$installed" | grep -Eq "^${v}[[:space:]]+${prefix}_"; then
      echo "$v"; return 0
    fi
  done
  return 1
}

convert_to_wav() { # convert_to_wav <aiff> <wav> — 16 kHz 16-bit mono PCM
  aiff="$1"; wav="$2"
  if command -v afconvert >/dev/null 2>&1; then
    afconvert -f WAVE -d LEI16@16000 -c 1 "$aiff" "$wav"
  elif command -v ffmpeg >/dev/null 2>&1; then
    ffmpeg -y -loglevel error -i "$aiff" -ar 16000 -ac 1 -sample_fmt s16 "$wav"
  else
    echo "ERROR: need afconvert (macOS) or ffmpeg for WAV conversion" >&2
    return 1
  fi
}

mkdir -p "$OUT_DIR"
while IFS='|' read -r stem lang text; do
  [ -n "$stem" ] || continue
  voice="$(pick_voice "$lang")" || {
    echo "ERROR: no installed $lang voice found (tried: $ZH_VOICES $EN_VOICES)" >&2
    exit 1
  }
  aiff="$TMP_DIR/$stem.aiff"
  wav="$OUT_DIR/$stem.wav"
  txt="$OUT_DIR/$stem.txt"
  # [[slnc 300]] pads 300 ms of silence head+tail (native `say` command, not
  # spoken) so the core VAD cannot clip the utterance onset/offset.
  say -v "$voice" -o "$aiff" "[[slnc 300]] $text [[slnc 300]]"
  convert_to_wav "$aiff" "$wav"
  printf '%s\n' "$text" > "$txt"
  bytes="$(wc -c < "$wav" | tr -d ' ')"
  if [ "$bytes" -gt "$MAX_BYTES" ]; then
    echo "ERROR: $wav is $bytes bytes (> $MAX_BYTES) — keep fixtures small" >&2
    exit 1
  fi
  echo "wrote real/$stem.wav ($bytes bytes, voice=$voice) + real/$stem.txt"
done <<<"$UTTERANCES"
echo "done: real-speech fixtures in $OUT_DIR"
