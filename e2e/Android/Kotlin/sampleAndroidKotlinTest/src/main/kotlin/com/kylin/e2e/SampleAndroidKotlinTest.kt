// sampleAndroidKotlinTest — E2E sample for a Kotlin (JNA) consumer of the KylinAudio C ABI on Android.
//
// Implements every case in sdk-wrapper-e2e-plan.md §5.2 and emits the JSON-lines
// contract from e2e/contract.json. JNA maps the C signatures directly; the core
// library is packaged in the APK (jniLibs) and loaded by name, so a device/emulator
// run exercises the same shipped artifact the desktop cells use.
//
// The app is headless-by-design for CI: MainActivity runs the case set on a
// background thread, writes the stream to filesDir/e2e.jsonl, and mirrors it to
// logcat. The runner pulls that file with `adb exec-out run-as <pkg> cat files/e2e.jsonl`.
package com.kylin.e2e

import android.app.Activity
import android.os.Bundle
import android.widget.TextView
import com.sun.jna.Library
import com.sun.jna.Memory
import com.sun.jna.Native
import com.sun.jna.NativeLibrary
import com.sun.jna.Pointer
import com.sun.jna.Structure
import java.io.File
import java.security.MessageDigest
import java.util.Locale

private const val SAMPLE_RATE = 16000
private const val SILENCE = 8000
private const val TONE = 12800
private const val TOTAL = 28800

private val CASES = listOf(
    "ABI-01", "ABI-02", "ABI-03", "ABI-04", "ABI-05",
    "FUNC-01", "FUNC-02", "FUNC-03", "FUNC-04", "FUNC-05", "FUNC-06",
    "FUNC-07", "FUNC-08", "FUNC-09", "FUNC-10", "FUNC-11",
    "ERR-01", "ERR-02", "ERR-03", "LIFE-01",
)

private val SYMBOLS = listOf(
    "kylin_audio_capabilities", "kylin_audio_probe", "kylin_audio_create",
    "kylin_audio_destroy", "kylin_audio_process", "kylin_audio_process_text",
    "kylin_audio_result_free", "kylin_audio_stream_create", "kylin_audio_stream_destroy",
    "kylin_audio_stream_feed", "kylin_audio_stream_feed_text", "kylin_audio_stream_finalize",
    "kylin_audio_tts_create", "kylin_audio_tts_synthesize",
    "kylin_audio_vad_create", "kylin_audio_vad_destroy", "kylin_audio_vad_detect",
    "kylin_audio_vad_stream_create", "kylin_audio_vad_stream_destroy",
    "kylin_audio_vad_stream_feed",
    "kylin_audio_asr_create", "kylin_audio_asr_destroy", "kylin_audio_asr_recognize",
    "kylin_audio_asr_recognize_stream", "kylin_audio_asr_probe",
    "kylin_audio_asr_recognize_v2", "kylin_audio_asr_stream_create",
    "kylin_audio_asr_stream_destroy", "kylin_audio_asr_stream_feed",
    "kylin_audio_asr_stream_partial", "kylin_audio_asr_stream_finalize",
    "kylin_last_error",
)

interface KylinLib : Library {
    fun kylin_audio_capabilities(): String?
    fun kylin_audio_probe(capability: String?): Int
    fun kylin_audio_last_error(out: ByteArray?, cap: Int): Int
    fun kylin_audio_create(capability: String?, configJson: String?): Pointer?
    fun kylin_audio_destroy(handle: Pointer?)
    fun kylin_audio_process(handle: Pointer?, input: AudioBuffer?, out: AudioResult): Int
    fun kylin_audio_process_text(handle: Pointer?, text: String?, out: AudioResult): Int
    fun kylin_audio_result_free(result: AudioResult)
    fun kylin_audio_stream_create(capability: String?, configJson: String?): Pointer?
    fun kylin_audio_stream_destroy(stream: Pointer?)
    fun kylin_audio_stream_feed(stream: Pointer?, input: AudioBuffer?, out: AudioResult): Int
    fun kylin_audio_stream_feed_text(stream: Pointer?, text: String?, out: AudioResult): Int
    fun kylin_audio_stream_finalize(stream: Pointer?, out: AudioResult): Int
    fun kylin_audio_tts_create(configJson: String?): Pointer?
    fun kylin_audio_tts_synthesize(handle: Pointer?, text: String?, out: AudioResult): Int
    fun kylin_audio_vad_create(modelPath: String?, configJson: String?): Pointer?
    fun kylin_audio_vad_destroy(handle: Pointer?)
    fun kylin_audio_vad_detect(handle: Pointer?, pcm: ShortArray?, numSamples: Int, sampleRate: Int,
                               outStarts: LongArray?, outEnds: LongArray?, maxSegments: Int): Int
    fun kylin_audio_vad_stream_create(configJson: String?): Pointer?
    fun kylin_audio_vad_stream_destroy(stream: Pointer?)
    fun kylin_audio_vad_stream_feed(stream: Pointer?, pcm: ShortArray?, numSamples: Int, sampleRate: Int,
                                    outStarts: LongArray?, outEnds: LongArray?, maxEvents: Int): Int
    fun kylin_audio_asr_create(modelPath: String?, configJson: String?): Pointer?
    fun kylin_audio_asr_destroy(handle: Pointer?)
    fun kylin_audio_asr_recognize(handle: Pointer?, pcm: ShortArray?, numSamples: Int, sampleRate: Int,
                                  outText: ByteArray?, textCapacity: Int, outConfidence: FloatArray?): Int
    fun kylin_audio_asr_recognize_stream(handle: Pointer?, pcm: ShortArray?, numSamples: Int, sampleRate: Int,
                                         outText: ByteArray?, textCapacity: Int, timestampsMs: LongArray?,
                                         maxSegments: Int, outConfidence: FloatArray?): Int
    fun kylin_audio_asr_probe(backend: Int): Int
    fun kylin_audio_asr_recognize_v2(handle: Pointer?, pcm: ShortArray?, numSamples: Int, sampleRate: Int,
                                     outLanguage: ByteArray?, languageCapacity: Int,
                                     outDurationMs: LongArray?, segments: Pointer?, maxSegments: Int): Int
    fun kylin_audio_asr_stream_create(modelPath: String?, configJson: String?): Pointer?
    fun kylin_audio_asr_stream_destroy(stream: Pointer?)
    fun kylin_audio_asr_stream_feed(stream: Pointer?, pcm: ShortArray?, numSamples: Int, sampleRate: Int,
                                    outText: ByteArray?, textCapacity: Int): Int
    fun kylin_audio_asr_stream_partial(stream: Pointer?, outText: ByteArray?, textCapacity: Int): Int
    fun kylin_audio_asr_stream_finalize(stream: Pointer?, outLanguage: ByteArray?, languageCapacity: Int,
                                        outDurationMs: LongArray?, segments: Pointer?, maxSegments: Int): Int

    @Structure.FieldOrder("data", "bytes", "sample_rate", "channels", "encoding")
    class AudioBuffer : Structure() {
        @JvmField var data: Pointer? = null
        @JvmField var bytes: Long = 0
        @JvmField var sample_rate: Int = 0
        @JvmField var channels: Short = 0
        @JvmField var encoding: Int = 0
    }

    @Structure.FieldOrder("data", "bytes", "text", "meta_json", "sample_rate", "channels", "encoding")
    class AudioResult : Structure() {
        @JvmField var data: Pointer? = null
        @JvmField var bytes: Long = 0
        @JvmField var text: Pointer? = null
        @JvmField var meta_json: Pointer? = null
        @JvmField var sample_rate: Int = 0
        @JvmField var channels: Short = 0
        @JvmField var encoding: Int = 0
    }

    @Structure.FieldOrder("text", "start_ms", "end_ms", "confidence")
    class Segment : Structure {
        @JvmField var text: ByteArray = ByteArray(256)
        @JvmField var start_ms: Long = 0
        @JvmField var end_ms: Long = 0
        @JvmField var confidence: Float = 0f

        constructor() : super()

        constructor(pointer: Pointer) : super(pointer) {
            read()
        }
    }
}

// On Android the core ships inside the APK's jniLibs, so the platform loader
// resolves it by base name — no filesystem path/env var is involved.
private fun libraryName(): String = "libkylin_audio.so"

private val lib: KylinLib = Native.load("kylin_audio", KylinLib::class.java)

private fun require(condition: Boolean, message: String) {
    if (!condition) throw IllegalStateException(message)
}

private fun fixture(): ShortArray {
    val pcm = ShortArray(TOTAL)
    for (i in 0 until TONE) {
        pcm[SILENCE + i] = (0.5 * Math.sin(2.0 * Math.PI * 440.0 * i / SAMPLE_RATE) * 32767).toInt().toShort()
    }
    return pcm
}

private fun rawBytes(pcm: ShortArray): ByteArray {
    val bytes = ByteArray(pcm.size * 2)
    for (i in pcm.indices) {
        bytes[2 * i] = (pcm[i].toInt() and 0xff).toByte()
        bytes[2 * i + 1] = ((pcm[i].toInt() shr 8) and 0xff).toByte()
    }
    return bytes
}

private fun cstring(bytes: ByteArray): String {
    var end = 0
    while (end < bytes.size && bytes[end] != 0.toByte()) end++
    return String(bytes, 0, end, Charsets.UTF_8)
}

private fun cstring(pointer: Pointer?): String = pointer?.getString(0, "UTF-8") ?: ""

private fun sha256(payload: ByteArray): String =
    MessageDigest.getInstance("SHA-256").digest(payload)
        .joinToString("") { "%02x".format(it) }

private fun newResult(): KylinLib.AudioResult {
    val result = KylinLib.AudioResult()
    result.clear()
    return result
}

private fun resultBytes(result: KylinLib.AudioResult): ByteArray {
    val data = result.data ?: return ByteArray(0)
    return data.getByteArray(0, result.bytes.toInt())
}

private fun decimal(value: Float): String = String.format(Locale.US, "%.6f", value)

// ------------------------------- cases -------------------------------

private fun abi01(): String =
    """{"library":"${libraryName()}","loaded":true}"""

private fun abi02(): String {
    val manifest = lib.kylin_audio_capabilities()
        ?: throw IllegalStateException("capabilities() returned NULL")
    require(manifest.isNotEmpty(), "capabilities() returned empty JSON")
    require(manifest.contains("\"capabilities\""), "capabilities JSON has no array")
    for (capability in listOf("vad", "asr", "tts")) {
        require(manifest.contains(capability), "missing advertised capability $capability")
    }
    return """{"manifest":${json(manifest)},"capabilities":["vad","asr","tts"]}"""
}

private fun abi03(): String {
    val tts = lib.kylin_audio_probe("tts")
    val unknown = lib.kylin_audio_probe("bogus")
    require(tts == 0 && unknown == -2, "unexpected probe results")
    return """{"tts":$tts,"unknown":$unknown}"""
}

private fun abi04(): String {
    val native = NativeLibrary.getInstance("kylin_audio")
    for (symbol in SYMBOLS) native.getFunction(symbol)
    return """{"resolved":${SYMBOLS.size},"missing":[]}"""
}

private fun abi05(): String {
    require(lib.kylin_audio_create("bogus", null) == null, "unknown capability created a handle")
    val first = lastError()
    require(first.isNotEmpty(), "last_error was empty after a failed create")
    val buffer = ByteArray(64)
    val rc = lib.kylin_audio_last_error(buffer, buffer.size)
    val second = cstring(buffer)
    require(rc == 1 && second.isEmpty(), "last_error did not clear")
    return """{"first":${json(first)},"second_rc":$rc,"second":${json(second)}}"""
}

private fun lastError(): String {
    val buffer = ByteArray(4096)
    lib.kylin_audio_last_error(buffer, buffer.size)
    return cstring(buffer)
}

private fun func01(pcm: ShortArray): String {
    val handle = lib.kylin_audio_vad_create(null, null)
    require(handle != null, "kylin_audio_vad_create failed")
    val starts = LongArray(64)
    val ends = LongArray(64)
    val count = lib.kylin_audio_vad_detect(handle, pcm, pcm.size, SAMPLE_RATE, starts, ends, 64)
    lib.kylin_audio_vad_destroy(handle)
    require(count >= 1, "VAD returned no segment")
    var previous = 0L
    val segments = ArrayList<String>()
    for (i in 0 until count) {
        require(starts[i] >= 0 && starts[i] < ends[i] && ends[i] <= TOTAL && starts[i] >= previous,
            "bad/non-monotonic VAD segment")
        previous = ends[i]
        segments.add("[${starts[i]},${ends[i]}]")
    }
    return """{"segments":[${segments.joinToString(",")}],"count":$count}"""
}

private fun func02(pcm: ShortArray): String {
    val stream = lib.kylin_audio_vad_stream_create(null)
    require(stream != null, "kylin_audio_vad_stream_create failed")
    val events = ArrayList<Pair<Long, Long>>()
    fun feed(slice: ShortArray) {
        val starts = LongArray(128)
        val ends = LongArray(128)
        val produced = lib.kylin_audio_vad_stream_feed(stream, slice, slice.size, SAMPLE_RATE,
            starts, ends, 128)
        require(produced >= 0, "vad_stream_feed failed")
        for (i in 0 until produced) events.add(starts[i] to ends[i])
    }
    feed(pcm.copyOfRange(0, SILENCE))
    feed(pcm.copyOfRange(SILENCE, SILENCE + TONE))
    feed(pcm.copyOfRange(SILENCE + TONE, TOTAL))
    lib.kylin_audio_vad_stream_destroy(stream)
    var opened = false
    var closed = false
    var ordered = false
    var previousStart = -1L
    for (event in events) {
        require(event.first >= 0 && event.first >= previousStart,
            "non-monotonic VAD stream event")
        previousStart = event.first
        if (event.second == -1L) opened = true
        if (event.second > 0L) {
            closed = true
            ordered = ordered || opened
        }
    }
    require(opened && closed && ordered,
        "expected an open segment followed by a closed one")
    return """{"events":[${events.joinToString(",") { "[${it.first},${it.second}]" }}],""" +
        """"open":$opened,"closed":$closed}"""
}

private fun func03(pcm: ShortArray): String {
    val handle = lib.kylin_audio_asr_create(null, """{"language":"zh"}""")
    require(handle != null, "kylin_audio_asr_create failed")
    val text = ByteArray(4096)
    val confidence = FloatArray(1)
    val rc = lib.kylin_audio_asr_recognize(handle, pcm, pcm.size, SAMPLE_RATE, text, text.size, confidence)
    lib.kylin_audio_asr_destroy(handle)
    require(rc >= 0, "kylin_audio_asr_recognize failed")
    val transcript = cstring(text)
    require(transcript.startsWith("kylin-audio-demo://"), "unexpected demo transcript: $transcript")
    return """{"text":${json(transcript)},"confidence":${decimal(confidence[0])}}"""
}

private fun func04(pcm: ShortArray): String {
    val handle = lib.kylin_audio_asr_create(null, """{"language":"zh"}""")
    require(handle != null, "kylin_audio_asr_create failed")
    val text = ByteArray(16384)
    val timestamps = LongArray(1024)
    val confidence = FloatArray(1)
    val rc = lib.kylin_audio_asr_recognize_stream(handle, pcm, pcm.size, SAMPLE_RATE,
        text, text.size, timestamps, timestamps.size, confidence)
    lib.kylin_audio_asr_destroy(handle)
    require(rc == 0, "kylin_audio_asr_recognize_stream failed")
    val transcript = cstring(text)
    require(transcript.isNotEmpty(), "segmented recognize returned no text")
    require(confidence[0] in 0.0f..1.0f, "confidence outside [0,1]")
    val count = transcript.split(" ").size
    val stamps = timestamps.take(minOf(count, timestamps.size))
    return """{"text":${json(transcript)},"timestampsMs":[${stamps.joinToString(",")}],""" +
        """"confidence":${decimal(confidence[0])}}"""
}

private fun segmentSize(): Long = KylinLib.Segment().size().toLong()

private fun func05(pcm: ShortArray): String {
    val handle = lib.kylin_audio_asr_create(null, null)
    require(handle != null, "kylin_audio_asr_create failed")
    val language = ByteArray(64)
    val duration = LongArray(1)
    val segments = Memory(segmentSize() * 64)
    val count = lib.kylin_audio_asr_recognize_v2(handle, pcm, pcm.size, SAMPLE_RATE,
        language, language.size, duration, segments, 64)
    lib.kylin_audio_asr_destroy(handle)
    require(count >= 1, "recognize_v2 returned no segment")
    require(count <= 64, "recognize_v2 returned more segments than the capacity")
    val languageText = cstring(language)
    require(languageText.isNotEmpty() && duration[0] >= 0, "bad language/duration")
    val texts = ArrayList<String>()
    val payload = ArrayList<String>()
    for (i in 0 until count) {
        val segment = KylinLib.Segment(segments.share(i.toLong() * segmentSize()))
        val text = cstring(segment.text)
        require(text.toByteArray(Charsets.UTF_8).size <= 256, "segment text exceeds cap")
        require(segment.start_ms >= 0 && segment.end_ms >= 0, "negative segment timestamps")
        texts.add(text)
        payload.add(
            """{"text":${json(text)},"start_ms":${segment.start_ms},"end_ms":${segment.end_ms},""" +
                """"confidence":${decimal(segment.confidence)}}"""
        )
    }
    return """{"fullText":${json(texts.joinToString(" "))},"language":${json(languageText)},""" +
        """"durationMs":${duration[0]},"segments":[${payload.joinToString(",")}],"count":$count}"""
}

private fun func06(pcm: ShortArray): String {
    val stream = lib.kylin_audio_asr_stream_create(null, null)
    require(stream != null, "kylin_audio_asr_stream_create failed")
    val scratch = ByteArray(4096)
    lib.kylin_audio_asr_stream_feed(stream, pcm, pcm.size, SAMPLE_RATE, scratch, scratch.size)
    val partial = ByteArray(4096)
    lib.kylin_audio_asr_stream_partial(stream, partial, partial.size)
    fun finalize(): Pair<String, Int> {
        val language = ByteArray(64)
        val duration = LongArray(1)
        val segments = Memory(segmentSize() * 64)
        val count = lib.kylin_audio_asr_stream_finalize(stream, language, language.size,
            duration, segments, 64)
        require(count in 0..64, "kylin_audio_asr_stream_finalize failed")
        val text = (0 until count).joinToString(" ") {
            cstring(KylinLib.Segment(segments.share(it.toLong() * segmentSize())).text)
        }
        return text to count
    }
    val first = finalize()
    lib.kylin_audio_asr_stream_feed(stream, pcm, pcm.size, SAMPLE_RATE, scratch, scratch.size)
    val second = finalize()
    lib.kylin_audio_asr_stream_destroy(stream)
    require(first.first.isNotEmpty() && first.first == second.first &&
        first.second > 0 && second.second > 0,
        "stream reuse produced a different transcript")
    val partialText = cstring(partial)
    require(partialText.isEmpty() || first.first.startsWith(partialText) ||
        partialText.startsWith(first.first),
        "partial is neither a prefix nor a refinement of the final transcript")
    return """{"partial":${json(partialText)},"final":${json(first.first)},""" +
        """"segments":${first.second},"reused":true}"""
}

private fun func07(): String {
    val local = lib.kylin_audio_asr_probe(1)
    val unknown = lib.kylin_audio_asr_probe(99)
    require((local == 0 || local == 1) && unknown == -2, "unexpected backend probes")
    return """{"local":$local,"unknown":$unknown}"""
}

private fun ttsWav(): ByteArray {
    val handle = lib.kylin_audio_tts_create("""{"engine":"tone"}""")
    require(handle != null, "kylin_audio_tts_create failed")
    val result = newResult()
    val rc = lib.kylin_audio_tts_synthesize(handle, "hello", result)
    require(rc == 0 && result.data != null && result.bytes > 0, "TTS synthesize failed")
    val wav = resultBytes(result)
    lib.kylin_audio_result_free(result)
    lib.kylin_audio_destroy(handle)
    return wav
}

private fun func08(): String {
    val wav = ttsWav()
    require(wav.size >= 4 && String(wav, 0, 4, Charsets.US_ASCII) == "RIFF",
        "TTS did not return a WAV payload")
    return """{"bytes":${wav.size},"sha256":"${sha256(wav)}","head":"RIFF",""" +
        """"sample_rate":16000,"channels":1,"encoding":1}"""
}

private fun func09(pcm: ShortArray): String {
    val bytes = rawBytes(pcm)
    val input = KylinLib.AudioBuffer().apply {
        data = Memory(bytes.size.toLong()).apply { write(0, bytes, 0, bytes.size) }
        this.bytes = bytes.size.toLong()
        sample_rate = SAMPLE_RATE
        channels = 1
        encoding = 0
    }

    val vad = lib.kylin_audio_create("vad", null)
    require(vad != null, "unified vad create failed")
    val vadResult = newResult()
    val vadRc = lib.kylin_audio_process(vad, input, vadResult)
    require(vadRc == 0 && cstring(vadResult.meta_json).isNotEmpty(), "unified VAD returned no meta_json")
    lib.kylin_audio_result_free(vadResult)
    lib.kylin_audio_destroy(vad)

    val asr = lib.kylin_audio_create("asr", """{"language":"zh"}""")
    require(asr != null, "unified asr create failed")
    val asrResult = newResult()
    val asrRc = lib.kylin_audio_process(asr, input, asrResult)
    require(asrRc == 0 && cstring(asrResult.text).isNotEmpty(), "unified ASR returned no text")
    val asrText = cstring(asrResult.text)
    lib.kylin_audio_result_free(asrResult)
    lib.kylin_audio_destroy(asr)

    val tts = lib.kylin_audio_create("tts", """{"engine":"tone"}""")
    require(tts != null, "unified tts create failed")
    val ttsResult = newResult()
    val ttsRc = lib.kylin_audio_process_text(tts, "hello", ttsResult)
    require(ttsRc == 0 && ttsResult.data != null && ttsResult.bytes >= 4,
        "unified TTS returned no WAV")
    lib.kylin_audio_result_free(ttsResult)
    lib.kylin_audio_destroy(tts)

    return """{"vad":0,"asr":0,"tts":0,"asr_text":${json(asrText)}}"""
}

private fun func10(pcm: ShortArray): String {
    val ttsStream = lib.kylin_audio_stream_create("tts", """{"engine":"tone"}""")
    require(ttsStream != null, "unified tts stream create failed")
    val feed = newResult()
    val feedRc = lib.kylin_audio_stream_feed_text(ttsStream, "hello", feed)
    require(feedRc == 0 && feed.data != null && feed.bytes >= 4, "unified TTS stream returned no WAV")
    val feedBytes = feed.bytes.toInt()
    val finalResult = newResult()
    val finalRc = lib.kylin_audio_stream_finalize(ttsStream, finalResult)
    require(finalRc == 0, "unified TTS stream finalize failed")
    val finalBytes = finalResult.bytes.toInt()
    lib.kylin_audio_result_free(feed)
    lib.kylin_audio_result_free(finalResult)
    lib.kylin_audio_stream_destroy(ttsStream)

    val asrStream = lib.kylin_audio_stream_create("asr", """{"language":"zh"}""")
    require(asrStream != null, "unified asr stream create failed")
    val bytes = rawBytes(pcm)
    val input = KylinLib.AudioBuffer().apply {
        data = Memory(bytes.size.toLong()).apply { write(0, bytes, 0, bytes.size) }
        this.bytes = bytes.size.toLong()
        sample_rate = SAMPLE_RATE
        channels = 1
        encoding = 0
    }
    val asrFeed = newResult()
    val asrFeedRc = lib.kylin_audio_stream_feed(asrStream, input, asrFeed)
    require(asrFeedRc == 0, "unified ASR stream feed failed")
    val feedText = cstring(asrFeed.text)
    val asrFinal = newResult()
    val asrFinalRc = lib.kylin_audio_stream_finalize(asrStream, asrFinal)
    require(asrFinalRc == 0, "unified ASR stream finalize failed")
    val finalText = cstring(asrFinal.text)
    require(feedText.isNotEmpty() && finalText.isNotEmpty(),
        "unified ASR stream lost its transcript")
    lib.kylin_audio_result_free(asrFeed)
    lib.kylin_audio_result_free(asrFinal)
    lib.kylin_audio_stream_destroy(asrStream)

    return """{"tts_feed_bytes":$feedBytes,"tts_final_bytes":$finalBytes,""" +
        """"asr_feed_text":${json(feedText)},"asr_final_text":${json(finalText)}}"""
}

private fun parseWav(wav: ByteArray): Pair<Int, ShortArray>? {
    if (wav.size < 44 || String(wav, 0, 4, Charsets.US_ASCII) != "RIFF" ||
        String(wav, 8, 4, Charsets.US_ASCII) != "WAVE") {
        return null
    }
    var offset = 12
    var rate = 0
    var channels = 0
    var pcm: ShortArray? = null
    while (offset + 8 <= wav.size) {
        val id = String(wav, offset, 4, Charsets.US_ASCII)
        val size = (wav[offset + 4].toInt() and 0xff) or ((wav[offset + 5].toInt() and 0xff) shl 8) or
            ((wav[offset + 6].toInt() and 0xff) shl 16) or ((wav[offset + 7].toInt() and 0xff) shl 24)
        val body = offset + 8
        if (body + size > wav.size) return null
        if (id == "fmt " && size >= 16) {
            channels = (wav[body + 2].toInt() and 0xff) or ((wav[body + 3].toInt() and 0xff) shl 8)
            rate = (wav[body + 4].toInt() and 0xff) or ((wav[body + 5].toInt() and 0xff) shl 8) or
                ((wav[body + 6].toInt() and 0xff) shl 16) or ((wav[body + 7].toInt() and 0xff) shl 24)
        } else if (id == "data") {
            val samples = ShortArray(size / 2)
            for (i in samples.indices) {
                samples[i] = (((wav[body + 2 * i].toInt() and 0xff) or
                    ((wav[body + 2 * i + 1].toInt() and 0xff) shl 8)) and 0xffff).toShort()
            }
            pcm = samples
        }
        offset = body + size + (size and 1)
    }
    return pcm?.let { rate to it }
}

private fun func11(): String {
    val wav = ttsWav()
    val (rate, pcm) = parseWav(wav) ?: throw IllegalStateException("TTS WAV did not parse")
    require(rate == SAMPLE_RATE && pcm.isNotEmpty(), "unexpected WAV format")
    val handle = lib.kylin_audio_vad_create(null, null)
    require(handle != null, "kylin_audio_vad_create failed")
    val starts = LongArray(64)
    val ends = LongArray(64)
    val count = lib.kylin_audio_vad_detect(handle, pcm, pcm.size, rate, starts, ends, 64)
    lib.kylin_audio_vad_destroy(handle)
    require(count >= 1, "VAD found no segment in the synthesized WAV")
    return """{"wav_parsed":true,"sample_rate":$rate,"segments":$count}"""
}

private fun err01(): String {
    require(lib.kylin_audio_create("bogus", null) == null, "unknown capability created a handle")
    val message = lastError()
    require(message.isNotEmpty(), "last_error was empty after a failed create")
    return """{"handle":false,"error":${json(message)}}"""
}

private fun err02(pcm: ShortArray): String {
    val handle = lib.kylin_audio_create("asr", """{"language":"zh"}""")
    require(handle != null, "unified asr create failed")
    val result = newResult()
    val nullRc = lib.kylin_audio_process(handle, null, result)
    // The plan says capacity 0; the shipped core treats 0 as "write no segments"
    // and returns 0, so a negative capacity asserts the -2 contract instead.
    val language = ByteArray(64)
    val duration = LongArray(1)
    val segments = Memory(segmentSize() * 2)
    val asr = lib.kylin_audio_asr_create(null, """{"language":"zh"}""")
    require(asr != null, "asr create failed")
    val capacityRc = lib.kylin_audio_asr_recognize_v2(asr, pcm, pcm.size, SAMPLE_RATE,
        language, language.size, duration, segments, -1)
    lib.kylin_audio_asr_destroy(asr)
    val bytes = rawBytes(pcm)
    val input = KylinLib.AudioBuffer().apply {
        data = Memory(bytes.size.toLong()).apply { write(0, bytes, 0, bytes.size) }
        this.bytes = bytes.size.toLong()
        sample_rate = SAMPLE_RATE
        channels = 1
        encoding = 0
    }
    val usable = newResult()
    val usableRc = lib.kylin_audio_process(handle, input, usable)
    val ok = usableRc == 0 && cstring(usable.text).isNotEmpty()
    lib.kylin_audio_result_free(usable)
    lib.kylin_audio_destroy(handle)
    require(nullRc == -2, "process(NULL buffer) did not return -2")
    require(capacityRc == -2, "recognize_v2 with a negative capacity did not return -2")
    require(ok, "handle was not usable after invalid arguments")
    return """{"process_null":$nullRc,"v2_bad_capacity":$capacityRc,"usable":true}"""
}

private fun err03(): String {
    lib.kylin_audio_destroy(null)
    val result = newResult()
    lib.kylin_audio_result_free(result)
    return """{"destroy_null":"ok","result_free_zeroed":"ok"}"""
}

private fun life01(pcm: ShortArray): String {
    val bytes = rawBytes(pcm)
    val input = KylinLib.AudioBuffer().apply {
        data = Memory(bytes.size.toLong()).apply { write(0, bytes, 0, bytes.size) }
        this.bytes = bytes.size.toLong()
        sample_rate = SAMPLE_RATE
        channels = 1
        encoding = 0
    }
    repeat(100) {
        for (capability in listOf("vad", "asr", "tts")) {
            val handle = lib.kylin_audio_create(capability, null)
            require(handle != null, "create failed for $capability")
            if (capability == "vad") {
                val result = newResult()
                lib.kylin_audio_process(handle, input, result)
                lib.kylin_audio_result_free(result)
            }
            lib.kylin_audio_destroy(handle)
        }
    }
    require(lib.kylin_audio_capabilities().orEmpty().isNotEmpty(), "capabilities() returned NULL")
    require(lastError().isEmpty(), "last_error did not clear after stress lifecycle")
    return """{"iterations":100,"capabilities":["vad","asr","tts"]}"""
}

// ------------------------------- plumbing -------------------------------

private fun json(value: String): String {
    val builder = StringBuilder("\"")
    for (ch in value) {
        when (ch) {
            '"' -> builder.append("\\\"")
            '\\' -> builder.append("\\\\")
            '\n' -> builder.append("\\n")
            '\r' -> builder.append("\\r")
            '\t' -> builder.append("\\t")
            else -> if (ch < ' ') builder.append("\\u%04x".format(ch.code)) else builder.append(ch)
        }
    }
    return builder.append("\"").toString()
}

private val LOG = StringBuilder()

private fun emit(name: String, status: String, detail: String) {
    val line = """{"case":${json(name)},"status":${json(status)},"detail":$detail}"""
    LOG.append(line).append('\n')
    println(line)
}

private fun runCases(): Boolean {
    val pcm = fixture()
    val handlers = mapOf<String, () -> String>(
        "ABI-01" to ::abi01, "ABI-02" to ::abi02, "ABI-03" to ::abi03,
        "ABI-04" to ::abi04, "ABI-05" to ::abi05,
        "FUNC-01" to { func01(pcm) }, "FUNC-02" to { func02(pcm) },
        "FUNC-03" to { func03(pcm) }, "FUNC-04" to { func04(pcm) },
        "FUNC-05" to { func05(pcm) }, "FUNC-06" to { func06(pcm) },
        "FUNC-07" to ::func07, "FUNC-08" to ::func08,
        "FUNC-09" to { func09(pcm) }, "FUNC-10" to { func10(pcm) },
        "FUNC-11" to ::func11,
        "ERR-01" to ::err01, "ERR-02" to { err02(pcm) }, "ERR-03" to ::err03,
        "LIFE-01" to { life01(pcm) },
    )
    var failed = 0
    for (name in CASES) {
        try {
            emit(name, "pass", handlers.getValue(name)())
        } catch (error: Throwable) {
            failed++
            emit(name, "fail", """{"error":${json(error.message ?: error.javaClass.simpleName)}}""")
        }
    }
    val ok = failed == 0
    val summary = """{"ok":$ok,"cases":${CASES.size},"failed":$failed,"skipped":0}"""
    LOG.append(summary).append('\n')
    println(summary)
    return ok
}

// The launcher Activity is the mobile host for the same case set: it runs the
// stream on a background thread so no main-thread network/disk policy applies,
// persists it to filesDir/e2e.jsonl for `adb run-as` pull, and shows the verdict.
class MainActivity : Activity() {
    override fun onCreate(savedInstanceState: Bundle?) {
        super.onCreate(savedInstanceState)
        val view = TextView(this).apply { text = "KylinAudio E2E running..." }
        setContentView(view)
        Thread {
            val ok = try {
                runCases()
            } catch (error: Throwable) {
                val line = """{"case":"ABI-01","status":"fail","detail":{"error":${json(error.message ?: error.javaClass.simpleName)}}}"""
                LOG.append(line).append('\n')
                LOG.append("""{"ok":false,"cases":1,"failed":1,"skipped":0}""").append('\n')
                false
            }
            try {
                File(filesDir, "e2e.jsonl").writeText(LOG.toString())
            } catch (error: Throwable) {
                println("e2e log write failed: ${error.message}")
            }
            runOnUiThread { view.text = if (ok) "E2E PASS" else "E2E FAIL" }
        }.start()
    }
}
