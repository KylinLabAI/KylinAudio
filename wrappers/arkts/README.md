# ArkTS wrapper (`@kylin/asr-arkts`)

Thin **OHOS / ArkTS** binding for `libkylin_audio` via the device-ABI NAPI shim
(`src/main/ets/kylinaudio/KylinAudio.ets`). No recognition logic here
(kylin-sdk-architecture §4). The native libkylin_audio is pulled into `vendor/` via
KylinArtifacts (§8) and linked as a native dependency in the OHOS module.

## NAPI shim (`@kylin/native-asr`)

`KylinAudio.ets` imports `@kylin/native-asr`; that module is the C++ shim under
`native/`:

| File | Purpose |
|---|---|
| `native/kylin_napi.cpp` | NAPI functions `kylin_audio_asr_create`, `kylin_audio_asr_destroy`, `kylin_audio_asr_recognize_v2`, `kylin_audio_last_error` — thin forwarding only |
| `native/CMakeLists.txt` | builds `libkylin_native_asr.so` for the device ABI and links `libkylin_audio.so` from `vendor/` |
| `native/oh-package.json5` | package name resolves the `@kylin/native-asr` import |
| `native/types/kylin_native_asr/index.d.ts` | TS declarations used by the .ets binding |

Build path (OHOS NDK / DevEco):

```sh
export OHOS_NDK=/path/to/ohos-sdk/native
cmake -B build \
  -DCMAKE_TOOLCHAIN_FILE=$OHOS_NDK/build/cmake/ohos.toolchain.cmake \
  -DOHOS_ARCH=arm64-v8a \
  -DKYLINAUDIO_LIB=/path/to/vendor/ohos-arm64-v8a/libkylin_audio.so
cmake --build build --target kylin_native_asr
```

Install `libkylin_native_asr.so` and `libkylin_audio.so` into the module's
`libs/arm64-v8a/` (both share `$ORIGIN` rpath), then:

```sh
ohpm install
hdc shell ...   # run the on-device smoke test
```

## Status

Registered in `scripts/build.py` as `arkts`; the `arkts-any` source bundle now ships
`native/` alongside the .ets binding. Building the shim itself needs the OHOS NDK, so
the on-device build is deferred to the OHOS CI leg/host procedure above (not
verifiable on a Windows desktop host).
