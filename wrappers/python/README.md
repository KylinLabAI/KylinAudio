# Python wrapper (`kylin_asr`)

A thin ctypes binding over `libkylin_asr` (the C ABI). No recognition logic is
reimplemented — every call delegates to `kylin_vad_*` / `kylin_asr_*`.

## Low level (existing)

```python
from kylin_asr import Vad, Asr

pcm = [...]          # 16-bit PCM @ 16000 Hz
segs = Vad().detect(pcm, 16000)
text, ts, conf = Asr().recognize_stream(pcm, 16000)
```

## High level — `WhisperASR` (XiangXia `ASREngine` contract)

Drop-in replacement for XiangXia's `WhisperASR`: same `transcribe(audio: bytes)
-> str` signature, same `model_size` / `language="zh"` / `vad_filter=True`
parameter semantics (KylinASR offline default model is `base`).

```python
from kylin_asr import WhisperASR

asr = WhisperASR(model_size="base", language="zh", vad_filter=True)
text = asr.transcribe(wav_bytes)   # 16 kHz PCM WAV bytes -> transcript str
```

The model is resolved from `<repo>/models/whisper/ggml-{size}.bin` (run
`scripts/fetch_model.sh`) or passed explicitly via `model_path=...`.

## Cloud provider (opt-in, G4)

```python
from kylin_asr import CloudAsrProvider

provider = CloudAsrProvider(endpoint="http://127.0.0.1:8000", api_key="...")
if provider.is_available():
    text = provider.transcribe(wav_bytes)  # whisper-compatible /inference
```

**Privacy**: uploads audio to a remote server — only enable explicitly. It is
never part of the privacy-first default chain.

Requires the compiled cdylib staged at `dist/packages/lib` (run `cargo build
--release` or `scripts/package.sh`). Tests: `tests/test_e2e.py` (pytest);
real-model facade tests need `KYLIN_ASR_MODEL` pointing at a ggml model.
