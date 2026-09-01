#ifndef KYLIN_ASR_H
#define KYLIN_ASR_H

#include <stdint.h>

#ifdef __cplusplus
extern "C" {
#endif

/* Opaque handles */
typedef struct KylinVadHandle KylinVadHandle;
typedef struct KylinAsrHandle KylinAsrHandle;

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

#ifdef __cplusplus
}
#endif

#endif /* KYLIN_ASR_H */
