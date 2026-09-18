#ifndef KYLIN_ASR_H
#define KYLIN_ASR_H

#include <stdint.h>

#ifdef __cplusplus
extern "C" {
#endif

/* Opaque handles */
typedef struct KylinVadHandle KylinVadHandle;
typedef struct KylinAsrHandle KylinAsrHandle;
typedef struct KylinVadStreamHandle KylinVadStreamHandle;
typedef struct KylinStreamHandle KylinStreamHandle;

/* Backend kinds (KylinASR AsrConfig.preferred chain) */
enum {
    KYLIN_BACKEND_SYSTEM = 0,
    KYLIN_BACKEND_LOCAL = 1,
    KYLIN_BACKEND_CLOUD = 2,
};

/* Backend availability (KylinASR availability()) */
enum {
    KYLIN_BACKEND_AVAILABLE = 0,
    KYLIN_BACKEND_UNAVAILABLE = 1,
};

/* A single recognized segment (KylinASR AsrSegment) */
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

/** V2 (KylinASR AsrResult contract): VAD -> recognize each segment -> segments.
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

/* -------------------- Streaming ASR (P4: true streaming) -------------------- */

/* Online VAD — frame-level state machine emitting speech start/end events.
 * Sample offsets are stream-global, starting at 0; an in-progress segment is
 * reported with end_sample == -1. */

/** Create an online VAD stream. `config_json` may be NULL; supports
 *  {"energy_threshold": <float>}. */
KylinVadStreamHandle* kylin_vad_stream_create(const char* config_json);

/** Destroy an online VAD stream. */
void kylin_vad_stream_destroy(KylinVadStreamHandle* h);

/** Feed a PCM chunk. Writes up to `max_events` (start,end) sample pairs into
 *  `out_starts`/`out_ends`; an open (still-speaking) segment is written with
 *  end_sample == -1. Returns the number of events (capped by `max_events`),
 *  -2 on invalid arguments. */
int kylin_vad_stream_feed(KylinVadStreamHandle* h,
                          const int16_t* pcm, int num_samples, int sample_rate,
                          long long* out_starts, long long* out_ends, int max_events);

/* Incremental recognizer — feed PCM chunks, read partials, then finalize.
 * Each partial re-runs whisper.cpp on everything heard so far (fixed hop,
 * default 480ms); finalize returns the final segments. NULL/empty model_path
 * selects the deterministic Demo stream (no weights). */

/** Create an incremental recognizer. `model_path` NULL/empty -> Demo stream;
 *  otherwise loads a whisper.cpp ggml model. `config_json` may be NULL;
 *  supports {"language","n_threads","hop_ms"}. Returns NULL if the model
 *  cannot be loaded. */
KylinStreamHandle* kylin_asr_stream_create(const char* model_path, const char* config_json);

/** Destroy an incremental recognizer. */
void kylin_asr_stream_destroy(KylinStreamHandle* h);

/** Feed a PCM chunk. Writes the current partial transcript into `out_text`
 *  (refreshed when `hop_ms` of new audio has accumulated). Returns 0 on
 *  success, -2 on invalid arguments. */
int kylin_asr_stream_feed(KylinStreamHandle* h,
                          const int16_t* pcm, int num_samples, int sample_rate,
                          char* out_text, int text_capacity);

/** Force a partial refresh without feeding audio. Writes the current partial
 *  transcript into `out_text`. Returns 0 on success, -2 on invalid arguments. */
int kylin_asr_stream_partial(KylinStreamHandle* h,
                             char* out_text, int text_capacity);

/** Finalize the stream: returns the final segments (KylinASR `AsrSegment`
 *  shape) and resets the stream for reuse. Same contract as
 *  `kylin_asr_recognize_v2`: fills `out_language`, `out_duration_ms` and up to
 *  `max_segments` KylinSegment entries. Returns the number of segments written
 *  (0..max_segments); -1 truncated language, -2 invalid argument. */
int kylin_asr_stream_finalize(KylinStreamHandle* h,
                              char* out_language, int language_capacity,
                              long long* out_duration_ms,
                              KylinSegment* segments, int max_segments);

/** Retrieve the last error message (detailed-error interface, §2.2).
 *
 * Writes the most recent error into `out` (capacity `cap`) and clears it.
 * Returns 0 on success, -1 if truncated, -2 if `out` is null/zero-capacity,
 * or 1 if no error is pending (writes an empty string). Call immediately after
 * a function returns an error code.
 */
int kylin_last_error(char* out, int cap);

#ifdef __cplusplus
}
#endif

#endif /* KYLIN_ASR_H */
