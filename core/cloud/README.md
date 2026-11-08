# core/cloud/

Reserved for future **in-core cloud** channels: cloud ASR **and** cloud TTS.
v0.1.0 ships only the **offline** `core/local` path (whisper.cpp ASR + offline
TTS); the Rust core deliberately contains no cloud/network code.

Cloud backends are instead provided as **optional language-wrapper
extensions**, kept OUT of the conformant thin wrapper per
kylin-sdk-architecture.md §4 (wrappers contain zero recognition logic — here the
work runs server-side, so the wrapper is network I/O only):

- Python: `kylin_audio.extras.CloudAsrProvider` (opt-in HTTP client to a
  whisper-compatible `/inference` endpoint).
- Cloud TTS (placeholder): no implementation ships yet. The reserved shape is
  a `tts` backend id `cloud` with a wrapper-side HTTP client that returns WAV
  bytes, mirroring `CloudAsrProvider`. Until then the `tts` capability
  advertises only the offline backends (`system`, `model`, `tone`) and
  `kylin_audio_probe("tts")` reports the offline backends as available.

When a cloud backend is added **in core**, it must follow the same contract as
`core/local`: expose `kylin_audio_*` / `kylin_audio_vad_*` (or a cloud-backed
facade) so wrappers and consumers stay unchanged. Offline-first remains the
default; cloud is opt-in and reports `UNAVAILABLE` through the core `probe`
until wired in.
