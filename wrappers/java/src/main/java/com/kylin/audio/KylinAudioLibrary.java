package com.kylin.audio;

import com.sun.jna.Library;
import com.sun.jna.Native;
import com.sun.jna.Pointer;
import com.sun.jna.Structure;

import java.io.File;
import java.net.URISyntaxException;

/**
 * JNA mirror of the KylinAudio C ABI ({@code core/local/include/kylin_audio.h}).
 *
 * <p>This type contains no recognition logic: it only maps C signatures to Java types
 * (kylin-sdk-architecture.md §4). The core library is resolved only from the
 * app-owned bundle relative to this class's code source.</p>
 */
public interface KylinAudioLibrary extends Library {

    KylinAudioLibrary INSTANCE = load();

    /** {@code const char* kylin_audio_capabilities(void)}. */
    String kylin_audio_capabilities();

    /** {@code int kylin_audio_probe(const char* capability)}. */
    int kylin_audio_probe(String capability);

    /** {@code int kylin_audio_last_error(char* out, int cap)}. */
    int kylin_audio_last_error(byte[] out, int cap);

    Pointer kylin_audio_create(String capability, String configJson);

    void kylin_audio_destroy(Pointer handle);

    int kylin_audio_process(Pointer handle, AudioBuffer input, AudioResult out);

    int kylin_audio_process_text(Pointer handle, String text, AudioResult out);

    void kylin_audio_result_free(AudioResult result);

    Pointer kylin_audio_stream_create(String capability, String configJson);

    void kylin_audio_stream_destroy(Pointer stream);

    int kylin_audio_stream_feed(Pointer stream, AudioBuffer input, AudioResult out);

    int kylin_audio_stream_feed_text(Pointer stream, String text, AudioResult out);

    int kylin_audio_stream_finalize(Pointer stream, AudioResult out);

    Pointer kylin_audio_tts_create(String configJson);

    int kylin_audio_tts_synthesize(Pointer handle, String text, AudioResult out);

    Pointer kylin_audio_vad_create(String modelPath, String configJson);

    void kylin_audio_vad_destroy(Pointer handle);

    int kylin_audio_vad_detect(Pointer handle, short[] pcm, int numSamples, int sampleRate,
                               long[] outStarts, long[] outEnds, int maxSegments);

    Pointer kylin_audio_vad_stream_create(String configJson);

    void kylin_audio_vad_stream_destroy(Pointer stream);

    int kylin_audio_vad_stream_feed(Pointer stream, short[] pcm, int numSamples, int sampleRate,
                                    long[] outStarts, long[] outEnds, int maxEvents);

    Pointer kylin_audio_asr_create(String modelPath, String configJson);

    void kylin_audio_asr_destroy(Pointer handle);

    int kylin_audio_asr_recognize(Pointer handle, short[] pcm, int numSamples, int sampleRate,
                                  byte[] outText, int textCapacity, float[] outConfidence);

    int kylin_audio_asr_recognize_stream(Pointer handle, short[] pcm, int numSamples,
                                         int sampleRate, byte[] outText, int textCapacity,
                                         long[] timestampsMs, int maxSegments,
                                         float[] outConfidence);

    int kylin_audio_asr_probe(int backend);

    int kylin_audio_asr_recognize_v2(Pointer handle, short[] pcm, int numSamples, int sampleRate,
                                     byte[] outLanguage, int languageCapacity,
                                     long[] outDurationMs, Pointer segments, int maxSegments);

    Pointer kylin_audio_asr_stream_create(String modelPath, String configJson);

    void kylin_audio_asr_stream_destroy(Pointer stream);

    int kylin_audio_asr_stream_feed(Pointer stream, short[] pcm, int numSamples, int sampleRate,
                                    byte[] outText, int textCapacity);

    int kylin_audio_asr_stream_partial(Pointer stream, byte[] outText, int textCapacity);

    int kylin_audio_asr_stream_finalize(Pointer stream, byte[] outLanguage, int languageCapacity,
                                        long[] outDurationMs, Pointer segments, int maxSegments);

    /** {@code KylinAudioBuffer}. Zero-initialize, then point at caller-owned audio. */
    @Structure.FieldOrder({"data", "bytes", "sample_rate", "channels", "encoding"})
    class AudioBuffer extends Structure {
        public Pointer data;
        public long bytes;
        public int sample_rate;
        public short channels;
        public int encoding;
    }

    /** {@code KylinAudioResult}. Zero-initialize, then release with {@code result_free}. */
    @Structure.FieldOrder({"data", "bytes", "text", "meta_json", "sample_rate", "channels", "encoding"})
    class AudioResult extends Structure {
        public Pointer data;
        public long bytes;
        public Pointer text;
        public Pointer meta_json;
        public int sample_rate;
        public short channels;
        public int encoding;
    }

    /** {@code KylinSegment}: {@code char text[256] + long long start_ms + long long end_ms + float}. */
    @Structure.FieldOrder({"text", "start_ms", "end_ms", "confidence"})
    class Segment extends Structure {
        public byte[] text = new byte[256];
        public long start_ms;
        public long end_ms;
        public float confidence;

        public Segment() {
            super();
        }

        public Segment(Pointer pointer) {
            super(pointer);
            read();
        }
    }

    static KylinAudioLibrary load() {
        File module = findNativeModule();
        if (module == null) {
            throw new IllegalStateException(
                    "native module not found under the app-owned bundle; "
                            + "stage it with scripts/build.py or scripts/pull-kylinaudio.py; "
                            + "no system-library fallback is used");
        }
        return Native.load(module.getAbsolutePath(), KylinAudioLibrary.class);
    }

    /** The same bundle-only candidates used by smoke tests and the loader. */
    static File findNativeModule() {
        File source;
        try {
            source = new File(KylinAudioLibrary.class.getProtectionDomain()
                    .getCodeSource().getLocation().toURI()).getAbsoluteFile();
        } catch (URISyntaxException exc) {
            throw new IllegalStateException("cannot locate the app-owned bundle", exc);
        }
        File bundleDir = source.isFile() ? source.getParentFile() : source;
        File cwd = new File(".").getAbsoluteFile();
        File repoRoot = source;
        while (repoRoot != null && !new File(repoRoot, "wrappers").isDirectory()
                && !new File(repoRoot, "build").isDirectory()) {
            repoRoot = repoRoot.getParentFile();
        }
        if (repoRoot == null) repoRoot = cwd;
        for (String name : new String[]{
                "kylin_audio.dll", "libkylin_audio.dylib", "libkylin_audio.so"}) {
            File[] candidates = new File[]{
                    new File(bundleDir, name),
                    new File(new File(bundleDir, "lib"), name),
                    new File(new File(bundleDir, "bin"), name),
                    new File(new File(bundleDir.getParentFile(), "lib"), name),
                    new File(cwd, name),
                    new File(new File(cwd, "lib"), name),
                    new File(new File(cwd, "bin"), name),
                    new File(new File(cwd, "vendor/kylinaudio"), name),
                    new File(new File(cwd, "vendor/kylinaudio/lib"), name),
                    new File(new File(repoRoot, "vendor/kylinaudio"), name),
                    new File(new File(repoRoot, "vendor/kylinaudio/lib"), name),
            };
            for (File candidate : candidates) {
                if (candidate.isFile()) return candidate;
            }
            for (String slug : new String[]{
                    "windows-x64", "darwin-arm64", "darwin-x64", "linux-x64"}) {
                for (String sub : new String[]{"bin", "lib", "stage/lib"}) {
                    File candidate = new File(repoRoot,
                            "build/" + slug + "/release/" + sub + "/" + name);
                    if (candidate.isFile()) return candidate;
                }
            }
        }
        return null;
    }
}
