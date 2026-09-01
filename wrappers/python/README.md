# Python wrapper (`kylin_asr`)

A thin ctypes binding over `libkylin_asr` (the C ABI). No recognition logic is
reimplemented — every call delegates to `kylin_vad_*` / `kylin_asr_*`.

```python
from kylin_asr import Vad, Asr

pcm = [...]          # 16-bit PCM @ 16000 Hz
segs = Vad().detect(pcm, 16000)
text, ts, conf = Asr().recognize_stream(pcm, 16000)
```

Requires the compiled cdylib staged at `dist/packages/lib` (run `cargo build
--release` or `scripts/package.sh`). E2E tests: `tests/test_e2e.py` (pytest).
