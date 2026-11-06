# ArkTS wrapper (`@kylin/asr-arkts`)

Thin **OHOS / ArkTS** binding for `libkylin_audio` via the device-ABI NAPI shim
(`src/main/ets/kylinaudio/KylinAudio.ets`). No recognition logic here
(kylin-sdk-architecture §4). The native libkylin_audio is pulled into `vendor/` via
KylinArtifacts (§8) and linked as a native dependency in the OHOS module.

## Build & test

```sh
ohpm install
# build the NAPI shim for the target ABI, then:
hdc shell ...   # run on-device smoke test
```

## Status

Registered in `scripts/build.py` `LANGS` (Phase 4) as a **skeleton** — build/test
wiring is a no-op `skip` until the OHOS/NAPI toolchain steps land. Binding source
is complete.
