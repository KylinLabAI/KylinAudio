# Kotlin wrapper (shares the module with Java)

Thin Kotlin/JVM binding over `libkylin_audio` via JNA
(`src/main/kotlin/com/kylin/asr/KylinAudio.kt`). No recognition logic is
reimplemented (kylin-sdk-architecture §4). Java consumers share this module
(Gradle `sourceSets` — one package, two front-end languages).

## Build & test

```sh
export KYLINAUDIO_LIB=<path/to/libkylin_audio>
./gradlew build
./gradlew test
```

The published binary is pulled into `vendor/` via KylinArtifacts (§8).

## Status

Registered in `scripts/build.py` `LANGS` (Phase 4) as a **skeleton** — build/test
wiring is a no-op `skip` until the Gradle/JNA steps land. Binding source is complete.
