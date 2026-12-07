# js-lite wrapper (`@kylin/asr-js-lite`)

Thin **WASM** binding for `libkylin_audio` for browser / edge runtimes
(`index.mjs`). The core is compiled to `wasm32` (emscripten); this module is the
JS glue only — no recognition logic (kylin-sdk-architecture §4). The host-CPU /
N-API binding lives in `../node`; the two ship together as `ts-any.tgz` (§4
footnote).

## Build & test

```sh
npm install
# In application code: await init('vendor/kylin_audio.js') with an app-owned path.
```

The WASM artifact is pulled into `vendor/` via KylinArtifacts (§8).

## Status

Registered in `scripts/build.py` `LANGS` (Phase 4) as a **skeleton** — build/test
wiring is a no-op `skip` until the emscripten toolchain steps land. Binding source
is complete.
