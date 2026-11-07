#!/usr/bin/env bash
# package_apple.sh — build Apple slices and assemble the KylinAudio.xcframework (GC-P3).
#
# Artifacts (default OUT; `--out` re-points it, and scripts/build.py passes
# build/<platform>/release/obj/apple for the iOS deliverable) — OutputFolder §0 / §9:
# build/ is the ONE artifact root, so the build-machine default lives under build/host/:
#   build/host/release/obj/apple/macos/libkylin_audio.dylib      universal (arm64 + x86_64) — FFI/dlopen
#   build/host/release/obj/apple/macos/libkylin_audio.a          universal static — macOS slice
#   build/host/release/obj/apple/ios-device/libkylin_audio.a     aarch64-apple-ios (static)
#   build/host/release/obj/apple/ios-simulator/libkylin_audio.a  aarch64-apple-ios-sim (static)
#   build/host/release/obj/apple/KylinAudio.xcframework          xcodebuild -create-xcframework
#
# iOS slices are skipped gracefully (with instructions) when the toolchain or
# SDK is missing — a macOS-only xcframework is still produced as proof.
# Usage:
#   ./scripts/package_apple.sh                # macOS + iOS (best effort)
#   ./scripts/package_apple.sh --macos-only   # macOS slices only (CI job)
set -euo pipefail

ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
cd "$ROOT"

CRATE="kylin-audio-core"                       # workspace member (core/local)
# build/ is the ONE artifact root (OutputFolder §0 / §9); a standalone run is a
# build-machine tool, so it defaults under build/host/<config>/obj. scripts/build.py
# re-points it with --out for the real per-platform deliverable.
OUT="build/host/release/obj/apple"
MACOS_TARGETS="aarch64-apple-darwin x86_64-apple-darwin"
IOS_DEVICE_TARGET="aarch64-apple-ios"
IOS_SIM_TARGET="aarch64-apple-ios-sim"
HEADER="core/local/include/kylin_audio.h"
MACOS_ONLY=0
while [ $# -gt 0 ]; do
  case "$1" in
    --out)         OUT="${2:-}"; shift 2 ;;
    --macos-only)  MACOS_ONLY=1; shift ;;
    *) echo "error: unknown arg '$1'" >&2; exit 1 ;;
  esac
done
# OutputFolder §5: redirect cargo into the single artifact root (build/), never
# the legacy repo-level `target/`, so this script does not create a second output
# root. `scripts/build.py` invokes it with --out build/<p>/<c>/obj/apple.
export CARGO_TARGET_DIR="${CARGO_TARGET_DIR:-$ROOT/build/apple/release/cargo}"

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
    return 1
  fi
}

# CMAKE_OSX_DEPLOYMENT_TARGET is the one variable the darwin and ios slices
# SHARE, and this script builds both in a single shell process — so a `:-`
# default inside the case below keeps whatever the previous slice exported.
# Remember the caller's value once; each slice then picks its own default.
KYLIN_CALLER_CMAKE_OSX_DEPLOYMENT_TARGET="${CMAKE_OSX_DEPLOYMENT_TARGET:-}"

# `scripts/build.py build --feature` narrows the compiled capability set; forward
# the same cargo features to every slice so the xcframework advertises exactly the
# capabilities of the per-platform library instead of silently building them all
# (capability-roadmap §3 Feature flag). Empty = default capability set.
CARGO_FEATURE_ARGS=""
if [ -n "${KYLINAUDIO_CAPABILITY_FEATURES:-}" ]; then
  CARGO_FEATURE_ARGS="--no-default-features --features ${KYLINAUDIO_CAPABILITY_FEATURES}"
fi

build_target() {
  local triple="$1"
  # Align deployment targets across rustc and CMake. The aarch64-apple-ios
  # triple defaults to min iOS 10.0, while modern SDKs emit objects that call
  # version-gated symbols (___chkstk_darwin, added in iOS 12) — the link then
  # fails with "symbol(s) not found". rustc honors IPHONEOS_DEPLOYMENT_TARGET;
  # whisper-rs-sys forwards CMAKE_* env vars into its CMake invocation.
  case "$triple" in
    *ios*)
      export IPHONEOS_DEPLOYMENT_TARGET="${IPHONEOS_DEPLOYMENT_TARGET:-13.0}"
      export CMAKE_OSX_DEPLOYMENT_TARGET="${KYLIN_CALLER_CMAKE_OSX_DEPLOYMENT_TARGET:-13.0}"
      ;;
    *darwin*)
      export MACOSX_DEPLOYMENT_TARGET="${MACOSX_DEPLOYMENT_TARGET:-11.0}"
      export CMAKE_OSX_DEPLOYMENT_TARGET="${KYLIN_CALLER_CMAKE_OSX_DEPLOYMENT_TARGET:-11.0}"
      ;;
  esac
  log "cargo build --release --target $triple $CARGO_FEATURE_ARGS"
  cargo build --release --target "$triple" -p "$CRATE" $CARGO_FEATURE_ARGS
}

# --- macOS slices (always built; this is the part CI exercises) -----------
build_macos() {
  local t
  for t in $MACOS_TARGETS; do
    require_rustup_target "$t"
    build_target "$t"
  done

  mkdir -p "$OUT/macos" "$OUT/include"
  cp -f "$HEADER" "$OUT/include/"

  # Universal dynamic library (dlopen consumers: Python wrapper, bench hosts).
  lipo -create \
    "${CARGO_TARGET_DIR}/aarch64-apple-darwin/release/libkylin_audio.dylib" \
    "${CARGO_TARGET_DIR}/x86_64-apple-darwin/release/libkylin_audio.dylib" \
    -output "$OUT/macos/libkylin_audio.dylib"

  # Universal static library (xcframework macOS slice; iOS links static only).
  lipo -create \
    "${CARGO_TARGET_DIR}/aarch64-apple-darwin/release/libkylin_audio.a" \
    "${CARGO_TARGET_DIR}/x86_64-apple-darwin/release/libkylin_audio.a" \
    -output "$OUT/macos/libkylin_audio.a"

  log "universal macOS dylib: lipo -info"
  lipo -info "$OUT/macos/libkylin_audio.dylib"
  lipo -info "$OUT/macos/libkylin_audio.a"
}

# --- iOS slices (best effort) ----------------------------------------------
ios_available() {
  if ! command -v xcrun >/dev/null 2>&1; then
    echo "skip iOS: xcrun not available (Xcode command line tools missing)"
    return 1
  fi
  if ! xcrun --sdk iphoneos --show-sdk-path >/dev/null 2>&1; then
    echo "skip iOS: iPhoneOS SDK not found. Install Xcode and run:"
    echo "  xcodebuild -runFirstLaunch   # then: xcodebuild -downloadPlatform iOS"
    return 1
  fi
  return 0
}

build_ios() {
  if ! require_rustup_target "$IOS_DEVICE_TARGET" \
     || ! require_rustup_target "$IOS_SIM_TARGET"; then
    echo "skip iOS: could not install rust targets. Run:"
    echo "  rustup target add $IOS_DEVICE_TARGET $IOS_SIM_TARGET"
    return 1
  fi
  # Explicit per-slice failure handling: a failed device build must not leave
  # a stale .a for xcframework assembly (set -e is suppressed by `|| true`).
  if ! build_target "$IOS_DEVICE_TARGET"; then
    echo "skip iOS device slice: build failed (see log above)"
    return 1
  fi
  if ! build_target "$IOS_SIM_TARGET"; then
    echo "skip iOS simulator slice: build failed (see log above)"
    return 1
  fi

  mkdir -p "$OUT/ios-device" "$OUT/ios-simulator"
  # iOS apps link static libraries — use the staticlib artifact.
  cp -f "${CARGO_TARGET_DIR}/$IOS_DEVICE_TARGET/release/libkylin_audio.a" "$OUT/ios-device/"
  cp -f "${CARGO_TARGET_DIR}/$IOS_SIM_TARGET/release/libkylin_audio.a" "$OUT/ios-simulator/"
  file "$OUT/ios-device/libkylin_audio.a" "$OUT/ios-simulator/libkylin_audio.a"
  return 0
}

# --- xcframework assembly ---------------------------------------------------
create_xcframework() {
  log "xcodebuild -create-xcframework -> $OUT/KylinAudio.xcframework"
  rm -rf "$OUT/KylinAudio.xcframework"          # idempotent: xcodebuild fails on existing output
  local args=(-library "$OUT/macos/libkylin_audio.a" -headers "$OUT/include")
  if [ -f "$OUT/ios-device/libkylin_audio.a" ]; then
    args+=(-library "$OUT/ios-device/libkylin_audio.a" -headers "$OUT/include")
  fi
  if [ -f "$OUT/ios-simulator/libkylin_audio.a" ]; then
    args+=(-library "$OUT/ios-simulator/libkylin_audio.a" -headers "$OUT/include")
  fi
  xcodebuild -create-xcframework "${args[@]}" -output "$OUT/KylinAudio.xcframework"
}

main() {
  build_macos

  if [ "$MACOS_ONLY" -eq 1 ]; then
    log "--macos-only: skipping iOS slices"
  else
    # Best-effort iOS; failures degrade to a macOS-only xcframework.
    build_ios || true
  fi

  create_xcframework

  log "$OUT contents:"
  ls -la "$OUT" "$OUT"/KylinAudio.xcframework
  log "OK: $OUT/KylinAudio.xcframework"
}

main "$@"
