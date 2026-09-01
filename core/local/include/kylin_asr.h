#ifndef KYLIN_ASR_H
#define KYLIN_ASR_H

#include <stdint.h>

#ifdef __cplusplus
extern "C" {
#endif

/* Opaque handles */
typedef struct KylinVadHandle KylinVadHandle;
typedef struct KylinAsrHandle KylinAsrHandle;

/* Backend kinds (RecXia AsrConfig.preferred chain) */
enum {
    KYLIN_BACKEND_SYSTEM = 0,
    KYLIN_BACKEND_LOCAL = 1,
    KYLIN_BACKEND_CLOUD = 2,
};

/* Backend availability (RecXia availability()) */
enum {
    KYLIN_BACKEND_AVAILABLE = 0,
    KYLIN_BACKEND_UNAVAILABLE = 1,
};

/* A single recognized segment (RecXia AsrSegment) */
#define KYLIN_SEGMENT_TEXT_CAP 256
typedef struct KylinSegment {
    char text[KYLIN_SEGMENT_TEXT_CAP];
    long long start_ms;
    long long end_ms;
    float confidence;
} KylinSegment;

/* ----------------------------- VAD ----------------------------- */

/** Create a VAD engine. `model_path` may be NULL for the built-in detector.
 *  `config_json` may be NULL; supports {"energy_threshold": <float>}. */
KylinVadHandle* kylin_vad_create(const char* model_path, const char* config_json);

/** Destroy a VAD engine. */
void kylin_vad_destroy(KylinVadHandle* h);

/** Detect speech segments. Returns number of segments found.
 *  Writes up to `max_segments` [start,end] sample pairs into the output arrays. */
int kylin_vad_detect(KylinVadHandle* h,
                     const int16_t* pcm, int num_samples, int sample_rate,
                     long long* out_starts, long long* out_ends, int max_segments);

/* ----------------------------- ASR ----------------------------- */

/** Create an ASR engine.
 *  `model_path` NULL/empty -> built-in DemoAsrModel (no weights, deterministic).
 *  `model_path` set -> load a whisper.cpp ggml model (e.g. ggml-base.bin, fetched
 *  via scripts/fetch_model.sh); returns NULL if the model cannot be loaded.
 *  `config_json` may be NULL; supports {"language": "zh", "n_threads": 4}. */
KylinAsrHandle* kylin_asr_create(const char* model_path, const char* config_json);

/** Destroy an ASR engine. */
void kylin_asr_destroy(KylinAsrHandle* h);

/** Recognize a single audio buffer (whole buffer treated as one segment).
 *  `out_text` must hold at least `text_capacity` bytes. Confidence via `out_conf`. */
int kylin_asr_recognize(KylinAsrHandle* h,
                        const int16_t* pcm, int num_samples, int sample_rate,
                        char* out_text, int text_capacity, float* out_conf);

/** Combined pipeline: VAD -> recognize each segment -> merged UTF-8 text.
 *  `timestamps_ms` receives per-segment start times (length `max_segments`).
 *  Confidence (mean) via `out_conf`. */
int kylin_asr_recognize_stream(KylinAsrHandle* h,
                               const int16_t* pcm, int num_samples, int sample_rate,
                               char* out_text, int text_capacity,
                               long long* timestamps_ms, int max_segments,
                               float* out_conf);

/** Probe backend availability. `backend` is a KYLIN_BACKEND_* value.
 *  Returns KYLIN_BACKEND_AVAILABLE / KYLIN_BACKEND_UNAVAILABLE, -2 on invalid. */
int kylin_asr_probe(int backend);

/** V2 (RecXia AsrResult contract): VAD -> recognize each segment -> segments.
 *  Fills `out_language` ("zh"/"en"/"auto"), `out_duration_ms` (total audio ms),
 *  and up to `max_segments` KylinSegment entries. Segments below the engine's
 *  `min_confidence` are filtered out.
 *  Returns the number of segments written (0..max_segments); -1 truncated
 *  language, -2 invalid arg. */
int kylin_asr_recognize_v2(KylinAsrHandle* h,
                           const int16_t* pcm, int num_samples, int sample_rate,
                           char* out_language, int language_capacity,
                           long long* out_duration_ms,
                           KylinSegment* segments, int max_segments);

#ifdef __cplusplus
}
#endif

#endif /* KYLIN_ASR_H */
