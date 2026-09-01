"""ctypes binding for libkylin_asr (KylinASR C ABI).

Thin binding only: it registers nothing and reimplements no recognition logic —
every call delegates to the compiled `kylin_asr_*` / `kylin_vad_*` symbols.
"""
import ctypes
import os
import struct
import sys
from dataclasses import dataclass, field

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
    candidates = [
        os.path.join(here, "..", "..", "..", "dist", "packages", "lib", name),
        os.path.join(here, "..", "..", "..", "target", "release", name),
        os.path.join(here, "..", "..", "..", "target", "debug", name),
        name,  # system search path
    ]
    for c in candidates:
        if c and os.path.exists(c):
            return c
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


def probe(backend):
    """Query a backend's availability (RecXia availability()).

    Returns `BACKEND_AVAILABLE` / `BACKEND_UNAVAILABLE`. Raises `ValueError`
    for an unknown backend kind.
    """
    rc = _LIB.kylin_asr_probe(backend)
    if rc < 0:
        raise ValueError("unknown backend kind: %d" % backend)
    return rc


def read_wav_pcm(path):
    """Parse a PCM WAV file -> (sample_rate, list[int16]).

    Supports 16-bit PCM, mono or stereo (stereo is averaged to mono). Any
    sample rate is accepted — the core resamples to 16 kHz internally.
    """
    with open(path, "rb") as f:
        data = f.read()
    if data[:4] != b"RIFF" or data[8:12] != b"WAVE":
        raise ValueError("not a WAV file: %s" % path)
    pos = 12
    fmt = None
    pcm = None
    while pos + 8 <= len(data):
        cid = data[pos:pos + 4]
        csz = struct.unpack("<I", data[pos + 4:pos + 8])[0]
        body = data[pos + 8:pos + 8 + csz]
        if cid == b"fmt ":
            fmt = struct.unpack("<HHIIHH", body[:16])
        elif cid == b"data":
            pcm = body
        pos += 8 + csz + (csz & 1)  # chunks are word-aligned
    if fmt is None or pcm is None:
        raise ValueError("malformed WAV: %s" % path)
    audio_format, channels, sample_rate, _ = fmt[0], fmt[1], fmt[2], fmt[3]
    bits = fmt[5]
    if audio_format != 1 or bits != 16:
        raise ValueError(
            "only 16-bit PCM WAV supported (got fmt=%d bits=%d): %s"
            % (audio_format, bits, path)
        )
    vals = struct.unpack("<%dh" % (len(pcm) // 2), pcm)
    if channels == 1:
        out = list(vals)
    elif channels == 2:
        out = [(vals[i] + vals[i + 1]) // 2 for i in range(0, len(vals), 2)]
    else:
        raise ValueError("only mono/stereo WAV supported (channels=%d): %s" % (channels, path))
    return sample_rate, out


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
