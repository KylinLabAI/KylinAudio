"""KylinASR Python wrapper — thin ctypes binding over the C-ABI core."""

from .kylin_asr import Vad, Asr, read_wav_pcm, recognize_wav

__all__ = ["Vad", "Asr", "read_wav_pcm", "recognize_wav"]
__version__ = "0.1.0"
