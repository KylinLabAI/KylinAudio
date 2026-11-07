/* KylinAudio C example — uses the C ABI directly (no wrapper). */
#define _USE_MATH_DEFINES
#include <stdio.h>
#include <stdlib.h>
#include <stdint.h>
#include <math.h>
#include "kylin_audio.h"

static int16_t *gen_pcm(int sr, float seconds, float freq, float amp, int *nout) {
    int n = (int)(sr * seconds);
    int16_t *p = (int16_t *)malloc((size_t)n * sizeof(int16_t));
    for (int i = 0; i < n; i++) {
        float t = (float)i / sr;
        p[i] = (int16_t)(amp * sinf(2.0f * (float)M_PI * freq * t) * 32767.0f);
    }
    *nout = n;
    return p;
}

int main(void) {
    int sr = 16000;
    int n1 = 0, n2 = 0, n3 = 0;
    int16_t *sil_a = gen_pcm(sr, 1.0f, 440.0f, 0.0f, &n1);
    int16_t *tone  = gen_pcm(sr, 0.8f, 440.0f, 0.5f, &n2);
    int16_t *sil_b = gen_pcm(sr, 0.5f, 440.0f, 0.0f, &n3);

    int total = n1 + n2 + n3;
    int16_t *pcm = (int16_t *)malloc((size_t)total * sizeof(int16_t));
    for (int i = 0; i < n1; i++) pcm[i] = sil_a[i];
    for (int i = 0; i < n2; i++) pcm[n1 + i] = tone[i];
    for (int i = 0; i < n3; i++) pcm[n1 + n2 + i] = sil_b[i];

    KylinAudioAsrHandle *h = kylin_audio_asr_create(NULL, NULL);
    if (!h) { fprintf(stderr, "kylin_audio_asr_create failed\n"); return 1; }

    char buf[4096];
    float conf = 0.0f;
    int rc = kylin_audio_asr_recognize_stream(h, pcm, total, sr, buf, sizeof(buf), NULL, 0, &conf);
    if (rc != 0) { fprintf(stderr, "recognize_stream error %d\n", rc); return 1; }
    printf("KylinAudio(C): text=%s conf=%.2f\n", buf, conf);

    /* Unified capability manifest + TTS through the same handle contract. */
    printf("KylinAudio(C): capabilities=%s\n", kylin_audio_capabilities());
    printf("KylinAudio(C): probe(tts)=%d\n", kylin_audio_probe("tts"));

    KylinAudioHandle *tts = kylin_audio_create("tts", "{\"engine\":\"tone\",\"sample_rate\":16000}");
    if (!tts) { fprintf(stderr, "kylin_audio_create(tts) failed\n"); return 1; }
    KylinAudioResult result = {0};
    rc = kylin_audio_process_text(tts, "hello", &result);
    if (rc != 0 || result.bytes == 0) {
        fprintf(stderr, "kylin_audio_process_text error %d: %s\n", rc, kylin_audio_last_error(buf, sizeof(buf)) == 0 ? buf : "");
        return 1;
    }
    printf("KylinAudio(C): tts wav bytes=%zu sr=%u encoding=%u\n",
           result.bytes, result.sample_rate, result.encoding);
    kylin_audio_result_free(&result);
    kylin_audio_destroy(tts);

    kylin_audio_asr_destroy(h);
    free(pcm); free(sil_a); free(tone); free(sil_b);
    return 0;
}
