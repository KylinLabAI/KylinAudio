// WinRTBackend.cs — system ASR backend on Windows (P6 scaffold).
//
// CONTRACT: see ../SYSTEM_BACKEND_CONTRACT.md — emit KylinSegment with
// text/startSec/endSec/confidence (1.0 when unavailable).
// SCAFFOLD: real Windows.Media.SpeechRecognition.SpeechRecognizer calls need the
// Windows SDK (and microphone consent) to run; not exercised on this host.
using System.Collections.Generic;

namespace KylinASR.Native
{
    /// Segment shape identical to RecXia AsrSegment (start/end in seconds).
    public readonly struct KylinSegment
    {
        public readonly string Text;
        public readonly double StartSec;
        public readonly double EndSec;
        /// 1.0 when the platform exposes no per-segment confidence.
        public readonly double Confidence = 1.0;

        public KylinSegment(string text, double startSec, double endSec)
        {
            Text = text;
            StartSec = startSec;
            EndSec = endSec;
        }
    }

    /// Thin adapter over Windows.Media.SpeechRecognition.SpeechRecognizer.
    /// Fill the SDK-specific calls to actually recognize. Returns [] until done.
    public sealed class WinRTBackend
    {
        public bool IsAvailable() => false; // TODO(scaffold)

        public List<KylinSegment> Recognize(IReadOnlyList<short> pcm16_16kMono)
        {
            _ = pcm16_16kMono;
            return new List<KylinSegment>();
        }
    }
}