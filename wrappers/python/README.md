# Python wrapper (`kylin_asr`)

A **thin ctypes binding** over `libkylin_asr` (the KylinASR C ABI). No recognition
logic is reimplemented here — every call delegates to `kylin_vad_*` / `kylin_asr_*`.
This keeps the wrapper compliant with the Kylin SDK architecture (§4: wrappers
contain zero computation; all recognition lives in the core).

## Low level

```python
from kylin_asr import Vad, Asr

pcm = [...]          # 16-bit PCM @ 16000 Hz
segs = Vad().detect(pcm, 16000)
text, ts, conf = Asr().recognize_stream(pcm, 16000)
```

## High level — `WhisperASR` (KylinASR `ASREngine` contract)

```python
from kylin_asr import WhisperASR

asr = WhisperASR(model_size="base", language="zh", vad_filter=True)
text = asr.transcribe(wav_bytes)   # 16 kHz PCM WAV bytes -> transcript str
```

Same `transcribe(audio: bytes) -> str` signature and `model_size` /
`language="zh"` / `vad_filter=True` semantics across every KylinASR language
wrapper. The model is resolved from `<repo>/models/whisper/ggml-{size}.bin` (run
`scripts/fetch_model.sh`) or passed explicitly via `model_path=...`.

## Optional engines — `kylin_asr.extras` (NOT part of the thin wrapper)

The following engines reimplement recognition / network logic **outside the
core** and therefore break the thin-wrapper contract, so they are quarantined in
`kylin_asr.extras` and are **not** exported from the top-level `kylin_asr` package.
Import them explicitly only when you accept the divergence:

```python
from kylin_asr.extras import FasterWhisperEngine, CloudAsrProvider

# FasterWhisperEngine: CUDA-capable drop-in (requires `pip install faster-whisper`).
asr = WhisperASR(engine=FasterWhisperEngine(model_size="base"))

# CloudAsrProvider: opt-in HTTP client to a remote /inference endpoint.
provider = CloudAsrProvider(endpoint="http://127.0.0.1:8000", api_key="...")
if provider.is_available():
    text = provider.transcribe(wav_bytes)  # whisper-compatible /inference
```

**Privacy**: `CloudAsrProvider` uploads audio to a remote server — only enable
explicitly. It is never part of the privacy-first default chain.

## Library resolution

`kylin_asr` finds `libkylin_asr` in this order (see `_find_library`):

1. `KYLINASR_LIB` env var (explicit lib override),
2. `KYLINASR_DIR` — the published package root (set via
   `export KYLINASR_DIR="$(pwd)/vendor/kylinasr"` after
   `python3 ../../scripts/pull-kylinasr.py` from the repo root),
3. `<repo>/vendor/kylinasr/` — the binary linked there by `kyart install`
   (artifact-cli pull; `DEFAULT_LINK_DIR`); the legacy `wrappers/python/vendor/`
   is also scanned,
4. the local build tree `build/<platform>/<config>/{bin,stage/lib,lib}` (contributor-only),
5. the system linker search path.

## Build & test

Requires the compiled cdylib staged under `build/` (run
`python3 scripts/build.py build --lang rust --version <v> --strict` from the repo root —
`cargo build` on its own writes to `target/`, which is not the artifact root).
Tests: `tests/test_e2e.py` (pytest, needs the
built lib) and `tests/test_facade.py` (facade + extras, needs `KYLIN_ASR_MODEL`
pointing at a ggml model for the real-model cases).
