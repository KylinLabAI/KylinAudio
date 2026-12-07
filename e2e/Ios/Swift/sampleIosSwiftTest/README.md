# sampleIosSwiftTest

The iOS **Swift** cell of the cross-language E2E set: the same 20 cases
(`e2e/contract.json`) every other sample runs, linked **statically** against the
`KylinAudio.xcframework` simulator slice.

`Sources/main.swift` imports `kylin_audio.h` through `-import-objc-header`, so
the C surface is visible directly. There is no `dlopen` and no symbol lookup:
the linker resolves every call, which is the iOS packaging rule the plan
requires (an app store build cannot `dlopen` a library it shipped).

## Running

```sh
python e2e/Ios/run_ios_e2e.py --lang swift
```

The runner packages the xcframework (`scripts/build.py package --platform
ios-arm64`), compiles the sample for `arm64-apple-ios13.0-simulator`, spawns it
in a booted simulator with `simctl spawn`, and validates the stream with
`e2e/e2e_contract.py`. Artifacts go to `$TEMP/kylinaudio/ios/swift/`.

## Documented deviation from plan §5.2

Plan §5.2 names this cell `sampleIosSwiftTest (SwiftUI + XCTest)`. It is a
command-line harness instead, for two reasons:

- a SwiftUI app bundle needs a hand-authored `.pbxproj`, and this repository is
  developed on Windows where no Xcode can open/validate it — a broken project
  file would only surface as a CI failure that is hard to diagnose;
- an XCTest bundle runs the identical code through the identical static link
  on the identical simulator, so it adds a test-runner indirection without
  adding coverage of the thin wrapper.

The ABI/link surface exercised is the same one an app uses, and the runner is
plain `xcrun` + `simctl`, so nothing here needs an Xcode project to reproduce.
If the project later needs the SwiftUI host for UI-level coverage, this cell can
gain an app target without changing the case code.

## Host requirement

macOS on Apple Silicon with Xcode (or the command-line tools) and an installed
iOS simulator runtime. On any other host `run_ios_e2e.py` prints a CAVEAT and
exits 2 — it never reports a pass it did not observe.

## Compile status: never type-checked

This cell was authored on a Windows host with no Swift toolchain and no Xcode,
so `Sources/main.swift` has **never been compiled or type-checked**. It is not
green anywhere: the `NOT TYPE-CHECKED` banner at the top of the source, the CI
job name (`E2E iOS simulator (Swift UNVERIFIED-unless-green-here + C)`) and a
`::warning` annotation all say so. Only a passing `e2e-ios-sim` stream may
remove that marking.

## Native module resolution

Every sample resolves the native module from the app-owned bundle: the staged
`build/<platform>/<config>/{bin,stage/lib,lib}/` tree, or the native file copied
beside the executable or into `lib/`. No module-location environment variable is
required or read. Python and JS-Lite additionally accept an explicit call-site
path with `--library`; a wrong path is exclusive and fails ABI-01 instead of
falling back. A missing or wrong-architecture module fails with an actionable
diagnostic; there is no system-library fallback.
