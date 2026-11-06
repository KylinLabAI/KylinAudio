#!/usr/bin/env bash
# build_android.sh — cross-compile libkylin_audio.so for Android (GC-P3).
#
# Targets (GC-P3 scope): aarch64-linux-android (arm64-v8a) and
# x86_64-linux-android (x86_64 emulator), minSdkVersion 24.
#
# Strategy:
#   1. cargo-ndk (preferred) — handles NDK toolchain + linker wiring itself.
#   2. Fallback: explicit `cargo --target` with NDK clang linkers wired via
#      CARGO_TARGET_*_LINKER / CC_* / CXX_* / AR_* env (needs ANDROID_NDK_HOME).
#   3. Nothing available: print precise install instructions and exit 1.
#
# Output: build/<platform-slug>/release/stage/libkylin_audio.so
#   (OutputFolder §0 / §9 — build/ is the ONE artifact root; cargo's own `target/`
#    and every staging dir are redirected inside it. There is no dist/ root.)
# Usage:
#   ./scripts/build_android.sh                 # both targets
#   TARGETS="aarch64-linux-android" ./scripts/build_android.sh
set -euo pipefail

ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
cd "$ROOT"

MIN_SDK=24
TARGETS="${TARGETS:-aarch64-linux-android x86_64-linux-android}"
CRATE="kylin-audio-core"                       # workspace member (core/local)

log() { echo "==> $*"; }

require_rustup_target() {
  local triple="$1"
  if rustup target list --installed 2>/dev/null | grep -qx "$triple"; then
    return 0
  fi
  if command -v rustup >/dev/null 2>&1; then
    log "Installing missing rust target: $triple"
    rustup target add "$triple"
  else
    echo "error: rust target '$triple' missing and rustup not on PATH." >&2
    echo "       Install: rustup target add $triple" >&2
    exit 1
  fi
}

# --- 1) Locate the Android NDK -------------------------------------------
# Detection order: ANDROID_NDK_HOME -> ANDROID_NDK_ROOT -> ANDROID_HOME/ndk
# -> newest version dir under ~/Library/Android/sdk/ndk.
find_ndk() {
  local candidates=()
  [ -n "${ANDROID_NDK_HOME:-}" ] && candidates+=("$ANDROID_NDK_HOME")
  [ -n "${ANDROID_NDK_ROOT:-}" ] && candidates+=("$ANDROID_NDK_ROOT")
  [ -n "${ANDROID_HOME:-}" ] && candidates+=("$ANDROID_HOME/ndk")
  candidates+=("$HOME/Library/Android/sdk/ndk")
  local c
  for c in "${candidates[@]}"; do
    [ -d "$c" ] || continue
    # An NDK root directly contains toolchains/llvm/prebuilt — accept it as-is
    # (ANDROID_NDK_HOME may point at a specific version, not at <sdk>/ndk).
    if [ -d "$c/toolchains/llvm/prebuilt" ]; then
      printf '%s' "$c"
      return 0
    fi
    # Otherwise treat it as a version container like <sdk>/ndk — newest wins.
    if [ -n "$(ls "$c" 2>/dev/null | head -1)" ]; then
      local newest
      newest="$(ls -1 "$c" | sort -V | tail -1)"
      if [ -d "$c/$newest/toolchains/llvm/prebuilt" ]; then
        printf '%s' "$c/$newest"
        return 0
      fi
    fi
  done
  return 1
}

# --- 2) NDK prebuilt host tag (uname -m based; NDK ships x86_64 binaries) --
ndk_host_tag() {
  case "$(uname -s)-$(uname -m)" in
    Darwin-*) echo "darwin-x86_64" ;;
    Linux-x86_64) echo "linux-x86_64" ;;
    Linux-aarch64) echo "linux-aarch64" ;;
    *) echo "" ;;
  esac
}

# --- 2b) CMake >= 3.22 is required by NDK r26+ toolchain files. If the
# system cmake is older, prefer the newest one Android Studio shipped under
# <ANDROID_HOME>/cmake (e.g. 3.22.1).
prefer_android_sdk_cmake() {
  local need_major=3 need_minor=22
  local have
  have="$(cmake --version 2>/dev/null | head -1 | sed -E 's/cmake version ([0-9]+)\.([0-9]+).*/\1 \2/')"
  local have_major have_minor
  have_major="${have%% *}"
  have_minor="${have#* }"
  if [ "${have_major:-0}" -gt "$need_major" ] \
     || { [ "${have_major:-0}" -eq "$need_major" ] && [ "${have_minor:-0}" -ge "$need_minor" ]; }; then
    return 0
  fi
  local sdk_cmake_root="${ANDROID_HOME:-$HOME/Library/Android/sdk}/cmake"
  [ -d "$sdk_cmake_root" ] || return 0
  local newest
  newest="$(ls -1 "$sdk_cmake_root" | sort -V | tail -1)"
  if [ -x "$sdk_cmake_root/$newest/bin/cmake" ]; then
    export PATH="$sdk_cmake_root/$newest/bin:$PATH"
    log "system cmake too old for NDK r26+ — using $sdk_cmake_root/$newest/bin/cmake"
  fi
}

# --- 2c) whisper-rs-sys host-OS bug workaround ------------------------------
# Its build.rs emits `cargo:rustc-link-lib=static=ggml-blas` when the HOST is
# macOS (`cfg!` in build scripts evaluates host-side), but ggml-blas is never
# built for Android (GGML_BLAS off). Provide an empty, NDK-format archive on
# the rustc link path — safe: ggml without GGML_BLAS references no BLAS symbols.
prepare_ggmlblas_fix() {
  local ndk="$1" host_tag="$2" triple="$3"
  local tc="$ndk/toolchains/llvm/prebuilt/$host_tag/bin"
  local fix_dir="${TMPDIR:-/tmp}/kylin_android_ggmlblas_fix/$triple"
  mkdir -p "$fix_dir"
  # Rebuild if the cache is stale (e.g. produced by a different NDK toolchain —
  # a host-object archive would trip `ld.lld: not ET_REL` warnings on link).
  local stamp="$fix_dir/.toolchain"
  if [ ! -f "$fix_dir/libggml-blas.a" ] || [ "$(cat "$stamp" 2>/dev/null)" != "$tc" ]; then
    printf 'void __kylin_ggml_blas_placeholder(void) {}\n' > "$fix_dir/p.c"
    # --target is mandatory: without it NDK clang emits a Mach-O host object
    # and ld.lld warns `archive member is neither ET_REL nor LLVM bitcode`.
    # One shim per triple — an aarch64 archive would warn under x86_64 links.
    "$tc/clang" --target="${triple}${MIN_SDK}" -c "$fix_dir/p.c" -o "$fix_dir/p.o"
    "$tc/llvm-ar" rcs "$fix_dir/libggml-blas.a" "$fix_dir/p.o"
    printf '%s' "$tc" > "$stamp"
    log "created BLAS shim: $fix_dir/libggml-blas.a (whisper-rs-sys macOS-host bug)"
  fi
  # Target-scoped RUSTFLAGS (not global RUSTFLAGS): the aarch64 -L path must
  # never leak into the x86_64 link, or ld picks the wrong-arch shim archive.
  # (tr 'a-z-' 'A-Z__' = uppercase + dash->underscore; bash 3.2 has no ${v^^}.)
  local rf_var="CARGO_TARGET_$(printf '%s' "$triple" | tr 'a-z-' 'A-Z__')_RUSTFLAGS"
  rf_var="${rf_var//-/_}"
  export "$rf_var=${!rf_var:-} -L native=$fix_dir"
}

# --- 3) Preferred path: cargo-ndk -----------------------------------------
build_with_cargo_ndk() {
  local triple="$1"
  # cargo-ndk accepts rust triples in -t and maps them to Android ABIs.
  cargo ndk --platform "$MIN_SDK" -t "$triple" build --release -p "$CRATE"
}

# --- 4) Fallback path: explicit cargo --target + NDK env -------------------
build_with_ndk_env() {
  local triple="$1"
  local ndk="$2" host_tag="$3"
  local tc="$ndk/toolchains/llvm/prebuilt/$host_tag/bin"
  if [ ! -x "$tc/clang" ]; then
    echo "error: NDK toolchain binaries not found at $tc" >&2
    return 1
  fi
  # cc crate + linker env (underscore form of the triple; keep bash 3.2
  # compatible — no ${var^^}, hence the tr-based uppercase).
  local u up
  u="${triple//-/_}"
  up="$(printf '%s' "$u" | tr '[:lower:]' '[:upper:]')"
  export "CARGO_TARGET_${up}_LINKER=$tc/${triple}${MIN_SDK}-clang"
  export "CC_${u}=$tc/${triple}${MIN_SDK}-clang"
  export "CXX_${u}=$tc/${triple}${MIN_SDK}-clang++"
  export "AR_${u}=$tc/llvm-ar"
  export "RANLIB=$tc/llvm-ranlib"
  # whisper.cpp builds via CMake. Do NOT pass the NDK android.toolchain.cmake:
  # its ANDROID_ABI defaults to armeabi-v7a and whisper-rs-sys's env passthrough
  # cannot inject -DANDROID_ABI. Instead rely on CMake's own NDK detection
  # (CMake >= 3.21 auto-finds the NDK via ANDROID_NDK_ROOT/ANDROID_NDK/NDK_HOME
  # env — hence the three exports), with the arch from CMAKE_SYSTEM_PROCESSOR
  # and the API level embedded in the per-triple clang driver name.
  export "ANDROID_NDK_HOME=$ndk"
  export "ANDROID_NDK_ROOT=$ndk"
  export "ANDROID_NDK=$ndk"
  log "cargo build --release --target $triple (NDK: $(basename "$ndk"), minSdk $MIN_SDK)"
  cargo build --release --target "$triple" -p "$CRATE"
}

print_install_instructions() {
  cat >&2 <<'EOF'
error: Android NDK not found and cargo-ndk is not installed.

Install the missing pieces (one-time):
  1. Rust cross targets:
       rustup target add aarch64-linux-android x86_64-linux-android
  2. cargo-ndk (preferred — wires NDK toolchains automatically):
       cargo install cargo-ndk
  3. Android NDK (r25+; via Android Studio SDK Manager or commandlinetools):
       # macOS (Homebrew):
       brew install --cask android-ndk
       # or download from https://developer.android.com/ndk/downloads
       export ANDROID_NDK_HOME=/path/to/android-ndk-r28   # or detected automatically

Then re-run: ./scripts/build_android.sh
EOF
}

main() {
  local host_tag
  host_tag="$(ndk_host_tag)"
  if [ -z "$host_tag" ]; then
    echo "error: unsupported host OS for NDK cross builds: $(uname -s)-$(uname -m)" >&2
    exit 1
  fi

  prefer_android_sdk_cmake

  local ndk ndk_found=0
  if find_ndk >/dev/null; then
    ndk="$(find_ndk)"
    ndk_found=1
  fi

  local use_cargo_ndk=0
  if command -v cargo-ndk >/dev/null 2>&1; then
    use_cargo_ndk=1
    log "cargo-ndk detected: $(cargo ndk --version 2>/dev/null || echo 'ok')"
  fi

  if [ "$use_cargo_ndk" -eq 0 ] && [ "$ndk_found" -eq 0 ]; then
    print_install_instructions
    exit 1
  fi

  local triple
  for triple in $TARGETS; do
    # OutputFolder §0 / §9: build/ is the ONE artifact root — redirect cargo's own
    # target/ and the staging dir into build/<platform-slug>/release/{obj,stage}.
    # This MUST be exported before cargo runs, not after it.
    local slug
    case "$triple" in
      aarch64-linux-android) slug="android-arm64" ;;
      x86_64-linux-android)  slug="android-x64" ;;
      *) echo "error: no platform slug registered for triple '$triple'" >&2; exit 1 ;;
    esac
    export CARGO_TARGET_DIR="$ROOT/build/$slug/release/obj"
    require_rustup_target "$triple"
    if [ "$ndk_found" -eq 1 ]; then
      prepare_ggmlblas_fix "$ndk" "$host_tag" "$triple"
    fi
    if [ "$use_cargo_ndk" -eq 1 ]; then
      build_with_cargo_ndk "$triple"
    else
      build_with_ndk_env "$triple" "$ndk" "$host_tag"
    fi
    local out_dir="$ROOT/build/$slug/release/stage"
    mkdir -p "$out_dir"
    cp -f "$CARGO_TARGET_DIR/$triple/release/libkylin_audio.so" "$out_dir/"
    log "staged build/$slug/release/stage/libkylin_audio.so"
  done
}

main "$@"
