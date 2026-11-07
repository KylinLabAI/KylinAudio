# sampleLinuxGoTest

Go E2E sample for the KylinAudio C ABI. It implements every case in
`sdk-wrapper-e2e-plan.md` §5.2 and emits the JSON-lines contract from
`e2e/contract.json`.

## Build and run (Linux)

```bash
cd e2e/Linux/Go/sampleLinuxGoTest
CGO_ENABLED=1 \
CGO_CFLAGS="-I$(git rev-parse --show-toplevel)/core/local/include" \
go build -o ../../../../build/e2e/linux/go/sampleLinuxGoTest .
KYLINAUDIO_LIB=../../../../build/linux-x64/release/bin/libkylin_audio.so \
  ../../../../build/e2e/linux/go/sampleLinuxGoTest
```

The binary goes under the repo artifact root `build/`, never into the sample
directory or a `target/` tree. `#cgo CFLAGS` already points at
`${SRCDIR}/../../../../core/local/include`, so the explicit `CGO_CFLAGS` is optional.

## Library resolution

Symbols are resolved at runtime in the architecture §8 order:

1. `KYLINAUDIO_LIB` — file, or a directory containing the platform library.
2. `KYLINAUDIO_DIR` — package root (`<dir>/<lib>`, `<dir>/lib/<lib>`,
   `<dir>/lib/<platform>/<lib>`).
3. `<repo>/build/<platform>/release/{bin,stage/lib,lib}/<lib>`.
4. The platform loader path (bare library name).

The repo root is discovered at runtime by walking up from the sample source
until `core/local/include/kylin_audio.h` is found — no hard-coded absolute path.

## Output

stdout is JSON-only: one `{"case","status","detail"}` line per case plus a
terminal `{"ok","cases","failed","skipped"}` summary. Diagnostics go to stderr.
`ok:false` exits 1.

## ERR-02 note

The plan lists `recognize_v2` with capacity `0` as the invalid-argument probe. The
shipped core treats capacity `0` as "write no segments" and returns `0`, which is
valid. The sample therefore asserts `-2` with a negative capacity (`-1`) and with
`process(handle, NULL, &result)`; the ABI is not changed.
