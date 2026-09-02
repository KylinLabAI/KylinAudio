// SpeechRecognizerBackend.kt — system ASR backend on Android (P6 scaffold).
//
// CONTRACT: see ../SYSTEM_BACKEND_CONTRACT.md — emit KylinSegment with
// text/startSec/endSec/confidence (1.0 when unavailable).
// SCAFFOLD: real SpeechRecognizer (android.speech) calls + RECORD_AUDIO perm +
// RecognizerIntent and partial listeners need the Android SDK + device to run.
// Not exercised on this host.
package kylin_asr.native

data class KylinSegment(
    val text: String,
    val startSec: Double,
    val endSec: Double,
    /** 1.0 when the platform exposes no per-segment confidence. */
    val confidence: Double = 1.0,
)

/**
 * Thin adapter over android.speech.SpeechRecognizer. Fill the SDK-specific
 * calls (createRecognizer, RecognizerIntent, RecognitionListener, cutoff) to
 * actually recognize. Returns [] until implemented.
 */
class SpeechRecognizerBackend(private val language: String = "auto") {

    /** approx. RecXia availability(): recognizer present && RECORD_AUDIO granted. */
    fun isAvailable(): Boolean = false // TODO(scaffold)

    fun recognize(pcm16_16kMono: ShortArray): List<KylinSegment> {
        // TODO(scaffold): feed pcm16_16kMono to SpeechRecognizer's
        // RecognitionListener and map partial/final results -> KylinSegment.
        return emptyList()
    }
}