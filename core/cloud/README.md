# core/cloud/

Placeholder for a future **cloud ASR** channel. v0.1.0 ships only the **offline**
`core/local` path.

When implemented, the cloud channel must follow the same contract as `core/local`:
expose `kylin_asr_*` / `kylin_vad_*` (or a cloud-backed facade) so wrappers and
consumers stay unchanged. Offline-first remains the default; cloud is opt-in.
