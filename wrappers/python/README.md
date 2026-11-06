# Python wrapper (`kylin_audio`)

A **thin ctypes binding** over `libkylin_audio` (the KylinAudio C ABI). No recognition
logic is reimplemented here — every call delegates to `kylin_audio_vad_*` / `kylin_audio_*`.
This keeps the wrapper compliant with the Kylin SDK architecture (§4: wrappers
contain zero computation; all recognition lives in the core).

## Low level

```python
from kylin_audio import Vad, Asr

pcm = [...]          # 16-bit PCM @ 16000 Hz
segs = Vad().detect(pcm, 16000)
text, ts, conf = Asr().recognize_stream(pcm, 16000)
```

## High level — `WhisperASR` (KylinAudio `ASREngine` contract)

```python
from kylin_audio import WhisperASR

asr = WhisperASR(model_size="base", language="zh", vad_filter=True)
text = asr.transcribe(wav_bytes)   # 16 kHz PCM WAV bytes -> transcript str
```

Same `transcribe(audio: bytes) -> str` signature and `model_size` /
`language="zh"` / `vad_filter=True` semantics across every KylinAudio language
wrapper. The model is resolved from `<repo>/models/whisper/ggml-{size}.bin` (run
`scripts/fetch_model.sh`) or passed explicitly via `model_path=...`.

## Optional engines — `kylin_audio.extras` (NOT part of the thin wrapper)

The following engines reimplement recognition / network logic **outside the
core** and therefore break the thin-wrapper contract, so they are quarantined in
`kylin_audio.extras` and are **not** exported from the top-level `kylin_audio` package.
Import them explicitly only when you accept the divergence:

```python
from kylin_audio.extras import FasterWhisperEngine, CloudAsrProvider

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

`kylin_audio` finds `libkylin_audio` in this order (see `_find_library`):

1. `KYLINAUDIO_LIB` env var (explicit lib override),
2. `KYLINAUDIO_DIR` — the published package root (set via
   `export KYLINAUDIO_DIR="$(pwd)/vendor/kylinaudio"` after
   `python3 ../../scripts/pull-kylinaudio.py` from the repo root),
3. `<repo>/vendor/kylinaudio/` — the binary linked there by `kyart install`
   (artifact-cli pull; `DEFAULT_LINK_DIR`); the legacy `wrappers/python/vendor/`
   is also scanned,
4. the local build tree `build/<platform>/<config>/{bin,stage/lib,lib}` (contributor-only),
5. the system linker search path.

## Build & test

Requires the compiled cdylib staged under `build/` (run
`python3 scripts/build.py build --lang rust --version <v> --strict` from the repo root —
`cargo build` on its own writes to `target/`, which is not the artifact root).
Tests: `tests/test_e2e.py` (pytest, needs the
built lib) and `tests/test_facade.py` (facade + extras, needs `KYLIN_AUDIO_MODEL`
pointing at a ggml model for the real-model cases).

