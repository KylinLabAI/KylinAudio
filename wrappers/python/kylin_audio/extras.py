"""Optional KylinAudio engines kept OUTSIDE the conformant thin wrapper.

kylin-sdk-architecture.md §4 requires language wrappers to contain ZERO
recognition / network logic — all computation must live in the core
(`libkylin_audio`). The two helpers here intentionally BREAK that rule, which is
why they are quarantined in this module and are NOT exported from the top-level
`kylin_audio` package:

  * `FasterWhisperEngine` — an optional CUDA-capable backend that reimplements
    recognition in Python (via `faster-whisper`) instead of delegating to the
    core. Use it only when you explicitly need GPU acceleration and accept the
    divergence from the cross-language contract.
  * `CloudAsrProvider` — an opt-in HTTP client that sends audio to a remote
    inference endpoint. It is network I/O only; the actual recognition happens
    server-side.

They implement the same `AsrEngine` interface as `WhisperCppEngine`, so they can
be injected into `WhisperASR(engine=...)`. Import them explicitly:

    from kylin_audio.extras import FasterWhisperEngine, CloudAsrProvider
"""
import json
import os
import tempfile
import uuid
import urllib.error
import urllib.request

from .kylin_audio import AsrEngine, AsrResult, AsrSegment, parse_wav_bytes, _WHISPER_VARIANTS


class FasterWhisperEngine(AsrEngine):
    """Optional CUDA-capable backend: faster-whisper.

    A drop-in for `WhisperCppEngine` on GPU production hosts — same `AsrEngine`
    interface, so the facade and the HTTP server call sites never change.
    Requires ``pip install faster-whisper`` (GPU: ``faster-whisper[cuda]``) plus
    numpy; both imports are lazy so the SDK stays dependency-free when this
    engine is unused.

    NOTE: this reimplements recognition in Python and therefore diverges from the
    core's `AsrResult` contract (e.g. per-segment confidence). Prefer the core
    backend for cross-language consistency.
    """

    _VALID_SIZES = _WHISPER_VARIANTS

    def __init__(self, model_size="base", device="auto", compute_type="float16", language="zh"):
        if model_size not in self._VALID_SIZES:
            model_size = "base"
        self._model_size = model_size
        self._device = device
        self._compute_type = compute_type
        self._language = language
        self._model = None

    def _ensure(self):
        if self._model is not None:
            return
        try:
            import numpy  # noqa: F401
            from faster_whisper import WhisperModel
        except ImportError as e:
            raise RuntimeError(
                "FasterWhisperEngine requires `pip install faster-whisper` "
                "(GPU: `pip install faster-whisper[cuda]`); numpy is also required"
            ) from e
        self._model = WhisperModel(
            self._model_size, device=self._device, compute_type=self._compute_type
        )

    def recognize(self, audio):
        sample_rate, pcm = parse_wav_bytes(audio)
        if not pcm:
            return AsrResult(fullText="", language=self._language, durationMs=0)
        self._ensure()
        import numpy
        samples = numpy.asarray(pcm, dtype=numpy.float32) / 32768.0
        segments_iter, info = self._model.transcribe(
            samples, language=(self._language or None), beam_size=5
        )
        segments = [
            AsrSegment(
                text=seg.text,
                start_ms=int(round(seg.start * 1000)),
                end_ms=int(round(seg.end * 1000)),
                confidence=1.0,  # faster-whisper exposes no per-segment score here
            )
            for seg in segments_iter
        ]
        full_text = " ".join(s.text for s in segments)
        language = getattr(info, "language", None) or self._language
        duration_ms = int(round(getattr(info, "duration", 0.0) * 1000))
        return AsrResult(
            fullText=full_text, language=language, durationMs=duration_ms, segments=segments
        )

    def transcribe(self, audio):
        return self.recognize(audio).fullText

    def close(self):
        self._model = None


# ---------------------------------------------------------------------------
# Opt-in HTTP cloud ASR provider. Uses only the stdlib so the package stays
# dependency-free. The actual recognition happens server-side; this is network
# I/O only.
# ---------------------------------------------------------------------------

def _escape_disposition(v):
    """Escape a value for a `Content-Disposition` header field.

    Quotes and CR/LF are neutralized so a caller-supplied filename/field name
    cannot break out of the header (header-injection hardening).
    """
    return (
        str(v)
        .replace("\\", "\\\\")
        .replace('"', '\\"')
        .replace("\r", "%0D")
        .replace("\n", "%0A")
    )


def _build_multipart(fields, files, boundary):
    """Build a `multipart/form-data` body (stdlib-only).

    ``fields`` is ``[(name, value), ...]``; ``files`` is
    ``[(name, filename, data), ...]``. Returns ``(body, content_type)``.
    """
    chunks = []
    for name, value in fields:
        chunks.append(("--%s" % boundary).encode())
        chunks.append(
            ('Content-Disposition: form-data; name="%s"' % _escape_disposition(name)).encode()
        )
        chunks.append(b"")
        chunks.append(str(value).encode("utf-8"))
    for name, filename, data in files:
        chunks.append(("--%s" % boundary).encode())
        chunks.append(
            ('Content-Disposition: form-data; name="%s"; filename="%s"'
             % (_escape_disposition(name), _escape_disposition(filename))).encode()
        )
        chunks.append(b"Content-Type: audio/wav")
        chunks.append(b"")
        chunks.append(data)
    chunks.append(("--%s--" % boundary).encode())
    body = b"\r\n".join(chunks)
    return body, "multipart/form-data; boundary=%s" % boundary


def _result_from_verbose_json(payload):
    """Map a whisper-compatible `verbose_json` payload -> `AsrResult`."""
    text = payload.get("text", "")
    language = payload.get("language", "auto")
    duration = payload.get("duration")
    duration_ms = int(round(duration * 1000)) if isinstance(duration, (int, float)) else 0
    segments = []
    for s in payload.get("segments", []) or []:
        start = s.get("start", 0) or 0
        end = s.get("end", 0) or 0
        segments.append(
            AsrSegment(
                text=s.get("text", ""),
                start_ms=int(round(start * 1000)),
                end_ms=int(round(end * 1000)),
                confidence=float(s.get("confidence", 1.0)),
            )
        )
    return AsrResult(
        fullText=text,
        language=language,
        durationMs=duration_ms,
        segments=segments,
    )


class CloudAsrProvider:
    """Opt-in HTTP cloud ASR provider.

    **PRIVACY**: this uploads the original audio to a remote server — never
    use it for confidential material. OFF by default: it only activates when
    an ``endpoint`` is configured, which is opt-in and never part of the
    privacy-first default chain.
    """

    def __init__(self, endpoint=None, api_key=None, language="auto", timeout=60.0):
        self._endpoint = (endpoint or "").rstrip("/")
        self._api_key = api_key
        self._language = language
        self._timeout = timeout

    @property
    def endpoint(self):
        return self._endpoint

    def is_available(self):
        """`GET {endpoint}/health` -> bool. False when unconfigured."""
        if not self._endpoint:
            return False
        try:
            with urllib.request.urlopen(self._endpoint + "/health", timeout=3.0) as r:
                return r.status == 200
        except Exception:
            return False

    def recognize(self, wav_path):
        """`POST {endpoint}/inference` -> `AsrResult` (whisper verbose_json)."""
        if not self._endpoint:
            raise RuntimeError("CloudAsrProvider: endpoint is not configured")
        with open(wav_path, "rb") as f:
            audio = f.read()
        boundary = "----kylinaudio" + uuid.uuid4().hex
        body, content_type = _build_multipart(
            [("language", self._language), ("response_format", "verbose_json")],
            [("file", os.path.basename(wav_path), audio)],
            boundary,
        )
        req = urllib.request.Request(
            self._endpoint + "/inference", data=body, method="POST"
        )
        req.add_header("Content-Type", content_type)
        if self._api_key:
            req.add_header("Authorization", "Bearer " + self._api_key)
        try:
            with urllib.request.urlopen(req, timeout=self._timeout) as r:
                payload = json.loads(r.read().decode("utf-8"))
        except urllib.error.HTTPError as e:
            raise RuntimeError(
                "Cloud ASR failed: %d %s" % (e.code, e.read().decode("utf-8", "replace"))
            ) from e
        return _result_from_verbose_json(payload)

    def transcribe(self, audio):
        """Transcribe WAV bytes -> transcript string (facade convenience)."""
        fd, tmp = tempfile.mkstemp(suffix=".wav")
        try:
            with os.fdopen(fd, "wb") as f:
                f.write(audio)
            return self.recognize(tmp).fullText
        finally:
            os.unlink(tmp)
