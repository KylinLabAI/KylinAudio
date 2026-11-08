# sampleLinuxDartTest

Dart E2E sample for the KylinAudio C ABI using `dart:ffi`. It implements every
case in `sdk-wrapper-e2e-plan.md` §5.2 and emits the JSON-lines contract from
`e2e/contract.json`. The package has no third-party dependencies.

## Build and run (Linux)

```bash
cd e2e/Linux/Dart/sampleLinuxDartTest
KYLINAUDIO_LIB=../../../../build/linux-x64/release/bin/libkylin_audio.so \
  dart run bin/main.dart
```

Use `linux-arm64` on ARM64 hosts. `dart pub get --offline` is enough to resolve
the package; nothing is downloaded.

## Library resolution

`libkylin_audio.so` is loaded at runtime in the architecture §8 order:

1. `KYLINAUDIO_LIB` — file, or a directory containing the shared object. When
   set, this path is exclusive: a wrong value fails ABI-01 instead of falling
   back to another copy.
2. `KYLINAUDIO_DIR` — package root (`<dir>/<lib>`, `<dir>/lib/<lib>`,
   `<dir>/lib/<platform>/<lib>`).
3. `<repo>/build/<platform>/release/{bin,stage/lib,lib}/<lib>`.

## Output

stdout is JSON-only: one `{"case","status","detail"}` line per case plus a
terminal `{"ok","cases","failed","skipped"}` summary. Diagnostics go to stderr.
`ok:false` exits 1.

## ERR-02 note

The plan lists `recognize_v2` with capacity `0` as the invalid-argument probe. The
shipped core treats capacity `0` as "write no segments" and returns `0`, which is
valid. The sample therefore asserts `-2` with a negative capacity (`-1`) and with
`process(handle, NULL, &result)`; the ABI is not changed.
