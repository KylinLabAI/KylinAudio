# C example

Demonstrates direct use of the KylinASR C ABI (`kylin_asr.h`) with **no wrapper**.

```bash
# from repo root, build the cdylib first
cargo build --release
# then build + run the example
cd examples/c_example
make            # links ../../target/release/libkylin_asr
./c_example
```

Relevant symbols: `kylin_asr_create`, `kylin_asr_recognize_stream`,
`kylin_asr_destroy` (see `core/local/include/kylin_asr.h`).
