"""KylinASR Python wrapper — ctypes binding + high-level facades.

Low level: `Vad` / `Asr` / `probe` (thin ctypes over the C-ABI core).
High level: `WhisperASR` (XiangXia `transcribe(bytes) -> str` contract) and
`CloudAsrProvider` (opt-in HTTP cloud backend).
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
    CloudAsrProvider,
    FasterWhisperEngine,
    Vad,
    VadStream,
    WhisperASR,
    WhisperCppEngine,
    parse_wav_bytes,
    probe,
    read_wav_pcm,
    recognize_wav,
    recognize_wav_v2,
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
    "FasterWhisperEngine",
    "WhisperASR",
    "CloudAsrProvider",
    "probe",
    "parse_wav_bytes",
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
