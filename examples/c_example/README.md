# C example

Demonstrates direct use of the KylinAudio C ABI (`kylin_audio.h`) with **no wrapper**.

```bash
# from repo root: build + package the native core through the single build entry
python3 scripts/build.py build --lang rust --version v0.1.0 --strict
python3 scripts/build.py package --lang rust --version v0.1.0 --strict
# then build + run the example
cd examples/c_example
make            # links ../../build/<platform>/release/stage/lib/libkylin_audio
./c_example
```

The library is never built into `target/` — `scripts/build.py` redirects cargo with
`CARGO_TARGET_DIR` into `build/<platform>/<config>/obj` and stages the deliverable
into `build/<platform>/<config>/stage/lib`. Override `LIBDIR` for another
platform/config (`make LIBDIR=../../build/ios-arm64/release/stage/lib`).

`python3 scripts/build.py test --lang cpp --version v0.1.0 --strict` does build + run this
example in one step.

Relevant symbols: `kylin_audio_asr_create`, `kylin_audio_asr_recognize_stream`,
`kylin_audio_asr_destroy` (see `core/local/include/kylin_audio.h`).
