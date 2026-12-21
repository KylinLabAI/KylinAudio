"""KylinAudio Python wrapper — ctypes binding + high-level facades.

Unified: `Audio(capability, config)` / `AudioStream` / `capabilities()` / `probe()`.
Typed:   `Vad` / `Asr` / `TTS` (thin ctypes over the C-ABI core).
High level: `WhisperASR` (KylinAudio `transcribe(bytes) -> str` contract).

Optional engines that reimplement recognition/network logic OUTSIDE the core
(`FasterWhisperEngine`, `CloudAsrProvider`) live in `kylin_audio.extras` and are
NOT part of the conformant thin wrapper (import them explicitly when needed).
"""

from .kylin_audio import (
    BACKEND_AVAILABLE,
    BACKEND_CLOUD,
    BACKEND_LOCAL,
    BACKEND_SYSTEM,
    BACKEND_UNAVAILABLE,
    ENCODING_PCM_S16LE,
    ENCODING_UTF8,
    ENCODING_WAV,
    Audio,
    AudioResult,
    AudioStream,
    Asr,
    AsrEngine,
    AsrResult,
    AsrSegment,
    AsrStream,
    TTS,
    Vad,
    VadStream,
    WhisperASR,
    WhisperCppEngine,
    asr,
    capabilities,
    configure,
    last_error,
    parse_wav_bytes,
    probe,
    probe_backend,
    read_wav_pcm,
    recognize_wav,
    recognize_wav_v2,
    resample,
    to_wav,
    tts,
    vad,
)

__all__ = [
    # Unified capability surface
    "Audio",
    "AudioStream",
    "AudioResult",
    "TTS",
    "capabilities",
    "configure",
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
__version__ = "0.2.0"
