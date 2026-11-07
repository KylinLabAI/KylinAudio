# sampleLinuxKotlinTest

Kotlin E2E sample for the KylinAudio C ABI using JNA. It implements every case in
`sdk-wrapper-e2e-plan.md` §5.2 and emits the JSON-lines contract from
`e2e/contract.json`.

## Build and run (Linux)

```bash
cd e2e/Linux/Kotlin/sampleLinuxKotlinTest
gradle installDist
KYLINAUDIO_LIB=../../../../build/linux-x64/release/bin/libkylin_audio.so \
  build/install/sampleLinuxKotlinTest/bin/sampleLinuxKotlinTest
```

`build/` here is Gradle's own output directory inside the sample; it is ignored
by the repo `.gitignore` (`build` / `**/build`). Nothing is written to a `target/`
directory.

## Library resolution

JNA loads `kylin_audio` at runtime:

1. `KYLINAUDIO_LIB` — file, or a directory containing the platform library.
2. The platform loader path (bare library name used otherwise).

`ABI-04` uses `NativeLibrary.getFunction` for all 32 exported symbols.

## Output

stdout is JSON-only: one `{"case","status","detail"}` line per case plus a
terminal `{"ok","cases","failed","skipped"}` summary. Diagnostics go to stderr.
`ok:false` exits 1.

## ERR-02 note

The plan lists `recognize_v2` with capacity `0` as the invalid-argument probe. The
shipped core treats capacity `0` as "write no segments" and returns `0`, which is
valid. The sample therefore asserts `-2` with a negative capacity (`-1`) and with
`process(handle, NULL, &result)`; the ABI is not changed.
