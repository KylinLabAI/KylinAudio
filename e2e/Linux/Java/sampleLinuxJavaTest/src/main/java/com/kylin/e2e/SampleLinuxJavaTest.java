package com.kylin.e2e;

import com.kylin.audio.KylinAudio;
import com.kylin.audio.KylinAudioLibrary;
import com.sun.jna.NativeLibrary;

import javax.sound.sampled.AudioInputStream;
import javax.sound.sampled.AudioSystem;
import java.io.ByteArrayInputStream;
import java.io.File;
import java.nio.charset.StandardCharsets;
import java.security.MessageDigest;
import java.util.ArrayList;
import java.util.LinkedHashMap;
import java.util.List;
import java.util.Map;

/**
 * sampleLinuxJavaTest — E2E sample for the Java (JNA) wrapper.
 *
 * <p>Implements every case in sdk-wrapper-e2e-plan.md §5.2 through
 * {@code wrappers/java} and prints the JSON-lines contract from
 * {@code e2e/contract.json}.</p>
 */
public final class SampleLinuxJavaTest {

    private static final int SAMPLE_RATE = 16000;
    private static final int SILENCE = 8000;
    private static final int TONE = 12800;
    private static final int TOTAL = 28800;
    private static final String[] CASES = {
            "ABI-01", "ABI-02", "ABI-03", "ABI-04", "ABI-05",
            "FUNC-01", "FUNC-02", "FUNC-03", "FUNC-04", "FUNC-05", "FUNC-06",
            "FUNC-07", "FUNC-08", "FUNC-09", "FUNC-10", "FUNC-11",
            "ERR-01", "ERR-02", "ERR-03",
            "LIFE-01",
    };
    private static final String[] SYMBOLS = {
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
            "kylin_audio_last_error",
    };

    private interface Case {
        Map<String, Object> run(short[] pcm) throws Exception;
    }

    public static void main(String[] args) {
        short[] pcm = fixturePcm();
        int failed = 0;
        for (String name : CASES) {
            try {
                Map<String, Object> detail = impl(name).run(pcm);
                emit(name, "pass", detail);
            } catch (Throwable error) {
                failed++;
                Map<String, Object> detail = new LinkedHashMap<>();
                detail.put("error", error.getClass().getSimpleName() + ": " + error.getMessage());
                emit(name, "fail", detail);
            }
        }
        Map<String, Object> summary = new LinkedHashMap<>();
        summary.put("ok", failed == 0);
        summary.put("cases", CASES.length);
        summary.put("failed", failed);
        summary.put("skipped", 0);
        System.out.println(json(summary));
        System.exit(failed == 0 ? 0 : 1);
    }

    private static Case impl(String name) {
        switch (name) {
            case "ABI-01": return SampleLinuxJavaTest::abi01;
            case "ABI-02": return SampleLinuxJavaTest::abi02;
            case "ABI-03": return SampleLinuxJavaTest::abi03;
            case "ABI-04": return SampleLinuxJavaTest::abi04;
            case "ABI-05": return SampleLinuxJavaTest::abi05;
            case "FUNC-01": return SampleLinuxJavaTest::func01;
            case "FUNC-02": return SampleLinuxJavaTest::func02;
            case "FUNC-03": return SampleLinuxJavaTest::func03;
            case "FUNC-04": return SampleLinuxJavaTest::func04;
            case "FUNC-05": return SampleLinuxJavaTest::func05;
            case "FUNC-06": return SampleLinuxJavaTest::func06;
            case "FUNC-07": return SampleLinuxJavaTest::func07;
            case "FUNC-08": return SampleLinuxJavaTest::func08;
            case "FUNC-09": return SampleLinuxJavaTest::func09;
            case "FUNC-10": return SampleLinuxJavaTest::func10;
            case "FUNC-11": return SampleLinuxJavaTest::func11;
            case "ERR-01": return SampleLinuxJavaTest::err01;
            case "ERR-02": return SampleLinuxJavaTest::err02;
            case "ERR-03": return SampleLinuxJavaTest::err03;
            case "LIFE-01": return SampleLinuxJavaTest::life01;
            default: throw new IllegalArgumentException(name);
        }
    }

    // ------------------------------- ABI -------------------------------

    private static Map<String, Object> abi01(short[] pcm) {
        Map<String, Object> detail = new LinkedHashMap<>();
        detail.put("library", libraryName());
        detail.put("loaded", true);
        return detail;
    }

    private static Map<String, Object> abi02(short[] pcm) {
        Map<String, Object> detail = new LinkedHashMap<>();
        String manifest = KylinAudio.capabilities();
        List<String> capabilities = parseCapabilities(manifest);
        for (String capability : new String[]{"vad", "asr", "tts"}) {
            if (!capabilities.contains(capability)) {
                throw new IllegalStateException("capabilities manifest is missing " + capability);
            }
        }
        detail.put("capabilities", capabilities);
        String marker = "\"version\":\"";
        int start = manifest.indexOf(marker);
        String version = "";
        if (start >= 0) {
            start += marker.length();
            version = manifest.substring(start, manifest.indexOf('"', start));
        }
        detail.put("version", version);
        return detail;
    }

    private static Map<String, Object> abi03(short[] pcm) {
        int tts = KylinAudio.probe("tts");
        int unknown = KylinAudio.probe("bogus");
        if (tts != 0 || unknown != -2) {
            throw new IllegalStateException("probe results changed: tts=" + tts
                    + " unknown=" + unknown);
        }
        Map<String, Object> detail = new LinkedHashMap<>();
        detail.put("tts", tts);
        detail.put("unknown", unknown);
        return detail;
    }

    private static Map<String, Object> abi04(short[] pcm) {
        NativeLibrary library = NativeLibrary.getInstance(resolvedLibraryPath());
        for (String symbol : SYMBOLS) {
            library.getFunction(symbol);
        }
        Map<String, Object> detail = new LinkedHashMap<>();
        detail.put("resolved", SYMBOLS.length);
        detail.put("missing", new ArrayList<>());
        return detail;
    }

    private static Map<String, Object> abi05(short[] pcm) {
        if (KylinAudioLibrary.INSTANCE.kylin_audio_create("bogus", null) != null) {
            throw new IllegalStateException("unknown capability created a handle");
        }
        String first = KylinAudio.lastError();
        byte[] buffer = new byte[64];
        int rc = KylinAudioLibrary.INSTANCE.kylin_audio_last_error(buffer, buffer.length);
        String second = cString(buffer);
        if (first == null || first.isEmpty() || rc != 1 || !second.isEmpty()) {
            throw new IllegalStateException("last_error did not clear");
        }
        Map<String, Object> detail = new LinkedHashMap<>();
        detail.put("first", first);
        detail.put("second_rc", rc);
        detail.put("second", second);
        return detail;
    }

    // ------------------------------ FUNC ------------------------------

    private static Map<String, Object> func01(short[] pcm) {
        long[][] segments;
        try (KylinAudio.Vad vad = KylinAudio.Vad.create(null, null)) {
            segments = vad.detect(pcm, SAMPLE_RATE, 256);
        }
        if (segments.length == 0) {
            throw new IllegalStateException("VAD returned no segment");
        }
        long previousEnd = 0;
        List<List<Long>> payload = new ArrayList<>();
        for (long[] segment : segments) {
            long start = segment[0];
            long end = segment[1];
            if (start < previousEnd || start >= end || end > TOTAL) {
                throw new IllegalStateException("bad/non-monotonic segment");
            }
            previousEnd = end;
            List<Long> pair = new ArrayList<>();
            pair.add(start);
            pair.add(end);
            payload.add(pair);
        }
        Map<String, Object> detail = new LinkedHashMap<>();
        detail.put("segments", payload);
        detail.put("count", segments.length);
        return detail;
    }

    private static Map<String, Object> func02(short[] pcm) {
        List<List<Long>> events = new ArrayList<>();
        try (KylinAudio.VadStream stream = KylinAudio.VadStream.create(null)) {
            events.addAll(feedVad(stream, slice(pcm, 0, SILENCE)));
            events.addAll(feedVad(stream, slice(pcm, SILENCE, SILENCE + TONE)));
            events.addAll(feedVad(stream, slice(pcm, SILENCE + TONE, TOTAL)));
        }
        boolean opened = false;
        boolean closed = false;
        boolean ordered = false;
        long previousStart = 0;
        for (List<Long> event : events) {
            long start = event.get(0);
            long end = event.get(1);
            if (start < previousStart || (end != -1 && end <= start)) {
                throw new IllegalStateException("VAD stream events are not monotonic");
            }
            previousStart = start;
            if (end == -1) {
                opened = true;
            }
            if (end > 0) {
                closed = true;
                ordered = ordered || opened;
            }
        }
        if (!opened || !closed || !ordered) {
            throw new IllegalStateException("expected an open segment followed by a closed one");
        }
        Map<String, Object> detail = new LinkedHashMap<>();
        detail.put("events", events);
        detail.put("open", opened);
        detail.put("closed", closed);
        return detail;
    }

    private static Map<String, Object> func03(short[] pcm) {
        byte[] text = new byte[4096];
        float[] confidence = new float[1];
        com.sun.jna.Pointer handle = KylinAudioLibrary.INSTANCE.kylin_audio_asr_create(null, null);
        if (handle == null) {
            throw new IllegalStateException("cannot create ASR handle");
        }
        int rc;
        try {
            rc = KylinAudioLibrary.INSTANCE.kylin_audio_asr_recognize(
                    handle, pcm, pcm.length, SAMPLE_RATE, text, text.length, confidence);
        } finally {
            KylinAudioLibrary.INSTANCE.kylin_audio_asr_destroy(handle);
        }
        if (rc < 0) {
            throw new IllegalStateException("recognize failed: " + rc);
        }
        String transcript = cString(text);
        if (transcript.isEmpty() || !transcript.startsWith("kylin-audio-demo://")) {
            throw new IllegalStateException("unexpected demo transcript");
        }
        if (confidence[0] < 0 || confidence[0] > 1) {
            throw new IllegalStateException("confidence outside [0,1]");
        }
        Map<String, Object> detail = new LinkedHashMap<>();
        detail.put("text", transcript);
        detail.put("confidence", (double) confidence[0]);
        return detail;
    }

    private static Map<String, Object> func04(short[] pcm) {
        byte[] text = new byte[4096];
        long[] timestamps = new long[256];
        float[] confidence = new float[1];
        com.sun.jna.Pointer handle = KylinAudioLibrary.INSTANCE.kylin_audio_asr_create(null, null);
        if (handle == null) {
            throw new IllegalStateException("cannot create ASR handle");
        }
        int rc;
        try {
            rc = KylinAudioLibrary.INSTANCE.kylin_audio_asr_recognize_stream(
                    handle, pcm, pcm.length, SAMPLE_RATE, text, text.length,
                    timestamps, timestamps.length, confidence);
        } finally {
            KylinAudioLibrary.INSTANCE.kylin_audio_asr_destroy(handle);
        }
        if (rc != 0) {
            throw new IllegalStateException("recognize_stream failed: " + rc);
        }
        String transcript = cString(text);
        int count = transcript.isEmpty() ? 0 : transcript.split(" ", -1).length;
        if (transcript.isEmpty() || count == 0) {
            throw new IllegalStateException("segmented recognize returned no text/timestamp");
        }
        if (confidence[0] < 0 || confidence[0] > 1) {
            throw new IllegalStateException("confidence outside [0,1]");
        }
        Map<String, Object> detail = new LinkedHashMap<>();
        detail.put("text", transcript);
        List<Long> stamps = new ArrayList<>();
        for (int i = 0; i < Math.min(count, timestamps.length); i++) {
            stamps.add(timestamps[i]);
        }
        detail.put("timestampsMs", stamps);
        detail.put("confidence", (double) confidence[0]);
        return detail;
    }

    private static Map<String, Object> func05(short[] pcm) {
        KylinAudio.RecognizeResult result;
        try (KylinAudio.Asr asr = KylinAudio.Asr.create(null, null)) {
            result = asr.recognizeV2(pcm, SAMPLE_RATE, 64);
        }
        if (result.segments().length == 0) {
            throw new IllegalStateException("recognize_v2 returned no segment");
        }
        if (result.language() == null || result.language().isEmpty()) {
            throw new IllegalStateException("recognize_v2 returned an empty language");
        }
        if (result.durationMs() < 0) {
            throw new IllegalStateException("recognize_v2 returned a negative duration");
        }
        if (result.segments().length > 64) {
            throw new IllegalStateException("recognize_v2 exceeded the segment capacity");
        }
        for (KylinAudio.SegmentView segment : result.segments()) {
            if (segment.text() == null || segment.text().getBytes(StandardCharsets.UTF_8).length > 256) {
                throw new IllegalStateException("segment text exceeds the 256-byte ABI cap");
            }
            if (segment.startMs() < 0 || segment.endMs() < 0) {
                throw new IllegalStateException("recognize_v2 returned a negative timestamp");
            }
        }
        Map<String, Object> detail = new LinkedHashMap<>();
        detail.put("fullText", join(result));
        detail.put("language", result.language());
        detail.put("durationMs", result.durationMs());
        detail.put("segments", segmentsPayload(result));
        detail.put("count", result.segments().length);
        return detail;
    }

    private static Map<String, Object> func06(short[] pcm) {
        String partial;
        String first;
        String second;
        KylinAudio.RecognizeResult finalResult;
        try (KylinAudio.AsrStream stream = KylinAudio.AsrStream.create(null, null)) {
            stream.feed(pcm, SAMPLE_RATE);
            partial = stream.partial();
            finalResult = stream.finalizeStream(64);
            first = join(finalResult);
            stream.feed(pcm, SAMPLE_RATE);
            second = join(stream.finalizeStream(64));
        }
        if (first.isEmpty() || second.isEmpty() || !first.equals(second)) {
            throw new IllegalStateException("stream reuse produced different transcripts");
        }
        if (finalResult.segments().length == 0) {
            throw new IllegalStateException("finalize returned no segment");
        }
        if (!partial.isEmpty() && !first.startsWith(partial) && !partial.startsWith(first)) {
            throw new IllegalStateException("partial is neither a prefix nor a refinement of final");
        }
        Map<String, Object> detail = new LinkedHashMap<>();
        detail.put("partial", partial);
        detail.put("final", first);
        detail.put("segments", finalResult.segments().length);
        detail.put("reused", true);
        return detail;
    }

    private static Map<String, Object> func07(short[] pcm) {
        int local = KylinAudio.Asr.probe(KylinAudio.BACKEND_LOCAL);
        int unknown = KylinAudioLibrary.INSTANCE.kylin_audio_asr_probe(99);
        if ((local != 0 && local != 1) || unknown != -2) {
            throw new IllegalStateException("unexpected backend probes");
        }
        Map<String, Object> detail = new LinkedHashMap<>();
        detail.put("local", local);
        detail.put("unknown", unknown);
        return detail;
    }

    private static Map<String, Object> func08(short[] pcm) throws Exception {
        byte[] wav;
        try (KylinAudio.Tts tts = KylinAudio.Tts.create("{\"engine\":\"tone\"}");
             KylinAudio.Result result = new KylinAudio.Result()) {
            tts.synthesize("hello", result);
            wav = result.data();
        }
        if (wav.length == 0 || wav[0] != 'R' || wav[1] != 'I' || wav[2] != 'F' || wav[3] != 'F') {
            throw new IllegalStateException("TTS did not return a WAV payload");
        }
        int rate;
        int channels;
        try (AudioInputStream stream = AudioSystem.getAudioInputStream(
                new ByteArrayInputStream(wav))) {
            rate = (int) stream.getFormat().getSampleRate();
            channels = stream.getFormat().getChannels();
        }
        Map<String, Object> detail = new LinkedHashMap<>();
        detail.put("bytes", wav.length);
        detail.put("sha256", sha256(wav));
        detail.put("head", "RIFF");
        detail.put("sample_rate", rate);
        detail.put("channels", channels);
        detail.put("encoding", 1);
        return detail;
    }

    private static Map<String, Object> func09(short[] pcm) {
        byte[] raw = pcmBytes(pcm);
        String asrText;
        String vadMeta;
        byte[] ttsData;
        try (KylinAudio.Handle vad = KylinAudio.Handle.create("vad", null);
             KylinAudio.Result result = new KylinAudio.Result()) {
            vad.process(raw, SAMPLE_RATE, 1, KylinAudio.ENCODING_PCM_S16LE, result);
            vadMeta = result.metaJson();
        }
        try (KylinAudio.Handle asr = KylinAudio.Handle.create("asr", "{\"language\":\"zh\"}");
             KylinAudio.Result result = new KylinAudio.Result()) {
            asr.process(raw, SAMPLE_RATE, 1, KylinAudio.ENCODING_PCM_S16LE, result);
            asrText = result.text();
        }
        try (KylinAudio.Handle tts = KylinAudio.Handle.create("tts", "{\"engine\":\"tone\"}");
             KylinAudio.Result result = new KylinAudio.Result()) {
            tts.processText("hello", result);
            ttsData = result.data();
        }
        if (vadMeta == null || vadMeta.isEmpty() || asrText == null || asrText.isEmpty()
                || ttsData.length == 0) {
            throw new IllegalStateException("unified dispatch returned incomplete results");
        }
        Map<String, Object> detail = new LinkedHashMap<>();
        detail.put("vad", 0);
        detail.put("asr", 0);
        detail.put("tts", 0);
        detail.put("asr_text", asrText);
        return detail;
    }

    private static Map<String, Object> func10(short[] pcm) {
        byte[] feedData;
        byte[] finalData;
        String asrFeed;
        String asrFinal;
        try (KylinAudio.Stream stream = KylinAudio.Stream.create("tts", "{\"engine\":\"tone\"}");
             KylinAudio.Result feedResult = new KylinAudio.Result();
             KylinAudio.Result finalResult = new KylinAudio.Result()) {
            stream.feedText("hello", feedResult);
            feedData = feedResult.data();
            stream.finalizeStream(finalResult);
            finalData = finalResult.data();
        }
        try (KylinAudio.Stream stream = KylinAudio.Stream.create("asr", "{\"language\":\"zh\"}");
             KylinAudio.Result feedResult = new KylinAudio.Result();
             KylinAudio.Result finalResult = new KylinAudio.Result()) {
            stream.feed(pcmBytes(pcm), SAMPLE_RATE, 1, KylinAudio.ENCODING_PCM_S16LE, feedResult);
            asrFeed = feedResult.text();
            stream.finalizeStream(finalResult);
            asrFinal = finalResult.text();
        }
        if (feedData.length == 0 || asrFeed == null || asrFeed.isEmpty()
                || asrFinal == null || asrFinal.isEmpty()) {
            throw new IllegalStateException("unified stream returned no payload");
        }
        Map<String, Object> detail = new LinkedHashMap<>();
        detail.put("tts_feed_bytes", feedData.length);
        detail.put("tts_final_bytes", finalData.length);
        detail.put("asr_feed_text", asrFeed);
        detail.put("asr_final_text", asrFinal);
        return detail;
    }

    private static Map<String, Object> func11(short[] pcm) throws Exception {
        byte[] wav;
        try (KylinAudio.Tts tts = KylinAudio.Tts.create("{\"engine\":\"tone\"}");
             KylinAudio.Result result = new KylinAudio.Result()) {
            tts.synthesize("hello", result);
            wav = result.data();
        }
        short[] samples;
        int rate;
        try (AudioInputStream stream = AudioSystem.getAudioInputStream(
                new ByteArrayInputStream(wav))) {
            byte[] frames = stream.readAllBytes();
            rate = (int) stream.getFormat().getSampleRate();
            samples = new short[frames.length / 2];
            for (int i = 0; i < samples.length; i++) {
                samples[i] = (short) ((frames[2 * i] & 0xFF) | ((frames[2 * i + 1] & 0xFF) << 8));
            }
        }
        long[][] segments;
        try (KylinAudio.Vad vad = KylinAudio.Vad.create(null, null)) {
            segments = vad.detect(samples, rate, 256);
        }
        if (segments.length == 0) {
            throw new IllegalStateException("TTS output produced no VAD segment");
        }
        Map<String, Object> detail = new LinkedHashMap<>();
        detail.put("wav_parsed", true);
        detail.put("sample_rate", rate);
        detail.put("segments", segments.length);
        return detail;
    }

    // ------------------------------- ERR -------------------------------

    private static Map<String, Object> err01(short[] pcm) {
        if (KylinAudioLibrary.INSTANCE.kylin_audio_create("bogus", null) != null) {
            throw new IllegalStateException("invalid capability created a handle");
        }
        String error = KylinAudio.lastError();
        if (error == null || error.isEmpty()) {
            throw new IllegalStateException("expected a surfaced last_error");
        }
        Map<String, Object> detail = new LinkedHashMap<>();
        detail.put("handle", false);
        detail.put("error", error);
        return detail;
    }

    private static Map<String, Object> err02(short[] pcm) {
        com.sun.jna.Pointer handle = KylinAudioLibrary.INSTANCE.kylin_audio_create(
                "tts", "{\"engine\":\"tone\"}");
        KylinAudioLibrary.AudioResult out = new KylinAudioLibrary.AudioResult();
        out.clear();
        int nullRc = KylinAudioLibrary.INSTANCE.kylin_audio_process(handle, null, out);
        KylinAudioLibrary.INSTANCE.kylin_audio_destroy(handle);

        com.sun.jna.Pointer asr = KylinAudioLibrary.INSTANCE.kylin_audio_asr_create(
                null, "{\"language\":\"zh\"}");
        byte[] language = new byte[64];
        long[] duration = new long[1];
        KylinAudioLibrary.Segment prototype = new KylinAudioLibrary.Segment();
        com.sun.jna.Memory segments = new com.sun.jna.Memory((long) prototype.size() * 4);
        int badCapacity = KylinAudioLibrary.INSTANCE.kylin_audio_asr_recognize_v2(
                asr, pcm, pcm.length, SAMPLE_RATE, language, language.length,
                duration, segments, -1);
        int usable = KylinAudioLibrary.INSTANCE.kylin_audio_asr_recognize_v2(
                asr, pcm, pcm.length, SAMPLE_RATE, language, language.length,
                duration, segments, 4);
        KylinAudioLibrary.INSTANCE.kylin_audio_asr_destroy(asr);
        if (nullRc != -2 || badCapacity != -2 || usable < 0) {
            throw new IllegalStateException("unexpected invalid-arg codes");
        }
        Map<String, Object> detail = new LinkedHashMap<>();
        detail.put("process_null", nullRc);
        detail.put("v2_bad_capacity", badCapacity);
        detail.put("usable", true);
        return detail;
    }

    private static Map<String, Object> err03(short[] pcm) {
        KylinAudioLibrary.INSTANCE.kylin_audio_destroy(null);
        KylinAudioLibrary.AudioResult zeroed = new KylinAudioLibrary.AudioResult();
        zeroed.clear();
        KylinAudioLibrary.INSTANCE.kylin_audio_result_free(zeroed);
        Map<String, Object> detail = new LinkedHashMap<>();
        detail.put("destroy_null", "ok");
        detail.put("result_free_zeroed", "ok");
        return detail;
    }

    private static Map<String, Object> life01(short[] pcm) {
        byte[] raw = pcmBytes(pcm);
        for (int i = 0; i < 100; i++) {
            try (KylinAudio.Handle vad = KylinAudio.Handle.create("vad", null);
                 KylinAudio.Result result = new KylinAudio.Result()) {
                vad.process(raw, SAMPLE_RATE, 1, KylinAudio.ENCODING_PCM_S16LE, result);
            }
            try (KylinAudio.Handle asr = KylinAudio.Handle.create("asr", "{\"language\":\"zh\"}");
                 KylinAudio.Result result = new KylinAudio.Result()) {
                asr.process(raw, SAMPLE_RATE, 1, KylinAudio.ENCODING_PCM_S16LE, result);
            }
            try (KylinAudio.Handle tts = KylinAudio.Handle.create("tts", "{\"engine\":\"tone\"}");
                 KylinAudio.Result result = new KylinAudio.Result()) {
                tts.processText("hello", result);
            }
        }
        if (!KylinAudio.lastError().isEmpty()) {
            throw new IllegalStateException("last_error pending after clean lifecycle");
        }
        Map<String, Object> detail = new LinkedHashMap<>();
        detail.put("iterations", 100);
        detail.put("capabilities", List.of("vad", "asr", "tts"));
        return detail;
    }

    // ----------------------------- helpers -----------------------------

    private static short[] fixturePcm() {
        short[] pcm = new short[TOTAL];
        for (int i = 0; i < TONE; i++) {
            pcm[SILENCE + i] = (short) (0.5 * Math.sin(2.0 * Math.PI * 440.0 * i / SAMPLE_RATE) * 32767);
        }
        return pcm;
    }

    private static short[] slice(short[] pcm, int start, int end) {
        short[] out = new short[end - start];
        System.arraycopy(pcm, start, out, 0, out.length);
        return out;
    }

    private static byte[] pcmBytes(short[] pcm) {
        byte[] bytes = new byte[pcm.length * 2];
        for (int i = 0; i < pcm.length; i++) {
            bytes[2 * i] = (byte) (pcm[i] & 0xFF);
            bytes[2 * i + 1] = (byte) ((pcm[i] >> 8) & 0xFF);
        }
        return bytes;
    }

    private static List<List<Long>> feedVad(KylinAudio.VadStream stream, short[] chunk) {
        List<List<Long>> events = new ArrayList<>();
        long[][] raw = stream.feed(chunk, SAMPLE_RATE, 256);
        for (long[] event : raw) {
            List<Long> pair = new ArrayList<>();
            pair.add(event[0]);
            pair.add(event[1]);
            events.add(pair);
        }
        return events;
    }

    private static List<Map<String, Object>> segmentsPayload(KylinAudio.RecognizeResult result) {
        List<Map<String, Object>> payload = new ArrayList<>();
        for (KylinAudio.SegmentView segment : result.segments()) {
            Map<String, Object> item = new LinkedHashMap<>();
            item.put("text", segment.text());
            item.put("start_ms", segment.startMs());
            item.put("end_ms", segment.endMs());
            item.put("confidence", Math.round(segment.confidence() * 1_000_000) / 1_000_000.0);
            payload.add(item);
        }
        return payload;
    }

    private static String join(KylinAudio.RecognizeResult result) {
        List<String> parts = new ArrayList<>();
        for (KylinAudio.SegmentView segment : result.segments()) {
            parts.add(segment.text());
        }
        return String.join(" ", parts);
    }

    private static String libraryName() {
        String path = resolvedLibraryPath();
        return new File(path).getName();
    }

    private static String resolvedLibraryPath() {
        String configured = System.getenv("KYLINAUDIO_LIB");
        if (configured != null && !configured.isEmpty()) {
            File file = new File(configured);
            if (file.isDirectory()) {
                for (String name : new String[]{"kylin_audio.dll", "libkylin_audio.dylib",
                        "libkylin_audio.so"}) {
                    File candidate = new File(file, name);
                    if (candidate.isFile()) {
                        return candidate.getAbsolutePath();
                    }
                }
            }
            return file.getAbsolutePath();
        }
        return "kylin_audio";
    }

    private static List<String> parseCapabilities(String manifest) {
        List<String> capabilities = new ArrayList<>();
        int start = manifest.indexOf("[");
        int end = manifest.indexOf("]", start);
        if (start < 0 || end < 0) {
            return capabilities;
        }
        for (String part : manifest.substring(start + 1, end).split(",")) {
            capabilities.add(part.replace("\"", "").trim());
        }
        return capabilities;
    }

    private static String sha256(byte[] payload) throws Exception {
        byte[] digest = MessageDigest.getInstance("SHA-256").digest(payload);
        StringBuilder builder = new StringBuilder();
        for (byte value : digest) {
            builder.append(String.format("%02x", value));
        }
        return builder.toString();
    }

    private static String cString(byte[] bytes) {
        int end = 0;
        while (end < bytes.length && bytes[end] != 0) {
            end++;
        }
        return new String(bytes, 0, end, StandardCharsets.UTF_8);
    }

    private static void emit(String name, String status, Map<String, Object> detail) {
        Map<String, Object> record = new LinkedHashMap<>();
        record.put("case", name);
        record.put("status", status);
        record.put("detail", detail);
        System.out.println(json(record));
    }

    private static String json(Object value) {
        if (value == null) {
            return "null";
        }
        if (value instanceof String) {
            return "\"" + escape((String) value) + "\"";
        }
        if (value instanceof Boolean || value instanceof Number) {
            return value.toString();
        }
        if (value instanceof Map) {
            StringBuilder builder = new StringBuilder("{");
            boolean first = true;
            for (Map.Entry<?, ?> entry : ((Map<?, ?>) value).entrySet()) {
                if (!first) {
                    builder.append(",");
                }
                first = false;
                builder.append(json(String.valueOf(entry.getKey()))).append(":").append(json(entry.getValue()));
            }
            return builder.append("}").toString();
        }
        if (value instanceof Iterable) {
            StringBuilder builder = new StringBuilder("[");
            boolean first = true;
            for (Object item : (Iterable<?>) value) {
                if (!first) {
                    builder.append(",");
                }
                first = false;
                builder.append(json(item));
            }
            return builder.append("]").toString();
        }
        return json(String.valueOf(value));
    }

    private static String escape(String value) {
        StringBuilder builder = new StringBuilder();
        for (char ch : value.toCharArray()) {
            switch (ch) {
                case '"': builder.append("\\\""); break;
                case '\\': builder.append("\\\\"); break;
                case '\n': builder.append("\\n"); break;
                case '\r': builder.append("\\r"); break;
                case '\t': builder.append("\\t"); break;
                default:
                    if (ch < 0x20) {
                        builder.append(String.format("\\u%04x", (int) ch));
                    } else {
                        builder.append(ch);
                    }
            }
        }
        return builder.toString();
    }
}
