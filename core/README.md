# core/

The standalone compute layer of KylinAudio. It has **zero wrapper dependency** and is
exposed only through the C ABI / prebuilt library (`core/local`) or per-platform FFI
glue (`core/native`). `core/cloud` is a placeholder for a future cloud ASR channel.

- `local/` — cross-platform Rust shared core (VAD + ASR + TTS). **This is the source of truth.**
- `native/` — per-platform FFI glue (iOS/macOS C interop, Android JNI, Windows P/Invoke, OHOS NAPI).
- `cloud/` — cloud ASR (placeholder, v0.1.0 not implemented).

Consumers may take `core/local` (C ABI / prebuilt library) directly, with **no** wrapper
dependency. See `docs/references.md` for the design docs (they live in the central draft).
