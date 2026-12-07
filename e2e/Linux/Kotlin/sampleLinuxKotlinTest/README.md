# sampleLinuxKotlinTest

Kotlin E2E sample for the KylinAudio C ABI using JNA. It implements every case in
`sdk-wrapper-e2e-plan.md` §5.2 and emits the JSON-lines contract from
`e2e/contract.json`.

## Build and run (Linux)

```bash
cd e2e/Linux/Kotlin/sampleLinuxKotlinTest
gradle installDist
  build/install/sampleLinuxKotlinTest/bin/sampleLinuxKotlinTest
```

`build/` here is Gradle's own output directory inside the sample; it is ignored
by the repo `.gitignore` (`build` / `**/build`). Nothing is written to a `target/`
directory.

## Native module resolution

Every sample resolves the native module from the app-owned bundle: the staged
`build/<platform>/<config>/{bin,stage/lib,lib}/` tree, or the native file copied
beside the executable or into `lib/`. No module-location environment variable is
required or read. Python and JS-Lite additionally accept an explicit call-site
path with `--library`; a wrong path is exclusive and fails ABI-01 instead of
falling back. A missing or wrong-architecture module fails with an actionable
diagnostic; there is no system-library fallback.

## Output

stdout is JSON-only: one `{"case","status","detail"}` line per case plus a
terminal `{"ok","cases","failed","skipped"}` summary. Diagnostics go to stderr.
`ok:false` exits 1.

## ERR-02 note

The plan lists `recognize_v2` with capacity `0` as the invalid-argument probe. The
shipped core treats capacity `0` as "write no segments" and returns `0`, which is
valid. The sample therefore asserts `-2` with a negative capacity (`-1`) and with
`process(handle, NULL, &result)`; the ABI is not changed.
