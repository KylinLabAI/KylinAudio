# System ASR backend contract (P6)

KylinAudio's *first-choice* backend is the platform **system recognizer**
(SpeechKit / SpeechRecognizer / CoreSpeechKit / WinRT). This is the contract every
`core/native/*` system backend must satisfy so that results feed the rest of the
KylinAudio SDK unchanged.

## Unified output: `KylinSegment`

Every platform backend produces the **same** result shape, mirroring KylinAudio's
`AsrSegment` contract:

| field       | type       | notes                                              |
|-------------|------------|----------------------------------------------------|
| `text`      | `string`   | recognized text for the segment                    |
| `start`     | `double`   | start **seconds** (0-based), == `start_ms / 1000`  |
| `end`       | `double`   | end **seconds**, == `end_ms / 1000`                |
| `confidence`| `double`   | [0,1]; **1.0 when the platform exposes none** (KylinAudio semantics) |

For consistency with the local backend, a segment also maps to
`KylinSegment{text, start_ms, end_ms, confidence}` (ms) — the conversion is
trivial (`*1000`).

## Backend interface

A bare minimum a system backend must expose (language-specific, e.g. `SystemAsr`
adapter):

- `create(config) -> handle` — configure language (zh/en/auto), preferred locale.
- `recognize(pcm16_16k_mono) -> KylinSegment[]` — batch transcription.
- `availability() -> available|unavailable` — whether SpeechKit/etc. exists on
  this OS/device (drives KylinAudio's `availability()` setting page).

## Integration expectation

- Audio handed in is already **16 kHz mono 16-bit PCM** (the SDK normalizes before
  reaching the backend).
- The **local whisper.cpp backend stays the SDK's offline fallback**; `system` is
  `preferred` in KylinAudio's privacy-first chain. Both are interchangeable behind the
  same `AsrBackend` seam (P2).
- Availability is **per-platform-native**: the Rust core cannot reach the OS
  speech services, so `kylin_audio_asr_probe(SYSTEM)` reports `Unavailable` by design.
  Real availability is asked at the platform layer (Dart `asr/system`
  MethodChannel → the backends below).
- Implementations (GC-P1): the files below contain **real** platform calls.
  Platform caveats: iOS/macOS is file-based (`SFSpeechURLRecognitionRequest`
  over a temp 16 kHz mono WAV) and compile-checked on macOS; Android/Windows
  recognizers are **mic-only** (they cannot accept PCM — the buffer is used as
  a duration/validity hint); HarmonyOS follows the public CoreSpeechKit docs.
  Android / HarmonyOS / Windows still require their target toolchain
  (Android SDK / DevEco / .NET + Windows SDK) to compile and were **not
  exercised on this (macOS) host**.

## Per-platform files

- `ios_macos/SpeechKitBackend.swift`
- `android/SpeechRecognizerBackend.kt`
- `harmonyos/CoreSpeechKitBackend.ets`
- `windows/WinRTBackend.cs`