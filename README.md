# KylinASR

KylinASR is a **brand-agnostic, cross-platform, offline-first speech-recognition
SDK**. It is the speech sibling of [KylinOCR](https://github.com/KylinLabAI/KylinOCR)
in the **KylinLab multimodal-perception SDK family** (KylinASR listens, KylinOCR
sees). A standalone Rust core exposes a stable C ABI (`kylin_asr_*` / `kylin_vad_*`)
that runs identically on iOS, macOS, Android, Windows and HarmonyOS NEXT, and can be
consumed directly (prebuilt library / FFI) or through thin language wrappers.

**It is an SDK, not an app** — no App System Logger, no bundle id. Consumers
integrate the binary/core artifact (core library + chosen wrapper package).

## Features

- **One C ABI, every platform** — the same `kylin_vad_*` / `kylin_asr_*` functions
  are called via C interop (iOS/macOS), JNI (Android), P/Invoke (Windows) and
  NAPI (HarmonyOS NEXT).
- **Offline by default** — end-side inference, no network dependency; audio data
  never leaves the device.
- **Thin wrappers only** — Rust / Python / (C / Go / Java / C++ / TS skeletons)
  just delegate to the core; no recognition logic is reimplemented.
- **Three modes** — real-time streaming, whole-file, and batched parallel
  recognition.
- **Centrally distributed** — build artifacts land in `build/dist/`
  (lib + include, per platform), produced by `scripts/build.py`.

## Repository layout

```
KylinASR/
├── core/            # standalone package (zero wrapper dependency; C ABI / prebuilt lib)
│   ├── local/       #   cross-platform Rust shared core (vad / asr) + C header
│   ├── native/      #   per-platform FFI glue (ios/macos/android/ohos/windows)
│   └── cloud/       #   cloud ASR (placeholder, v0.1.0 not implemented)
├── wrappers/        # thin per-language packages, delegate to core
├── examples/        # integration demos (core_only, c_example, python_example)
├── test/            # centralized tests (core + wrappers layered)
├── docs/            # architecture + API docs (pointer to draft)
├── scripts/         # build / package / publish -> build/ (single artifact root)
└── build/           # single artifact root (gitignored): build/<platform>/<config>/{bin,lib,stage,pkg} + build/dist
```

## Which integration path should I use?

| If you… | Use | What you get |
| --- | --- | --- |
| Control the platform, want zero runtime deps | `core/` C ABI / prebuilt lib | Full vad/asr control, no wrapper |
| Use Python | `wrappers/python` (`kylin_asr`) | `Vad` / `Asr` facade over the C ABI |
| Use C/C++ | `examples/c_example` + `kylin_asr.h` | Direct FFI |
| Other languages | `wrappers/<lang>/` (skeleton) | Thin delegation layer |

## Getting started

```bash
# Build the core (produces libkylin_asr + header) and stage a platform package.
# scripts/build.py is the single build entry point (local + CI share it).
python3 scripts/build.py build --lang rust,python --platform "$(uname -s | tr A-Z a-z)-$(uname -m | grep -q arm64 && echo arm64 || echo x64)" --version v0.1.0
python3 scripts/build.py package --lang rust,python --platform darwin-arm64 --version v0.1.0
#   -> build/darwin-arm64/release/{bin,lib,stage} and build/dist/kylinasr-v0.1.0-darwin-arm64.zip

# The Python wrapper auto-discovers the native lib under
# build/<platform>/<config>/{bin,stage/lib,lib} — no env var needed.
# For an explicit override, point KYLINASR_LIB at the .dylib/.so/.dll FILE:
#   export KYLINASR_LIB="$(python3 scripts/build.py build --lang rust --platform darwin-arm64 --version v0.1.0 | tail -1 | cut -d= -f2-)"

# Rust (core_only example)
cargo run -p core_only

# Python
cd wrappers/python && python3 examples/python_example/main.py
```

See `docs/api.md` for the C ABI and `docs/architecture.md` for the module design.

## Consuming the published SDK (KylinArtifacts)

The `libkylin_asr` binary is a published Kylin SDK artifact (`kylinasr`) — it is
**never built from source by a consumer**. Obtain it from the KylinArtifacts
central repo through `kyart` (the `artifact-cli`):

```bash
# 1) Declares + pulls + links + locks kylinasr@v0.1.0-rc1 into vendor/kylinasr/
python3 scripts/pull-kylinasr.py
# 2) Point the loader at the pulled package (printed by the script):
export KYLINASR_DIR="$(pwd)/vendor/kylinasr"
```

`kylinartifacts.json` (intent) and `kylinartifacts.lock` (pinned closure, with
sha256 verification built into `kyart`) are committed; `vendor/` is gitignored.
The wrappers resolve the binary in this order: `KYLINASR_LIB` (explicit lib) →
`KYLINASR_DIR` (package root printed by the pull script) → `<repo>/vendor/kylinasr/`
(artifact-cli pull, `DEFAULT_LINK_DIR`) → `wrappers/python/vendor/` (legacy) →
`build/` (contributor-only local build) → system linker.

> Contributors building the core from source: `python3 scripts/build.py build ...`
> populates `build/` and is for *publishing* `kylinasr`, not for consumers.

## License

MIT — see [LICENSE](LICENSE).
