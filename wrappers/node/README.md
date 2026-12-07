# Node wrapper (`@kylin/asr-node`)

Thin Node binding over `libkylin_audio` via [koffi](https://github.com/Koromix/koffi)
(`index.js`). No recognition logic is reimplemented (kylin-sdk-architecture §4).
This is the **N-API / native** binding (host has a real CPU); the browser/WASM
binding lives in `../js-lite`.

## Build & test

```sh
npm install          # pulls koffi
# The native module is resolved from the app-owned local bundle.
npm test
```

The published binary is pulled into `vendor/` via KylinArtifacts (§8); published
shape per kylin-sdk-architecture §4 footnote: `ts-any.tgz` (node + js-lite
shipped together).

## Status

Registered in `scripts/build.py` `LANGS` (Phase 4) as a **skeleton** — build/test
wiring is a no-op `skip` until the toolchain steps land. Binding source is complete.
