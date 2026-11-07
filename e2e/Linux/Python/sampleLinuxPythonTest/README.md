# sampleLinuxPythonTest

Python E2E sample for the KylinAudio C ABI through `wrappers/python`. It
implements every case in `sdk-wrapper-e2e-plan.md` §5.2 and emits the JSON-lines
contract from `e2e/contract.json`. ABI and error-path cases also touch the raw
`ctypes` symbols exposed by the wrapper.

## Run (Linux)

```bash
PYTHONPATH=wrappers/python \
KYLINAUDIO_LIB=build/linux-x64/release/bin/libkylin_audio.so \
  python3 e2e/Linux/Python/sampleLinuxPythonTest/sample.py
```

No build step and no generated files.

## Library resolution

`wrappers/python` resolves the core in the architecture §8 order: `KYLINAUDIO_LIB`
→ packaged `vendor/` directory → repo `build/<platform>/release/{bin,stage/lib,lib}`
→ system loader.

## Output

stdout is JSON-only: one `{"case","status","detail"}` line per case plus a
terminal `{"ok","cases","failed","skipped"}` summary. Diagnostics go to stderr.
`ok:false` exits 1.

## ERR-02 note

The plan lists `recognize_v2` with capacity `0` as the invalid-argument probe. The
shipped core treats capacity `0` as "write no segments" and returns `0`, which is
valid. The sample therefore asserts `-2` with a negative capacity (`-1`) and with
`process(handle, NULL, &result)`; the ABI is not changed.
