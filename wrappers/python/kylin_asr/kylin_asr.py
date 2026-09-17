"""ctypes binding for libkylin_asr (KylinASR C ABI).

Thin binding only: it registers nothing and reimplements no recognition logic —
every call delegates to the compiled `kylin_asr_*` / `kylin_vad_*` symbols.

Also hosts the high-level, consumer-facing surface:
  * `WhisperASR` — XiangXia-compatible facade (`transcribe(audio: bytes) -> str`)
  * `AsrEngine` + `WhisperCppEngine` / `FasterWhisperEngine` — injectable engine
    implementations (D3: 收口接口而非收口实现; whisper.cpp is the default,
    faster-whisper is an optional CUDA-capable drop-in)
  * `CloudAsrProvider` — opt-in HTTP cloud provider (RecXia `/inference` contract)
"""
import abc
import ctypes
import ctypes.util
import json
import logging
import os
import struct
import sys
import tempfile
import uuid
import urllib.error
import urllib.request
from dataclasses import dataclass, field

_logger = logging.getLogger("kylin_asr")

_LIB_BASENAME = {
    "darwin": "libkylin_asr.dylib",
    "linux": "libkylin_asr.so",
    "win32": "kylin_asr.dll",
}

# Backend kinds (RecXia AsrConfig.preferred chain) / availability status.
BACKEND_SYSTEM = 0
BACKEND_LOCAL = 1
BACKEND_CLOUD = 2
BACKEND_AVAILABLE = 0
BACKEND_UNAVAILABLE = 1

_KYLIN_SEGMENT_TEXT_CAP = 256


def _find_library():
    name = _LIB_BASENAME.get(sys.platform)
    if name is None:
        raise RuntimeError("Unsupported platform: %s" % sys.platform)
    here = os.path.dirname(os.path.abspath(__file__))
    # here == <repo>/wrappers/python/kylin_asr ; repo root is three levels up.
    #
    # `build/` is the ONE artifact root (OutputFolder §0): `scripts/build.py`
    # stages the core into build/<platform>/<config>/{bin,stage/lib,lib} and
    # prints `KYLINASR_LIB=...` for a local direct link (Consumption §3). The
    # env var wins, then the staged tree, and only then a system-wide install.
    # `dist/` was the pre-migration root and is intentionally NOT probed.
    override = os.environ.get("KYLINASR_LIB")
    if override:
        candidates = [override]
    else:
        repo_root = os.path.join(here, "..", "..", "..")
        build_root = os.path.join(repo_root, "build")
        candidates = [os.path.join(build_root, sub, name)
                      for sub in (os.path.join("darwin-arm64", "release"),
                                  os.path.join("darwin-x64", "release"),
                                  os.path.join("linux-x64", "release"),
                                  os.path.join("linux-arm64", "release"),
                                  os.path.join("windows-x64", "release"))]
        # Any other <platform>/<config> pair the developer built locally.
        if os.path.isdir(build_root):
            for entry in sorted(os.listdir(build_root)):
                if entry.startswith("."):
                    continue
                for config in ("release", "debug"):
                    for sub in ("bin", "stage/lib", "lib"):
                        candidates.append(
                            os.path.join(build_root, entry, config, sub, name))
        candidates.append(name)  # system search path
    for c in candidates:
        if c and os.path.exists(c):
            return c
    # System dirs (e.g. /usr/local/lib) are invisible to os.path.exists — ask
    # the dynamic linker (ldconfig cache) before giving up.
    found = ctypes.util.find_library("kylin_asr")
    if found:
        return found
    raise RuntimeError(
        "Could not find %s. Build the SDK first: `cargo build --release` "
        "or run `scripts/package.sh`." % name
    )


_LIB = ctypes.CDLL(_find_library())

_LIB.kylin_vad_create.argtypes = [ctypes.c_char_p, ctypes.c_char_p]
_LIB.kylin_vad_create.restype = ctypes.c_void_p
_LIB.kylin_vad_destroy.argtypes = [ctypes.c_void_p]
_LIB.kylin_vad_destroy.restype = None
_LIB.kylin_vad_detect.argtypes = [
    ctypes.c_void_p, ctypes.POINTER(ctypes.c_int16), ctypes.c_int, ctypes.c_int,
    ctypes.POINTER(ctypes.c_int64), ctypes.POINTER(ctypes.c_int64), ctypes.c_int,
]
_LIB.kylin_vad_detect.restype = ctypes.c_int

_LIB.kylin_asr_create.argtypes = [ctypes.c_char_p, ctypes.c_char_p]
_LIB.kylin_asr_create.restype = ctypes.c_void_p
_LIB.kylin_asr_destroy.argtypes = [ctypes.c_void_p]
_LIB.kylin_asr_destroy.restype = None
_LIB.kylin_asr_recognize.argtypes = [
    ctypes.c_void_p, ctypes.POINTER(ctypes.c_int16), ctypes.c_int, ctypes.c_int,
    ctypes.c_char_p, ctypes.c_int, ctypes.POINTER(ctypes.c_float),
]
_LIB.kylin_asr_recognize.restype = ctypes.c_int
_LIB.kylin_asr_recognize_stream.argtypes = [
    ctypes.c_void_p, ctypes.POINTER(ctypes.c_int16), ctypes.c_int, ctypes.c_int,
    ctypes.c_char_p, ctypes.c_int, ctypes.POINTER(ctypes.c_int64), ctypes.c_int,
    ctypes.POINTER(ctypes.c_float),
]
_LIB.kylin_asr_recognize_stream.restype = ctypes.c_int

_LIB.kylin_asr_probe.argtypes = [ctypes.c_int]
_LIB.kylin_asr_probe.restype = ctypes.c_int


class _C_KylinSegment(ctypes.Structure):
    _fields_ = [
        ("text", ctypes.c_char * _KYLIN_SEGMENT_TEXT_CAP),
        ("start_ms", ctypes.c_int64),
        ("end_ms", ctypes.c_int64),
        ("confidence", ctypes.c_float),
    ]


_LIB.kylin_asr_recognize_v2.argtypes = [
    ctypes.c_void_p, ctypes.POINTER(ctypes.c_int16), ctypes.c_int, ctypes.c_int,
    ctypes.c_char_p, ctypes.c_int, ctypes.POINTER(ctypes.c_int64),
    ctypes.POINTER(_C_KylinSegment), ctypes.c_int,
]
_LIB.kylin_asr_recognize_v2.restype = ctypes.c_int

# Streaming API (P4: true streaming / incremental recognition).
_LIB.kylin_vad_stream_create.argtypes = [ctypes.c_char_p]
_LIB.kylin_vad_stream_create.restype = ctypes.c_void_p
_LIB.kylin_vad_stream_destroy.argtypes = [ctypes.c_void_p]
_LIB.kylin_vad_stream_destroy.restype = None
_LIB.kylin_vad_stream_feed.argtypes = [
    ctypes.c_void_p, ctypes.POINTER(ctypes.c_int16), ctypes.c_int, ctypes.c_int,
    ctypes.POINTER(ctypes.c_int64), ctypes.POINTER(ctypes.c_int64), ctypes.c_int,
]
_LIB.kylin_vad_stream_feed.restype = ctypes.c_int

_LIB.kylin_asr_stream_create.argtypes = [ctypes.c_char_p, ctypes.c_char_p]
_LIB.kylin_asr_stream_create.restype = ctypes.c_void_p
_LIB.kylin_asr_stream_destroy.argtypes = [ctypes.c_void_p]
_LIB.kylin_asr_stream_destroy.restype = None
_LIB.kylin_asr_stream_feed.argtypes = [
    ctypes.c_void_p, ctypes.POINTER(ctypes.c_int16), ctypes.c_int, ctypes.c_int,
    ctypes.c_char_p, ctypes.c_int,
]
_LIB.kylin_asr_stream_feed.restype = ctypes.c_int
_LIB.kylin_asr_stream_partial.argtypes = [ctypes.c_void_p, ctypes.c_char_p, ctypes.c_int]
_LIB.kylin_asr_stream_partial.restype = ctypes.c_int
_LIB.kylin_asr_stream_finalize.argtypes = [
    ctypes.c_void_p, ctypes.c_char_p, ctypes.c_int, ctypes.POINTER(ctypes.c_int64),
    ctypes.POINTER(_C_KylinSegment), ctypes.c_int,
]
_LIB.kylin_asr_stream_finalize.restype = ctypes.c_int


@dataclass
class AsrSegment:
    """One recognized segment (RecXia AsrSegment)."""
    text: str
    start_ms: int
    end_ms: int
    confidence: float


@dataclass
class AsrResult:
    """Full recognition result (RecXia AsrResult)."""
    fullText: str
    language: str
    durationMs: int
    segments: list = field(default_factory=list)


class Vad:
    """Voice Activity Detection — locates speech segments, drops silence."""

    def __init__(self, model_path=None, energy_threshold=None):
        cfg = None
        if energy_threshold is not None:
            cfg = '{"energy_threshold": %s}' % float(energy_threshold)
        self._h = _LIB.kylin_vad_create(
            model_path.encode() if model_path else None,
            cfg.encode() if cfg else None,
        )
        if not self._h:
            raise RuntimeError("kylin_vad_create failed")

    def __del__(self):
        if getattr(self, "_h", None):
            _LIB.kylin_vad_destroy(self._h)
            self._h = None

    def detect(self, pcm, sample_rate):
        n = len(pcm)
        arr = (ctypes.c_int16 * n)(*pcm)
        starts = (ctypes.c_int64 * n)()
        ends = (ctypes.c_int64 * n)()
        cnt = _LIB.kylin_vad_detect(self._h, arr, n, sample_rate, starts, ends, n)
        if cnt < 0:
            raise RuntimeError("kylin_vad_detect error %d" % cnt)
        return [(int(starts[i]), int(ends[i])) for i in range(cnt)]


class Asr:
    """Offline speech recognition — VAD + acoustic model + decode."""

    def __init__(self, model_path=None, config_json=None):
        self._h = _LIB.kylin_asr_create(
            model_path.encode() if model_path else None,
            config_json.encode() if config_json else None,
        )
        if not self._h:
            raise RuntimeError("kylin_asr_create failed")

    def __del__(self):
        if getattr(self, "_h", None):
            _LIB.kylin_asr_destroy(self._h)
            self._h = None

    def recognize(self, pcm, sample_rate):
        n = len(pcm)
        arr = (ctypes.c_int16 * n)(*pcm)
        buf = ctypes.create_string_buffer(4096)
        conf = ctypes.c_float(0.0)
        rc = _LIB.kylin_asr_recognize(self._h, arr, n, sample_rate, buf, 4096, ctypes.byref(conf))
        if rc != 0:
            raise RuntimeError("kylin_asr_recognize error %d" % rc)
        return buf.value.decode("utf-8"), conf.value

    def recognize_stream(self, pcm, sample_rate, max_segments=1024):
        n = len(pcm)
        arr = (ctypes.c_int16 * n)(*pcm)
        buf = ctypes.create_string_buffer(16384)
        ts = (ctypes.c_int64 * max_segments)()
        conf = ctypes.c_float(0.0)
        rc = _LIB.kylin_asr_recognize_stream(
            self._h, arr, n, sample_rate, buf, 16384, ts, max_segments, ctypes.byref(conf)
        )
        if rc != 0:
            raise RuntimeError("kylin_asr_recognize_stream error %d" % rc)
        text = buf.value.decode("utf-8")
        nseg = text.count(" ") + 1 if text else 0
        timestamps = [int(ts[i]) for i in range(min(nseg, max_segments))]
        return text, timestamps, conf.value

    def recognize_v2(self, pcm, sample_rate, max_segments=1024):
        """V2 recognize -> `AsrResult` (RecXia contract: language/durationMs/segments).

        Segments below the engine's `min_confidence` are already filtered
        core-side; `fullText` is re-joined from the returned segments.
        """
        n = len(pcm)
        arr = (ctypes.c_int16 * n)(*pcm)
        lang = ctypes.create_string_buffer(64)
        dur = ctypes.c_int64(0)
        segs = (_C_KylinSegment * max_segments)()
        cnt = _LIB.kylin_asr_recognize_v2(
            self._h, arr, n, sample_rate, lang, 64, ctypes.byref(dur), segs, max_segments
        )
        if cnt < 0:
            raise RuntimeError("kylin_asr_recognize_v2 error %d" % cnt)
        segments = [
            AsrSegment(
                text=segs[i].text.decode("utf-8"),
                start_ms=int(segs[i].start_ms),
                end_ms=int(segs[i].end_ms),
                confidence=float(segs[i].confidence),
            )
            for i in range(cnt)
        ]
        full_text = " ".join(s.text for s in segments)
        return AsrResult(
            fullText=full_text,
            language=lang.value.decode("utf-8"),
            durationMs=int(dur.value),
            segments=segments,
        )


class VadStream:
    """Online VAD (P4): feed PCM chunks, receive speech start/end events.

    Sample offsets are stream-global, starting at 0. An event with
    ``end == -1`` marks a still-open (still-speaking) segment — the value
    is the segment's start offset.
    """

    def __init__(self, energy_threshold=None):
        cfg = None
        if energy_threshold is not None:
            cfg = '{"energy_threshold": %s}' % float(energy_threshold)
        self._h = _LIB.kylin_vad_stream_create(cfg.encode() if cfg else None)
        if not self._h:
            raise RuntimeError("kylin_vad_stream_create failed")

    def __del__(self):
        if getattr(self, "_h", None):
            _LIB.kylin_vad_stream_destroy(self._h)
            self._h = None

    def feed(self, pcm, sample_rate, max_events=1024):
        """Feed a PCM chunk; returns ``[(start_sample, end_sample), ...]``.

        ``end_sample == -1`` marks an open (still-speaking) segment.
        """
        n = len(pcm)
        arr = (ctypes.c_int16 * n)(*pcm)
        starts = (ctypes.c_int64 * max_events)()
        ends = (ctypes.c_int64 * max_events)()
        cnt = _LIB.kylin_vad_stream_feed(self._h, arr, n, sample_rate, starts, ends, max_events)
        if cnt < 0:
            raise RuntimeError("kylin_vad_stream_feed error %d" % cnt)
        return [(int(starts[i]), int(ends[i])) for i in range(cnt)]


class AsrStream:
    """Incremental recognizer (P4: true streaming).

    Feed PCM chunks, read partial transcripts, then ``finalize()`` for the
    final ``AsrResult`` (RecXia contract). Each partial re-runs whisper.cpp on
    everything heard so far (fixed hop, default 480 ms); ``finalize()`` resets
    the stream so it can be reused for the next utterance.

    An empty ``model_path`` selects the deterministic Demo stream (no weights,
    hermetic); a real path loads a whisper.cpp ggml model.
    """

    def __init__(self, model_path=None, config_json=None):
        self._h = _LIB.kylin_asr_stream_create(
            model_path.encode() if model_path else None,
            config_json.encode() if config_json else None,
        )
        if not self._h:
            raise RuntimeError("kylin_asr_stream_create failed")

    def __del__(self):
        if getattr(self, "_h", None):
            _LIB.kylin_asr_stream_destroy(self._h)
            self._h = None

    def feed(self, pcm, sample_rate):
        """Feed a PCM chunk; returns the current partial transcript (str)."""
        n = len(pcm)
        arr = (ctypes.c_int16 * n)(*pcm)
        buf = ctypes.create_string_buffer(16384)
        rc = _LIB.kylin_asr_stream_feed(self._h, arr, n, sample_rate, buf, 16384)
        if rc != 0:
            raise RuntimeError("kylin_asr_stream_feed error %d" % rc)
        return buf.value.decode("utf-8")

    def partial(self):
        """Force a partial refresh; returns the current partial transcript (str)."""
        buf = ctypes.create_string_buffer(16384)
        rc = _LIB.kylin_asr_stream_partial(self._h, buf, 16384)
        if rc != 0:
            raise RuntimeError("kylin_asr_stream_partial error %d" % rc)
        return buf.value.decode("utf-8")

    def finalize(self, max_segments=1024):
        """Finalize the stream -> ``AsrResult``; resets the stream for reuse."""
        lang = ctypes.create_string_buffer(64)
        dur = ctypes.c_int64(0)
        segs = (_C_KylinSegment * max_segments)()
        cnt = _LIB.kylin_asr_stream_finalize(
            self._h, lang, 64, ctypes.byref(dur), segs, max_segments
        )
        if cnt < 0:
            raise RuntimeError("kylin_asr_stream_finalize error %d" % cnt)
        segments = [
            AsrSegment(
                text=segs[i].text.decode("utf-8"),
                start_ms=int(segs[i].start_ms),
                end_ms=int(segs[i].end_ms),
                confidence=float(segs[i].confidence),
            )
            for i in range(cnt)
        ]
        full_text = " ".join(s.text for s in segments)
        return AsrResult(
            fullText=full_text,
            language=lang.value.decode("utf-8"),
            durationMs=int(dur.value),
            segments=segments,
        )


def probe(backend):
    """Query a backend's availability (RecXia availability()).

    Returns `BACKEND_AVAILABLE` / `BACKEND_UNAVAILABLE`. Raises `ValueError`
    for an unknown backend kind.

    NOTE (GC-P1): `BACKEND_SYSTEM` always reports UNAVAILABLE through the C
    core — system recognizers are platform-native code outside the Rust core
    (see core/native/SYSTEM_BACKEND_CONTRACT.md), so the core can never reach
    them. Real system availability is per-platform-native: ask the platform
    backend (Dart `asr/system` channel / native backend classes), not this
    probe. `BACKEND_LOCAL` availability through the core is unaffected.
    """
    rc = _LIB.kylin_asr_probe(backend)
    if rc < 0:
        raise ValueError("unknown backend kind: %d" % backend)
    return rc


def parse_wav_bytes(data):
    """Parse raw WAV bytes -> (sample_rate, list[int16]).

    Supports 16-bit PCM, mono or stereo (stereo is averaged to mono). Any
    sample rate is accepted — the core resamples to 16 kHz internally.
    """
    if data[:4] != b"RIFF" or data[8:12] != b"WAVE":
        raise ValueError("not a WAV file")
    pos = 12
    fmt = None
    pcm = None
    while pos + 8 <= len(data):
        cid = data[pos:pos + 4]
        csz = struct.unpack("<I", data[pos + 4:pos + 8])[0]
        if pos + 8 + csz > len(data):
            raise ValueError("malformed WAV: truncated chunk")
        body = data[pos + 8:pos + 8 + csz]
        if cid == b"fmt ":
            if len(body) < 16:
                raise ValueError("malformed WAV: short fmt chunk")
            fmt = struct.unpack("<HHIIHH", body[:16])
        elif cid == b"data":
            pcm = body
        pos += 8 + csz + (csz & 1)  # chunks are word-aligned
    if fmt is None or pcm is None:
        raise ValueError("malformed WAV")
    audio_format, channels, sample_rate, _ = fmt[0], fmt[1], fmt[2], fmt[3]
    bits = fmt[5]
    if audio_format != 1 or bits != 16:
        raise ValueError(
            "only 16-bit PCM WAV supported (got fmt=%d bits=%d)" % (audio_format, bits)
        )
    vals = struct.unpack("<%dh" % (len(pcm) // 2), pcm)
    if channels == 1:
        out = list(vals)
    elif channels == 2:
        out = [(vals[i] + vals[i + 1]) // 2 for i in range(0, len(vals), 2)]
    else:
        raise ValueError("only mono/stereo WAV supported (channels=%d)" % channels)
    return sample_rate, out


def read_wav_pcm(path):
    """Parse a WAV file -> (sample_rate, list[int16]).

    See `parse_wav_bytes` for the supported format.
    """
    with open(path, "rb") as f:
        return parse_wav_bytes(f.read())


def recognize_wav(wav_path, model_path=None, config_json=None):
    """End-to-end: read a WAV file and recognize it in one call.

    Returns ``(text, confidence)``. With a ``model_path`` the real whisper.cpp
    backend is used; otherwise the deterministic Demo backend runs.
    """
    sr, pcm = read_wav_pcm(wav_path)
    return Asr(model_path=model_path, config_json=config_json).recognize(pcm, sr)


def recognize_wav_v2(wav_path, model_path=None, config_json=None):
    """End-to-end v2: read a WAV file -> `AsrResult` (RecXia contract).

    Returns a ``AsrResult`` with ``fullText``/``language``/``durationMs``/
    ``segments``, mirroring RecXia's ``AsrResult`` field-for-field.
    """
    sr, pcm = read_wav_pcm(wav_path)
    return Asr(model_path=model_path, config_json=config_json).recognize_v2(pcm, sr)


# ----------------------------- High-level facade --------------------------

# Valid ggml model sizes (whisper.cpp) and their file names, matching
# `scripts/fetch_model.sh` (models are NOT committed to git).
_WHISPER_VARIANTS = ("tiny", "base", "small", "medium", "large-v3")
_GGML_VARIANT = {
    "tiny": "ggml-tiny.bin",
    "base": "ggml-base.bin",
    "small": "ggml-small.bin",
    "medium": "ggml-medium.bin",
    "large-v3": "ggml-large-v3.bin",
}


# ----------------------------- Injectable engines (D3) --------------------

class AsrEngine(metaclass=abc.ABCMeta):
    """Engine implementation contract (decision D3).

    The facade accepts any object implementing this interface, so the engine is
    swappable (whisper.cpp default, faster-whisper optional) without touching
    call sites — 收口接口而非收口实现.
    """

    @abc.abstractmethod
    def transcribe(self, audio):
        """Transcribe WAV bytes -> transcript string (XiangXia ASREngine contract)."""
        raise NotImplementedError

    def recognize(self, audio):
        """Transcribe WAV bytes -> `AsrResult` (structured; used by the HTTP server)."""
        return AsrResult(fullText=self.transcribe(audio), language="auto", durationMs=0)

    def close(self):
        """Release any long-lived engine resources. Optional; default no-op."""


class WhisperCppEngine(AsrEngine):
    """Default engine: whisper.cpp via the KylinASR C ABI (ctypes `Asr`).

    ``model_path=None`` selects the deterministic Demo backend (no weights,
    hermetic — used by tests and by a model-less HTTP server). ``language`` /
    ``vad_filter`` mirror the `WhisperASR` facade semantics.
    """

    def __init__(self, model_path=None, language="zh", vad_filter=True, config_json=None):
        self._model_path = model_path
        self._language = language
        self._vad_filter = bool(vad_filter)
        self._config_json = config_json
        self._asr = None

    def _engine(self):
        if self._asr is None:
            cfg = self._config_json
            if cfg is None and self._language and self._language != "auto":
                cfg = '{"language": "%s"}' % self._language
            self._asr = Asr(model_path=self._model_path, config_json=cfg)
        return self._asr

    def recognize(self, audio):
        sample_rate, pcm = parse_wav_bytes(audio)
        if not pcm:
            return AsrResult(fullText="", language=self._language, durationMs=0)
        return self._engine().recognize_v2(pcm, sample_rate)

    def transcribe(self, audio):
        sample_rate, pcm = parse_wav_bytes(audio)
        if not pcm:
            return ""
        asr = self._engine()
        if self._vad_filter:
            return asr.recognize_v2(pcm, sample_rate).fullText
        text, _conf = asr.recognize(pcm, sample_rate)
        return text

    def close(self):
        self._asr = None


class FasterWhisperEngine(AsrEngine):
    """Optional CUDA-capable backend: faster-whisper (decision D3).

    A drop-in for `WhisperCppEngine` on GPU production hosts (XiangXia RTX-class
    machines) — same `AsrEngine` interface, so the facade, the HTTP server, and
    `pipeline.py` call sites never change. Requires ``pip install faster-whisper``
    (GPU: ``faster-whisper[cuda]``) plus numpy; both imports are lazy so the SDK
    stays dependency-free when this engine is unused.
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


class WhisperASR:
    """High-level facade matching XiangXia's `WhisperASR(ASREngine)`.

    ``transcribe(audio: bytes) -> str`` — feed WAV bytes, get the transcript.
    Internally: WAV parse -> (optional VAD) -> whisper.cpp via the C ABI
    (VAD + per-segment recognition + text join all happen in the core).

    Parameter semantics aligned with XiangXia `src/app/core/asr.py`:
      model_size : tiny/base/small/medium/large-v3 (ggml variant)
      language   : "zh" / "en" / "auto" (default "zh")
      vad_filter : True -> core VAD segments the audio before recognition
                   (whisper.cpp gets speech-only slices); False -> recognize
                   the whole clip in one pass.

    Model resolution: an explicit ``model_path`` wins; otherwise the SDK
    convention ``<repo>/models/whisper/ggml-{model_size}.bin`` is used (download
    via ``scripts/fetch_model.sh``). Missing models raise ``FileNotFoundError``
    with a hint.

    Engine injection (D3): pass an `AsrEngine` (e.g. `WhisperCppEngine` or
    `FasterWhisperEngine`) to override the default whisper.cpp engine — the
    facade then delegates to it and skips model-size/path resolution entirely.
    """

    def __init__(
        self,
        model_size="",
        language="zh",
        vad_filter=True,
        model_path=None,
        config_json=None,
        engine=None,
    ):
        self._model_size = model_size or os.environ.get("WHISPER_MODEL", "base")
        if self._model_size not in _WHISPER_VARIANTS:
            _logger.warning(
                "Unknown WHISPER_MODEL '%s', falling back to 'base'. "
                "Valid options: %s",
                self._model_size,
                ", ".join(_WHISPER_VARIANTS),
            )
            self._model_size = "base"
        self._language = language
        self._vad_filter = bool(vad_filter)
        self._model_path = model_path
        self._config_json = config_json
        # D3: injected engine implementation (wins over the defaults below).
        self._engine = engine
        # Lazily-created default engine — the whisper model is loaded ONCE per
        # facade instance (XiangXia `load()`-once semantics), not per transcribe.
        self._asr = None

    @property
    def model_size(self):
        return self._model_size

    @property
    def language(self):
        return self._language

    @property
    def vad_filter(self):
        return self._vad_filter

    def _resolve_model_path(self):
        if self._model_path:
            return self._model_path
        here = os.path.dirname(os.path.abspath(__file__))
        repo = os.path.abspath(os.path.join(here, "..", "..", ".."))
        candidate = os.path.join(repo, "models", "whisper", _GGML_VARIANT[self._model_size])
        if os.path.exists(candidate):
            return candidate
        raise FileNotFoundError(
            "whisper.cpp model not found at %s — run `scripts/fetch_model.sh %s` "
            "or pass model_path=... to WhisperASR" % (candidate, self._model_size)
        )

    def _config(self):
        if self._config_json is not None:
            return self._config_json
        if self._language and self._language != "auto":
            return '{"language": "%s"}' % self._language
        return None

    def _asr_engine(self):
        """Lazily create and reuse the engine (model loaded once).

        An injected `engine` (D3) wins over the default whisper.cpp engine
        built from ``model_size``/``model_path``/``language``.
        """
        if self._engine is not None:
            return self._engine
        if self._asr is None:
            self._asr = WhisperCppEngine(
                model_path=self._resolve_model_path(),
                language=self._language,
                vad_filter=self._vad_filter,
                config_json=self._config(),
            )
        return self._asr

    def transcribe(self, audio):
        """Transcribe WAV bytes -> transcript string (XiangXia contract)."""
        return self._asr_engine().transcribe(audio)

    def recognize(self, audio):
        """Transcribe WAV bytes -> `AsrResult` (structured; used by the HTTP server)."""
        return self._asr_engine().recognize(audio)

    def close(self):
        """Release the underlying engine (model handle).

        Only closes an engine that was actually created (an injected `engine` or a
        lazily-built default) — it never builds a new engine just to release it.
        """
        eng = self._engine or self._asr
        closer = getattr(eng, "close", None)
        if closer:
            closer()
        self._asr = None


# ------------------------------- Cloud provider ---------------------------
# Opt-in HTTP ASR provider (RecXia `/inference` contract, G4). Uses only the
# stdlib so the package stays dependency-free.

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
    """Opt-in HTTP cloud ASR provider (RecXia `/inference` contract).

    **PRIVACY**: this uploads the original audio to a remote server — never
    use it for confidential material. OFF by default: it only activates when
    an ``endpoint`` is configured (RecXia ``AsrConfig.cloudEndpoint``), which
    is opt-in and never part of the privacy-first default chain.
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
        boundary = "----kylinasr" + uuid.uuid4().hex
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
