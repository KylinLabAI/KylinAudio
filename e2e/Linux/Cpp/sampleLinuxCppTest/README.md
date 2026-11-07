# sampleLinuxCppTest

C++ E2E sample for the KylinAudio C ABI. It implements every case in
`sdk-wrapper-e2e-plan.md` §5.2 and emits the JSON-lines contract from
`e2e/contract.json`.

## Build and run (Linux)

```bash
cmake -S e2e/Linux/Cpp/sampleLinuxCppTest -B build/e2e/linux/cpp
cmake --build build/e2e/linux/cpp
KYLINAUDIO_LIB=build/linux-x64/release/bin/libkylin_audio.so \
  build/e2e/linux/cpp/sampleLinuxCppTest
```

The build output goes under the repo artifact root `build/` — never a `target/`
or other stray directory in the source tree.

## Library resolution

The sample links no core binary at build time. It resolves the shared library at
runtime, in the architecture §8 order:

1. `KYLINAUDIO_LIB` — file, or a directory containing the platform library.
2. `KYLINAUDIO_DIR` — package root (`<dir>/<lib>`, `<dir>/lib/<lib>`,
   `<dir>/lib/<platform>/<lib>`).
3. `<repo>/build/<platform>/release/{bin,stage/lib,lib}/<lib>`.
4. The platform loader path (bare library name).

`KYLIN_REPO_ROOT` is computed from the sample's source directory at configure
time; it is not a hard-coded absolute path.

## Output

stdout is JSON-only: one `{"case","status","detail"}` line per case plus a
terminal `{"ok","cases","failed","skipped"}` summary. Diagnostics go to stderr.
`ok:false` exits 1.

## ERR-02 note

The plan lists `recognize_v2` with capacity `0` as the invalid-argument probe. The
shipped core treats capacity `0` as "write no segments" and returns `0`, which is
valid. The sample therefore asserts `-2` with a negative capacity (`-1`) and with
`process(handle, NULL, &result)`; the ABI is not changed.
