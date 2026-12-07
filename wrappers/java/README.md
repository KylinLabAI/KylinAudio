# Java wrapper

Thin Java/JVM binding over `libkylin_audio` via JNA
(`src/main/java/com/kylin/audio/KylinAudio.java`). No recognition logic is
reimplemented (kylin-sdk-architecture §4). The package is a standalone Gradle
module; the Kotlin facade shares the same C ABI, not this module's internals.

## Build & test

```sh
./gradlew build
./gradlew test
```

The published binary is pulled into the app-owned `vendor/` bundle via
KylinArtifacts (§8). A smoke test skips when no native module is staged in
that bundle, so plain `./gradlew build` never reports a green pass without a
native core.

## Status

Registered in `scripts/build.py` `LANGS` / `BINDING_TOKENS` / `BINDING_DIRS`
as `java` (asset token `java`). The build step stages a pure source bundle
(`java-any`): wrapper sources + the C ABI header + in-package `kylinaudio.json`.
