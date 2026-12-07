"""ctypes binding for libkylin_audio (KylinAudio C ABI).

Thin binding only: it registers nothing and reimplements no recognition logic —
every call delegates to the compiled `kylin_audio_*` / `kylin_audio_vad_*` symbols.

Hosts the high-level, consumer-facing surface:
  * `WhisperASR` — facade (`transcribe(audio: bytes) -> str`)
  * `AsrEngine` + `WhisperCppEngine` — injectable engine implementations; the
    only engine shipped with the thin wrapper delegates to whisper.cpp via the
    C ABI (D3: 收口接口而非收口实现).

Optional engines that reimplement recognition/network logic OUTSIDE the core
(`FasterWhisperEngine`, a CUDA-capable drop-in) and the opt-in `CloudAsrProvider`
HTTP provider live in `kylin_audio.extras` and are NOT part of the conformant
thin wrapper (kylin-sdk-architecture.md §4: wrappers contain zero recognition
logic — all computation must live in the core).
"""
import abc
import ctypes
import json
import logging
import os
import platform
import struct
import sys
from dataclasses import dataclass, field
from types import SimpleNamespace

_logger = logging.getLogger("kylin_audio")

_LIB_BASENAME = {
    "darwin": "libkylin_audio.dylib",
    "linux": "libkylin_audio.so",
    "win32": "kylin_audio.dll",
}


def _store_slug():
    """The store's `<os>-<arch>` slug for THIS host (e.g. `darwin-x64`).

    Must match publish.py / dedup.py: the core slot is materialized under exactly
    this name inside the assembled version directory, so the binding looks there.
    """
    os_name = {"darwin": "darwin", "linux": "linux",
               "win32": "windows"}.get(sys.platform)
    if os_name is None:
        return None
    machine = (platform.machine() or "").lower()
    arch = "arm64" if machine in ("arm64", "aarch64") else "x64"
    return "%s-%s" % (os_name, arch)

# Backend kinds (KylinAudio AsrConfig.preferred chain) / availability status.
BACKEND_SYSTEM = 0
BACKEND_LOCAL = 1
BACKEND_CLOUD = 2
BACKEND_AVAILABLE = 0
BACKEND_UNAVAILABLE = 1

_KYLIN_SEGMENT_TEXT_CAP = 256


_EXPLICIT_LIBRARY_PATH = ""


def configure(*, library_path=""):
    """Select an explicit native module path before the first FFI call.

    This is a call-site argument, not an environment contract. A wrong path is
    authoritative and fails closed; there is no fallback to another bundle.
    """
    global _EXPLICIT_LIBRARY_PATH
    if not library_path:
        _EXPLICIT_LIBRARY_PATH = ""
        return
    resolved = os.path.abspath(library_path)
    if not os.path.isfile(resolved):
        raise RuntimeError("explicit native module path does not exist: %s" % resolved)
    _EXPLICIT_LIBRARY_PATH = resolved


def _find_library():
    name = _LIB_BASENAME.get(sys.platform)
    if name is None:
        raise RuntimeError("Unsupported platform: %s" % sys.platform)
    here = os.path.dirname(os.path.abspath(__file__))
    repo_root = os.path.normpath(os.path.join(here, "..", "..", ".."))
    candidates = []
    if _EXPLICIT_LIBRARY_PATH:
        candidates.append(_EXPLICIT_LIBRARY_PATH)
    # App-owned package slots. No environment variable participates in lookup.
    slug = _store_slug()
    if slug:
        candidates.append(os.path.normpath(
            os.path.join(here, "..", "..", "lib", slug, name)))
    vendor_root = os.path.join(repo_root, "vendor")
    if os.path.isdir(vendor_root):
        for entry in sorted(os.listdir(vendor_root)):
            if entry.startswith("."):
                continue
            entry_dir = os.path.join(vendor_root, entry)
            candidates.extend([
                os.path.join(entry_dir, name),
                os.path.join(entry_dir, "lib", name),
                os.path.join(entry_dir, "bin", name),
            ])
            if slug:
                candidates.append(os.path.join(entry_dir, "lib", slug, name))
    vendor_dir = os.path.normpath(os.path.join(here, "..", "vendor"))
    if os.path.isdir(vendor_dir):
        for entry in sorted(os.listdir(vendor_dir)):
            if not entry.startswith("."):
                candidates.append(os.path.join(vendor_dir, entry, name))
    build_root = os.path.join(repo_root, "build")
    if os.path.isdir(build_root):
        entries = [slug] if slug else []
        entries += [entry for entry in sorted(os.listdir(build_root))
                    if not entry.startswith(".") and entry not in entries]
        for entry in entries:
            for config in ("release", "debug"):
                for sub in ("bin", os.path.join("stage", "lib"), "lib"):
                    candidates.append(
                        os.path.join(build_root, entry, config, sub, name))
    for candidate in candidates:
        if candidate and os.path.isfile(candidate):
            return os.path.abspath(candidate)
    searched = "\n  ".join(candidates)
    raise RuntimeError(
        "Could not find the app-owned native module %s. Stage it with "
        "`python3 scripts/build.py build --lang rust ...` or "
        "`python3 scripts/pull-kylinaudio.py`, or pass an explicit path via "
        "kylin_audio.configure(library_path=...). Searched:\n  %s" % (name, searched)
    )


_SIGNATURES = {}


class _LazyLibrary:
    """Defer CDLL loading until the first FFI call so configure() can be used."""

    def __init__(self):
        self._handle = None

    def __getattr__(self, name):
        if self._handle is None:
            self._handle = ctypes.CDLL(_find_library())
            for func_name, signature in _SIGNATURES.items():
                func = getattr(self._handle, func_name, None)
                if func is not None:
                    for field, value in signature.items():
                        setattr(func, field, value)
        return getattr(self._handle, name)


_LIB = _LazyLibrary()

_SIGNATURES.setdefault("kylin_audio_vad_create", {})["argtypes"] = [ctypes.c_char_p, ctypes.c_char_p]
_SIGNATURES.setdefault("kylin_audio_vad_create", {})["restype"] = ctypes.c_void_p
_SIGNATURES.setdefault("kylin_audio_vad_destroy", {})["argtypes"] = [ctypes.c_void_p]
_SIGNATURES.setdefault("kylin_audio_vad_destroy", {})["restype"] = None
_SIGNATURES.setdefault("kylin_audio_vad_detect", {})["argtypes"] = [
    ctypes.c_void_p, ctypes.POINTER(ctypes.c_int16), ctypes.c_int, ctypes.c_int,
    ctypes.POINTER(ctypes.c_int64), ctypes.POINTER(ctypes.c_int64), ctypes.c_int,
]
_SIGNATURES.setdefault("kylin_audio_vad_detect", {})["restype"] = ctypes.c_int

_SIGNATURES.setdefault("kylin_audio_asr_create", {})["argtypes"] = [ctypes.c_char_p, ctypes.c_char_p]
_SIGNATURES.setdefault("kylin_audio_asr_create", {})["restype"] = ctypes.c_void_p
_SIGNATURES.setdefault("kylin_audio_asr_destroy", {})["argtypes"] = [ctypes.c_void_p]
_SIGNATURES.setdefault("kylin_audio_asr_destroy", {})["restype"] = None
_SIGNATURES.setdefault("kylin_audio_asr_recognize", {})["argtypes"] = [
    ctypes.c_void_p, ctypes.POINTER(ctypes.c_int16), ctypes.c_int, ctypes.c_int,
    ctypes.c_char_p, ctypes.c_int, ctypes.POINTER(ctypes.c_float),
]
_SIGNATURES.setdefault("kylin_audio_asr_recognize", {})["restype"] = ctypes.c_int
_SIGNATURES.setdefault("kylin_audio_asr_recognize_stream", {})["argtypes"] = [
    ctypes.c_void_p, ctypes.POINTER(ctypes.c_int16), ctypes.c_int, ctypes.c_int,
    ctypes.c_char_p, ctypes.c_int, ctypes.POINTER(ctypes.c_int64), ctypes.c_int,
    ctypes.POINTER(ctypes.c_float),
]
_SIGNATURES.setdefault("kylin_audio_asr_recognize_stream", {})["restype"] = ctypes.c_int

_SIGNATURES.setdefault("kylin_audio_asr_probe", {})["argtypes"] = [ctypes.c_int]
_SIGNATURES.setdefault("kylin_audio_asr_probe", {})["restype"] = ctypes.c_int

# Detailed-error interface (kylin-sdk-architecture.md §2.2): read the last core
# error after any function returns an error code.
_SIGNATURES.setdefault("kylin_audio_last_error", {})["argtypes"] = [ctypes.c_char_p, ctypes.c_int]
_SIGNATURES.setdefault("kylin_audio_last_error", {})["restype"] = ctypes.c_int


class _C_KylinSegment(ctypes.Structure):
    _fields_ = [
        ("text", ctypes.c_char * _KYLIN_SEGMENT_TEXT_CAP),
        ("start_ms", ctypes.c_int64),
        ("end_ms", ctypes.c_int64),
        ("confidence", ctypes.c_float),
    ]


_SIGNATURES.setdefault("kylin_audio_asr_recognize_v2", {})["argtypes"] = [
    ctypes.c_void_p, ctypes.POINTER(ctypes.c_int16), ctypes.c_int, ctypes.c_int,
    ctypes.c_char_p, ctypes.c_int, ctypes.POINTER(ctypes.c_int64),
    ctypes.POINTER(_C_KylinSegment), ctypes.c_int,
]
_SIGNATURES.setdefault("kylin_audio_asr_recognize_v2", {})["restype"] = ctypes.c_int

# Streaming API (P4: true streaming / incremental recognition).
_SIGNATURES.setdefault("kylin_audio_vad_stream_create", {})["argtypes"] = [ctypes.c_char_p]
_SIGNATURES.setdefault("kylin_audio_vad_stream_create", {})["restype"] = ctypes.c_void_p
_SIGNATURES.setdefault("kylin_audio_vad_stream_destroy", {})["argtypes"] = [ctypes.c_void_p]
_SIGNATURES.setdefault("kylin_audio_vad_stream_destroy", {})["restype"] = None
_SIGNATURES.setdefault("kylin_audio_vad_stream_feed", {})["argtypes"] = [
    ctypes.c_void_p, ctypes.POINTER(ctypes.c_int16), ctypes.c_int, ctypes.c_int,
    ctypes.POINTER(ctypes.c_int64), ctypes.POINTER(ctypes.c_int64), ctypes.c_int,
]
_SIGNATURES.setdefault("kylin_audio_vad_stream_feed", {})["restype"] = ctypes.c_int

_SIGNATURES.setdefault("kylin_audio_asr_stream_create", {})["argtypes"] = [ctypes.c_char_p, ctypes.c_char_p]
_SIGNATURES.setdefault("kylin_audio_asr_stream_create", {})["restype"] = ctypes.c_void_p
_SIGNATURES.setdefault("kylin_audio_asr_stream_destroy", {})["argtypes"] = [ctypes.c_void_p]
_SIGNATURES.setdefault("kylin_audio_asr_stream_destroy", {})["restype"] = None
_SIGNATURES.setdefault("kylin_audio_asr_stream_feed", {})["argtypes"] = [
    ctypes.c_void_p, ctypes.POINTER(ctypes.c_int16), ctypes.c_int, ctypes.c_int,
    ctypes.c_char_p, ctypes.c_int,
]
_SIGNATURES.setdefault("kylin_audio_asr_stream_feed", {})["restype"] = ctypes.c_int
_SIGNATURES.setdefault("kylin_audio_asr_stream_partial", {})["argtypes"] = [ctypes.c_void_p, ctypes.c_char_p, ctypes.c_int]
_SIGNATURES.setdefault("kylin_audio_asr_stream_partial", {})["restype"] = ctypes.c_int
_SIGNATURES.setdefault("kylin_audio_asr_stream_finalize", {})["argtypes"] = [
    ctypes.c_void_p, ctypes.c_char_p, ctypes.c_int, ctypes.POINTER(ctypes.c_int64),
    ctypes.POINTER(_C_KylinSegment), ctypes.c_int,
]
_SIGNATURES.setdefault("kylin_audio_asr_stream_finalize", {})["restype"] = ctypes.c_int

# --------------------- Unified capability ABI (VAD/ASR/TTS) ------------------
# One handle / buffer / result contract for every capability. Values map 1:1
# to include/kylin_audio.h.

ENCODING_PCM_S16LE = 0
ENCODING_WAV = 1
ENCODING_UTF8 = 2


class _C_AudioBuffer(ctypes.Structure):
    _fields_ = [
        ("data", ctypes.POINTER(ctypes.c_uint8)),
        ("bytes", ctypes.c_size_t),
        ("sample_rate", ctypes.c_uint32),
        ("channels", ctypes.c_uint16),
        ("encoding", ctypes.c_uint32),
    ]


class _C_AudioResult(ctypes.Structure):
    _fields_ = [
        ("data", ctypes.POINTER(ctypes.c_uint8)),
        ("bytes", ctypes.c_size_t),
        ("text", ctypes.c_char_p),
        ("meta_json", ctypes.c_char_p),
        ("sample_rate", ctypes.c_uint32),
        ("channels", ctypes.c_uint16),
        ("encoding", ctypes.c_uint32),
    ]


_SIGNATURES.setdefault("kylin_audio_capabilities", {})["argtypes"] = []
_SIGNATURES.setdefault("kylin_audio_capabilities", {})["restype"] = ctypes.c_char_p
_SIGNATURES.setdefault("kylin_audio_probe", {})["argtypes"] = [ctypes.c_char_p]
_SIGNATURES.setdefault("kylin_audio_probe", {})["restype"] = ctypes.c_int
_SIGNATURES.setdefault("kylin_audio_create", {})["argtypes"] = [ctypes.c_char_p, ctypes.c_char_p]
_SIGNATURES.setdefault("kylin_audio_create", {})["restype"] = ctypes.c_void_p
_SIGNATURES.setdefault("kylin_audio_destroy", {})["argtypes"] = [ctypes.c_void_p]
_SIGNATURES.setdefault("kylin_audio_destroy", {})["restype"] = None
_SIGNATURES.setdefault("kylin_audio_process", {})["argtypes"] = [
    ctypes.c_void_p,
    ctypes.POINTER(_C_AudioBuffer),
    ctypes.POINTER(_C_AudioResult),
]
_SIGNATURES.setdefault("kylin_audio_process", {})["restype"] = ctypes.c_int
_SIGNATURES.setdefault("kylin_audio_process_text", {})["argtypes"] = [
    ctypes.c_void_p,
    ctypes.c_char_p,
    ctypes.POINTER(_C_AudioResult),
]
_SIGNATURES.setdefault("kylin_audio_process_text", {})["restype"] = ctypes.c_int
_SIGNATURES.setdefault("kylin_audio_result_free", {})["argtypes"] = [ctypes.POINTER(_C_AudioResult)]
_SIGNATURES.setdefault("kylin_audio_result_free", {})["restype"] = None
_SIGNATURES.setdefault("kylin_audio_tts_create", {})["argtypes"] = [ctypes.c_char_p]
_SIGNATURES.setdefault("kylin_audio_tts_create", {})["restype"] = ctypes.c_void_p
_SIGNATURES.setdefault("kylin_audio_stream_create", {})["argtypes"] = [ctypes.c_char_p, ctypes.c_char_p]
_SIGNATURES.setdefault("kylin_audio_stream_create", {})["restype"] = ctypes.c_void_p
_SIGNATURES.setdefault("kylin_audio_stream_destroy", {})["argtypes"] = [ctypes.c_void_p]
_SIGNATURES.setdefault("kylin_audio_stream_destroy", {})["restype"] = None
_SIGNATURES.setdefault("kylin_audio_stream_feed", {})["argtypes"] = [
    ctypes.c_void_p,
    ctypes.POINTER(_C_AudioBuffer),
    ctypes.POINTER(_C_AudioResult),
]
_SIGNATURES.setdefault("kylin_audio_stream_feed", {})["restype"] = ctypes.c_int
_SIGNATURES.setdefault("kylin_audio_stream_feed_text", {})["argtypes"] = [
    ctypes.c_void_p,
    ctypes.c_char_p,
    ctypes.POINTER(_C_AudioResult),
]
_SIGNATURES.setdefault("kylin_audio_stream_feed_text", {})["restype"] = ctypes.c_int
_SIGNATURES.setdefault("kylin_audio_stream_finalize", {})["argtypes"] = [
    ctypes.c_void_p,
    ctypes.POINTER(_C_AudioResult),
]
_SIGNATURES.setdefault("kylin_audio_stream_finalize", {})["restype"] = ctypes.c_int


@dataclass
class AsrSegment:
    """One recognized segment (KylinAudio AsrSegment)."""
    text: str
    start_ms: int
    end_ms: int
    confidence: float


@dataclass
class AsrResult:
    """Full recognition result (KylinAudio AsrResult)."""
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
        self._h = _LIB.kylin_audio_vad_create(
            model_path.encode() if model_path else None,
            cfg.encode() if cfg else None,
        )
        if not self._h:
            raise RuntimeError("kylin_audio_vad_create failed")

    def __del__(self):
        if getattr(self, "_h", None):
            _LIB.kylin_audio_vad_destroy(self._h)
            self._h = None

    def detect(self, pcm, sample_rate):
        n = len(pcm)
        arr = (ctypes.c_int16 * n)(*pcm)
        starts = (ctypes.c_int64 * n)()
        ends = (ctypes.c_int64 * n)()
        cnt = _LIB.kylin_audio_vad_detect(self._h, arr, n, sample_rate, starts, ends, n)
        if cnt < 0:
            raise RuntimeError("kylin_audio_vad_detect error %d" % cnt)
        return [(int(starts[i]), int(ends[i])) for i in range(cnt)]


class Asr:
    """Offline speech recognition — VAD + acoustic model + decode."""

    def __init__(self, model_path=None, config_json=None):
        self._h = _LIB.kylin_audio_asr_create(
            model_path.encode() if model_path else None,
            config_json.encode() if config_json else None,
        )
        if not self._h:
            raise RuntimeError("kylin_audio_asr_create failed: %s" % last_error())

    def __del__(self):
        if getattr(self, "_h", None):
            _LIB.kylin_audio_asr_destroy(self._h)
            self._h = None

    def recognize(self, pcm, sample_rate):
        n = len(pcm)
        arr = (ctypes.c_int16 * n)(*pcm)
        buf = ctypes.create_string_buffer(4096)
        conf = ctypes.c_float(0.0)
        rc = _LIB.kylin_audio_asr_recognize(self._h, arr, n, sample_rate, buf, 4096, ctypes.byref(conf))
        if rc != 0:
            raise RuntimeError("kylin_audio_asr_recognize error %d" % rc)
        return buf.value.decode("utf-8"), conf.value

    def recognize_stream(self, pcm, sample_rate, max_segments=1024):
        n = len(pcm)
        arr = (ctypes.c_int16 * n)(*pcm)
        buf = ctypes.create_string_buffer(16384)
        ts = (ctypes.c_int64 * max_segments)()
        conf = ctypes.c_float(0.0)
        rc = _LIB.kylin_audio_asr_recognize_stream(
            self._h, arr, n, sample_rate, buf, 16384, ts, max_segments, ctypes.byref(conf)
        )
        if rc != 0:
            raise RuntimeError("kylin_audio_asr_recognize_stream error %d" % rc)
        text = buf.value.decode("utf-8")
        nseg = text.count(" ") + 1 if text else 0
        timestamps = [int(ts[i]) for i in range(min(nseg, max_segments))]
        return text, timestamps, conf.value

    def recognize_v2(self, pcm, sample_rate, max_segments=1024):
        """V2 recognize -> `AsrResult` (KylinAudio contract: language/durationMs/segments).

        Segments below the engine's `min_confidence` are already filtered
        core-side; `fullText` is re-joined from the returned segments.
        """
        n = len(pcm)
        arr = (ctypes.c_int16 * n)(*pcm)
        lang = ctypes.create_string_buffer(64)
        dur = ctypes.c_int64(0)
        segs = (_C_KylinSegment * max_segments)()
        cnt = _LIB.kylin_audio_asr_recognize_v2(
            self._h, arr, n, sample_rate, lang, 64, ctypes.byref(dur), segs, max_segments
        )
        if cnt < 0:
            raise RuntimeError("kylin_audio_asr_recognize_v2 error %d" % cnt)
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
        self._h = _LIB.kylin_audio_vad_stream_create(cfg.encode() if cfg else None)
        if not self._h:
            raise RuntimeError("kylin_audio_vad_stream_create failed")

    def __del__(self):
        if getattr(self, "_h", None):
            _LIB.kylin_audio_vad_stream_destroy(self._h)
            self._h = None

    def feed(self, pcm, sample_rate, max_events=1024):
        """Feed a PCM chunk; returns ``[(start_sample, end_sample), ...]``.

        ``end_sample == -1`` marks an open (still-speaking) segment.
        """
        n = len(pcm)
        arr = (ctypes.c_int16 * n)(*pcm)
        starts = (ctypes.c_int64 * max_events)()
        ends = (ctypes.c_int64 * max_events)()
        cnt = _LIB.kylin_audio_vad_stream_feed(self._h, arr, n, sample_rate, starts, ends, max_events)
        if cnt < 0:
            raise RuntimeError("kylin_audio_vad_stream_feed error %d" % cnt)
        return [(int(starts[i]), int(ends[i])) for i in range(cnt)]


class AsrStream:
    """Incremental recognizer (P4: true streaming).

    Feed PCM chunks, read partial transcripts, then ``finalize()`` for the
    final ``AsrResult`` (KylinAudio contract). Each partial re-runs whisper.cpp on
    everything heard so far (fixed hop, default 480 ms); ``finalize()`` resets
    the stream so it can be reused for the next utterance.

    An empty ``model_path`` selects the deterministic Demo stream (no weights,
    hermetic); a real path loads a whisper.cpp ggml model.
    """

    def __init__(self, model_path=None, config_json=None):
        self._h = _LIB.kylin_audio_asr_stream_create(
            model_path.encode() if model_path else None,
            config_json.encode() if config_json else None,
        )
        if not self._h:
            raise RuntimeError("kylin_audio_asr_stream_create failed: %s" % last_error())

    def __del__(self):
        if getattr(self, "_h", None):
            _LIB.kylin_audio_asr_stream_destroy(self._h)
            self._h = None

    def feed(self, pcm, sample_rate):
        """Feed a PCM chunk; returns the current partial transcript (str)."""
        n = len(pcm)
        arr = (ctypes.c_int16 * n)(*pcm)
        buf = ctypes.create_string_buffer(16384)
        rc = _LIB.kylin_audio_asr_stream_feed(self._h, arr, n, sample_rate, buf, 16384)
        if rc != 0:
            raise RuntimeError("kylin_audio_asr_stream_feed error %d" % rc)
        return buf.value.decode("utf-8")

    def partial(self):
        """Force a partial refresh; returns the current partial transcript (str)."""
        buf = ctypes.create_string_buffer(16384)
        rc = _LIB.kylin_audio_asr_stream_partial(self._h, buf, 16384)
        if rc != 0:
            raise RuntimeError("kylin_audio_asr_stream_partial error %d" % rc)
        return buf.value.decode("utf-8")

    def finalize(self, max_segments=1024):
        """Finalize the stream -> ``AsrResult``; resets the stream for reuse."""
        lang = ctypes.create_string_buffer(64)
        dur = ctypes.c_int64(0)
        segs = (_C_KylinSegment * max_segments)()
        cnt = _LIB.kylin_audio_asr_stream_finalize(
            self._h, lang, 64, ctypes.byref(dur), segs, max_segments
        )
        if cnt < 0:
            raise RuntimeError("kylin_audio_asr_stream_finalize error %d" % cnt)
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


# --------------------- Unified capability facade (VAD/ASR/TTS) ----------------

@dataclass
class AudioResult:
    """Result of one unified `Audio.process` call."""
    data: bytes
    text: str
    meta: dict
    sample_rate: int
    channels: int
    encoding: int

    @property
    def is_audio(self):
        return bool(self.data) and self.encoding in (ENCODING_PCM_S16LE, ENCODING_WAV)

    def to_wav(self):
        """Return audio output as a WAV container (TTS results already are WAV)."""
        if self.encoding == ENCODING_WAV:
            return self.data
        pcm = struct.unpack("<%dh" % (len(self.data) // 2), self.data)
        return to_wav(list(pcm), self.sample_rate)


def _make_payload(payload):
    if not payload:
        return (ctypes.c_uint8 * 0)(), 0
    arr = (ctypes.c_uint8 * len(payload)).from_buffer_copy(payload)
    return arr, len(payload)


def _consume_result(res):
    try:
        data = bytes(res.data[: res.bytes]) if res.data and res.bytes else b""
        text = res.text.decode("utf-8", "replace") if res.text else ""
        raw_meta = res.meta_json.decode("utf-8", "replace") if res.meta_json else ""
        meta = json.loads(raw_meta) if raw_meta else {}
        return AudioResult(
            data=data,
            text=text,
            meta=meta,
            sample_rate=int(res.sample_rate),
            channels=int(res.channels),
            encoding=int(res.encoding),
        )
    finally:
        _LIB.kylin_audio_result_free(ctypes.byref(res))


class Audio:
    """Unified capability handle:
    ``Audio("vad" | "asr" | "tts" | "resample" | "convert" | "probe" | "level"
    | "trim" | "denoise" | "agc", config)``.

    ``config`` is a dict (serialized to the flat JSON option object the core
    accepts) or a pre-built JSON string. See the C header for per-capability
    keys: ASR ``model_path``/``language``/``n_threads``/``min_confidence``;
    VAD ``energy_threshold``; TTS ``engine``/``voice``/``sample_rate``;
    resample ``target_sample_rate``/``output_encoding``; convert
    ``target_encoding``; probe and level take no options (``{}``); trim
    ``energy_threshold``/``pad_ms``; denoise ``gain_floor_db``/
    ``noise_window_ms``/``output_encoding``; agc ``target_dbfs``/
    ``attack_ms``/``release_ms``/``max_gain_db``/``max_cut_db``/
    ``output_encoding``.
    """

    def __init__(self, capability, config=None):
        self.capability = capability
        cfg = config
        if isinstance(cfg, dict):
            cfg = json.dumps(cfg)
        self._h = _LIB.kylin_audio_create(
            capability.encode("utf-8"),
            cfg.encode("utf-8") if cfg else None,
        )
        if not self._h:
            raise RuntimeError("kylin_audio_create(%s) failed: %s" % (capability, last_error()))

    def __del__(self):
        if getattr(self, "_h", None):
            _LIB.kylin_audio_destroy(self._h)
            self._h = None

    def __enter__(self):
        return self

    def __exit__(self, *_exc):
        if self._h:
            _LIB.kylin_audio_destroy(self._h)
            self._h = None

    def process(self, data, encoding=ENCODING_PCM_S16LE, sample_rate=16000, channels=1):
        """Process one payload.

        ``encoding`` is ``ENCODING_PCM_S16LE`` (raw PCM), ``ENCODING_WAV``
        (RIFF container) or ``ENCODING_UTF8`` (text, required for TTS).
        """
        payload = data.encode("utf-8") if isinstance(data, str) else bytes(data)
        arr, n = _make_payload(payload)
        buf = _C_AudioBuffer(
            ctypes.cast(arr, ctypes.POINTER(ctypes.c_uint8)),
            n,
            sample_rate,
            channels,
            encoding,
        )
        res = _C_AudioResult()
        rc = _LIB.kylin_audio_process(self._h, ctypes.byref(buf), ctypes.byref(res))
        if rc != 0:
            raise RuntimeError("kylin_audio_process error %d: %s" % (rc, last_error()))
        return _consume_result(res)

    def process_text(self, text):
        """Synthesize text (TTS shorthand)."""
        res = _C_AudioResult()
        rc = _LIB.kylin_audio_process_text(
            self._h, text.encode("utf-8"), ctypes.byref(res)
        )
        if rc != 0:
            raise RuntimeError("kylin_audio_process_text error %d: %s" % (rc, last_error()))
        return _consume_result(res)


class TTS(Audio):
    """Text-to-speech facade. ``engine`` is ``auto`` / ``system`` / ``model`` / ``tone``."""

    def __init__(self, engine="auto", voice=None, sample_rate=16000):
        cfg = {"engine": engine, "sample_rate": sample_rate}
        if voice:
            cfg["voice"] = voice
        super().__init__("tts", cfg)
        self.sample_rate = sample_rate

    def synthesize(self, text):
        """Synthesize ``text`` and return WAV bytes."""
        return self.process_text(text).data

    def synthesize_pcm(self, text):
        """Synthesize ``text`` and return ``(sample_rate, list[int16])``."""
        return parse_wav_bytes(self.synthesize(text))


class AudioStream:
    """Unified streaming handle. TTS accepts text; VAD/ASR accept PCM/WAV."""

    def __init__(self, capability, config=None):
        self.capability = capability
        cfg = config
        if isinstance(cfg, dict):
            cfg = json.dumps(cfg)
        self._h = _LIB.kylin_audio_stream_create(
            capability.encode("utf-8"),
            cfg.encode("utf-8") if cfg else None,
        )
        if not self._h:
            raise RuntimeError(
                "kylin_audio_stream_create(%s) failed: %s" % (capability, last_error())
            )

    def __del__(self):
        if getattr(self, "_h", None):
            _LIB.kylin_audio_stream_destroy(self._h)
            self._h = None

    def feed(self, data, encoding=ENCODING_PCM_S16LE, sample_rate=16000, channels=1):
        if isinstance(data, str):
            return self.feed_text(data)
        arr, n = _make_payload(bytes(data))
        buf = _C_AudioBuffer(
            ctypes.cast(arr, ctypes.POINTER(ctypes.c_uint8)),
            n,
            sample_rate,
            channels,
            encoding,
        )
        res = _C_AudioResult()
        rc = _LIB.kylin_audio_stream_feed(self._h, ctypes.byref(buf), ctypes.byref(res))
        if rc != 0:
            raise RuntimeError("kylin_audio_stream_feed error %d: %s" % (rc, last_error()))
        return _consume_result(res)

    def feed_text(self, text):
        res = _C_AudioResult()
        rc = _LIB.kylin_audio_stream_feed_text(
            self._h, text.encode("utf-8"), ctypes.byref(res)
        )
        if rc != 0:
            raise RuntimeError("kylin_audio_stream_feed_text error %d: %s" % (rc, last_error()))
        return _consume_result(res)

    def finalize(self):
        res = _C_AudioResult()
        rc = _LIB.kylin_audio_stream_finalize(self._h, ctypes.byref(res))
        if rc != 0:
            raise RuntimeError("kylin_audio_stream_finalize error %d: %s" % (rc, last_error()))
        return _consume_result(res)


def capabilities():
    """Return the core capability manifest as a dict."""
    raw = _LIB.kylin_audio_capabilities()
    return json.loads(raw.decode("utf-8")) if raw else {}


def probe(target):
    """Probe a capability (``"vad"|"asr"|"tts"`` -> bool) or a backend kind.

    String argument -> unified capability probe; integer argument keeps the
    legacy backend probe (returns ``BACKEND_AVAILABLE``/``BACKEND_UNAVAILABLE``).
    """
    if isinstance(target, str):
        rc = _LIB.kylin_audio_probe(target.encode("utf-8"))
        if rc < 0:
            raise ValueError("unknown capability: %s" % target)
        return rc == 0
    return probe_backend(target)


def probe_backend(backend):
    """Query a backend's availability (KylinAudio availability()).

    Returns `BACKEND_AVAILABLE` / `BACKEND_UNAVAILABLE`. Raises `ValueError`
    for an unknown backend kind.

    NOTE (GC-P1): `BACKEND_SYSTEM` always reports UNAVAILABLE through the C
    core — system recognizers are platform-native code outside the Rust core
    (see core/native/SYSTEM_BACKEND_CONTRACT.md), so the core can never reach
    them. Real system availability is per-platform-native: ask the platform
    backend (Dart `asr/system` channel / native backend classes), not this
    probe. `BACKEND_LOCAL` availability through the core is unaffected.
    """
    rc = _LIB.kylin_audio_asr_probe(backend)
    if rc < 0:
        raise ValueError("unknown backend kind: %d" % backend)
    return rc


def last_error():
    """Return and clear the last core error message ('' if none).

    Call this immediately after any function returns an error code to get the
    human-readable failure reason (e.g. a whisper model path that failed to
    load). The core keeps only the most recent error per thread.
    """
    buf = ctypes.create_string_buffer(4096)
    rc = _LIB.kylin_audio_last_error(buf, 4096)
    if rc < 0:
        return ""
    return buf.value.decode("utf-8", "replace")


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


def to_wav(pcm, sample_rate):
    """Encode mono 16-bit PCM samples as a RIFF/WAVE byte buffer."""
    pcm = list(pcm)
    data = struct.pack("<%dh" % len(pcm), *pcm) if pcm else b""
    header = (
        b"RIFF" + struct.pack("<I", 36 + len(data)) + b"WAVE"
        + b"fmt " + struct.pack("<IHHIIHH", 16, 1, 1, sample_rate, sample_rate * 2, 2, 16)
        + b"data" + struct.pack("<I", len(data))
    )
    return header + data


def resample(pcm, from_rate, to_rate):
    """Linear-interpolation resample of mono 16-bit PCM (pure Python)."""
    pcm = list(pcm)
    if not pcm or from_rate <= 0 or to_rate <= 0 or from_rate == to_rate:
        return pcm
    ratio = from_rate / float(to_rate)
    out_len = int(round(len(pcm) / ratio))
    out = []
    for i in range(out_len):
        src = i * ratio
        idx = min(int(src), len(pcm) - 1)
        frac = src - int(src)
        a = pcm[idx]
        b = pcm[min(idx + 1, len(pcm) - 1)]
        out.append(int(round(a + (b - a) * frac)))
    return out


def recognize_wav(wav_path, model_path=None, config_json=None):
    """End-to-end: read a WAV file and recognize it in one call.

    Returns ``(text, confidence)``. With a ``model_path`` the real whisper.cpp
    backend is used; otherwise the deterministic Demo backend runs.
    """
    sr, pcm = read_wav_pcm(wav_path)
    return Asr(model_path=model_path, config_json=config_json).recognize(pcm, sr)


def recognize_wav_v2(wav_path, model_path=None, config_json=None):
    """End-to-end v2: read a WAV file -> `AsrResult` (KylinAudio contract).

    Returns a ``AsrResult`` with ``fullText``/``language``/``durationMs``/
    ``segments``, mirroring KylinAudio's ``AsrResult`` field-for-field.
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
    swappable (whisper.cpp default, an optional CUDA drop-in) without touching
    call sites — 收口接口而非收口实现.
    """

    @abc.abstractmethod
    def transcribe(self, audio):
        """Transcribe WAV bytes -> transcript string (KylinAudio ASREngine contract)."""
        raise NotImplementedError

    def recognize(self, audio):
        """Transcribe WAV bytes -> `AsrResult` (structured; used by the HTTP server)."""
        return AsrResult(fullText=self.transcribe(audio), language="auto", durationMs=0)

    def close(self):
        """Release any long-lived engine resources. Optional; default no-op."""


class WhisperCppEngine(AsrEngine):
    """Default engine: whisper.cpp via the KylinAudio C ABI (ctypes `Asr`).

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


class WhisperASR:
    """High-level facade matching KylinAudio's `WhisperASR(ASREngine)`.

    ``transcribe(audio: bytes) -> str`` — feed WAV bytes, get the transcript.
    Internally: WAV parse -> (optional VAD) -> whisper.cpp via the C ABI
    (VAD + per-segment recognition + text join all happen in the core).

    Parameter semantics aligned with KylinAudio `src/app/core/asr.py`:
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
    `kylin_audio.extras.FasterWhisperEngine`) to override the default whisper.cpp
    engine — the facade then delegates to it and skips model-size/path resolution
    entirely.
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
        # facade instance (KylinAudio `load()`-once semantics), not per transcribe.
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
        """Transcribe WAV bytes -> transcript string (KylinAudio contract)."""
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


# ----------------------------- Capability namespaces -----------------------

asr = SimpleNamespace(
    Asr=Asr,
    AsrStream=AsrStream,
    AsrResult=AsrResult,
    AsrSegment=AsrSegment,
    Engine=AsrEngine,
    WhisperCppEngine=WhisperCppEngine,
    WhisperASR=WhisperASR,
    recognize_wav=recognize_wav,
    recognize_wav_v2=recognize_wav_v2,
)
vad = SimpleNamespace(Vad=Vad, VadStream=VadStream)
tts = SimpleNamespace(TTS=TTS, Audio=Audio, AudioStream=AudioStream)


__all__ = [
    # Unified capability surface
    "Audio",
    "AudioStream",
    "AudioResult",
    "TTS",
    "capabilities",
    "probe",
    "resample",
    "to_wav",
    "asr",
    "vad",
    "tts",
    "ENCODING_PCM_S16LE",
    "ENCODING_WAV",
    "ENCODING_UTF8",
    # Typed ASR convenience surface
    "Vad",
    "VadStream",
    "Asr",
    "AsrStream",
    "AsrResult",
    "AsrSegment",
    "AsrEngine",
    "WhisperCppEngine",
    "WhisperASR",
    "probe_backend",
    "parse_wav_bytes",
    "read_wav_pcm",
    "recognize_wav",
    "recognize_wav_v2",
    "last_error",
    "BACKEND_SYSTEM",
    "BACKEND_LOCAL",
    "BACKEND_CLOUD",
    "BACKEND_AVAILABLE",
    "BACKEND_UNAVAILABLE",
]
