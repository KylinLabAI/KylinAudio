# sampleAnyJsLiteTest

E2E sample for the **js-lite** surface: the KylinAudio core compiled to
WebAssembly with Emscripten.

This cell is **host-independent** — the artifact is a `kylin_audio.js` +
`kylin_audio.wasm` module pair and it runs anywhere Node.js runs, so it lives
under `e2e/Any/` instead of a desktop platform directory.

## Build the module

```sh
# emsdk activated so `emcc`/`em++`/`emar` are on PATH
python scripts/build.py build --platform wasm32 --lang rust --config release --allow-cross
# -> build/wasm32/release/bin/kylin_audio.js + kylin_audio.wasm
```

## Run

```sh
node runner.mjs --library build/wasm32/release/bin/kylin_audio.wasm
# or: KYLINAUDIO_LIB=<wasm> node runner.mjs
```

The runner loads the sibling `kylin_audio.js` glue through
`wrappers/js-lite/index.mjs`, which marshals the raw C ABI (no embind).

## Output

JSON Lines per `e2e/contract.json`: one record per case
(`ABI-01…05`, `FUNC-01…11`, `ERR-01…03`, `LIFE-01`), then exactly one terminal
summary record `{"ok":…,"cases":20,"failed":…,"skipped":0}`. Exit code 1 when any
case fails.

ABI-02 reports the capability list **read from the artifact** at runtime
(`kylin_audio_capabilities()`), and ABI-04 asserts every bound C symbol actually
resolves in the exported module — the sample never assumes a capability or an
export the build did not produce.
