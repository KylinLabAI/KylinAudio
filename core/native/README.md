# core/native/

Per-platform FFI glue that binds `core/local`'s C ABI into each platform's native
interop mechanism. Each subfolder builds the appropriate shim; the shared logic
lives in `core/local` (do not reimplement recognition here).

- **iOS / macOS** — C interop via a bridging header → `kylin_audio_*`.
- **Android** — JNI glue compiling `core/local` into a single `.so`.
- **Windows** — P/Invoke (`[DllImport("kylin_audio")]`).
- **HarmonyOS NEXT** — NAPI binding.

All platforms call the **same** `kylin_audio_vad_*` / `kylin_audio_*` symbols, guaranteeing
identical behavior.

## System ASR backends (P6 → GC-P1)

Each platform's *system* recognizer (KylinAudio's privacy-first preferred backend)
is implemented here against `SYSTEM_BACKEND_CONTRACT.md`, which defines the
unified `KylinSegment` output (text/startSec/endSec/confidence, default
confidence 1.0) and the `create / recognize / availability()` surface:

- **iOS / macOS** — `SpeechKitBackend.swift`: PCM is wrapped into a temp 16 kHz
  mono WAV and transcribed via `SFSpeechURLRecognitionRequest` (file-based,
  works on both OSes). Compile-checked on macOS (`xcrun swiftc -typecheck`) and
  unit-tested via the `SpeechKitRecognizing` fake-recognizer seam
  (`SpeechKitBackendTests.swift`, `-DSELFTEST`).
- **Android** — `SpeechRecognizerBackend.kt`: real `RecognitionListener` wiring.
  Mic-based: `android.speech.SpeechRecognizer` cannot accept arbitrary PCM, so
  `pcm16_16kMono` is only a duration/validity hint. Needs the Android SDK.
- **HarmonyOS NEXT** — `CoreSpeechKitBackend.ets`: `@kit.CoreSpeechKit`
  (`createEngine` → `startListening`/`writeAudio`/`finish`). Needs DevEco;
  not compiled locally.
- **Windows** — `WinRTBackend.cs`: `Windows.Media.SpeechRecognition`
  (`SpeechRecognizer`, `CompileConstraintsAsync`, continuous session).
  Mic-based like Android; needs the Windows SDK; not compiled locally.

The Rust core cannot reach these OS services, so `kylin_audio_asr_probe(SYSTEM)`
stays `Unavailable` by design — real system availability comes from the
platform layer (Dart `asr/system` MethodChannel, wired to these backends).
