# sampleAndroidDartTest

E2E sample for a **Dart/Flutter** consumer of the KylinAudio C ABI on Android.

The app binds `libkylin_audio.so` directly with `dart:ffi` (the Dart wrapper in
`wrappers/dart` only models the ASR provider chain, so it cannot express the
vad/tts/unified surface the shared case set asserts), runs the 20 cases from
`e2e/contract.json`, and writes the JSON-lines stream to the app's private
`files/e2e.jsonl`.

## Running

```sh
python e2e/Android/Dart/run_android_dart_e2e.py --abi x86_64
```

The runner builds the core with `scripts/build.py`, copies this project into
`$TEMP`, stages the core + the NDK's `libc++_shared.so` into a temporary
`jniLibs/<abi>/`, builds the APK, installs it on the attached
device/emulator, launches it, pulls `files/e2e.jsonl`, and validates the
stream against `e2e/contract.json`. Nothing is written into the repository
tree and no binary is committed.

The runner passes the Gradle property `kylinJniLibs` (via the standard
`ORG_GRADLE_PROJECT_kylinJniLibs` environment bridge) to redirect
`jniLibs.srcDir` at assemble time — see `android/app/build.gradle.kts`.

## Native module resolution

Every sample resolves the native module from the app-owned bundle: the staged
`build/<platform>/<config>/{bin,stage/lib,lib}/` tree, or the native file copied
beside the executable or into `lib/`. No module-location environment variable is
required or read. Python and JS-Lite additionally accept an explicit call-site
path with `--library`; a wrong path is exclusive and fails ABI-01 instead of
falling back. A missing or wrong-architecture module fails with an actionable
diagnostic; there is no system-library fallback.
