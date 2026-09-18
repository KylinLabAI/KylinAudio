// Thin Kotlin/JVM binding for libkylin_asr (KylinASR C ABI) via JNA.
// No recognition logic is reimplemented — all computation stays in the core
// (kylin-sdk-architecture.md §4). Java shares this module via Gradle sourceSets.
package com.kylin.asr

import com.sun.jna.Library
import com.sun.jna.Native
import com.sun.jna.Pointer
import com.sun.jna.Structure

/** One recognized segment (KylinASR AsrSegment). */
@Structure.FieldOrder("text", "start_ms", "end_ms", "confidence")
class KylinSegment : Structure() {
    @JvmField var text: ByteArray = ByteArray(256)
    @JvmField var start_ms: Long = 0
    @JvmField var end_ms: Long = 0
    @JvmField var confidence: Float = 0f

    class ByValue : KylinSegment(), Structure.ByValue
}

interface KylinAsrLib : Library {
    fun kylin_asr_create(modelPath: String?, configJson: String?): Pointer?
    fun kylin_asr_destroy(handle: Pointer?)
    fun kylin_asr_recognize_v2(
        handle: Pointer?, pcm: ShortArray?, n: Int, sampleRate: Int,
        lang: ByteArray?, langCap: Int, durationMs: LongArray?, segs: Array<KylinSegment.ByValue?>, maxSegs: Int
    ): Int
    fun kylin_last_error(out: ByteArray?, cap: Int): Int

    companion object {
        val INSTANCE: KylinAsrLib = Native.load(
            System.getenv("KYLINASR_LIB") ?: "kylin_asr", KylinAsrLib::class.java
        )
    }
}

/** Thin recognizer handle (Asr in the other wrappers). */
class Asr(modelPath: String? = null, configJson: String? = null) : AutoCloseable {
    private val handle: Pointer

    init {
        handle = KylinAsrLib.INSTANCE.kylin_asr_create(modelPath, configJson)
            ?: throw RuntimeException("kylin_asr_create failed: " + lastError())
    }

    fun recognizeV2(pcm: ShortArray, sampleRate: Int, maxSegments: Int = 256): AsrResult {
        val lang = ByteArray(64)
        val dur = LongArray(1)
        val segs = Array(maxSegments) { KylinSegment.ByValue() }
        val rc = KylinAsrLib.INSTANCE.kylin_asr_recognize_v2(
            handle, pcm, pcm.size, sampleRate, lang, 64, dur, segs, maxSegments
        )
        if (rc < 0) throw RuntimeException("kylin_asr_recognize_v2 error $rc: " + lastError())
        val segments = (0 until rc).map { i ->
            val s = segs[i]!!
            AsrSegmentView(cstr(s.text), s.start_ms, s.end_ms, s.confidence)
        }
        return AsrResult(segments.joinToString(" ") { it.text }, cstr(lang), dur[0], segments)
    }

    override fun close() = KylinAsrLib.INSTANCE.kylin_asr_destroy(handle)

    private fun lastError(): String {
        val buf = ByteArray(4096)
        KylinAsrLib.INSTANCE.kylin_last_error(buf, buf.size)
        return cstr(buf)
    }

    private fun cstr(b: ByteArray): String {
        val n = b.indexOf(0.toByte()).let { if (it < 0) b.size else it }
        return String(b, 0, n, Charsets.UTF_8)
    }
}

data class AsrSegmentView(val text: String, val startMs: Long, val endMs: Long, val confidence: Float)
data class AsrResult(val fullText: String, val language: String, val durationMs: Long, val segments: List<AsrSegmentView>)
