#ifndef KYLIN_AUDIO_H
#define KYLIN_AUDIO_H

#include <stddef.h>
#include <stdint.h>

#ifdef __cplusplus
extern "C" {
#endif

/* =========================================================================
 * KylinAudio — offline audio processing SDK (VAD + ASR + TTS)
 *
 * Two surfaces are exported from the same library:
 *   1. Unified capability API  — kylin_audio_create/process/capabilities
 *   2. Typed convenience API   — kylin_audio_asr_* / kylin_audio_vad_* / kylin_audio_tts_*
 *
 * All audio is mono 16-bit PCM unless a container is declared. Strings are
 * UTF-8. Opaque handles are created and destroyed explicitly.
 * ========================================================================= */

/* =========================================================================
 * C ABI CONTRACT (kylin-sdk-architecture.md §2.2 / §4)
 *
 * This header is the SDK's ONLY public API contract. Deleting or changing an
 * exported signature is a breaking change: bump the major version below and the
 * shared E2E case-set version in the same change. Additive symbols keep it.
 *
 * Strings: every string crossing the ABI is UTF-8 and, where a length is
 * supplied, is interpreted by its EXPLICIT BYTE LENGTH rather than by NUL
 * termination. The existing `const char*` inputs stay NUL-terminated for source
 * compatibility; every length-aware entry point carries an explicit byte count.
 *
 * Threading / handle Send semantics: a handle is Send — ownership may move to
 * another thread — but ONE handle must not be called concurrently from two
 * threads unless its function says otherwise. Distinct handles are independent
 * and may be used concurrently. `destroy` requires exclusive ownership: no
 * other thread may still be calling that handle. No exception ever crosses this
 * boundary; errors are returned as codes / a pending last-error message.
 *
 * Versioning: `kylin_audio_capabilities()` reports the product version, while
 * the ABI major below is the compatibility key consumers bind against.
 * ========================================================================= */
#define KYLIN_AUDIO_ABI_VERSION_MAJOR 1

/* Opaque handles */
typedef struct KylinAudioHandle KylinAudioHandle;         /* unified      */
typedef struct KylinAudioStream KylinAudioStream;         /* unified stream */
typedef struct KylinVadHandle KylinVadHandle;             /* typed VAD    */
typedef struct KylinVadStreamHandle KylinVadStreamHandle; /* typed VAD stream */
typedef struct KylinAudioAsrHandle KylinAudioAsrHandle;             /* typed ASR    */
typedef struct KylinAudioAsrStreamHandle KylinAudioAsrStreamHandle; /* typed ASR stream */

/* Deprecated source-compatibility aliases for the original typed-ASR names.
 * The C ABI is the stable contract, so published spellings stay valid. */
typedef KylinAudioAsrHandle KylinAsrHandle;
typedef KylinAudioAsrStreamHandle KylinAsrStreamHandle;

/* Backend kinds (AsrConfig.preferred chain) */
enum {
    KYLIN_BACKEND_SYSTEM = 0,
    KYLIN_BACKEND_LOCAL = 1,
    KYLIN_BACKEND_CLOUD = 2,
};

/* Backend availability */
enum {
    KYLIN_BACKEND_AVAILABLE = 0,
    KYLIN_BACKEND_UNAVAILABLE = 1,
};

/* Buffer encoding tags used by KylinAudioBuffer / KylinAudioResult */
enum {
    KYLIN_AUDIO_ENCODING_PCM_S16LE = 0,
    KYLIN_AUDIO_ENCODING_WAV = 1,
    KYLIN_AUDIO_ENCODING_UTF8 = 2,
};

/* A single recognized segment (typed ASR convenience surface) */
#define KYLIN_SEGMENT_TEXT_CAP 256
typedef struct KylinSegment {
    char text[KYLIN_SEGMENT_TEXT_CAP];
    long long start_ms;
    long long end_ms;
    float confidence;
} KylinSegment;

/* ----------------------- Unified capability API ----------------------- */

/** Input buffer. `data`/`bytes` describe PCM, a WAV container, or UTF-8 text
 *  depending on `encoding`. `sample_rate`/`channels` are used for raw PCM
 *  (0 means derive or default 16 kHz / mono). */
typedef struct KylinAudioBuffer {
    const uint8_t* data;
    size_t bytes;
    uint32_t sample_rate;
    uint16_t channels;
    uint32_t encoding;
} KylinAudioBuffer;

/** Result buffer. Zero-initialize before a call, then release with
 *  `kylin_audio_result_free`. */
typedef struct KylinAudioResult {
    uint8_t* data;      /**< audio bytes (WAV or raw PCM per the capability's
                         *   config); NULL when the capability produces no audio */
    size_t bytes;
    char* text;         /**< recognized text, NUL-terminated (may be NULL) */
    char* meta_json;    /**< structured metadata JSON (may be NULL) */
    uint32_t sample_rate;
    uint16_t channels;
    uint32_t encoding;
} KylinAudioResult;

/** Capabilities JSON, e.g.
 *  {"capabilities":["vad","asr","tts","resample","convert","probe","level","trim","denoise","agc"],"available":[...],"engines":{...},...}.
 *  Pointer is valid for the process lifetime; do not free. */
const char* kylin_audio_capabilities(void);

/** Probe a capability: 0 = available, 1 = unavailable, -2 = unknown. */
int kylin_audio_probe(const char* capability);

/** Create a unified handle. `capability` is "vad", "asr", "tts", "resample",
 *  "convert", "probe", "level", "trim", "denoise" or "agc".
 *  ASR config: {"model_path","language","n_threads","min_confidence","preferred"}
 *  VAD config: {"energy_threshold"}
 *  TTS config: {"engine":"auto|system|model|tone","voice","sample_rate"}
 *  resample config: {"target_sample_rate":8000..384000 (required),
 *                    "output_encoding":"wav|pcm_s16le"} (default "wav")
 *  convert config: {"target_encoding":"wav|pcm_s16le"} (required)
 *  probe config: {} (no options)
 *  level config: {} (no options)
 *  trim config: {"energy_threshold":0.0..1.0 (default 0.02),
 *                "pad_ms":0..10000 (default 50)}
 *  denoise config: {"gain_floor_db":-40.0..0.0 (default -8.0),
 *                   "noise_window_ms":100..5000 (default 500),
 *                   "output_encoding":"wav|pcm_s16le"} (default "wav")
 *  agc config: {"target_dbfs":-60.0..-3.0 (default -20.0),
 *               "attack_ms":1..1000 (default 10),
 *               "release_ms":10..5000 (default 200),
 *               "max_gain_db":0.0..60.0 (default 20.0),
 *               "max_cut_db":0.0..40.0 (default 12.0),
 *               "output_encoding":"wav|pcm_s16le"} (default "wav")
 *  Unknown config fields are rejected. Input is mono 16-bit PCM or WAV.
 *  Returns NULL on failure; read `kylin_audio_last_error`. */
KylinAudioHandle* kylin_audio_create(const char* capability, const char* config_json);

/** Destroy a unified handle (NULL is a no-op). */
void kylin_audio_destroy(KylinAudioHandle* h);

/** Process one buffer.
 *  - vad -> meta_json with sample-index segments
 *  - asr -> text + meta_json (language, duration_ms, segments)
 *  - tts -> data holds WAV bytes (encoding = 1); input must be UTF-8 text
 *  - resample -> data holds resampled audio (`encoding` follows the configured
 *    output_encoding); meta_json reports input/output sample rates and counts
 *  - convert -> data holds the re-containerized audio (`encoding` follows the
 *    configured target_encoding); meta_json reports input/output encodings,
 *    byte counts, sample rate and frame count
 *  - probe -> no audio; meta_json reports decodable, sample_rate, channels,
 *    frames, duration_ms, encoding and bytes (input buffer length, container
 *    header included). Facts describe the decoded mono 16-bit frame, so
 *    channels is always 1 (stereo WAV input is averaged) and a zero-length
 *    buffer is valid with frames = 0.
 *  - level -> no audio; meta_json reports peak_dbfs, rms_dbfs,
 *    true_peak_dbfs, clipping_samples, clipping_ratio, dc_offset and silent.
 *    clipping_samples counts samples with |sample| >= 32767 (so -32768 also
 *    counts). true_peak_dbfs is a 4x Catmull-Rom oversampling estimate; it is
 *    not clamped and can exceed 0 dBFS for intersample peaks. All dBFS values
 *    are clamped at a -120 dBFS floor, and silent means every decoded sample
 *    is zero (empty input is silent).
 *  - trim -> data holds the kept span in the input's container (raw PCM input
 *    stays PCM, WAV input stays WAV); meta_json reports start_sample,
 *    end_sample, original_ms, trimmed_ms, removed_ms and silent. start_sample /
 *    end_sample are half-open offsets into the decoded input frame (not into
 *    the trimmed output). All-silent or empty input yields empty data (no WAV
 *    header either) with silent = true and zero offsets.
 *  - denoise -> data holds the denoised audio (`encoding` follows the configured
 *    output_encoding); meta_json reports input_samples, output_samples,
 *    sample_rate, duration_ms, fft_size, hop_samples, frames, mean_gain_db
 *    (20*log10 of the average linear gain), min_gain_db (the smallest gain
 *    actually applied; bounded below by gain_floor_db) and silent. Output
 *    length equals input length (zero-phase gain, no delay) and the sample rate
 *    is preserved (8000..48000 Hz). Empty input is valid: WAV output is a
 *    zero-frame container and raw PCM output is empty, with silent = true.
 *    Working memory is about 24 bytes per input sample, so process files
 *    rather than multi-hour recordings in one call.
 *  - agc -> data holds the level-controlled audio (`encoding` follows the
 *    configured output_encoding); meta_json reports input_samples,
 *    output_samples, sample_rate, duration_ms, the effective target_dbfs,
 *    attack_ms, release_ms, max_gain_db, max_cut_db, input_rms_dbfs,
 *    output_rms_dbfs, gain_min_db, gain_max_db, gain_mean_db and silent.
 *    The detector is a ≈50 ms symmetric RMS window (a burst starting from
 *    digital silence initializes the envelope to its first sample so the
 *    opening is not boosted); attack/release smooth the gain, not the level,
 *    and gain changes are bounded by max_gain_db/max_cut_db.
 *    target_dbfs is an RMS target (-3.0 dBFS is a full-scale sine). Output
 *    length equals input length and the sample rate is preserved
 *    (8000..48000 Hz). Digital silence (every sample zero) passes through
 *    unchanged with unity gain. Empty input is valid: WAV output is a
 *    zero-frame container and raw PCM output is empty, with silent = true.
 *  Returns 0 on success, -1 on processing failure, -2 on invalid arguments. */
int kylin_audio_process(KylinAudioHandle* h,
                        const KylinAudioBuffer* input,
                        KylinAudioResult* out);

/** Synthesize text with a TTS handle (shorthand for process). */
int kylin_audio_process_text(KylinAudioHandle* h,
                             const char* text,
                             KylinAudioResult* out);

/** Release every buffer owned by a result and reset it. */
void kylin_audio_result_free(KylinAudioResult* result);

/** Create a unified stream for "vad", "asr" or "tts". Returns NULL on failure.
 *  `resample`, `convert`, `probe`, `level`, `trim`, `denoise` and `agc` have no streaming mode:
 *  this returns NULL and sets `last_error` to
 *  "kylin_audio_stream_create: capability '<name>' does not support streaming". */
KylinAudioStream* kylin_audio_stream_create(const char* capability, const char* config_json);

/** Destroy a unified stream. */
void kylin_audio_stream_destroy(KylinAudioStream* h);

/** Feed one chunk. For TTS the input must carry UTF-8 text (encoding = 2).
 *  Returns 0 on success, -1 on failure, -2 on invalid arguments. */
int kylin_audio_stream_feed(KylinAudioStream* h,
                            const KylinAudioBuffer* input,
                            KylinAudioResult* out);

/** Feed UTF-8 text to a streaming TTS handle. */
int kylin_audio_stream_feed_text(KylinAudioStream* h,
                                 const char* text,
                                 KylinAudioResult* out);

/** Finalize the stream and return the final result. */
int kylin_audio_stream_finalize(KylinAudioStream* h, KylinAudioResult* out);

/* ----------------------------- TTS convenience ----------------------------- */

/** Convenience TTS handle (same as kylin_audio_create("tts", config_json)). */
KylinAudioHandle* kylin_audio_tts_create(const char* config_json);

/** Convenience TTS synthesis into a result (WAV bytes, encoding = 1). */
int kylin_audio_tts_synthesize(KylinAudioHandle* h,
                               const char* text,
                               KylinAudioResult* out);

/* ----------------------------- VAD convenience ----------------------------- */

/** Create a VAD engine. `model_path` may be NULL for the built-in detector.
 *  `config_json` may be NULL; supports {"energy_threshold": <float>}. */
KylinVadHandle* kylin_audio_vad_create(const char* model_path, const char* config_json);

/** Destroy a VAD engine. */
void kylin_audio_vad_destroy(KylinVadHandle* h);

/** Detect speech segments. Returns the number of segments found.
 *  Writes up to `max_segments` [start,end] sample pairs into the output arrays. */
int kylin_audio_vad_detect(KylinVadHandle* h,
                           const int16_t* pcm, int num_samples, int sample_rate,
                           long long* out_starts, long long* out_ends, int max_segments);

/** Create an online VAD stream. config_json supports {"energy_threshold"}. */
KylinVadStreamHandle* kylin_audio_vad_stream_create(const char* config_json);

/** Destroy an online VAD stream. */
void kylin_audio_vad_stream_destroy(KylinVadStreamHandle* h);

/** Feed a PCM chunk. Writes up to `max_events` (start,end) sample pairs; an
 *  open segment is written with end_sample == -1. Returns the number of events,
 *  -2 on invalid arguments. */
int kylin_audio_vad_stream_feed(KylinVadStreamHandle* h,
                                const int16_t* pcm, int num_samples, int sample_rate,
                                long long* out_starts, long long* out_ends, int max_events);

/* ----------------------------- ASR convenience ----------------------------- */

/** Create an ASR engine.
 *  `model_path` NULL/empty -> built-in DemoAsrModel (no weights, deterministic).
 *  `model_path` set -> load a whisper.cpp ggml model.
 *  `config_json` supports {"language","n_threads","min_confidence","preferred"}. */
KylinAudioAsrHandle* kylin_audio_asr_create(const char* model_path, const char* config_json);

/** Destroy an ASR engine. */
void kylin_audio_asr_destroy(KylinAudioAsrHandle* h);

/** Recognize a single audio buffer (whole buffer treated as one segment).
 *  `out_text` must hold at least `text_capacity` bytes. Confidence via `out_conf`. */
int kylin_audio_asr_recognize(KylinAudioAsrHandle* h,
                              const int16_t* pcm, int num_samples, int sample_rate,
                              char* out_text, int text_capacity, float* out_conf);

/** Combined pipeline: VAD -> recognize each segment -> merged UTF-8 text. */
int kylin_audio_asr_recognize_stream(KylinAudioAsrHandle* h,
                                     const int16_t* pcm, int num_samples, int sample_rate,
                                     char* out_text, int text_capacity,
                                     long long* timestamps_ms, int max_segments,
                                     float* out_conf);

/** Probe backend availability. `backend` is a KYLIN_BACKEND_* value.
 *  Returns KYLIN_BACKEND_AVAILABLE / KYLIN_BACKEND_UNAVAILABLE, -2 on invalid. */
int kylin_audio_asr_probe(int backend);

/** V2 contract: VAD -> recognize each segment -> segments.
 *  Returns the number of segments written; -1 truncated language, -2 invalid arg. */
int kylin_audio_asr_recognize_v2(KylinAudioAsrHandle* h,
                                 const int16_t* pcm, int num_samples, int sample_rate,
                                 char* out_language, int language_capacity,
                                 long long* out_duration_ms,
                                 KylinSegment* segments, int max_segments);

/* -------------------- Streaming ASR convenience -------------------- */

/** Create an incremental recognizer. NULL/empty model_path -> Demo stream.
 *  config_json supports {"language","n_threads","hop_ms"}. */
KylinAudioAsrStreamHandle* kylin_audio_asr_stream_create(const char* model_path,
                                                    const char* config_json);

/** Destroy an incremental recognizer. */
void kylin_audio_asr_stream_destroy(KylinAudioAsrStreamHandle* h);

/** Feed a PCM chunk. Writes the current partial transcript into `out_text`. */
int kylin_audio_asr_stream_feed(KylinAudioAsrStreamHandle* h,
                                const int16_t* pcm, int num_samples, int sample_rate,
                                char* out_text, int text_capacity);

/** Force a partial refresh without feeding audio. */
int kylin_audio_asr_stream_partial(KylinAudioAsrStreamHandle* h,
                                   char* out_text, int text_capacity);

/** Finalize the stream: final segments; resets the stream for reuse. */
int kylin_audio_asr_stream_finalize(KylinAudioAsrStreamHandle* h,
                                    char* out_language, int language_capacity,
                                    long long* out_duration_ms,
                                    KylinSegment* segments, int max_segments);

/* ----------------------------- Errors ----------------------------- */

/** Retrieve the last error message and clear it.
 *  Returns 0 on success, -1 if truncated, -2 if `out` is null/zero-capacity,
 *  1 if no error is pending (writes an empty string). */
int kylin_audio_last_error(char* out, int cap);

/** Deprecated compatibility alias for `kylin_audio_last_error` (same signature). */
int kylin_last_error(char* out, int cap);

#ifdef __cplusplus
}
#endif

#endif /* KYLIN_AUDIO_H */
