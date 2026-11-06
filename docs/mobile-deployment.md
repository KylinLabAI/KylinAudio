# Mobile Deployment & Benchmark Guide (GC-P3)

Infrastructure for validating the offline ASR core on Android and iOS.
**Status: build/packaging infrastructure is in place and locally verified;
on-device numbers are PENDING HUMAN VERIFICATION** (empty baseline table at
the bottom of this document).

## 1. Artifacts

Everything lands under `build/` — the single artifact root (`build/dist/` is the delivery
staging root; `scripts/build.py` is the only build entry, OutputFolder §0 / §9):

```
build/
├── android-arm64/release/stage/libkylin_audio.so   # arm64-v8a devices (minSdk 24)
├── android-x64/release/stage/libkylin_audio.so     # x86_64 emulator
├── <platform>/release/obj/apple/                 # `--out` target of package_apple.sh
│   ├── macos/libkylin_audio.dylib                  # universal (arm64 + x86_64), dlopen/FFI
│   ├── macos/libkylin_audio.a                      # universal static
│   ├── ios-device/libkylin_audio.a                 # aarch64-apple-ios (static)
│   ├── ios-simulator/libkylin_audio.a              # aarch64-apple-ios-sim (static)
│   └── KylinAudio.xcframework/                     # assembled macos + ios + ios-sim slices
└── dist/                                         # delivery staging root (package → publish)
```

> Run standalone (`./scripts/package_apple.sh` with no `--out`) the Apple tree defaults to
> `build/host/release/obj/apple/`; `scripts/build.py` re-points it with
> `--out build/<platform>/release/obj/apple` so the xcframework is staged inside the same
> artifact root.

## 2. Android build

```bash
./scripts/build_android.sh                       # both targets
TARGETS="aarch64-linux-android" ./scripts/build_android.sh   # single target
```

Requirements (one-time):

1. Rust cross targets: `rustup target add aarch64-linux-android x86_64-linux-android`
2. Android NDK r25+ — install via Android Studio (SDK Manager → NDK) or
   commandlinetools. Detection order: `ANDROID_NDK_HOME` → `ANDROID_NDK_ROOT`
   → `ANDROID_HOME/ndk` → `~/Library/Android/sdk/ndk` (newest version wins).
3. Preferred driver: `cargo install cargo-ndk`. When absent, the script falls
   back to explicit `cargo --target` wiring: it sets `CARGO_TARGET_*_LINKER`,
   `CC_*`/`CXX_*`/`AR_*` to the NDK `aarch64-linux-android24-clang` family
   (min SDK 24) and exports `ANDROID_NDK_HOME`/`ANDROID_NDK_ROOT` so
   whisper.cpp's CMake build detects the NDK toolchain on its own
   (the script deliberately does not set `CMAKE_TOOLCHAIN_FILE`; see the
   comment in `build_android.sh`).
4. CMake ≥ 3.22 is required by NDK r26+ toolchain files. If the system cmake
   is older, the script automatically prefers the newest cmake under
   `<ANDROID_HOME>/cmake` (installed by Android Studio).

If nothing is installed, the script prints exact install commands and exits 1.

On-device deployment (consumer side): ship `libkylin_audio.so` as
`app/src/main/jniLibs/arm64-v8a/libkylin_audio.so`; the JNI glue in
`core/native/android/SpeechRecognizerBackend.kt` dlopens it through the
`kylin_audio_*` C ABI. Bundle the ggml model as an asset and pass its
absolute path to `kylin_audio_asr_create`.

## 3. Apple build (macOS + iOS)

```bash
./scripts/package_apple.sh                # macOS slices + iOS slices + xcframework
./scripts/package_apple.sh --macos-only   # macOS slices only (used by CI)
```

Requirements:

- Rust targets: `rustup target add aarch64-apple-darwin x86_64-apple-darwin \
  aarch64-apple-ios aarch64-apple-ios-sim`
- Xcode with the iOS SDK (`xcrun --sdk iphoneos --show-sdk-path` must resolve;
  install via `xcodebuild -runFirstLaunch` / `xcodebuild -downloadPlatform iOS`).

The macOS part produces both a universal **dylib** (for dlopen consumers such
as the Python wrapper and `scripts/mobile_bench.py`) and a universal **static
lib**. iOS slices are static (`libkylin_audio.a`) because iOS apps link static
libraries. `xcodebuild -create-xcframework` assembles
`<OUT>/KylinAudio.xcframework` (default `build/host/release/obj/apple/`, or
`build/ios-arm64/release/obj/apple/` when driven by `scripts/build.py`) with
`kylin_audio.h` as the module header.

If the iOS toolchain/SDK is missing, the script skips the iOS slices with
clear instructions and still produces a macOS-only xcframework.

Xcode consumption: drag `KylinAudio.xcframework` into the app target ("Embed &
Sign" is only needed for dynamic slices; the static slices link directly),
then call the `kylin_audio_*` / `kylin_audio_vad_*` C ABI from Swift/C.

## 4. Benchmark procedure

`scripts/mobile_bench.py` is the reference methodology. Metric contract:

| Metric | Definition |
| --- | --- |
| cold load | native lib load (module import → `ctypes.CDLL`) + engine/model load (`kylin_audio_asr_create`) |
| wall time | per-`kylin_audio_asr_recognize` call; mean / min / max over N runs (1 untimed warmup) |
| RTF | `audio_secs / wall_secs` (mean) — > 1.0 means faster than real time |
| peak RSS | Python host: `resource.getrusage(RUSAGE_SELF).ru_maxrss` (bytes on macOS, KiB on Linux, normalized to MB) |

Desktop host (validates the methodology and the host-side pipeline):

```bash
python3 scripts/build.py build --lang rust --version v0.1.0 --strict
python3 scripts/mobile_bench.py --runs 10 --json /tmp/mobile_bench.json
# real model baseline (NOT hermetic):
./scripts/fetch_model.sh tiny
python3 scripts/mobile_bench.py --model models/whisper/ggml-tiny.bin --runs 10
```

Android/iOS device measurement (PENDING HUMAN VERIFICATION) — the Python
wrapper does not run on device, so use a thin native host that loads the
same artifacts and times the same two call sites (`kylin_audio_asr_create`,
`kylin_audio_asr_recognize`):

- **Android**: build a small CLI from `examples/core_only` for
  `aarch64-linux-android`, then `adb push` the binary + `libkylin_audio.so` +
  ggml model + a 16 kHz mono WAV into `/data/local/tmp/` and run it via
  `adb shell`. Read peak memory from `VmHWM` in `/proc/<pid>/status` (or
  `Debug.getMemoryInfo()` in an app host).
- **iOS**: run an equivalent Swift/C harness on device (or simulator)
  linked against `KylinAudio.xcframework`, e.g. an XCTest `measure` block.
  iOS peak-memory equivalent of RSS: `task_vm_info.phys_footprint` via
  `mach task_info` (includes compressed memory; the number to record).

The `--json` output (`schema: kylin.mobile_bench/1`) contains
`cold_load_s`, `wall_s {mean,min,max,values}`, `rtf`, and `peak_rss_mb`.

## 5. Baseline table — PENDING HUMAN VERIFICATION

Fill one row per device/model after running the §4 procedure on hardware.
Decision rule from the plan: the **mobile default model is tiny (~75 MB)
vs base (~142 MB)** — to be decided from the measured RTF/memory rows
(e.g. keep the smaller default unless the larger one comfortably holds
RTF below real time with acceptable memory headroom on low-end devices).

| Device | Model | 10 s clip RTF | Cold start (s) | Peak RSS (MB) |
| --- | --- | --- | --- | --- |
| _(pending)_ | _(pending)_ | _(pending)_ | _(pending)_ | _(pending)_ |
