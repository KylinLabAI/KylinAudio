# Swift wrapper

Thin Swift package over `libkylin_audio` (C ABI, `core/local/include/kylin_audio.h`).
The dylib is loaded with `dlopen` from the app-owned bundle at runtime, so no
recognition logic and no C module map live here
(kylin-sdk-architecture §4).

## Build path (macOS)

```sh
# The dylib is staged under build/darwin-arm64/release/lib/ (no env setup).
swift build            # typecheck + build the source package
swift test             # (no tests yet; add native smoke against the staged bundle)
```

The publishable asset is a pure source bundle (`swift-any`): the SwiftPM package
plus the C ABI header and in-package `kylinaudio.json`. `scripts/build.py build
--lang swift` stages it without a compiler; `scripts/build.py test --lang swift`
keeps the existing Apple system-backend typecheck gate (macOS only).

## Platforms

* macOS desktop — supported through the dynamic loader.
* iOS — needs static linking of the core into the app target (the dynamic
  loader is unavailable); tracked as a Phase 3 sample (`sampleIosSwift`).
