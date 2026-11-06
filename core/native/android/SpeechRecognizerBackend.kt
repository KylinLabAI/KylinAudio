// SpeechRecognizerBackend.kt — system ASR backend on Android (GC-P1).
//
// CONTRACT: see ../SYSTEM_BACKEND_CONTRACT.md — emit KylinSegment with
// text/startSec/endSec/confidence (1.0 when unavailable).
//
// PLATFORM LIMITATION: android.speech.SpeechRecognizer captures audio from the
// MICROPHONE via the system speech service. It has no API to feed an arbitrary
// PCM buffer. recognize() therefore runs a mic-based recognition session and
// uses pcm16_16kMono only as a duration/validity hint (per contract).
// Requires API 23+ (SpeechRecognizer.isAvailable / checkSelfPermission).
package kylin_audio.native

import android.Manifest
import android.content.Context
import android.content.Intent
import android.content.pm.PackageManager
import android.os.Bundle
import android.os.Handler
import android.os.Looper
import android.os.SystemClock
import android.speech.RecognitionListener
import android.speech.RecognizerIntent
import android.speech.SpeechRecognizer
import android.util.Log
import java.util.Locale
import java.util.concurrent.CountDownLatch
import java.util.concurrent.TimeUnit

data class KylinSegment(
    val text: String,
    val startSec: Double,
    val endSec: Double,
    /** 1.0 when the platform exposes no per-segment confidence. */
    val confidence: Double = 1.0,
)

/**
 * Thin adapter over [SpeechRecognizer] (android.speech) satisfying the
 * KylinSegment contract.
 *
 * One recognize() call maps to ONE segment: the recognizer returns a single
 * progressive hypothesis per session and exposes neither timestamps nor
 * per-utterance segmentation, so segment bounds are session-relative wall-clock
 * approximations (start 0.0 -> end = elapsed session seconds).
 *
 * Threading: SpeechRecognizer must be driven from the main thread, while
 * recognize() blocks until onResults/onError. The adapter posts recognizer
 * calls to the main looper and awaits a latch, so recognize() MUST be called
 * off the main thread (enforced with an explicit check).
 */
class SpeechRecognizerBackend(
    context: Context,
    private val language: String = "auto",
) {
    companion object {
        private const val TAG = "KylinAudio"
        private const val SAMPLE_RATE = 16000
        /** Extra wait over the hinted duration for session start + finalization. */
        private const val TIMEOUT_GRACE_MS = 8_000L
        private const val TIMEOUT_MAX_MS = 60_000L
        private const val SILENCE_COMPLETE_MS = 4_000

        /** Kylin short code ("zh"/"en"/"auto") -> BCP-47 recognizer language. */
        private fun bcp47(language: String): String = when (language) {
            "zh" -> "zh-CN"
            "en" -> "en-US"
            "auto", "" -> Locale.getDefault().toLanguageTag()
            else -> language // assume already BCP-47
        }
    }

    private val appContext = context.applicationContext
    private val mainHandler = Handler(Looper.getMainLooper())

    /** KylinAudio availability(): recognizer present on device && RECORD_AUDIO granted. */
    fun isAvailable(): Boolean =
        SpeechRecognizer.isAvailable(appContext) &&
            appContext.checkSelfPermission(Manifest.permission.RECORD_AUDIO) ==
            PackageManager.PERMISSION_GRANTED

    /**
     * Batch recognition. IMPORTANT: mic-based — see the platform limitation in
     * the file header. [pcm16_16kMono] is used ONLY as a validity/duration
     * hint: an empty buffer short-circuits to [], and its implied duration
     * shapes the session timeout and silence cutoff. The actual audio is
     * whatever the microphone captures during the session.
     *
     * Returns [] when the backend is unavailable, the hint is empty, the
     * session errors before producing text, or the timeout elapses.
     */
    fun recognize(pcm16_16kMono: ShortArray): List<KylinSegment> {
        check(Looper.myLooper() != Looper.getMainLooper()) {
            "recognize() blocks on a recognition session; call it off the main thread"
        }
        // Validity hint: an empty buffer cannot carry speech — skip the session.
        if (pcm16_16kMono.isEmpty() || !isAvailable()) return emptyList()

        val durationMs = pcm16_16kMono.size * 1000L / SAMPLE_RATE
        val timeoutMs = (durationMs + TIMEOUT_GRACE_MS).coerceAtMost(TIMEOUT_MAX_MS)

        val done = CountDownLatch(1)
        val startedAtMs = SystemClock.elapsedRealtime()
        val segments = mutableListOf<KylinSegment>()

        val listener = object : RecognitionListener {
            override fun onReadyForSpeech(params: Bundle?) {}
            override fun onBeginningOfSpeech() {}
            override fun onRmsChanged(rmsdB: Float) {}
            override fun onBufferReceived(buffer: ByteArray?) {}
            override fun onEndOfSpeech() {}
            override fun onEvent(eventType: Int, params: Bundle?) {}

            override fun onError(error: Int) {
                Log.w(TAG, "SpeechRecognizer error $error after ${elapsedSec(startedAtMs)}s")
                done.countDown()
            }

            override fun onResults(results: Bundle?) {
                val text = results
                    ?.getStringArrayList(SpeechRecognizer.RESULTS_RECOGNITION)
                    ?.firstOrNull()
                if (!text.isNullOrEmpty()) {
                    segments.add(
                        KylinSegment(
                            text = text,
                            startSec = 0.0,
                            endSec = elapsedSec(startedAtMs),
                            confidence = firstConfidence(results) ?: 1.0,
                        )
                    )
                }
                done.countDown()
            }

            override fun onPartialResults(partialResults: Bundle?) {
                // Partials restate the same utterance progressively; they are
                // superseded by onResults and do not map to extra segments.
            }
        }

        val recognizer = SpeechRecognizer.createSpeechRecognizer(appContext)
        val intent = Intent(RecognizerIntent.ACTION_RECOGNIZE_SPEECH).apply {
            putExtra(RecognizerIntent.EXTRA_LANGUAGE_MODEL, RecognizerIntent.LANGUAGE_MODEL_FREE_FORM)
            putExtra(RecognizerIntent.EXTRA_LANGUAGE, bcp47(language))
            putExtra(RecognizerIntent.EXTRA_MAX_RESULTS, 1)
            putExtra(RecognizerIntent.EXTRA_PARTIAL_RESULTS, true)
            // Duration hint shapes the silence cutoffs (int extras per docs).
            putExtra(RecognizerIntent.EXTRA_SPEECH_INPUT_COMPLETE_SILENCE_LENGTH_MILLIS, SILENCE_COMPLETE_MS)
        }

        mainHandler.post {
            recognizer.setRecognitionListener(listener)
            recognizer.startListening(intent)
        }
        try {
            if (!done.await(timeoutMs, TimeUnit.MILLISECONDS)) {
                Log.w(TAG, "recognition timed out after ${timeoutMs}ms")
            }
        } finally {
            mainHandler.post { recognizer.destroy() }
        }
        return segments
    }

    private fun elapsedSec(startedAtMs: Long): Double =
        (SystemClock.elapsedRealtime() - startedAtMs) / 1000.0

    /** Confidence scores bundle (android.speech), when the service provides it. */
    private fun firstConfidence(results: Bundle): Double? =
        results.getFloatArray(SpeechRecognizer.CONFIDENCE_SCORES)
            ?.firstOrNull()
            ?.toDouble()
            ?.coerceIn(0.0, 1.0)
}
