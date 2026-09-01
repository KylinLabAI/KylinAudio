"""ctypes binding for libkylin_asr (KylinASR C ABI).

Thin binding only: it registers nothing and reimplements no recognition logic —
every call delegates to the compiled `kylin_asr_*` / `kylin_vad_*` symbols.
"""
import ctypes
import os
import sys

_LIB_BASENAME = {
    "darwin": "libkylin_asr.dylib",
    "linux": "libkylin_asr.so",
    "win32": "kylin_asr.dll",
}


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
