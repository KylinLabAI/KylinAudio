# core/native/

Per-platform FFI glue that binds `core/local`'s C ABI into each platform's native
interop mechanism. Each subfolder builds the appropriate shim; the shared logic
lives in `core/local` (do not reimplement recognition here).

- **iOS / macOS** — C interop via a bridging header → `kylin_asr_*`.
- **Android** — JNI glue compiling `core/local` into a single `.so`.
- **Windows** — P/Invoke (`[DllImport("kylin_asr")]`).
- **HarmonyOS NEXT** — NAPI binding.

All platforms call the **same** `kylin_vad_*` / `kylin_asr_*` symbols, guaranteeing
identical behavior.
