# Java wrapper (skeleton — thin binding)

**Contract:** a Java package that delegates to `libkylin_audio` via JNI. It must
**only** call the C ABI (`kylin_audio_vad_*` / `kylin_audio_*`); no recognition logic is
reimplemented here. On Android, compile the JNI bridge with Gradle's
`externalNativeBuild` and link the cdylib into a single `.so`.

Expose `KylinVad` / `KylinAudio` classes mirroring `wrappers/python`. Tracked as a
follow-up to the v0.1.0 initial release.
