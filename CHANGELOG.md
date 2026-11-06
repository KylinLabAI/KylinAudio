# Changelog — KylinAudio

All notable changes to this SDK are recorded here. Versions follow the
`v<major>.<minor>.<patch>` tag convention used by KylinArtifacts.

## v0.1.0 — 2026-11-06

First release of **KylinAudio**, seeded from the KylinASR core (commit
history preserved) and refactored from a speech-recognition-only SDK into an
offline **VAD + ASR + TTS** audio SDK.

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

- Package / product rename: `KylinASR` → `KylinAudio`, `kylin_asr` →
  `kylin_audio`, `kylinasr` → `kylinaudio`, env `KYLINASR_*` →
  `KYLINAUDIO_*`.
- C symbols renamed: `kylin_asr_*` → `kylin_audio_asr_*`, `kylin_vad_*` →
  `kylin_audio_vad_*`, `kylin_last_error` → `kylin_audio_last_error`.
  The unified `kylin_audio_create` now takes `(capability, config_json)`.
- Header renamed `kylin_asr.h` → `kylin_audio.h`.
- Python package renamed `kylin_asr` → `kylin_audio`; `probe(int)` remains the
  legacy backend probe, `probe("vad"|"asr"|"tts")` is the capability probe.
- Artifact product id is `kylinaudio`; asset naming follows
  `kylinaudio-<version>-<language>-<platform>`.

### Notes

- The whisper.cpp ASR path and the demo ASR model are unchanged in behaviour.
- The `tone` TTS engine is a v0.1.0 placeholder for a trained offline model;
  the capability contract and result format are final.
