// Thin plain-C example binding for libkylin_audio (KylinAudio C ABI).
// Delegates all recognition to the core; contains no recognition logic.
#include "kylin_audio.h"
#include <stdio.h>
#include <stdlib.h>
#include <string.h>

int main(int argc, char** argv) {
    const char* model_path = argc > 1 ? argv[1] : NULL;
    void* asr = kylin_audio_asr_create(model_path, "{\"language\":\"zh\"}");
    if (!asr) {
        char err[1024] = {0};
        kylin_audio_last_error(err, sizeof(err));
        fprintf(stderr, "kylin_audio_asr_create failed: %s\n", err);
        return 1;
    }

    // Feed 16-bit PCM @ 16000 Hz; read back an AsrResult (v2 contract).
    short* pcm = NULL;  // load your WAV PCM here
    int n = 0, sample_rate = 16000;
    char lang[64] = {0};
    long long duration_ms = 0;
    KylinSegment segs[64];
    int cnt = kylin_audio_asr_recognize_v2(asr, pcm, n, sample_rate, lang, 64, &duration_ms, segs, 64);
    if (cnt < 0) {
        char err[1024] = {0};
        kylin_audio_last_error(err, sizeof(err));
        fprintf(stderr, "kylin_audio_asr_recognize_v2 error %d: %s\n", cnt, err);
    } else {
        for (int i = 0; i < cnt; i++) {
            printf("[%.2f-%.2f] %s (%.2f)\n", segs[i].start_ms / 1000.0,
                   segs[i].end_ms / 1000.0, segs[i].text, segs[i].confidence);
        }
    }

    kylin_audio_asr_destroy(asr);
    return 0;
}
