"""KylinASR Python wrapper — ctypes binding + high-level facades.

Low level: `Vad` / `Asr` / `probe` (thin ctypes over the C-ABI core).
High level: `WhisperASR` (KylinASR `transcribe(bytes) -> str` contract).

Optional engines that reimplement recognition/network logic OUTSIDE the core
(`FasterWhisperEngine`, `CloudAsrProvider`) live in `kylin_asr.extras` and are
NOT part of the conformant thin wrapper (import them explicitly when needed).
"""

from .kylin_asr import (
    BACKEND_AVAILABLE,
    BACKEND_CLOUD,
    BACKEND_LOCAL,
    BACKEND_SYSTEM,
    BACKEND_UNAVAILABLE,
    Asr,
    AsrEngine,
    AsrResult,
    AsrSegment,
    AsrStream,
    Vad,
    VadStream,
    WhisperASR,
    WhisperCppEngine,
    parse_wav_bytes,
    probe,
    read_wav_pcm,
    recognize_wav,
    recognize_wav_v2,
    last_error,
)

__all__ = [
    "Vad",
    "VadStream",
    "Asr",
    "AsrStream",
    "AsrResult",
    "AsrSegment",
    "AsrEngine",
    "WhisperCppEngine",
    "WhisperASR",
    "probe",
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
__version__ = "0.1.0"
