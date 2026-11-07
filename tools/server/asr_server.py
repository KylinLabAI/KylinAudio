#!/usr/bin/env python3
"""asr_server.py — KylinAudio whisper-compatible ASR HTTP server (P5).

A FastAPI server exposing a whisper.cpp/OpenAI-compatible `POST /inference`
endpoint so KylinAudio's `AiService.transcribe()` can point at it with **zero
protocol change** — the response carries exactly the fields AiService reads:
`text`, `language`, `duration` (seconds, float), and
`segments[].{start, end, text}`.

Pipeline:
    KylinAudio AiService → POST /inference (multipart)
        → KylinAudio Python facade (`WhisperASR` + injectable `AsrEngine`, D3)
        → ffmpeg re-encode to 16 kHz mono 16-bit PCM WAV (direct PCM passthrough
          when the upload is already that format and ffmpeg is absent)
        → verbose_json-shaped response

Engine selection (D2 / D3):
    * `KYLINAUDIO_WHISPER_MODEL`  — path to a ggml model. Set → whisper.cpp backend on that
                          model (for CUDA on Linux/Windows build the lib with
                          `python3 scripts/build.py build --lang rust --features cuda`).
                          Unset → deterministic Demo transcripts (hermetic, no weights).
    * `KYLINAUDIO_LANGUAGE` — server-wide default language (default "zh").
    * One engine facade per distinct request language is cached and reused.

Run:
    pip install -r tools/server/requirements.txt
    python tools/server/asr_server.py            # 0.0.0.0:8081

Endpoints:
    GET  /health      → 200 (readiness probe)
    POST /inference   → verbose_json
"""

from __future__ import annotations

import logging
import os
import shutil
import struct
import subprocess
import sys
import tempfile
import threading
from pathlib import Path
from typing import Optional

# Make the KylinAudio Python wrapper importable when run from the repo
# (<repo>/tools/server -> <repo>/wrappers/python; file is tools/server/asr_server.py,
#  so repo root is three levels up via parents[2]).
sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "wrappers" / "python"))

from fastapi import FastAPI, File, Form, UploadFile  # noqa: E402
from fastapi.responses import JSONResponse  # noqa: E402
import uvicorn  # noqa: E402

from kylin_audio import WhisperASR, WhisperCppEngine, parse_wav_bytes  # noqa: E402

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s %(levelname)s %(name)s: %(message)s",
)
logger = logging.getLogger("kylin_audio.server")

# Audio whisper expects: 16 kHz mono 16-bit PCM WAV. Arbitrary uploads are
# re-encoded defensively via ffmpeg (installed in the Docker image).
_FFMPEG = os.environ.get("FFMPEG_BIN", "ffmpeg")

_MODEL_PATH = os.environ.get("KYLINAUDIO_WHISPER_MODEL", "").strip()
_DEFAULT_LANG = os.environ.get("KYLINAUDIO_LANGUAGE", "zh") or "zh"

# One `WhisperASR` facade per request language; inference is serialized (the
# whisper.cpp full pass is not reentrant). Engine construction (a model load) is
# guarded by `_CACHE_LOCK` so concurrent first requests for the same language do
# not each load the model; actual inference is serialized by `_INFER_LOCK`.
_ENGINES: dict[str, WhisperASR] = {}
_CACHE_LOCK = threading.Lock()
_INFER_LOCK = threading.Lock()

# Reject multi-hundred-MB uploads up front (413) to bound memory/disk usage.
_MAX_UPLOAD_BYTES = int(os.environ.get("KYLINAUDIO_MAX_UPLOAD_BYTES", str(64 * 1024 * 1024)))

# Language-hint allowlist (the documented /inference contract). Bounding the
# input also bounds the per-language engine cache — an unvalidated string would
# let any request trigger a full model load (RAM/VRAM exhaustion with large-v3).
_ALLOWED_LANGS = ("zh", "en", "auto")

app = FastAPI(title="KylinAudio inference server", version="0.1.0")


class _UnsupportedFormat(ValueError):
    """Raised when uploaded audio cannot be normalized to 16k mono PCM."""


def _build_engine(language: str) -> WhisperASR:
    """Build a `WhisperASR` facade with a `WhisperCppEngine` (D3 injection).

    `KYLINAUDIO_WHISPER_MODEL` set -> real whisper.cpp model; unset -> deterministic
    Demo engine (hermetic transcripts).
    """
    if _MODEL_PATH and not os.path.exists(_MODEL_PATH):
        raise FileNotFoundError("KYLINAUDIO_WHISPER_MODEL not found: %s" % _MODEL_PATH)
    if _MODEL_PATH:
        engine = WhisperCppEngine(model_path=_MODEL_PATH, language=language, vad_filter=True)
        logger.info("serving with whisper.cpp model %s (lang=%s)", _MODEL_PATH, language)
    else:
        engine = WhisperCppEngine(language=language, vad_filter=True)  # deterministic Demo
        logger.warning(
            "KYLINAUDIO_WHISPER_MODEL is unset — serving deterministic Demo transcripts "
            "(set it to a ggml model path for real recognition)"
        )
    return WhisperASR(engine=engine)


def get_engine(language: Optional[str] = None) -> WhisperASR:
    """Return the cached engine facade for a language, building it on first use.

    Building is guarded by `_CACHE_LOCK` so concurrent first requests for the
    same language load the model exactly once.
    """
    lang = (language or _DEFAULT_LANG).strip() or _DEFAULT_LANG
    with _CACHE_LOCK:
        if lang not in _ENGINES:
            _ENGINES[lang] = _build_engine(lang)
        return _ENGINES[lang]


@app.get("/health")
def health() -> dict:
    """Readiness probe — 200 once the server can serve requests."""
    return {"status": "ok", "model": _MODEL_PATH or "demo"}


@app.post("/inference")
def inference(
    file: Optional[UploadFile] = File(None),
    language: Optional[str] = Form(None),
    response_format: str = Form("verbose_json"),
):
    """Transcribe an uploaded audio file -> whisper `verbose_json`.

    Multipart form fields (mirrors whisper.cpp whisper-server):
      file            — the audio file (any ffmpeg-decodable format)
      language        — "zh" / "en" / "auto" (default `KYLINAUDIO_LANGUAGE`)
      response_format — "verbose_json" (only this shape is returned)
    """
    if file is None:
        return JSONResponse({"error": "Missing 'file' field"}, status_code=400)
    upload = file.file.read(_MAX_UPLOAD_BYTES + 1)
    if not upload:
        return JSONResponse({"error": "Empty 'file' upload"}, status_code=400)
    if len(upload) > _MAX_UPLOAD_BYTES:
        return JSONResponse(
            {"error": "Upload too large (limit %d bytes)" % _MAX_UPLOAD_BYTES},
            status_code=413,
        )

    suffix = Path(file.filename or "audio.wav").suffix.lower() or ".wav"
    lang = (language or "").strip() or _DEFAULT_LANG
    if lang not in _ALLOWED_LANGS:
        return JSONResponse(
            {"error": "Unsupported language '%s' (expected one of: %s)"
                      % (lang, ", ".join(_ALLOWED_LANGS))},
            status_code=400,
        )

    try:
        engine = get_engine(lang)
    except Exception as e:
        logger.error("Engine init failed: %s", e, exc_info=True)
        return JSONResponse({"error": "ASR engine unavailable: %s" % e}, status_code=503)

    with tempfile.TemporaryDirectory(prefix="kylin_audio_") as tmpdir:
        raw_path = Path(tmpdir) / ("input" + suffix)
        raw_path.write_bytes(upload)
        wav_path = Path(tmpdir) / "audio_16k_mono.wav"

        try:
            _normalize(raw_path, wav_path, upload)
        except _UnsupportedFormat as e:
            return JSONResponse({"error": str(e)}, status_code=415)
        except subprocess.CalledProcessError as e:
            logger.error("ffmpeg re-encode failed: %s", e.stderr or e)
            return JSONResponse(
                {"error": "Audio re-encode failed (unsupported format?)"}, status_code=415
            )

        with _INFER_LOCK:
            try:
                result = engine.recognize(wav_path.read_bytes())
            except Exception as e:
                logger.error("Transcription failed: %s", e, exc_info=True)
                return JSONResponse({"error": "Transcription failed: %s" % e}, status_code=500)

    body = _verbose_json(result, lang)
    logger.info(
        "transcribed %d bytes -> %d segments (%.2fs, lang=%s)",
        len(upload), len(body["segments"]), body["duration"], lang,
    )
    return body


def _normalize(raw_path: Path, out_path: Path, upload_bytes: bytes) -> None:
    """Re-encode any audio to 16 kHz mono 16-bit PCM WAV (whisper input).

    Uses ffmpeg when available (matches KylinAudio: `-ar 16000 -ac 1 -acodec
    pcm_s16le`). Without ffmpeg, only an already-16 kHz mono 16-bit PCM WAV is
    accepted (direct passthrough) — keeps the hermetic test path dependency-free.
    Raises `_UnsupportedFormat` / `subprocess.CalledProcessError` on failure.
    """
    ffmpeg = shutil.which(_FFMPEG) if _FFMPEG else None
    if ffmpeg:
        subprocess.run(
            [ffmpeg, "-y", "-i", str(raw_path), "-vn", "-ar", "16000", "-ac", "1",
             "-acodec", "pcm_s16le", str(out_path)],
            capture_output=True, text=True, check=True,
        )
        return
    try:
        sample_rate, _pcm = parse_wav_bytes(upload_bytes)
    except (ValueError, struct.error) as e:
        # struct.error: truncated/odd-size data chunk (still a malformed upload).
        raise _UnsupportedFormat(
            "ffmpeg is required to decode non-WAV uploads (not found on PATH)"
        ) from e
    if sample_rate != 16000:
        raise _UnsupportedFormat(
            "ffmpeg is required to resample to 16 kHz (upload is %d Hz)" % sample_rate
        )
    shutil.copyfile(raw_path, out_path)


def _verbose_json(result, language: str) -> dict:
    """Map a KylinAudio `AsrResult` -> whisper `verbose_json` (KylinAudio contract)."""
    duration = result.durationMs / 1000.0
    return {
        "text": result.fullText,
        "language": result.language or language,
        "duration": round(duration, 3),
        "segments": [
            {"start": round(s.start_ms / 1000.0, 3), "end": round(s.end_ms / 1000.0, 3), "text": s.text}
            for s in result.segments
        ],
    }


def main() -> None:
    host = os.environ.get("KYLINAUDIO_HOST", "0.0.0.0")
    port = int(os.environ.get("KYLINAUDIO_PORT", "8081"))
    logger.info("KylinAudio ASR server listening on %s:%d", host, port)
    uvicorn.run(app, host=host, port=port, log_level="info")


if __name__ == "__main__":
    main()
