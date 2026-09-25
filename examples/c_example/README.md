# C example

Demonstrates direct use of the KylinASR C ABI (`kylin_asr.h`) with **no wrapper**.

```bash
# from repo root: build + package the native core through the single build entry
python3 scripts/build.py build --lang rust --version v0.1.0 --strict
python3 scripts/build.py package --lang rust --version v0.1.0 --strict
# then build + run the example
cd examples/c_example
make            # links ../../build/<platform>/release/stage/lib/libkylin_asr
./c_example
```

The library is never built into `target/` — `scripts/build.py` redirects cargo with
`CARGO_TARGET_DIR` into `build/<platform>/<config>/obj/cargo` and stages the deliverable
into `build/<platform>/<config>/stage/lib`. Override `LIBDIR` for another
platform/config (`make LIBDIR=../../build/ios-arm64/release/stage/lib`).

`python3 scripts/build.py test --lang cpp --version v0.1.0 --strict` does build + run this
example in one step.

Relevant symbols: `kylin_asr_create`, `kylin_asr_recognize_stream`,
`kylin_asr_destroy` (see `core/local/include/kylin_asr.h`).
