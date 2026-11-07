package com.kylin.audio;

import com.sun.jna.Memory;
import com.sun.jna.NativeLong;
import com.sun.jna.Pointer;

import java.nio.charset.StandardCharsets;

/**
 * Thin Java facade over {@link KylinAudioLibrary}.
 *
 * <p>Only handle lifecycle, C-to-Java type conversion and error-code-to-exception
 * mapping live here; every computation stays in the native core
 * (kylin-sdk-architecture.md §4).</p>
 */
public final class KylinAudio {

    public static final int ENCODING_PCM_S16LE = 0;
    public static final int ENCODING_WAV = 1;
    public static final int ENCODING_UTF8 = 2;

    public static final int BACKEND_SYSTEM = 0;
    public static final int BACKEND_LOCAL = 1;
    public static final int BACKEND_CLOUD = 2;

    public static final int BACKEND_AVAILABLE = 0;
    public static final int BACKEND_UNAVAILABLE = 1;

    private static final int TEXT_CAPACITY = 4096;
    private static final int LANGUAGE_CAPACITY = 64;
    private static final int DEFAULT_MAX_SEGMENTS = 256;

    private KylinAudio() {
    }

    public static String capabilities() {
        return KylinAudioLibrary.INSTANCE.kylin_audio_capabilities();
    }

    public static int probe(String capability) {
        return KylinAudioLibrary.INSTANCE.kylin_audio_probe(capability);
    }

    public static String lastError() {
        byte[] buffer = new byte[TEXT_CAPACITY];
        KylinAudioLibrary.INSTANCE.kylin_audio_last_error(buffer, buffer.length);
        return cString(buffer);
    }

    /** Owns one {@code KylinAudioResult}; always close it (releases core-owned buffers). */
    public static final class Result implements AutoCloseable {
        final KylinAudioLibrary.AudioResult struct = new KylinAudioLibrary.AudioResult();

        public Result() {
            struct.clear();
        }

        public byte[] data() {
            if (struct.data == null || struct.bytes.longValue() <= 0) {
                return new byte[0];
            }
            return struct.data.getByteArray(0, (int) struct.bytes.longValue());
        }

        public String text() {
            return struct.text == null ? null : struct.text.getString(0, "UTF-8");
        }

        public String metaJson() {
            return struct.meta_json == null ? null : struct.meta_json.getString(0, "UTF-8");
        }

        public int sampleRate() {
            return struct.sample_rate;
        }

        public int channels() {
            return struct.channels;
        }

        public int encoding() {
            return struct.encoding;
        }

        @Override
        public void close() {
            KylinAudioLibrary.INSTANCE.kylin_audio_result_free(struct);
        }
    }

    /** Unified capability handle ({@code vad}/{@code asr}/{@code tts}). */
    public static final class Handle implements AutoCloseable {
        private final Pointer handle;

        private Handle(Pointer handle) {
            this.handle = handle;
        }

        public static Handle create(String capability, String configJson) {
            Pointer handle = KylinAudioLibrary.INSTANCE.kylin_audio_create(capability, configJson);
            if (handle == null) {
                throw new IllegalStateException(
                        "kylin_audio_create(" + capability + ") failed: " + lastError());
            }
            return new Handle(handle);
        }

        public void process(byte[] data, int sampleRate, int channels, int encoding, Result out) {
            Memory[] keepAlive = new Memory[1];
            KylinAudioLibrary.AudioBuffer input = buffer(data, sampleRate, channels, encoding, keepAlive);
            check(KylinAudioLibrary.INSTANCE.kylin_audio_process(handle, input, out.struct),
                    "kylin_audio_process");
        }

        public void processText(String text, Result out) {
            check(KylinAudioLibrary.INSTANCE.kylin_audio_process_text(handle, text, out.struct),
                    "kylin_audio_process_text");
        }

        @Override
        public void close() {
            KylinAudioLibrary.INSTANCE.kylin_audio_destroy(handle);
        }
    }

    /** Unified streaming handle. */
    public static final class Stream implements AutoCloseable {
        private final Pointer stream;

        private Stream(Pointer stream) {
            this.stream = stream;
        }

        public static Stream create(String capability, String configJson) {
            Pointer stream = KylinAudioLibrary.INSTANCE.kylin_audio_stream_create(capability, configJson);
            if (stream == null) {
                throw new IllegalStateException(
                        "kylin_audio_stream_create(" + capability + ") failed: " + lastError());
            }
            return new Stream(stream);
        }

        public void feed(byte[] data, int sampleRate, int channels, int encoding, Result out) {
            Memory[] keepAlive = new Memory[1];
            KylinAudioLibrary.AudioBuffer input = buffer(data, sampleRate, channels, encoding, keepAlive);
            check(KylinAudioLibrary.INSTANCE.kylin_audio_stream_feed(stream, input, out.struct),
                    "kylin_audio_stream_feed");
        }

        public void feedText(String text, Result out) {
            check(KylinAudioLibrary.INSTANCE.kylin_audio_stream_feed_text(stream, text, out.struct),
                    "kylin_audio_stream_feed_text");
        }

        public void finalizeStream(Result out) {
            check(KylinAudioLibrary.INSTANCE.kylin_audio_stream_finalize(stream, out.struct),
                    "kylin_audio_stream_finalize");
        }

        @Override
        public void close() {
            KylinAudioLibrary.INSTANCE.kylin_audio_stream_destroy(stream);
        }
    }

    /** VAD convenience handle. */
    public static final class Vad implements AutoCloseable {
        private final Pointer handle;

        private Vad(Pointer handle) {
            this.handle = handle;
        }

        public static Vad create(String modelPath, String configJson) {
            Pointer handle = KylinAudioLibrary.INSTANCE.kylin_audio_vad_create(modelPath, configJson);
            if (handle == null) {
                throw new IllegalStateException("kylin_audio_vad_create failed: " + lastError());
            }
            return new Vad(handle);
        }

        /** @return {@code [start,end]} sample-index pairs. */
        public long[][] detect(short[] pcm, int sampleRate, int maxSegments) {
            long[] starts = new long[maxSegments];
            long[] ends = new long[maxSegments];
            int count = KylinAudioLibrary.INSTANCE.kylin_audio_vad_detect(
                    handle, pcm, pcm.length, sampleRate, starts, ends, maxSegments);
            if (count < 0) {
                throw new IllegalStateException("kylin_audio_vad_detect failed: " + lastError());
            }
            long[][] segments = new long[count][];
            for (int i = 0; i < count; i++) {
                segments[i] = new long[]{starts[i], ends[i]};
            }
            return segments;
        }

        @Override
        public void close() {
            KylinAudioLibrary.INSTANCE.kylin_audio_vad_destroy(handle);
        }
    }

    /** Online VAD stream. */
    public static final class VadStream implements AutoCloseable {
        private final Pointer stream;

        private VadStream(Pointer stream) {
            this.stream = stream;
        }

        public static VadStream create(String configJson) {
            Pointer stream = KylinAudioLibrary.INSTANCE.kylin_audio_vad_stream_create(configJson);
            if (stream == null) {
                throw new IllegalStateException("kylin_audio_vad_stream_create failed: " + lastError());
            }
            return new VadStream(stream);
        }

        /** @return {@code [start,end]} events; an open segment has {@code end == -1}. */
        public long[][] feed(short[] pcm, int sampleRate, int maxEvents) {
            long[] starts = new long[maxEvents];
            long[] ends = new long[maxEvents];
            int count = KylinAudioLibrary.INSTANCE.kylin_audio_vad_stream_feed(
                    stream, pcm, pcm.length, sampleRate, starts, ends, maxEvents);
            if (count < 0) {
                throw new IllegalStateException("kylin_audio_vad_stream_feed failed: " + lastError());
            }
            long[][] events = new long[count][];
            for (int i = 0; i < count; i++) {
                events[i] = new long[]{starts[i], ends[i]};
            }
            return events;
        }

        @Override
        public void close() {
            KylinAudioLibrary.INSTANCE.kylin_audio_vad_stream_destroy(stream);
        }
    }

    /** One recognized segment. */
    public record SegmentView(String text, long startMs, long endMs, float confidence) {
    }

    /** Result of {@code recognize_v2}. */
    public record RecognizeResult(String language, long durationMs, SegmentView[] segments) {
    }

    /** ASR convenience handle. */
    public static final class Asr implements AutoCloseable {
        private final Pointer handle;

        private Asr(Pointer handle) {
            this.handle = handle;
        }

        public static Asr create(String modelPath, String configJson) {
            Pointer handle = KylinAudioLibrary.INSTANCE.kylin_audio_asr_create(modelPath, configJson);
            if (handle == null) {
                throw new IllegalStateException("kylin_audio_asr_create failed: " + lastError());
            }
            return new Asr(handle);
        }

        public static int probe(int backend) {
            return KylinAudioLibrary.INSTANCE.kylin_audio_asr_probe(backend);
        }

        public String recognize(short[] pcm, int sampleRate) {
            byte[] text = new byte[TEXT_CAPACITY];
            float[] confidence = new float[1];
            check(KylinAudioLibrary.INSTANCE.kylin_audio_asr_recognize(
                    handle, pcm, pcm.length, sampleRate, text, text.length, confidence),
                    "kylin_audio_asr_recognize");
            return cString(text);
        }

        public String recognizeStream(short[] pcm, int sampleRate, int maxSegments) {
            byte[] text = new byte[TEXT_CAPACITY];
            long[] timestamps = new long[maxSegments];
            float[] confidence = new float[1];
            check(KylinAudioLibrary.INSTANCE.kylin_audio_asr_recognize_stream(
                    handle, pcm, pcm.length, sampleRate, text, text.length,
                    timestamps, maxSegments, confidence),
                    "kylin_audio_asr_recognize_stream");
            return cString(text);
        }

        public RecognizeResult recognizeV2(short[] pcm, int sampleRate, int maxSegments) {
            byte[] language = new byte[LANGUAGE_CAPACITY];
            long[] duration = new long[1];
            KylinAudioLibrary.Segment prototype = new KylinAudioLibrary.Segment();
            Memory segments = new Memory((long) prototype.size() * maxSegments);
            int count = KylinAudioLibrary.INSTANCE.kylin_audio_asr_recognize_v2(
                    handle, pcm, pcm.length, sampleRate, language, language.length,
                    duration, segments, maxSegments);
            if (count < 0) {
                throw new IllegalStateException("kylin_audio_asr_recognize_v2 failed: " + lastError());
            }
            return new RecognizeResult(cString(language), duration[0],
                    readSegments(segments, prototype.size(), count));
        }

        @Override
        public void close() {
            KylinAudioLibrary.INSTANCE.kylin_audio_asr_destroy(handle);
        }
    }

    /** Streaming ASR convenience handle. */
    public static final class AsrStream implements AutoCloseable {
        private final Pointer stream;

        private AsrStream(Pointer stream) {
            this.stream = stream;
        }

        public static AsrStream create(String modelPath, String configJson) {
            Pointer stream = KylinAudioLibrary.INSTANCE.kylin_audio_asr_stream_create(modelPath, configJson);
            if (stream == null) {
                throw new IllegalStateException("kylin_audio_asr_stream_create failed: " + lastError());
            }
            return new AsrStream(stream);
        }

        public String feed(short[] pcm, int sampleRate) {
            byte[] text = new byte[TEXT_CAPACITY];
            check(KylinAudioLibrary.INSTANCE.kylin_audio_asr_stream_feed(
                    stream, pcm, pcm.length, sampleRate, text, text.length),
                    "kylin_audio_asr_stream_feed");
            return cString(text);
        }

        public String partial() {
            byte[] text = new byte[TEXT_CAPACITY];
            check(KylinAudioLibrary.INSTANCE.kylin_audio_asr_stream_partial(
                    stream, text, text.length), "kylin_audio_asr_stream_partial");
            return cString(text);
        }

        public RecognizeResult finalizeStream(int maxSegments) {
            byte[] language = new byte[LANGUAGE_CAPACITY];
            long[] duration = new long[1];
            KylinAudioLibrary.Segment prototype = new KylinAudioLibrary.Segment();
            Memory segments = new Memory((long) prototype.size() * maxSegments);
            int count = KylinAudioLibrary.INSTANCE.kylin_audio_asr_stream_finalize(
                    stream, language, language.length, duration, segments, maxSegments);
            if (count < 0) {
                throw new IllegalStateException("kylin_audio_asr_stream_finalize failed: " + lastError());
            }
            return new RecognizeResult(cString(language), duration[0],
                    readSegments(segments, prototype.size(), count));
        }

        @Override
        public void close() {
            KylinAudioLibrary.INSTANCE.kylin_audio_asr_stream_destroy(stream);
        }
    }

    /** TTS convenience handle. */
    public static final class Tts implements AutoCloseable {
        private final Pointer handle;

        private Tts(Pointer handle) {
            this.handle = handle;
        }

        public static Tts create(String configJson) {
            Pointer handle = KylinAudioLibrary.INSTANCE.kylin_audio_tts_create(configJson);
            if (handle == null) {
                throw new IllegalStateException("kylin_audio_tts_create failed: " + lastError());
            }
            return new Tts(handle);
        }

        public void synthesize(String text, Result out) {
            check(KylinAudioLibrary.INSTANCE.kylin_audio_tts_synthesize(handle, text, out.struct),
                    "kylin_audio_tts_synthesize");
        }

        @Override
        public void close() {
            KylinAudioLibrary.INSTANCE.kylin_audio_destroy(handle);
        }
    }

    private static KylinAudioLibrary.AudioBuffer buffer(byte[] data, int sampleRate,
                                                        int channels, int encoding,
                                                        Memory[] keepAlive) {
        KylinAudioLibrary.AudioBuffer input = new KylinAudioLibrary.AudioBuffer();
        input.clear();
        if (data != null && data.length > 0) {
            Memory memory = new Memory(data.length);
            memory.write(0, data, 0, data.length);
            keepAlive[0] = memory;
            input.data = memory;
            input.bytes = new NativeLong(data.length);
        }
        input.sample_rate = sampleRate;
        input.channels = (short) channels;
        input.encoding = encoding;
        return input;
    }

    private static SegmentView[] readSegments(Pointer base, int stride, int count) {
        SegmentView[] segments = new SegmentView[count];
        for (int i = 0; i < count; i++) {
            KylinAudioLibrary.Segment segment =
                    new KylinAudioLibrary.Segment(base.share((long) i * stride));
            segments[i] = new SegmentView(cString(segment.text), segment.start_ms,
                    segment.end_ms, segment.confidence);
        }
        return segments;
    }

    private static void check(int code, String operation) {
        if (code < 0) {
            throw new IllegalStateException(operation + " failed (" + code + "): " + lastError());
        }
    }

    private static String cString(byte[] bytes) {
        int end = 0;
        while (end < bytes.length && bytes[end] != 0) {
            end++;
        }
        return new String(bytes, 0, end, StandardCharsets.UTF_8);
    }
}
