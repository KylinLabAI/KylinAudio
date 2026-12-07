# sampleIosCppTest

The iOS **C** cell of the cross-language E2E set: the same 20 cases
(`e2e/contract.json`), linked **statically** against the simulator slice of
`KylinAudio.xcframework`.

`main.c` is a plain C11 consumer of `kylin_audio.h` — no `dlopen`, no dynamic
lookup. ABI-04 references every declared export, so the static link itself is
the proof that the archive carries the whole surface (a missing symbol is a
build error, not a runtime probe).

## Running

```sh
python e2e/Ios/run_ios_e2e.py --lang cpp
```

The runner packages the xcframework, compiles the sample with
`xcrun --sdk iphonesimulator clang -target arm64-apple-ios13.0-simulator`,
spawns it with `simctl spawn`, and validates the stream. Artifacts go to
`$TEMP/kylinaudio/ios/cpp/`.

## Host smoke (non-macOS hosts)

`main.c` is platform-neutral C, so on a host that has a native core build the
case logic can still be executed:

```sh
python scripts/build.py build --lang rust --platform windows-x64   # or linux-x64 / darwin-*
python e2e/Ios/run_ios_e2e.py --host-smoke
```

This compiles the identical `main.c` against the host core and validates the
20 cases. It proves the case logic and the ABI usage; it does **not** prove the
iOS link/spawn path, which only `e2e-ios-sim` on a macOS runner can do.

## Native module resolution

Every sample resolves the native module from the app-owned bundle: the staged
`build/<platform>/<config>/{bin,stage/lib,lib}/` tree, or the native file copied
beside the executable or into `lib/`. No module-location environment variable is
required or read. Python and JS-Lite additionally accept an explicit call-site
path with `--library`; a wrong path is exclusive and fails ABI-01 instead of
falling back. A missing or wrong-architecture module fails with an actionable
diagnostic; there is no system-library fallback.
