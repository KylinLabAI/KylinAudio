# Architecture

KylinASR is organized around a **standalone Rust core** + thin language wrappers +
**centralized distribution root**. It is the speech sibling of KylinOCR; the SDK
rules (below) constrain how the pieces fit together.

## Repository layout

```
KylinASR/
├── core/            # standalone package (zero wrapper dependency; C ABI / prebuilt lib)
│   ├── native/      #   per-platform FFI glue (ios/macos/android/ohos/windows)
│   ├── local/       #   cross-platform Rust shared core (vad / asr) + C header
│   └── cloud/       #   cloud ASR (placeholder, v0.1.0 not implemented)
├── wrappers/        # thin per-language packages, delegate to core
├── examples/        # integration demos (core_only, c_example, python_example)
├── test/            # centralized tests (core + wrappers layered)
├── docs/            # architecture + API docs (pointer to draft)
├── dist/            # centralized distribution (gitignored except .gitkeep + README)
└── scripts/         # build / package -> dist
```

## Core is standalone

`core/` is the source of truth and is **fully self-contained** — it must not import
or depend on any wrapper framework. It comes in three flavors:

- **`core/local`** — the cross-platform Rust shared core (`vad` / `asr`), built as a
  `cdylib` + `staticlib` exposing the C ABI (`kylin_vad_*` / `kylin_asr_*`).
- **`core/native`** — per-platform FFI glue (C interop, JNI, P/Invoke, NAPI).
- **`core/cloud`** — cloud ASR (placeholder).

Consumers can take `core/` as-is (C ABI / prebuilt library) with **zero** wrapper
dependency.

## Wrappers are thin bindings

`wrappers/<lang>/` (python, c, go, java, cpp, ts) are **thin bindings only**: they
register a channel and delegate to `core/`. No recognition logic is reimplemented
in a wrapper. `wrappers/python` is the implemented reference; the others are
skeletons following the same contract.

## Centralized dist and test

- **`dist/`** is the single distribution root. Build outputs redirect here:
  `dist/packages/{lib,include}`, `dist/build/`, `dist/out/`.
- **`test/`** is centralized (core + wrappers layered) rather than scattered.

## Module mapping (libkylin_asr)

| Library | Source dir | What it does |
| --- | --- | --- |
| `libkylin_vad` | `core/local/src/vad.rs` | Voice activity detection: locate speech, drop silence |
| `libkylin_asr` | `core/local/src/asr/` + `ffi.rs` | Acoustic model + CTC decode + combined VAD→ASR pipeline |

## Recognition flow

```
Original audio
  → vad (speech segment detection)        [locate speech, drop silence]
  → asr.feature (frame energy / mel)
  → asr.model (acoustic inference)
  → asr.decode (CTC greedy)               [text + confidence]
  → combine: {text + timestamps + confidence}
```

## Platform integration

All platforms call the same C ABI: C interop (iOS/macOS), JNI (Android),
P/Invoke (Windows), NAPI (HarmonyOS NEXT). Identical behavior across platforms is
guaranteed by reusing one implementation.
