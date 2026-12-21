# Changelog — KylinAudio

All notable changes to this SDK are recorded here. Versions follow the
`v<major>.<minor>.<patch>` tag convention used by KylinArtifacts.

## Unreleased

### Changed — breaking

- The typed ASR handle structs are now named `KylinAudioAsrHandle` /
  `KylinAudioAsrStreamHandle` (source-breaking for direct C/C++/Go/ArkTS
  consumers; function symbols are unchanged).
- `kylin_last_error` stays exported and declared as a deprecated compatibility
  alias of `kylin_audio_last_error`: the C ABI is the stable contract, so
  published consumers that bind the original spelling keep resolving.
- TTS engine A is a pure-Rust offline **model** engine (`engine:"model"`):
  a compact phoneme/formant synthesizer with no external weights. The
  deterministic `tone` engine is now only a test fixture.
- `engine:"auto"` resolves explicitly: the system synthesizer when the host
  probe succeeds, otherwise the offline model. `tone` is never implicit.
- The system TTS backend uses WinRT `SpeechSynthesizer` on Windows and
  `NSSpeechSynthesizer` on macOS (AIFF-C decoded in-core), replacing the
  PowerShell `System.Speech` / `say` CLI paths.

### Added

- `core/local/src/audio/registry.rs` — capability registry (`CAPABILITIES`,
  `CAPABILITY_SPECS`) as the single source of truth for `kylin_audio_capabilities()`;
  the capabilities JSON now advertises the engines per capability.
- `core/local/src/audio/mod.rs` — `AudioResult`, the capability result type
  converted once in the FFI layer, plus AIFF/AIFF-C parsing.
- `core/local/src/tts/engine.rs` — `TtsEngine` trait (`synthesize` / `stream`).
- `denoise` capability — model-free spectral noise suppression behind the same
  `kylin_audio_create` / `kylin_audio_process` contract (offline `builtin`
  backend, no model asset). It is non-streaming, preserves the input length and
  sample rate exactly, and reports frame/gain statistics in `meta_json`.
- `agc` capability — model-free automatic gain control (RMS level detector +
  attack/release gain smoothing) behind the same `kylin_audio_create` /
  `kylin_audio_process` contract (offline `builtin` backend, no model asset).
  It is non-streaming, keeps the input length and sample rate, bounds boost and
  cut with `max_gain_db` / `max_cut_db`, passes digital silence through at unity
  gain, and reports input/output RMS and gain statistics in `meta_json`.

### Fixed

- Kotlin wrapper `Asr.recognizeV2` now writes segments into one contiguous JNA
  allocation; separately constructed `KylinSegment` elements tripped JNA's
  backing-address check on every call.
- Swift wrapper compiles under Swift 6: `@convention(c)` signatures use raw
  pointers for `CAudioBuffer` / `CAudioResult` (local Swift structs are not
  Objective-C-representable), with `&value` bridging preserved at call sites.

## v0.1.0 — 2026-11-06

First release of **KylinAudio**, seeded from the earlier speech-recognition core
(commit history preserved) and refactored from a speech-recognition-only SDK into
an offline **VAD + ASR + TTS** audio SDK.

### Added

- **TTS capability** — `tts` is now a first-class capability alongside `vad`
  and `asr`. Two offline engines:
  - `system`: operating-system synthesizer (Windows `System.Speech`, macOS
    `say`, Linux `espeak-ng`/`espeak`).
  - `tone`: deterministic pure-Rust engine for hosts without a system voice
    and for tests.
- **Unified C ABI** — `kylin_audio_capabilities()`, `kylin_audio_probe()`,
  `kylin_audio_create(capability, config)`, `kylin_audio_process()`,
  `kylin_audio_process_text()`, `kylin_audio_stream_{create,feed,feed_text,-
  finalize,destroy}()`, `kylin_audio_result_free()`.
- **Audio primitives** — `AudioBuffer` (PCM / WAV / UTF-8 text), 16-bit PCM
  WAV parsing, WAV encoding and linear resampling in `core/local/src/audio/`.
- **Python unified facade** — `Audio`, `AudioStream`, `AudioResult`, `TTS`,
  `capabilities()`, `probe()`, `resample()`, `to_wav()`, plus `asr` / `vad` /
  `tts` namespaces.
- **Examples** — `examples/tts_example` (Python), `examples/e2e_app` (egui
  WAV → VAD → ASR → TTS → playback demo, standalone package).

### Changed — breaking

- Product and package identity were renamed from the predecessor SDK to the
  current names: `KylinAudio` for the product, `kylin_audio` for the Python
  module, `kylinaudio` for the distribution id, and `KYLINAUDIO_*` for
  environment variables.
- C symbols were normalized to the `kylin_audio_*` surface: typed ASR functions
  are `kylin_audio_asr_*`, VAD functions are `kylin_audio_vad_*`, and the
  last-error function is `kylin_audio_last_error`.
  The unified `kylin_audio_create` now takes `(capability, config_json)`.
- The public C header was renamed to `kylin_audio.h`.
- The Python package was renamed to `kylin_audio`; `probe(int)` remains the
  legacy backend probe, `probe("vad"|"asr"|"tts")` is the capability probe.
- Artifact product id is `kylinaudio`; asset naming follows
  `kylinaudio-<version>-<language>-<platform>`.

### Notes

- The whisper.cpp ASR path and the demo ASR model are unchanged in behaviour.
- The `tone` TTS engine is a v0.1.0 placeholder for a trained offline model;
  the capability contract and result format are final.
