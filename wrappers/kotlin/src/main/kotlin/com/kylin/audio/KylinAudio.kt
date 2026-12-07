// Thin Kotlin/JVM binding for libkylin_audio (KylinAudio C ABI) via JNA.
// No recognition logic is reimplemented — all computation stays in the core
// (kylin-sdk-architecture.md §4). Java shares this module via Gradle sourceSets.
package com.kylin.asr

import com.sun.jna.Library
import com.sun.jna.Memory
import com.sun.jna.Native
import com.sun.jna.NativeLong
import com.sun.jna.Pointer
import com.sun.jna.Structure
import java.io.File

/** One recognized segment (KylinAudio AsrSegment). */
@Structure.FieldOrder("text", "start_ms", "end_ms", "confidence")
open class KylinSegment(p: Pointer? = null) : Structure(p) {
    @JvmField var text: ByteArray = ByteArray(256)
    @JvmField var start_ms: Long = 0
    @JvmField var end_ms: Long = 0
    @JvmField var confidence: Float = 0f

    class ByValue(p: Pointer? = null) : KylinSegment(p), Structure.ByValue
}

/** `KylinAudioBuffer`: caller-owned PCM/WAV bytes plus their format. */
@Structure.FieldOrder("data", "bytes", "sample_rate", "channels", "encoding")
class KylinAudioBuffer : Structure() {
    @JvmField var data: Pointer? = null
    @JvmField var bytes: NativeLong = NativeLong(0)
    @JvmField var sample_rate: Int = 0
    @JvmField var channels: Short = 0
    @JvmField var encoding: Int = 0
}

/** `KylinAudioResult`: zero-initialize, then release with `kylin_audio_result_free`. */
@Structure.FieldOrder("data", "bytes", "text", "meta_json", "sample_rate", "channels", "encoding")
class KylinAudioResultStruct : Structure() {
    @JvmField var data: Pointer? = null
    @JvmField var bytes: NativeLong = NativeLong(0)
    @JvmField var text: Pointer? = null
    @JvmField var meta_json: Pointer? = null
    @JvmField var sample_rate: Int = 0
    @JvmField var channels: Short = 0
    @JvmField var encoding: Int = 0
}

interface KylinAudioLib : Library {
    fun kylin_audio_asr_create(modelPath: String?, configJson: String?): Pointer?
    fun kylin_audio_asr_destroy(handle: Pointer?)
    fun kylin_audio_asr_recognize_v2(
        handle: Pointer?, pcm: ShortArray?, n: Int, sampleRate: Int,
        lang: ByteArray?, langCap: Int, durationMs: LongArray?, segs: Pointer?, maxSegs: Int
    ): Int
    fun kylin_audio_last_error(out: ByteArray?, cap: Int): Int

    fun kylin_audio_capabilities(): String?
    fun kylin_audio_probe(capability: String?): Int
    fun kylin_audio_create(capability: String?, configJson: String?): Pointer?
    fun kylin_audio_destroy(handle: Pointer?)
    fun kylin_audio_process(handle: Pointer?, input: KylinAudioBuffer?, out: KylinAudioResultStruct?): Int
    fun kylin_audio_process_text(handle: Pointer?, text: String?, out: KylinAudioResultStruct?): Int
    fun kylin_audio_result_free(result: KylinAudioResultStruct?)
    fun kylin_audio_stream_create(capability: String?, configJson: String?): Pointer?
    fun kylin_audio_stream_destroy(stream: Pointer?)
    fun kylin_audio_stream_feed(stream: Pointer?, input: KylinAudioBuffer?, out: KylinAudioResultStruct?): Int
    fun kylin_audio_stream_feed_text(stream: Pointer?, text: String?, out: KylinAudioResultStruct?): Int
    fun kylin_audio_stream_finalize(stream: Pointer?, out: KylinAudioResultStruct?): Int
    fun kylin_audio_tts_create(configJson: String?): Pointer?
    fun kylin_audio_tts_synthesize(handle: Pointer?, text: String?, out: KylinAudioResultStruct?): Int

    companion object {
        private fun bundleLibrary(): String {
            val module = findNativeModule()
                ?: error("native module not found under the app-owned bundle; "
                    + "stage it with scripts/build.py or scripts/pull-kylinaudio.py")
            return module.absolutePath
        }

        /** The same bundle-only candidates used by the loader. */
        fun findNativeModule(): File? {
            val source = File(KylinAudioLib::class.java.protectionDomain.codeSource.location.toURI())
            val bundle = if (source.isFile) source.parentFile else source
            val cwd = File(".").absoluteFile
            var repoRoot: File? = source
            while (repoRoot != null && !File(repoRoot, "wrappers").isDirectory
                && !File(repoRoot, "build").isDirectory) {
                repoRoot = repoRoot.parentFile
            }
            val root = repoRoot ?: cwd
            for (name in listOf("kylin_audio.dll", "libkylin_audio.dylib", "libkylin_audio.so")) {
                val candidates = listOf(
                    File(bundle, name),
                    File(bundle, "lib/$name"),
                    File(bundle, "bin/$name"),
                    File(bundle.parentFile, "lib/$name"),
                    File(cwd, name),
                    File(cwd, "lib/$name"),
                    File(cwd, "bin/$name"),
                    File(cwd, "vendor/kylinaudio/$name"),
                    File(cwd, "vendor/kylinaudio/lib/$name"),
                    File(root, "vendor/kylinaudio/$name"),
                    File(root, "vendor/kylinaudio/lib/$name"),
                ) + listOf("windows-x64", "darwin-arm64", "darwin-x64", "linux-x64").flatMap { slug ->
                    listOf("bin", "lib", "stage/lib").map { sub ->
                        File(root, "build/$slug/release/$sub/$name")
                    }
                }
                for (candidate in candidates) {
                    if (candidate.isFile) return candidate
                }
            }
            return null
        }

        val INSTANCE: KylinAudioLib = Native.load(bundleLibrary(), KylinAudioLib::class.java)
    }
}

/** Thin recognizer handle (Asr in the other wrappers). */
class Asr(modelPath: String? = null, configJson: String? = null) : AutoCloseable {
    private val handle: Pointer

    init {
        handle = KylinAudioLib.INSTANCE.kylin_audio_asr_create(modelPath, configJson)
            ?: throw RuntimeException("kylin_audio_asr_create failed: " + lastError())
    }

    fun recognizeV2(pcm: ShortArray, sampleRate: Int, maxSegments: Int = 256): AsrResult {
        val lang = ByteArray(64)
        val dur = LongArray(1)
        // JNA structure arrays must share one contiguous allocation. Pass a raw
        // Pointer into a single Memory block and read each element back through
        // `useMemory`, which keeps the bounds check satisfied on all JNA versions.
        val stride = KylinSegment.ByValue().size().toLong()
        val segs = Memory(stride * maxSegments)
        val rc = KylinAudioLib.INSTANCE.kylin_audio_asr_recognize_v2(
            handle, pcm, pcm.size, sampleRate, lang, 64, dur, segs, maxSegments
        )
        if (rc < 0) throw RuntimeException("kylin_audio_asr_recognize_v2 error $rc: " + lastError())
        val segments = (0 until rc).map { i ->
            val s = KylinSegment.ByValue(segs.share(i * stride))
            s.read()
            AsrSegmentView(cstr(s.text), s.start_ms, s.end_ms, s.confidence)
        }
        return AsrResult(segments.joinToString(" ") { it.text }, cstr(lang), dur[0], segments)
    }

    override fun close() = KylinAudioLib.INSTANCE.kylin_audio_asr_destroy(handle)

    private fun lastError(): String {
        val buf = ByteArray(4096)
        KylinAudioLib.INSTANCE.kylin_audio_last_error(buf, buf.size)
        return cstr(buf)
    }

    private fun cstr(b: ByteArray): String {
        val n = b.indexOf(0.toByte()).let { if (it < 0) b.size else it }
        return String(b, 0, n, Charsets.UTF_8)
    }
}

data class AsrSegmentView(val text: String, val startMs: Long, val endMs: Long, val confidence: Float)
data class AsrResult(val fullText: String, val language: String, val durationMs: Long, val segments: List<AsrSegmentView>)

/** One decoded `KylinAudioResult` (core buffers already released). */
data class AudioResultData(
    val data: ByteArray,
    val text: String?,
    val metaJson: String?,
    val sampleRate: Int,
    val channels: Int,
    val encoding: Int,
)

/** Unified capability API mirror: capabilities / probe / shared error buffer. */
object KylinAudio {
    const val ENCODING_PCM_S16LE = 0
    const val ENCODING_WAV = 1
    const val ENCODING_UTF8 = 2

    fun capabilities(): String = KylinAudioLib.INSTANCE.kylin_audio_capabilities().orEmpty()

    fun probe(capability: String): Int = KylinAudioLib.INSTANCE.kylin_audio_probe(capability)

    fun lastError(): String {
        val buf = ByteArray(4096)
        KylinAudioLib.INSTANCE.kylin_audio_last_error(buf, buf.size)
        return cstr(buf)
    }

    internal fun check(rc: Int, operation: String) {
        if (rc < 0) throw RuntimeException("$operation error $rc: " + lastError())
    }

    internal fun cstr(b: ByteArray): String {
        val n = b.indexOf(0.toByte()).let { if (it < 0) b.size else it }
        return String(b, 0, n, Charsets.UTF_8)
    }

    internal fun buffer(data: ByteArray?, sampleRate: Int, channels: Int, encoding: Int): KylinAudioBuffer {
        val input = KylinAudioBuffer()
        if (data != null && data.isNotEmpty()) {
            val memory = Memory(data.size.toLong())
            memory.write(0, data, 0, data.size)
            input.data = memory
            input.bytes = NativeLong(data.size.toLong())
        }
        input.sample_rate = sampleRate
        input.channels = channels.toShort()
        input.encoding = encoding
        input.write()
        return input
    }

    internal fun take(struct: KylinAudioResultStruct): AudioResultData {
        try {
            val bytes = struct.bytes.toLong().toInt()
            val data = if (bytes > 0 && struct.data != null) struct.data!!.getByteArray(0, bytes) else ByteArray(0)
            return AudioResultData(
                data,
                struct.text?.getString(0, "UTF-8"),
                struct.meta_json?.getString(0, "UTF-8"),
                struct.sample_rate,
                struct.channels.toInt(),
                struct.encoding,
            )
        } finally {
            KylinAudioLib.INSTANCE.kylin_audio_result_free(struct)
        }
    }
}

/** Unified capability handle (`vad` / `asr` / `tts`). */
class Audio(capability: String, configJson: String? = null) : AutoCloseable {
    private val handle: Pointer = KylinAudioLib.INSTANCE.kylin_audio_create(capability, configJson)
        ?: throw RuntimeException("kylin_audio_create($capability) failed: " + KylinAudio.lastError())

    fun process(data: ByteArray, sampleRate: Int = 16000, channels: Int = 1,
                encoding: Int = KylinAudio.ENCODING_PCM_S16LE): AudioResultData {
        val out = KylinAudioResultStruct()
        out.write()
        val rc = KylinAudioLib.INSTANCE.kylin_audio_process(
            handle, KylinAudio.buffer(data, sampleRate, channels, encoding), out
        )
        KylinAudio.check(rc, "kylin_audio_process")
        return KylinAudio.take(out)
    }

    fun processText(text: String): AudioResultData {
        val out = KylinAudioResultStruct()
        out.write()
        KylinAudio.check(
            KylinAudioLib.INSTANCE.kylin_audio_process_text(handle, text, out), "kylin_audio_process_text"
        )
        return KylinAudio.take(out)
    }

    override fun close() = KylinAudioLib.INSTANCE.kylin_audio_destroy(handle)
}

/** Unified streaming handle: create -> feed -> finalize. */
class AudioStream(capability: String, configJson: String? = null) : AutoCloseable {
    private val stream: Pointer = KylinAudioLib.INSTANCE.kylin_audio_stream_create(capability, configJson)
        ?: throw RuntimeException("kylin_audio_stream_create($capability) failed: " + KylinAudio.lastError())

    fun feed(data: ByteArray, sampleRate: Int = 16000, channels: Int = 1,
             encoding: Int = KylinAudio.ENCODING_PCM_S16LE): AudioResultData {
        val out = KylinAudioResultStruct()
        out.write()
        KylinAudio.check(
            KylinAudioLib.INSTANCE.kylin_audio_stream_feed(
                stream, KylinAudio.buffer(data, sampleRate, channels, encoding), out
            ),
            "kylin_audio_stream_feed",
        )
        return KylinAudio.take(out)
    }

    fun feedText(text: String): AudioResultData {
        val out = KylinAudioResultStruct()
        out.write()
        KylinAudio.check(
            KylinAudioLib.INSTANCE.kylin_audio_stream_feed_text(stream, text, out),
            "kylin_audio_stream_feed_text",
        )
        return KylinAudio.take(out)
    }

    fun finalize(): AudioResultData {
        val out = KylinAudioResultStruct()
        out.write()
        KylinAudio.check(
            KylinAudioLib.INSTANCE.kylin_audio_stream_finalize(stream, out), "kylin_audio_stream_finalize"
        )
        return KylinAudio.take(out)
    }

    override fun close() = KylinAudioLib.INSTANCE.kylin_audio_stream_destroy(stream)
}

/** TTS convenience handle (text in, WAV out). */
class Tts(configJson: String? = null) : AutoCloseable {
    private val handle: Pointer = KylinAudioLib.INSTANCE.kylin_audio_tts_create(configJson)
        ?: throw RuntimeException("kylin_audio_tts_create failed: " + KylinAudio.lastError())

    fun synthesize(text: String): AudioResultData {
        val out = KylinAudioResultStruct()
        out.write()
        KylinAudio.check(
            KylinAudioLib.INSTANCE.kylin_audio_tts_synthesize(handle, text, out), "kylin_audio_tts_synthesize"
        )
        return KylinAudio.take(out)
    }

    override fun close() = KylinAudioLib.INSTANCE.kylin_audio_destroy(handle)
}
