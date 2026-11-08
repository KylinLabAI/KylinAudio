// Cross-language conformance adapter for the Kotlin/JVM wrapper (JNA).
//
// Contract (test/conformance/README.md):
//   java -cp <jna>:<adapter.jar> AdapterKt <wav_path> <model_path> <pcm_path> <sample_rate>
// prints one AsrResult JSON line and exits 0. The harness owns WAV decoding and
// shape validation; this file only drives com.kylin.asr.Asr.recognizeV2.
import com.kylin.asr.Asr
import java.io.File
import java.nio.ByteBuffer
import java.nio.ByteOrder
import kotlin.system.exitProcess

private fun escape(input: String): String {
    val out = StringBuilder(input.length)
    for (ch in input) {
        when {
            ch == '"' -> out.append("\\\"")
            ch == '\\' -> out.append("\\\\")
            ch == '\n' -> out.append("\\n")
            ch == '\r' -> out.append("\\r")
            ch == '\t' -> out.append("\\t")
            ch.code < 0x20 -> out.append(String.format("\\u%04x", ch.code))
            else -> out.append(ch)
        }
    }
    return out.toString()
}

fun main(args: Array<String>) {
    if (args.size < 4) {
        System.err.println("usage: adapter <wav_path> <model_path> <pcm_path> <sample_rate>")
        exitProcess(2)
    }
    val modelPath = args[1].ifEmpty { null }
    val sampleRate = args[3].toIntOrNull()?.takeIf { it > 0 } ?: 16000

    val raw = File(args[2]).readBytes()
    val buffer = ByteBuffer.wrap(raw).order(ByteOrder.LITTLE_ENDIAN)
    val pcm = ShortArray(raw.size / 2) { buffer.short }

    try {
        Asr(modelPath).use { asr ->
            val result = asr.recognizeV2(pcm, sampleRate)
            val segments = result.segments.joinToString(",") { segment ->
                "{\"text\":\"${escape(segment.text)}\",\"start_ms\":${segment.startMs}," +
                    "\"end_ms\":${segment.endMs},\"confidence\":${segment.confidence}}"
            }
            println(
                "{\"fullText\":\"${escape(result.fullText)}\",\"language\":\"${escape(result.language)}\"," +
                    "\"durationMs\":${result.durationMs},\"segments\":[$segments]}"
            )
        }
    } catch (error: Exception) {
        System.err.println("adapter: ${error.message}")
        exitProcess(1)
    }
}
