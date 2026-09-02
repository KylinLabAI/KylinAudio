# System ASR backend contract (P6)

RecXia's *first-choice* backend is the platform **system recognizer**
(SpeechKit / SpeechRecognizer / CoreSpeechKit / WinRT). This is the contract every
`core/native/*` system backend must satisfy so that results feed the rest of the
KylinASR SDK unchanged.

## Unified output: `KylinSegment`

Every platform backend produces the **same** result shape, mirroring RecXia's
`AsrSegment` / `sancask_asr_engine`:

| field       | type       | notes                                              |
|-------------|------------|----------------------------------------------------|
| `text`      | `string`   | recognized text for the segment                    |
| `start`     | `double`   | start **seconds** (0-based), == `start_ms / 1000`  |
| `end`       | `double`   | end **seconds**, == `end_ms / 1000`                |
| `confidence`| `double`   | [0,1]; **1.0 when the platform exposes none** (RecXia semantics) |

For consistency with the local backend, a segment also maps to
`KylinSegment{text, start_ms, end_ms, confidence}` (ms) — the conversion is
trivial (`*1000`).

## Backend interface

A bare minimum a system backend must expose (language-specific, e.g. `SystemAsr`
adapter):

- `create(config) -> handle` — configure language (zh/en/auto), preferred locale.
- `recognize(pcm16_16k_mono) -> KylinSegment[]` — batch transcription.
- `availability() -> available|unavailable` — whether SpeechKit/etc. exists on
  this OS/device (drives RecXia's `availability()` setting page).

## Integration expectation

- Audio handed in is already **16 kHz mono 16-bit PCM** (the SDK normalizes before
  reaching the backend).
- The **local whisper.cpp backend stays the SDK's offline fallback**; `system` is
  `preferred` in RecXia's privacy-first chain. Both are interchangeable behind the
  same `AsrBackend` seam (P2).
- These files are **scaffolds**: real platform SDK calls (SpeechRecognizer perms,
  partial-result events, on-device language availability) require the target
  toolchain (Xcode / Android SDK / DevEco / .NET) and were **not compiled or
  exercised on this (macOS) host**. They document the surface; platform engineers
  fill the SDK-specific calls when their runner/CI lands.

## Per-platform files

- `ios_macos/SpeechKitBackend.swift`
- `android/SpeechRecognizerBackend.kt`
- `harmonyos/CoreSpeechKitBackend.ets`
- `windows/WinRTBackend.cs`