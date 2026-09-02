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

## System ASR backends (P6)

Each platform's *system* recognizer (RecXia's privacy-first preferred backend) is
scaffolded here: `SYSTEM_BACKEND_CONTRACT.md` defines the unified `KylinSegment`
output (text/startSec/endSec/confidence, default confidence 1.0) and the
`create / recognize / availability()` surface; `ios_macos/`, `android/`,
`harmonyos/`, `windows/` hold language scaffolds. They are **scaffolds** — the
real SpeechKit / SpeechRecognizer / CoreSpeechKit / WinRT calls need their target
toolchain (Xcode / Android SDK / DevEco / .NET) to compile and were not exercised
on a macOS host.
