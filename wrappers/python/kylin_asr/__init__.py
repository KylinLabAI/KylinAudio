"""KylinASR Python wrapper — thin ctypes binding over the C-ABI core."""

from .kylin_asr import (
    BACKEND_AVAILABLE,
    BACKEND_CLOUD,
    BACKEND_LOCAL,
    BACKEND_SYSTEM,
    BACKEND_UNAVAILABLE,
    Asr,
    AsrResult,
    AsrSegment,
    Vad,
    probe,
    read_wav_pcm,
    recognize_wav,
    recognize_wav_v2,
)

__all__ = [
    "Vad",
    "Asr",
    "AsrResult",
    "AsrSegment",
    "probe",
    "read_wav_pcm",
    "recognize_wav",
    "recognize_wav_v2",
    "BACKEND_SYSTEM",
    "BACKEND_LOCAL",
    "BACKEND_CLOUD",
    "BACKEND_AVAILABLE",
    "BACKEND_UNAVAILABLE",
]
__version__ = "0.1.0"
