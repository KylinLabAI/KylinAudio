// WinRTBackend.cs — system ASR backend on Windows (GC-P1).
//
// CONTRACT: see ../SYSTEM_BACKEND_CONTRACT.md — emit KylinSegment with
// text/startSec/endSec/confidence (1.0 when unavailable).
//
// PLATFORM LIMITATION: Windows.Media.SpeechRecognition listens on the
// MICROPHONE; it has no API to feed an arbitrary PCM buffer. Recognize()
// therefore runs a dictation session and uses pcm16_16kMono only as a
// duration/validity hint (per contract).
// NOT COMPILED LOCALLY: WinRT projections need the Windows SDK / .NET
// (net6.0-windows10.0.17763.0+ TFM); authored against the public docs on a
// macOS host.
using System;
using System.Collections.Generic;
using System.Diagnostics;
using System.Threading.Tasks;
using Windows.Globalization;
using Windows.Media.SpeechRecognition;

namespace KylinAudio.Native
{
    /// Segment shape identical to KylinAudio AsrSegment (start/end in seconds).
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
    public sealed class WinRTBackend
    {
        private const int SampleRate = 16000;
        private const int GraceMs = 2000;

        /// KylinAudio availability(): a system speech language is installed for
        /// speech recognition AND microphone consent is granted (checked via
        /// the AppCapability API where present; packaged apps must also declare
        /// the Microphone capability in their manifest).
        public bool IsAvailable()
        {
            try
            {
                var lang = SpeechRecognizer.SystemSpeechLanguage;
                if (lang == null) return false;
                if (!SpeechRecognizer.TrySetSystemSpeechLanguage(lang)) return false;

                // Microphone consent (Windows 11 AppCapability API; on older
                // builds consent is enforced at RecognizeAsync instead).
                if (Windows.Foundation.Metadata.ApiInformation.IsApiContractPresent(
                        "Windows.Foundation.UniversalApiContract", 12))
                {
                    var mic = Windows.Security.Authorization.AppCapabilityAccess.AppCapability
                        .Create("microphone");
                    if (mic.CheckState() !=
                        Windows.Security.Authorization.AppCapabilityAccess.AppCapabilityAccessState.Allowed)
                    {
                        return false;
                    }
                }
                return true;
            }
            catch
            {
                return false;
            }
        }

        /// Batch recognition. IMPORTANT: mic-based — see the platform limitation
        /// in the file header. <paramref name="pcm16_16kMono"/> is used ONLY as a
        /// validity/duration hint: an empty buffer short-circuits to an empty
        /// list, and its implied duration bounds the dictation session.
        /// One KylinSegment per ResultGenerated event; WinRT exposes only a
        /// coarse confidence enum, so confidence stays at the contract default
        /// 1.0 and bounds are session-relative wall-clock approximations.
        public List<KylinSegment> Recognize(IReadOnlyList<short> pcm16_16kMono)
        {
            int durationMs = pcm16_16kMono.Count * 1000 / SampleRate;
            if (durationMs <= 0) return new List<KylinSegment>();
            return RecognizeFromMicAsync(durationMs).GetAwaiter().GetResult();
        }

        private async Task<List<KylinSegment>> RecognizeFromMicAsync(int durationMs)
        {
            var segments = new List<KylinSegment>();
            var recognizer = new SpeechRecognizer(SpeechRecognizer.SystemSpeechLanguage);
            try
            {
                recognizer.Constraints.Add(
                    new SpeechRecognitionTopicConstraint(SpeechRecognitionScenario.Dictation, "dictation"));
                var compile = await recognizer.CompileConstraintsAsync();
                if (compile.Status != SpeechRecognitionResultStatus.Success)
                {
                    return segments;
                }

                var session = recognizer.ContinuousRecognitionSession;
                session.AutoStopSilenceTimeout = TimeSpan.FromMilliseconds(durationMs + GraceMs);

                var clock = Stopwatch.StartNew();
                double lastEndSec = 0.0;
                session.ResultGenerated += (sender, args) =>
                {
                    double endSec = clock.Elapsed.TotalSeconds;
                    if (!string.IsNullOrEmpty(args.Result.Text))
                    {
                        segments.Add(new KylinSegment(args.Result.Text, lastEndSec, endSec));
                        lastEndSec = endSec;
                    }
                };

                await session.StartAsync();
                await Task.Delay(durationMs + GraceMs);
                await session.StopAsync();
            }
            finally
            {
                recognizer.Dispose();
            }
            return segments;
        }
    }
}
