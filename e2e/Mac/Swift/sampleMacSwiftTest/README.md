# sampleMacSwiftTest

The macOS Swift cell of the cross-language E2E set (plan §3/§6.1, gap G-18).
It prints the same 20 contract cases as every other cell.

## Status: authored, never compiled

The authoring host is Windows. Its Swift 6.4.2 toolchain cannot build even an
empty target (`could not build C module 'SwiftShims'`: `stdlib.h` not found),
and this cell additionally imports Darwin/CryptoKit and links a macOS `.dylib`.
So this package has **never been type-checked**. The source is a copy
of the iOS Swift cell (`e2e/Ios/Swift/sampleIosSwiftTest`), which is equally
unverified. The banner at the top of `Sources/sampleMacSwiftTest/main.swift`
says so. Only a green `e2e-sample-matrix` macOS run may change that.

## Run

```
swift run -c release
```

The conformance runner does this from a `$TEMP` copy, builds with
`swift build -c release --quiet`, and then executes
`.build/release/sampleMacSwiftTest` directly so SwiftPM's build output cannot
pollute the JSON-lines contract stream. The native module is resolved from the
app-owned bundle only, like every other cell.

## Layout

- `Sources/CKylinAudio/module.modulemap` + `include/kylin_audio.h` — the public
  C header, copied from `core/local/include/kylin_audio.h`. A unit test asserts
  the two files stay byte-identical, so the copy cannot drift.
- `Sources/sampleMacSwiftTest/main.swift` — the 20 cases.

## Native module resolution

Every sample resolves the native module from the app-owned bundle: the staged
`build/<platform>/<config>/{bin,stage/lib,lib}/` tree, or the native file copied
beside the executable or into `lib/`. No module-location environment variable is
required or read. Python and JS-Lite additionally accept an explicit call-site
path with `--library`; a wrong path is exclusive and fails ABI-01 instead of
falling back. A missing or wrong-architecture module fails with an actionable
diagnostic; there is no system-library fallback.
