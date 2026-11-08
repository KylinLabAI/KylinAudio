// Thin plain-C example binding for libkylin_audio (KylinAudio C ABI).
// Delegates all recognition/synthesis to the core; contains no audio logic.
#include "kylin_audio.h"
#include <stdio.h>
#include <stdlib.h>
#include <string.h>

static int report_error(const char* what, int code) {
    char err[1024] = {0};
    kylin_audio_last_error(err, sizeof(err));
    fprintf(stderr, "%s error %d: %s\n", what, code, err);
    return 1;
}

int main(int argc, char** argv) {
    // Capability discovery: what this binary can do and which engines back it.
    printf("capabilities: %s\n", kylin_audio_capabilities());
    const char* caps[] = {"vad", "asr", "tts"};
    for (size_t i = 0; i < sizeof(caps) / sizeof(caps[0]); i++) {
        printf("probe %s -> %d\n", caps[i], kylin_audio_probe(caps[i]));
    }

    // Unified capability API: one handle kind, text in / WAV out for TTS.
    KylinAudioHandle* tts = kylin_audio_create("tts", "{\"engine\":\"auto\",\"sample_rate\":16000}");
    if (!tts) return report_error("kylin_audio_create(\"tts\")", -1);
    KylinAudioResult out;
    memset(&out, 0, sizeof(out));
    int tts_rc = kylin_audio_tts_synthesize(tts, "Hello from the KylinAudio C example.", &out);
    if (tts_rc < 0) {
        report_error("kylin_audio_tts_synthesize", tts_rc);
    } else {
        int is_wav = out.bytes >= 4 && out.data && memcmp(out.data, "RIFF", 4) == 0;
        printf("tts: %zu bytes, %u Hz, %u ch, encoding=%u, wav=%d\n", out.bytes,
               out.sample_rate, out.channels, out.encoding, is_wav);
    }
    kylin_audio_result_free(&out);
    kylin_audio_destroy(tts);

    // Typed ASR convenience surface (unchanged contract).
    const char* model_path = argc > 1 ? argv[1] : NULL;
    KylinAudioAsrHandle* asr = kylin_audio_asr_create(model_path, "{\"language\":\"zh\"}");
    if (!asr) return report_error("kylin_audio_asr_create", -1);

    // Feed 16-bit PCM @ 16000 Hz; read back an AsrResult (v2 contract).
    short* pcm = NULL;  // load your WAV PCM here
    int n = 0, sample_rate = 16000;
    char lang[64] = {0};
    long long duration_ms = 0;
    KylinSegment segs[64];
    int cnt = 0;
    if (n > 0) {
        cnt = kylin_audio_asr_recognize_v2(asr, pcm, n, sample_rate, lang, 64, &duration_ms, segs, 64);
    }
    if (cnt < 0) {
        report_error("kylin_audio_asr_recognize_v2", cnt);
    } else if (n == 0) {
        printf("asr: no PCM supplied — wire up your own 16 kHz int16 buffer here\n");
    } else {
        for (int i = 0; i < cnt; i++) {
            printf("[%.2f-%.2f] %s (%.2f)\n", segs[i].start_ms / 1000.0,
                   segs[i].end_ms / 1000.0, segs[i].text, segs[i].confidence);
        }
    }

    kylin_audio_asr_destroy(asr);
    return 0;
}
