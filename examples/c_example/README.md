# C example

Demonstrates direct use of the KylinAudio C ABI (`kylin_audio.h`) with **no wrapper**.

```bash
# from repo root: build + package the native core through the single build entry
python3 scripts/build.py build --lang rust --version v0.1.0 --strict
python3 scripts/build.py package --lang rust --version v0.1.0 --strict
# then build + run the example
cd examples/c_example
make            # links build/<platform>/release/stage/lib
./c_example
```

On Windows the stage dir holds `kylin_audio.dll` + `kylin_audio.dll.lib`; build
with MSVC (from a Developer PowerShell) and link the import library, then run
with the DLL next to the executable:

```powershell
cl main.c /I ..\..\core\local\include /link ..\..\build\windows-x64\release\lib\kylin_audio.dll.lib /OUT:main.exe
Copy-Item ..\..\build\windows-x64\release\bin\kylin_audio.dll .
.\main.exe
```

The library is never built into `target/` — `scripts/build.py` redirects cargo with
`CARGO_TARGET_DIR` into `build/<platform>/<config>/obj` and stages the deliverable
into `build/<platform>/<config>/stage/lib`. Override `LIBDIR` for another
platform/config (`make LIBDIR=../../build/ios-arm64/release/stage/lib`).

`python3 scripts/build.py test --lang cpp --version v0.1.0 --strict` does build + run this
example in one step.

Relevant symbols: `kylin_audio_capabilities`, `kylin_audio_create` /
`kylin_audio_process` / `kylin_audio_process_text` (unified), plus the typed
`kylin_audio_asr_*` / `kylin_audio_vad_*` / `kylin_audio_tts_*` calls (see
`core/local/include/kylin_audio.h`).
