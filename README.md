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
- **Centrally distributed** — build artifacts land in `dist/packages/`
  (lib + include).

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
├── dist/            # centralized distribution (gitignored except .gitkeep + README)
└── scripts/         # build / package -> dist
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
# Build the core (produces libkylin_asr + header)
cargo build --release
./scripts/package.sh          # stage into dist/packages/{lib,include}

# Rust (core_only example)
cargo run -p core_only

# Python
cd wrappers/python && python3 examples/../examples/python_example/main.py
```

See `docs/api.md` for the C ABI and `docs/architecture.md` for the module design.

## License

MIT — see [LICENSE](LICENSE).
