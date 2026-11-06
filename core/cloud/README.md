# core/cloud/

Reserved for a future **in-core cloud ASR** channel. v0.1.0 ships only the
**offline** `core/local` path (whisper.cpp); the Rust core deliberately contains
no cloud/network code.

Cloud ASR is instead provided as an **optional language-wrapper extension**, kept
OUT of the conformant thin wrapper per kylin-sdk-architecture.md §4 (wrappers
contain zero recognition logic — here the recognition runs server-side, so the
wrapper is network I/O only):

- Python: `kylin_audio.extras.CloudAsrProvider` (opt-in HTTP client to a
  whisper-compatible `/inference` endpoint).

When a cloud backend is added **in core**, it must follow the same contract as
`core/local`: expose `kylin_audio_*` / `kylin_audio_vad_*` (or a cloud-backed facade) so
wrappers and consumers stay unchanged. Offline-first remains the default; cloud
is opt-in and reports `UNAVAILABLE` through the core `probe` until wired in.
