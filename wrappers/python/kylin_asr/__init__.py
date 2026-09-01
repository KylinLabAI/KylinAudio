"""KylinASR Python wrapper — thin ctypes binding over the C-ABI core."""

from .kylin_asr import Vad, Asr

__all__ = ["Vad", "Asr"]
__version__ = "0.1.0"
