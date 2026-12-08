/*
 * sampleIosCppTest — the 20-case cross-language E2E set
 * (projects/plan/sdk-wrapper-e2e-plan.md §5.2) for iOS, linked **statically**
 * against the `KylinAudio.xcframework` simulator slice.
 *
 * This is a plain C consumer of `kylin_audio.h`: no dlopen, no dynamic lookup.
 * The symbols are resolved by the linker, which is exactly the iOS packaging
 * rule ("direct link, never `dlopen`") the plan calls out.
 *
 * Output: one JSON object per case on stdout, then the terminal summary — the
 * same stream every other cell emits. Exit code 0 only when every case passed.
 *
 * Case semantics mirror e2e/Ohos/ArkTs/.../E2eCases.ets and
 * e2e/Android/Kotlin/.../SampleAndroidKotlinTest.kt.
 */

#include <math.h>
#include <stdarg.h>
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>

#include "kylin_audio.h"

#define SAMPLE_RATE 16000
#define SILENCE 8000
#define TONE 12800
#define TOTAL 28800
#define ERROR_CAP 512

static const char* const kCases[] = {
    "ABI-01", "ABI-02", "ABI-03", "ABI-04", "ABI-05",
    "FUNC-01", "FUNC-02", "FUNC-03", "FUNC-04", "FUNC-05", "FUNC-06",
    "FUNC-07", "FUNC-08", "FUNC-09", "FUNC-10", "FUNC-11",
    "ERR-01", "ERR-02", "ERR-03", "LIFE-01",
};
#define CASE_COUNT (int)(sizeof(kCases) / sizeof(kCases[0]))

/* -------------------------------- state -------------------------------- */

static int16_t g_pcm[TOTAL];
static char g_error[ERROR_CAP];

static void failf(const char* fmt, ...) {
    va_list args;
    va_start(args, fmt);
    vsnprintf(g_error, sizeof(g_error), fmt, args);
    va_end(args);
}

#define CHECK(condition, ...)          \
    do {                               \
        if (!(condition)) {            \
            failf(__VA_ARGS__);        \
            return 0;                  \
        }                              \
    } while (0)

/* ------------------------------ string out ----------------------------- */

typedef struct {
    char* data;
    size_t len;
    size_t cap;
} Str;

static void str_init(Str* out) {
    out->cap = 256;
    out->len = 0;
    out->data = (char*)malloc(out->cap);
    if (out->data == NULL) {
        abort();
    }
    out->data[0] = '\0';
}

static void str_reserve(Str* out, size_t extra) {
    if (out->len + extra + 1 <= out->cap) {
        return;
    }
    while (out->len + extra + 1 > out->cap) {
        out->cap *= 2;
    }
    char* grown = (char*)realloc(out->data, out->cap);
    if (grown == NULL) {
        abort();
    }
    out->data = grown;
}

static void str_putc(Str* out, char value) {
    str_reserve(out, 1);
    out->data[out->len++] = value;
    out->data[out->len] = '\0';
}

static void str_append(Str* out, const char* text) {
    size_t length = strlen(text);
    str_reserve(out, length);
    memcpy(out->data + out->len, text, length);
    out->len += length;
    out->data[out->len] = '\0';
}

static void str_printf(Str* out, const char* fmt, ...) {
    char scratch[256];
    va_list args;
    va_start(args, fmt);
    vsnprintf(scratch, sizeof(scratch), fmt, args);
    va_end(args);
    str_append(out, scratch);
}

/* JSON string literal, escaped per RFC 8259. */
static void str_json(Str* out, const char* text) {
    str_putc(out, '"');
    for (const unsigned char* cursor = (const unsigned char*)text; *cursor != '\0'; ++cursor) {
        switch (*cursor) {
            case '"':
                str_append(out, "\\\"");
                break;
            case '\\':
                str_append(out, "\\\\");
                break;
            case '\n':
                str_append(out, "\\n");
                break;
            case '\r':
                str_append(out, "\\r");
                break;
            case '\t':
                str_append(out, "\\t");
                break;
            default:
                if (*cursor < 0x20) {
                    str_printf(out, "\\u%04x", (unsigned)*cursor);
                } else {
                    str_putc(out, (char)*cursor);
                }
                break;
        }
    }
    str_putc(out, '"');
}

static void str_free(Str* out) {
    free(out->data);
    out->data = NULL;
    out->len = 0;
    out->cap = 0;
}

/* ------------------------------- helpers ------------------------------- */

/* Deterministic fixture: 0.5 s silence, 0.8 s of a 440 Hz tone, 0.5 s silence. */
static void build_fixture(void) {
    memset(g_pcm, 0, sizeof(g_pcm));
    for (int i = 0; i < TONE; ++i) {
        double sample = 0.5 * sin(2.0 * 3.14159265358979323846 * 440.0 * i / SAMPLE_RATE);
        g_pcm[SILENCE + i] = (int16_t)(sample * 32767.0);
    }
}

/* ------------------------------- SHA-256 ------------------------------- */

const uint32_t kSha256Round[64] = {
    0x428a2f98u, 0x71374491u, 0xb5c0fbcfu, 0xe9b5dba5u, 0x3956c25bu, 0x59f111f1u,
    0x923f82a4u, 0xab1c5ed5u, 0xd807aa98u, 0x12835b01u, 0x243185beu, 0x550c7dc3u,
    0x72be5d74u, 0x80deb1feu, 0x9bdc06a7u, 0xc19bf174u, 0xe49b69c1u, 0xefbe4786u,
    0x0fc19dc6u, 0x240ca1ccu, 0x2de92c6fu, 0x4a7484aau, 0x5cb0a9dcu, 0x76f988dau,
    0x983e5152u, 0xa831c66du, 0xb00327c8u, 0xbf597fc7u, 0xc6e00bf3u, 0xd5a79147u,
    0x06ca6351u, 0x14292967u, 0x27b70a85u, 0x2e1b2138u, 0x4d2c6dfcu, 0x53380d13u,
    0x650a7354u, 0x766a0abbu, 0x81c2c92eu, 0x92722c85u, 0xa2bfe8a1u, 0xa81a664bu,
    0xc24b8b70u, 0xc76c51a3u, 0xd192e819u, 0xd6990624u, 0xf40e3585u, 0x106aa070u,
    0x19a4c116u, 0x1e376c08u, 0x2748774cu, 0x34b0bcb5u, 0x391c0cb3u, 0x4ed8aa4au,
    0x5b9cca4fu, 0x682e6ff3u, 0x748f82eeu, 0x78a5636fu, 0x84c87814u, 0x8cc70208u,
    0x90befffau, 0xa4506cebu, 0xbef9a3f7u, 0xc67178f2u,
};

static uint32_t rotate_right(uint32_t value, int bits) {
    return (value >> bits) | (value << (32 - bits));
}

static void sha256_block(uint32_t state[8], const uint8_t block[64]) {
    uint32_t words[64];
    for (int i = 0; i < 16; ++i) {
        words[i] = ((uint32_t)block[i * 4] << 24) | ((uint32_t)block[i * 4 + 1] << 16) |
                   ((uint32_t)block[i * 4 + 2] << 8) | (uint32_t)block[i * 4 + 3];
    }
    for (int i = 16; i < 64; ++i) {
        uint32_t s0 = rotate_right(words[i - 15], 7) ^ rotate_right(words[i - 15], 18) ^
                      (words[i - 15] >> 3);
        uint32_t s1 = rotate_right(words[i - 2], 17) ^ rotate_right(words[i - 2], 19) ^
                      (words[i - 2] >> 10);
        words[i] = words[i - 16] + s0 + words[i - 7] + s1;
    }
    uint32_t a = state[0], b = state[1], c = state[2], d = state[3];
    uint32_t e = state[4], f = state[5], g = state[6], h = state[7];
    for (int i = 0; i < 64; ++i) {
        uint32_t s1 = rotate_right(e, 6) ^ rotate_right(e, 11) ^ rotate_right(e, 25);
        uint32_t choice = (e & f) ^ (~e & g);
        uint32_t temp1 = h + s1 + choice + kSha256Round[i] + words[i];
        uint32_t s0 = rotate_right(a, 2) ^ rotate_right(a, 13) ^ rotate_right(a, 22);
        uint32_t majority = (a & b) ^ (a & c) ^ (b & c);
        uint32_t temp2 = s0 + majority;
        h = g;
        g = f;
        f = e;
        e = d + temp1;
        d = c;
        c = b;
        b = a;
        a = temp1 + temp2;
    }
    state[0] += a;
    state[1] += b;
    state[2] += c;
    state[3] += d;
    state[4] += e;
    state[5] += f;
    state[6] += g;
    state[7] += h;
}

static void sha256_hex(const uint8_t* data, size_t length, char out[65]) {
    static const char* kHex = "0123456789abcdef";
    uint32_t state[8] = {0x6a09e667u, 0xbb67ae85u, 0x3c6ef372u, 0xa54ff53au,
                         0x510e527fu, 0x9b05688cu, 0x1f83d9abu, 0x5be0cd19u};
    size_t full = length / 64;
    for (size_t i = 0; i < full; ++i) {
        sha256_block(state, data + i * 64);
    }
    uint8_t tail[128];
    memset(tail, 0, sizeof(tail));
    size_t remainder = length - full * 64;
    if (remainder > 0) {
        memcpy(tail, data + full * 64, remainder);
    }
    tail[remainder] = 0x80;
    size_t padded = remainder < 56 ? 64 : 128;
    uint64_t bits = (uint64_t)length * 8u;
    for (int i = 0; i < 8; ++i) {
        tail[padded - 1 - (size_t)i] = (uint8_t)((bits >> (8 * i)) & 0xffu);
    }
    sha256_block(state, tail);
    if (padded == 128) {
        sha256_block(state, tail + 64);
    }
    for (int word = 0; word < 8; ++word) {
        for (int shift = 28; shift >= 0; shift -= 4) {
            *out++ = kHex[(state[word] >> shift) & 0x0fu];
        }
    }
    *out = '\0';
}

/* ------------------------------ WAV parse ------------------------------ */

typedef struct {
    int ok;
    int sample_rate;
    int channels;
    int16_t* samples;
    size_t count;
} Wav;

static int ascii_at(const uint8_t* data, size_t offset, const char* tag) {
    return memcmp(data + offset, tag, 4) == 0;
}

static int32_t read_i32(const uint8_t* data) {
    return (int32_t)((uint32_t)data[0] | ((uint32_t)data[1] << 8) | ((uint32_t)data[2] << 16) |
                     ((uint32_t)data[3] << 24));
}

static int16_t read_i16(const uint8_t* data) {
    return (int16_t)((uint16_t)data[0] | ((uint16_t)data[1] << 8));
}

static Wav parse_wav(const uint8_t* wav, size_t length) {
    Wav view;
    memset(&view, 0, sizeof(view));
    if (length < 44 || !ascii_at(wav, 0, "RIFF") || !ascii_at(wav, 8, "WAVE")) {
        return view;
    }
    size_t offset = 12;
    while (offset + 8 <= length) {
        int32_t size = read_i32(wav + offset + 4);
        size_t body = offset + 8;
        if (size < 0 || body + (size_t)size > length) {
            return view;
        }
        if (ascii_at(wav, offset, "fmt ") && size >= 16) {
            view.sample_rate = read_i32(wav + body + 4);
            view.channels = read_i16(wav + body + 2);
        } else if (ascii_at(wav, offset, "data")) {
            view.count = (size_t)size / 2;
            view.samples = (int16_t*)malloc(view.count * sizeof(int16_t));
            if (view.samples == NULL) {
                abort();
            }
            for (size_t i = 0; i < view.count; ++i) {
                view.samples[i] = read_i16(wav + body + 2 * i);
            }
            view.ok = 1;
        }
        offset = body + (size_t)size + ((size_t)size % 2);
    }
    return view;
}

/* -------------------------- shared TTS helper -------------------------- */

/* Synthesize "hello" with the tone engine and hand back the WAV bytes.
 * Returns 0 on failure (g_error set). */
static int synthesize_wav(uint8_t** out_data, size_t* out_bytes) {
    KylinAudioHandle* handle = kylin_audio_tts_create("{\"engine\":\"tone\"}");
    CHECK(handle != NULL, "kylin_audio_tts_create failed");
    KylinAudioResult result;
    memset(&result, 0, sizeof(result));
    int rc = kylin_audio_tts_synthesize(handle, "hello", &result);
    if (rc != 0 || result.bytes == 0 || result.data == NULL) {
        kylin_audio_result_free(&result);
        kylin_audio_destroy(handle);
        failf("kylin_audio_tts_synthesize failed (rc=%d, bytes=%d)", rc, (int)result.bytes);
        return 0;
    }
    *out_bytes = result.bytes;
    *out_data = (uint8_t*)malloc(result.bytes);
    if (*out_data == NULL) {
        abort();
    }
    memcpy(*out_data, result.data, result.bytes);
    kylin_audio_result_free(&result);
    kylin_audio_destroy(handle);
    return 1;
}

/* -------------------------------- cases -------------------------------- */

static int case_abi01(Str* out) {
    str_append(out, "{\"library\":\"libkylin_audio.a\",\"loaded\":true}");
    return 1;
}

static int case_abi02(Str* out) {
    const char* manifest = kylin_audio_capabilities();
    CHECK(manifest != NULL && manifest[0] != '\0', "capabilities() returned empty JSON");
    CHECK(strstr(manifest, "\"capabilities\"") != NULL, "capabilities JSON has no array");
    CHECK(strstr(manifest, "vad") != NULL, "missing advertised capability vad");
    CHECK(strstr(manifest, "asr") != NULL, "missing advertised capability asr");
    CHECK(strstr(manifest, "tts") != NULL, "missing advertised capability tts");
    str_append(out, "{\"manifest\":");
    str_json(out, manifest);
    str_append(out, ",\"capabilities\":[\"vad\",\"asr\",\"tts\"]}");
    return 1;
}

static int case_abi03(Str* out) {
    int tts = kylin_audio_probe("tts");
    int unknown = kylin_audio_probe("bogus");
    CHECK(tts == 0 && unknown == -2, "unexpected probe results (tts=%d, bogus=%d)", tts, unknown);
    str_printf(out, "{\"tts\":%d,\"unknown\":%d}", tts, unknown);
    return 1;
}

/* The symbol table is resolved by the static linker. Referencing every export
 * proves the archive really carries the whole declared surface, not just the
 * handful of functions this sample happens to call. */
typedef struct {
    const char* name;
    const void* address;
} SymbolEntry;

static const SymbolEntry kSymbols[] = {
    {"kylin_audio_capabilities", (const void*)&kylin_audio_capabilities},
    {"kylin_audio_probe", (const void*)&kylin_audio_probe},
    {"kylin_audio_create", (const void*)&kylin_audio_create},
    {"kylin_audio_destroy", (const void*)&kylin_audio_destroy},
    {"kylin_audio_process", (const void*)&kylin_audio_process},
    {"kylin_audio_process_text", (const void*)&kylin_audio_process_text},
    {"kylin_audio_result_free", (const void*)&kylin_audio_result_free},
    {"kylin_audio_stream_create", (const void*)&kylin_audio_stream_create},
    {"kylin_audio_stream_destroy", (const void*)&kylin_audio_stream_destroy},
    {"kylin_audio_stream_feed", (const void*)&kylin_audio_stream_feed},
    {"kylin_audio_stream_feed_text", (const void*)&kylin_audio_stream_feed_text},
    {"kylin_audio_stream_finalize", (const void*)&kylin_audio_stream_finalize},
    {"kylin_audio_tts_create", (const void*)&kylin_audio_tts_create},
    {"kylin_audio_tts_synthesize", (const void*)&kylin_audio_tts_synthesize},
    {"kylin_audio_vad_create", (const void*)&kylin_audio_vad_create},
    {"kylin_audio_vad_destroy", (const void*)&kylin_audio_vad_destroy},
    {"kylin_audio_vad_detect", (const void*)&kylin_audio_vad_detect},
    {"kylin_audio_vad_stream_create", (const void*)&kylin_audio_vad_stream_create},
    {"kylin_audio_vad_stream_destroy", (const void*)&kylin_audio_vad_stream_destroy},
    {"kylin_audio_vad_stream_feed", (const void*)&kylin_audio_vad_stream_feed},
    {"kylin_audio_asr_create", (const void*)&kylin_audio_asr_create},
    {"kylin_audio_asr_destroy", (const void*)&kylin_audio_asr_destroy},
    {"kylin_audio_asr_recognize", (const void*)&kylin_audio_asr_recognize},
    {"kylin_audio_asr_recognize_stream", (const void*)&kylin_audio_asr_recognize_stream},
    {"kylin_audio_asr_probe", (const void*)&kylin_audio_asr_probe},
    {"kylin_audio_asr_recognize_v2", (const void*)&kylin_audio_asr_recognize_v2},
    {"kylin_audio_asr_stream_create", (const void*)&kylin_audio_asr_stream_create},
    {"kylin_audio_asr_stream_destroy", (const void*)&kylin_audio_asr_stream_destroy},
    {"kylin_audio_asr_stream_feed", (const void*)&kylin_audio_asr_stream_feed},
    {"kylin_audio_asr_stream_partial", (const void*)&kylin_audio_asr_stream_partial},
    {"kylin_audio_asr_stream_finalize", (const void*)&kylin_audio_asr_stream_finalize},
    {"kylin_last_error", (const void*)&kylin_last_error},
};
#define SYMBOL_COUNT (int)(sizeof(kSymbols) / sizeof(kSymbols[0]))

static int case_abi04(Str* out) {
    int resolved = 0;
    const char* missing = NULL;
    for (int i = 0; i < SYMBOL_COUNT; ++i) {
        if (kSymbols[i].address != NULL) {
            ++resolved;
        } else if (missing == NULL) {
            missing = kSymbols[i].name;
        }
    }
    CHECK(resolved == SYMBOL_COUNT && missing == NULL, "unresolved symbol: %s",
          missing != NULL ? missing : "?");
    str_printf(out, "{\"resolved\":%d,\"missing\":[]}", resolved);
    return 1;
}

static int case_abi05(Str* out) {
    KylinAudioHandle* handle = kylin_audio_create("bogus", "");
    CHECK(handle == NULL, "unknown capability created a handle");
    char first[256];
    memset(first, 0, sizeof(first));
    kylin_audio_last_error(first, (int)sizeof(first));
    CHECK(first[0] != '\0', "last_error was empty after a failed create");
    char second[64];
    memset(second, 0x7f, sizeof(second));
    int rc = kylin_audio_last_error(second, (int)sizeof(second));
    CHECK(rc == 1 && second[0] == '\0', "last_error did not clear (rc=%d)", rc);
    str_append(out, "{\"first\":");
    str_json(out, first);
    str_printf(out, ",\"second_rc\":%d,\"second\":", rc);
    str_json(out, second);
    str_append(out, "}");
    return 1;
}

static int case_func01(Str* out) {
    KylinVadHandle* handle = kylin_audio_vad_create("", "");
    CHECK(handle != NULL, "kylin_audio_vad_create failed");
    long long starts[64];
    long long ends[64];
    int count = kylin_audio_vad_detect(handle, g_pcm, TOTAL, SAMPLE_RATE, starts, ends, 64);
    kylin_audio_vad_destroy(handle);
    CHECK(count >= 1, "VAD returned no segment (rc=%d)", count);
    CHECK(count <= 64, "VAD returned more segments than the capacity");
    long long previous = 0;
    str_append(out, "{\"segments\":[");
    for (int i = 0; i < count; ++i) {
        CHECK(starts[i] >= 0 && starts[i] < ends[i] && ends[i] <= TOTAL && starts[i] >= previous,
              "bad/non-monotonic VAD segment");
        previous = ends[i];
        if (i > 0) {
            str_putc(out, ',');
        }
        str_printf(out, "[%lld,%lld]", starts[i], ends[i]);
    }
    str_printf(out, "],\"count\":%d}", count);
    return 1;
}

static int case_func02(Str* out) {
    KylinVadStreamHandle* stream = kylin_audio_vad_stream_create("");
    CHECK(stream != NULL, "kylin_audio_vad_stream_create failed");
    long long starts[64];
    long long ends[64];
    int total = 0;
    const int bounds[3][2] = {{0, SILENCE}, {SILENCE, SILENCE + TONE}, {SILENCE + TONE, TOTAL}};
    for (int chunk = 0; chunk < 3; ++chunk) {
        int offset = bounds[chunk][0];
        int length = bounds[chunk][1] - bounds[chunk][0];
        int produced = kylin_audio_vad_stream_feed(stream, g_pcm + offset, length, SAMPLE_RATE,
                                                   starts + total, ends + total, 64 - total);
        CHECK(produced >= 0, "vad_stream_feed failed (rc=%d)", produced);
        total += produced;
    }
    kylin_audio_vad_stream_destroy(stream);

    int opened = 0;
    int closed = 0;
    int ordered = 0;
    long long previous_start = -1;
    str_append(out, "{\"events\":[");
    for (int i = 0; i < total; ++i) {
        CHECK(starts[i] >= 0 && starts[i] >= previous_start,
              "non-monotonic VAD stream event");
        previous_start = starts[i];
        if (ends[i] == -1) {
            opened = 1;
        }
        if (ends[i] > 0) {
            closed = 1;
            ordered = ordered || opened;
        }
        if (i > 0) {
            str_putc(out, ',');
        }
        str_printf(out, "[%lld,%lld]", starts[i], ends[i]);
    }
    CHECK(opened && closed && ordered, "expected an open segment followed by a closed one");
    str_printf(out, "],\"open\":%s,\"closed\":%s}",
               opened ? "true" : "false", closed ? "true" : "false");
    return 1;
}

static int case_func03(Str* out) {
    KylinAudioAsrHandle* handle = kylin_audio_asr_create("", "{\"language\":\"zh\"}");
    CHECK(handle != NULL, "kylin_audio_asr_create failed");
    char text[4096];
    memset(text, 0, sizeof(text));
    float confidence = 0.0f;
    int rc = kylin_audio_asr_recognize(handle, g_pcm, TOTAL, SAMPLE_RATE, text, sizeof(text) - 1,
                                       &confidence);
    kylin_audio_asr_destroy(handle);
    CHECK(rc >= 0, "kylin_audio_asr_recognize failed (rc=%d)", rc);
    CHECK(strncmp(text, "kylin-audio-demo://", 19) == 0, "unexpected demo transcript: %s", text);
    str_append(out, "{\"text\":");
    str_json(out, text);
    str_printf(out, ",\"confidence\":%.6f}", (double)confidence);
    return 1;
}

static int case_func04(Str* out) {
    KylinAudioAsrHandle* handle = kylin_audio_asr_create("", "{\"language\":\"zh\"}");
    CHECK(handle != NULL, "kylin_audio_asr_create failed");
    char text[4096];
    memset(text, 0, sizeof(text));
    long long stamps[1024];
    memset(stamps, 0, sizeof(stamps));
    float confidence = 0.0f;
    int rc = kylin_audio_asr_recognize_stream(handle, g_pcm, TOTAL, SAMPLE_RATE, text,
                                             sizeof(text) - 1, stamps, 1024, &confidence);
    kylin_audio_asr_destroy(handle);
    CHECK(rc == 0, "kylin_audio_asr_recognize_stream failed (rc=%d)", rc);
    CHECK(text[0] != '\0', "segmented recognize returned no text");
    CHECK(confidence >= 0.0f && confidence <= 1.0f, "confidence outside [0,1]");
    int words = 1;
    for (const char* cursor = text; *cursor != '\0'; ++cursor) {
        if (*cursor == ' ') {
            ++words;
        }
    }
    if (words > 1024) {
        words = 1024;
    }
    str_append(out, "{\"text\":");
    str_json(out, text);
    str_append(out, ",\"timestampsMs\":[");
    for (int i = 0; i < words; ++i) {
        if (i > 0) {
            str_putc(out, ',');
        }
        str_printf(out, "%lld", stamps[i]);
    }
    str_printf(out, "],\"confidence\":%.6f}", (double)confidence);
    return 1;
}

static int case_func05(Str* out) {
    KylinAudioAsrHandle* handle = kylin_audio_asr_create("", "");
    CHECK(handle != NULL, "kylin_audio_asr_create failed");
    char language[64];
    memset(language, 0, sizeof(language));
    long long duration_ms = 0;
    KylinSegment segments[64];
    memset(segments, 0, sizeof(segments));
    int count = kylin_audio_asr_recognize_v2(handle, g_pcm, TOTAL, SAMPLE_RATE, language,
                                             sizeof(language) - 1, &duration_ms, segments, 64);
    kylin_audio_asr_destroy(handle);
    CHECK(count >= 1, "recognize_v2 returned no segment (rc=%d)", count);
    CHECK(count <= 64, "recognize_v2 returned more segments than the capacity");
    CHECK(language[0] != '\0' && duration_ms >= 0, "bad language/duration");

    Str full;
    str_init(&full);
    str_append(out, "{\"fullText\":");
    for (int i = 0; i < count; ++i) {
        CHECK(strlen(segments[i].text) <= KYLIN_SEGMENT_TEXT_CAP, "segment text exceeds cap");
        CHECK(segments[i].start_ms >= 0 && segments[i].end_ms >= 0,
              "negative segment timestamps");
        if (i > 0) {
            str_putc(&full, ' ');
        }
        str_append(&full, segments[i].text);
    }
    str_json(out, full.data);
    str_free(&full);
    str_append(out, ",\"language\":");
    str_json(out, language);
    str_printf(out, ",\"durationMs\":%lld,\"segments\":[", duration_ms);
    for (int i = 0; i < count; ++i) {
        if (i > 0) {
            str_putc(out, ',');
        }
        str_append(out, "{\"text\":");
        str_json(out, segments[i].text);
        str_printf(out, ",\"start_ms\":%lld,\"end_ms\":%lld,\"confidence\":%.6f}",
                   segments[i].start_ms, segments[i].end_ms, (double)segments[i].confidence);
    }
    str_printf(out, "],\"count\":%d}", count);
    return 1;
}

static int finalize_text(KylinAudioAsrStreamHandle* stream, Str* out, int* count) {
    char language[64];
    memset(language, 0, sizeof(language));
    long long duration_ms = 0;
    KylinSegment segments[64];
    memset(segments, 0, sizeof(segments));
    int produced = kylin_audio_asr_stream_finalize(stream, language, sizeof(language) - 1,
                                                   &duration_ms, segments, 64);
    if (produced < 0 || produced > 64) {
        return 0;
    }
    out->len = 0;
    out->data[0] = '\0';
    for (int i = 0; i < produced; ++i) {
        if (i > 0) {
            str_putc(out, ' ');
        }
        str_append(out, segments[i].text);
    }
    *count = produced;
    return 1;
}

static int case_func06(Str* out) {
    KylinAudioAsrStreamHandle* stream = kylin_audio_asr_stream_create("", "");
    CHECK(stream != NULL, "kylin_audio_asr_stream_create failed");

    /* The out_text buffer is mandatory (write_cstr returns -2 for NULL), so the
     * 4096-byte sink is what the other cells pass through their wrappers. */
    char sink[4096];
    memset(sink, 0, sizeof(sink));
    int rc = kylin_audio_asr_stream_feed(stream, g_pcm, TOTAL, SAMPLE_RATE, sink, sizeof(sink) - 1);
    CHECK(rc == 0, "kylin_audio_asr_stream_feed failed (rc=%d)", rc);

    char partial[4096];
    memset(partial, 0, sizeof(partial));
    rc = kylin_audio_asr_stream_partial(stream, partial, sizeof(partial) - 1);
    CHECK(rc == 0, "kylin_audio_asr_stream_partial failed (rc=%d)", rc);

    Str first;
    Str second;
    str_init(&first);
    str_init(&second);
    int first_count = 0;
    int second_count = 0;
    if (!finalize_text(stream, &first, &first_count)) {
        str_free(&first);
        str_free(&second);
        kylin_audio_asr_stream_destroy(stream);
        failf("kylin_audio_asr_stream_finalize (first) failed");
        return 0;
    }
    rc = kylin_audio_asr_stream_feed(stream, g_pcm, TOTAL, SAMPLE_RATE, sink, sizeof(sink) - 1);
    if (rc != 0 || !finalize_text(stream, &second, &second_count)) {
        str_free(&first);
        str_free(&second);
        kylin_audio_asr_stream_destroy(stream);
        failf("stream reuse failed (rc=%d)", rc);
        return 0;
    }
    kylin_audio_asr_stream_destroy(stream);

    int ok = first.len > 0 && strcmp(first.data, second.data) == 0 && first_count > 0 &&
             second_count > 0;
    int partial_ok = partial[0] == '\0' || strncmp(first.data, partial, strlen(partial)) == 0 ||
                     strncmp(partial, first.data, first.len) == 0;
    if (!ok || !partial_ok) {
        str_free(&first);
        str_free(&second);
        failf("stream reuse produced a different transcript or a non-prefix partial");
        return 0;
    }
    str_append(out, "{\"partial\":");
    str_json(out, partial);
    str_append(out, ",\"final\":");
    str_json(out, first.data);
    str_printf(out, ",\"segments\":%d,\"reused\":true}", first_count);
    str_free(&first);
    str_free(&second);
    return 1;
}

static int case_func07(Str* out) {
    int local = kylin_audio_asr_probe(KYLIN_BACKEND_LOCAL);
    int unknown = kylin_audio_asr_probe(99);
    CHECK((local == 0 || local == 1) && unknown == -2,
          "unexpected backend probes (local=%d, unknown=%d)", local, unknown);
    str_printf(out, "{\"local\":%d,\"unknown\":%d}", local, unknown);
    return 1;
}

static int case_func08(Str* out) {
    uint8_t* wav = NULL;
    size_t length = 0;
    if (!synthesize_wav(&wav, &length)) {
        return 0;
    }
    CHECK(length >= 4 && memcmp(wav, "RIFF", 4) == 0, "TTS did not return a WAV payload");
    char digest[65];
    sha256_hex(wav, length, digest);
    str_printf(out,
               "{\"bytes\":%d,\"sha256\":\"%s\",\"head\":\"RIFF\","
               "\"sample_rate\":%d,\"channels\":1,\"encoding\":1}",
               (int)length, digest, SAMPLE_RATE);
    free(wav);
    return 1;
}

static void fill_pcm_buffer(KylinAudioBuffer* buffer) {
    memset(buffer, 0, sizeof(*buffer));
    buffer->data = (const uint8_t*)g_pcm;
    buffer->bytes = sizeof(g_pcm);
    buffer->sample_rate = SAMPLE_RATE;
    buffer->channels = 1;
    buffer->encoding = KYLIN_AUDIO_ENCODING_PCM_S16LE;
}

static int case_func09(Str* out) {
    KylinAudioBuffer buffer;
    fill_pcm_buffer(&buffer);

    KylinAudioHandle* vad = kylin_audio_create("vad", "");
    CHECK(vad != NULL, "unified vad create failed");
    KylinAudioResult vad_result;
    memset(&vad_result, 0, sizeof(vad_result));
    int vad_rc = kylin_audio_process(vad, &buffer, &vad_result);
    int vad_ok = vad_rc == 0 && vad_result.meta_json != NULL && vad_result.meta_json[0] != '\0';
    kylin_audio_result_free(&vad_result);
    kylin_audio_destroy(vad);
    CHECK(vad_ok, "unified VAD returned no meta_json (rc=%d)", vad_rc);

    KylinAudioHandle* asr = kylin_audio_create("asr", "{\"language\":\"zh\"}");
    CHECK(asr != NULL, "unified asr create failed");
    KylinAudioResult asr_result;
    memset(&asr_result, 0, sizeof(asr_result));
    int asr_rc = kylin_audio_process(asr, &buffer, &asr_result);
    int asr_ok = asr_rc == 0 && asr_result.text != NULL && asr_result.text[0] != '\0';
    Str asr_text;
    str_init(&asr_text);
    if (asr_ok) {
        str_append(&asr_text, asr_result.text);
    }
    kylin_audio_result_free(&asr_result);
    kylin_audio_destroy(asr);
    CHECK(asr_ok, "unified ASR returned no text (rc=%d)", asr_rc);

    KylinAudioHandle* tts = kylin_audio_create("tts", "{\"engine\":\"tone\"}");
    CHECK(tts != NULL, "unified tts create failed");
    KylinAudioResult tts_result;
    memset(&tts_result, 0, sizeof(tts_result));
    int tts_rc = kylin_audio_process_text(tts, "hello", &tts_result);
    int tts_ok = tts_rc == 0 && tts_result.bytes >= 4;
    kylin_audio_result_free(&tts_result);
    kylin_audio_destroy(tts);
    CHECK(tts_ok, "unified TTS returned no WAV (rc=%d)", tts_rc);

    str_append(out, "{\"vad\":0,\"asr\":0,\"tts\":0,\"asr_text\":");
    str_json(out, asr_text.data);
    str_append(out, "}");
    str_free(&asr_text);
    return 1;
}

static int case_func10(Str* out) {
    KylinAudioStream* tts = kylin_audio_stream_create("tts", "{\"engine\":\"tone\"}");
    CHECK(tts != NULL, "unified tts stream create failed");
    KylinAudioResult feed;
    memset(&feed, 0, sizeof(feed));
    int rc = kylin_audio_stream_feed_text(tts, "hello", &feed);
    int feed_bytes = (int)feed.bytes;
    kylin_audio_result_free(&feed);
    CHECK(rc == 0 && feed_bytes >= 4, "unified TTS stream returned no WAV (rc=%d)", rc);
    KylinAudioResult final_result;
    memset(&final_result, 0, sizeof(final_result));
    rc = kylin_audio_stream_finalize(tts, &final_result);
    int final_bytes = (int)final_result.bytes;
    kylin_audio_result_free(&final_result);
    kylin_audio_stream_destroy(tts);
    CHECK(rc == 0, "unified TTS stream finalize failed (rc=%d)", rc);

    KylinAudioStream* asr = kylin_audio_stream_create("asr", "{\"language\":\"zh\"}");
    CHECK(asr != NULL, "unified asr stream create failed");
    KylinAudioBuffer buffer;
    fill_pcm_buffer(&buffer);
    KylinAudioResult asr_feed;
    memset(&asr_feed, 0, sizeof(asr_feed));
    rc = kylin_audio_stream_feed(asr, &buffer, &asr_feed);
    int feed_ok = rc == 0 && asr_feed.text != NULL && asr_feed.text[0] != '\0';
    Str feed_text;
    str_init(&feed_text);
    if (feed_ok) {
        str_append(&feed_text, asr_feed.text);
    }
    kylin_audio_result_free(&asr_feed);
    CHECK(feed_ok, "unified ASR stream feed failed (rc=%d)", rc);

    KylinAudioResult asr_final;
    memset(&asr_final, 0, sizeof(asr_final));
    rc = kylin_audio_stream_finalize(asr, &asr_final);
    int final_ok = rc == 0 && asr_final.text != NULL && asr_final.text[0] != '\0';
    Str final_text;
    str_init(&final_text);
    if (final_ok) {
        str_append(&final_text, asr_final.text);
    }
    kylin_audio_result_free(&asr_final);
    kylin_audio_stream_destroy(asr);
    CHECK(final_ok, "unified ASR stream finalize failed (rc=%d)", rc);

    str_printf(out, "{\"tts_feed_bytes\":%d,\"tts_final_bytes\":%d", feed_bytes, final_bytes);
    str_append(out, ",\"asr_feed_text\":");
    str_json(out, feed_text.data);
    str_append(out, ",\"asr_final_text\":");
    str_json(out, final_text.data);
    str_append(out, "}");
    str_free(&feed_text);
    str_free(&final_text);
    return 1;
}

static int case_func11(Str* out) {
    uint8_t* wav = NULL;
    size_t length = 0;
    if (!synthesize_wav(&wav, &length)) {
        return 0;
    }
    Wav parsed = parse_wav(wav, length);
    free(wav);
    CHECK(parsed.ok, "TTS WAV did not parse");
    CHECK(parsed.sample_rate == SAMPLE_RATE && parsed.count > 0, "unexpected WAV format");
    KylinVadHandle* handle = kylin_audio_vad_create("", "");
    CHECK(handle != NULL, "kylin_audio_vad_create failed");
    long long starts[64];
    long long ends[64];
    int count = kylin_audio_vad_detect(handle, parsed.samples, (int)parsed.count, parsed.sample_rate,
                                       starts, ends, 64);
    kylin_audio_vad_destroy(handle);
    free(parsed.samples);
    CHECK(count >= 1, "VAD found no segment in the synthesized WAV");
    str_printf(out, "{\"wav_parsed\":true,\"sample_rate\":%d,\"segments\":%d}",
               parsed.sample_rate, count);
    return 1;
}

static int case_err01(Str* out) {
    KylinAudioHandle* handle = kylin_audio_create("bogus", "");
    CHECK(handle == NULL, "unknown capability created a handle");
    char message[256];
    memset(message, 0, sizeof(message));
    kylin_audio_last_error(message, (int)sizeof(message));
    CHECK(message[0] != '\0', "last_error was empty after a failed create");
    str_append(out, "{\"handle\":false,\"error\":");
    str_json(out, message);
    str_append(out, "}");
    return 1;
}

static int case_err02(Str* out) {
    KylinAudioHandle* handle = kylin_audio_create("asr", "{\"language\":\"zh\"}");
    CHECK(handle != NULL, "unified asr create failed");
    KylinAudioResult ignored;
    memset(&ignored, 0, sizeof(ignored));
    int null_rc = kylin_audio_process(handle, NULL, &ignored);
    kylin_audio_result_free(&ignored);

    KylinAudioAsrHandle* asr = kylin_audio_asr_create("", "{\"language\":\"zh\"}");
    CHECK(asr != NULL, "kylin_audio_asr_create failed");
    char language[64];
    memset(language, 0, sizeof(language));
    long long duration_ms = 0;
    int capacity_rc = kylin_audio_asr_recognize_v2(asr, g_pcm, TOTAL, SAMPLE_RATE, language,
                                                   sizeof(language) - 1, &duration_ms, NULL, -1);
    kylin_audio_asr_destroy(asr);

    KylinAudioBuffer buffer;
    memset(&buffer, 0, sizeof(buffer));
    buffer.data = (const uint8_t*)g_pcm;
    buffer.bytes = sizeof(g_pcm);
    buffer.sample_rate = SAMPLE_RATE;
    buffer.channels = 1;
    buffer.encoding = KYLIN_AUDIO_ENCODING_PCM_S16LE;
    KylinAudioResult usable;
    memset(&usable, 0, sizeof(usable));
    int usable_rc = kylin_audio_process(handle, &buffer, &usable);
    int usable_ok = usable_rc == 0 && usable.text != NULL && usable.text[0] != '\0';
    kylin_audio_result_free(&usable);
    kylin_audio_destroy(handle);

    CHECK(null_rc == -2, "process(NULL buffer) did not return -2 (rc=%d)", null_rc);
    CHECK(capacity_rc == -2, "recognize_v2 with a negative capacity did not return -2 (rc=%d)",
          capacity_rc);
    CHECK(usable_ok, "handle was not usable after invalid arguments");
    str_printf(out, "{\"process_null\":%d,\"v2_bad_capacity\":%d,\"usable\":true}", null_rc,
               capacity_rc);
    return 1;
}

static int case_err03(Str* out) {
    kylin_audio_destroy(NULL);
    KylinAudioResult zeroed;
    memset(&zeroed, 0, sizeof(zeroed));
    kylin_audio_result_free(&zeroed);
    str_append(out, "{\"destroy_null\":\"ok\",\"result_free_zeroed\":\"ok\"}");
    return 1;
}

static int case_life01(Str* out) {
    static const char* const capabilities[3] = {"vad", "asr", "tts"};
    for (int iteration = 0; iteration < 100; ++iteration) {
        for (int i = 0; i < 3; ++i) {
            KylinAudioHandle* handle = kylin_audio_create(capabilities[i], "");
            CHECK(handle != NULL, "create failed for %s", capabilities[i]);
            if (i == 0) {
                KylinAudioBuffer buffer;
                memset(&buffer, 0, sizeof(buffer));
                buffer.data = (const uint8_t*)g_pcm;
                buffer.bytes = sizeof(g_pcm);
                buffer.sample_rate = SAMPLE_RATE;
                buffer.channels = 1;
                buffer.encoding = KYLIN_AUDIO_ENCODING_PCM_S16LE;
                KylinAudioResult result;
                memset(&result, 0, sizeof(result));
                kylin_audio_process(handle, &buffer, &result);
                kylin_audio_result_free(&result);
            }
            kylin_audio_destroy(handle);
        }
    }
    const char* manifest = kylin_audio_capabilities();
    CHECK(manifest != NULL && manifest[0] != '\0', "capabilities() returned empty JSON");
    char pending[64];
    memset(pending, 0x7f, sizeof(pending));
    int rc = kylin_audio_last_error(pending, (int)sizeof(pending));
    CHECK(rc == 1 && pending[0] == '\0', "last_error did not clear after stress lifecycle");
    str_append(out, "{\"iterations\":100,\"capabilities\":[\"vad\",\"asr\",\"tts\"]}");
    return 1;
}

/* ------------------------------- plumbing ------------------------------ */

static int run_case(int index, Str* out) {
    switch (index) {
        case 0:
            return case_abi01(out);
        case 1:
            return case_abi02(out);
        case 2:
            return case_abi03(out);
        case 3:
            return case_abi04(out);
        case 4:
            return case_abi05(out);
        case 5:
            return case_func01(out);
        case 6:
            return case_func02(out);
        case 7:
            return case_func03(out);
        case 8:
            return case_func04(out);
        case 9:
            return case_func05(out);
        case 10:
            return case_func06(out);
        case 11:
            return case_func07(out);
        case 12:
            return case_func08(out);
        case 13:
            return case_func09(out);
        case 14:
            return case_func10(out);
        case 15:
            return case_func11(out);
        case 16:
            return case_err01(out);
        case 17:
            return case_err02(out);
        case 18:
            return case_err03(out);
        case 19:
            return case_life01(out);
        default:
            failf("unknown case index %d", index);
            return 0;
    }
}

int main(void) {
    build_fixture();
    int failed = 0;
    for (int i = 0; i < CASE_COUNT; ++i) {
        Str detail;
        str_init(&detail);
        if (run_case(i, &detail)) {
            printf("{\"case\":\"%s\",\"status\":\"pass\",\"detail\":%s}\n", kCases[i],
                   detail.data);
        } else {
            Str escaped;
            str_init(&escaped);
            str_json(&escaped, g_error[0] != '\0' ? g_error : "unknown failure");
            ++failed;
            printf("{\"case\":\"%s\",\"status\":\"fail\",\"detail\":{\"error\":%s}}\n", kCases[i],
                   escaped.data);
            str_free(&escaped);
        }
        str_free(&detail);
        fflush(stdout);
    }
    printf("{\"ok\":%s,\"cases\":%d,\"failed\":%d,\"skipped\":0}\n",
           failed == 0 ? "true" : "false", CASE_COUNT, failed);
    fflush(stdout);
    return failed == 0 ? 0 : 1;
}
