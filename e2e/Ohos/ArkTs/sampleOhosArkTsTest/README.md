# sampleOhosArkTsTest

E2E sample for an **ArkTS** consumer of the KylinAudio C ABI on OpenHarmony.

ArkTS cannot call a C ABI directly, so the sample carries its own thin NAPI
module (`entry/src/main/cpp/kylin_e2e_napi.cpp`) that forwards to the packaged
`libs/arm64-v8a/libkylin_audio.so`. That glue is deliberately sample-local: it
is the same shape a consumer writes, and it is why the shipped
`wrappers/arkts` NAPI shim (ASR-only) is not this cell's entry point. The page
`entry/src/main/ets/pages/Index.ets` runs the 20 cases from `e2e/contract.json`
on `aboutToAppear`, then writes the JSON-lines stream to the app's private
`files/e2e.jsonl` and mirrors every line to hilog as `KYLIN_E2E <json>`.

## Running

```sh
python e2e/Ohos/ArkTs/run_ohos_arkts_e2e.py [--require-device] [--skip-build]
```

The runner:

1. builds the core with `scripts/build.py --platform ohos-arm64` (cross-compile
   with the OHOS SDK clang);
2. copies this project into `$TEMP`, stages `libkylin_audio.so` into
   `entry/libs/arm64-v8a/` and `kylin_audio.h` into
   `entry/src/main/cpp/include/`;
3. runs `hvigorw assembleHap` against DevEco Studio's bundled SDK;
4. signs the debug HAP with the OpenHarmony default material
   (`OpenHarmony.p12` + `UnsgnedDebugProfileTemplate.json`) after rewriting the
   profile's `bundle-name` and the attached device's UDID, then checks the
   signature with `hap-sign-tool verify-app`;
5. installs and launches it on the attached `hdc` target, pulls
   `files/e2e.jsonl` (falling back to `hdc hilog -x`), and validates the stream
   against `e2e/contract.json`.

Nothing is written into the repository tree and no binary is committed.

## Without a device

When no `hdc` target is attached and no emulator image is installed, the runner
still builds, signs and verifies the HAP, prints the core/HAP hashes, and exits
**2** with an explicit caveat — it never reports a device pass it did not
observe. `--require-device` turns that caveat into a failure, which is what CI
uses.

## Host requirements

DevEco Studio (SDK + `hvigorw` + `hdc`), a `libclang` for bindgen
(`LIBCLANG_PATH`; `~/dev-tools/llvm-*` and `C:\Program Files\LLVM` are probed),
and a short build root on Windows (e.g. `C:\kw`) because the whisper.cpp CMake
scratch path already consumes ~185 characters.

## Native module resolution

Every sample resolves the native module from the app-owned bundle: the staged
`build/<platform>/<config>/{bin,stage/lib,lib}/` tree, or the native file copied
beside the executable or into `lib/`. No module-location environment variable is
required or read. Python and JS-Lite additionally accept an explicit call-site
path with `--library`; a wrong path is exclusive and fails ABI-01 instead of
falling back. A missing or wrong-architecture module fails with an actionable
diagnostic; there is no system-library fallback.
