# TypeScript / Node.js wrapper (skeleton — thin binding)

**Contract:** a Node NAPI addon (or `ffi-napi` binding) that delegates to
`libkylin_asr`. It must **only** call the C ABI (`kylin_vad_*` / `kylin_asr_*`);
no recognition logic is reimplemented here. Suited for Electron / Tauri desktop
apps and Node speech services.

Expose `Vad` / `Asr` classes mirroring `wrappers/python`. Tracked as a follow-up
to the v0.1.0 initial release.
