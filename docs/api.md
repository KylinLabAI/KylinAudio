# API (C ABI)

Public C ABI symbols (stable). Breaking changes require an `api.md` update + version
bump per `binary-distribution.md`.

## Handles

```c
typedef struct KylinVadHandle KylinVadHandle;   // opaque
typedef struct KylinAsrHandle KylinAsrHandle;   // opaque
```

## VAD (`kylin_vad_*`)

```c
KylinVadHandle* kylin_vad_create(const char* model_path, const char* config_json);
void            kylin_vad_destroy(KylinVadHandle* h);
int kylin_vad_detect(KylinVadHandle* h,
                     const int16_t* pcm, int num_samples, int sample_rate,
                     long long* out_starts, long long* out_ends, int max_segments);
```

`config_json` may be `NULL`; supports `{"energy_threshold": <float>}`.
Returns the number of speech segments found (writes up to `max_segments` pairs).

## ASR (`kylin_asr_*`)

```c
typedef struct KylinSegment {
    char text[KYLIN_SEGMENT_TEXT_CAP];   // 256
    long long start_ms;
    long long end_ms;
    float confidence;
} KylinSegment;

KylinAsrHandle* kylin_asr_create(const char* model_path, const char* config_json);
void            kylin_asr_destroy(KylinAsrHandle* h);
int kylin_asr_recognize(KylinAsrHandle* h,
                        const int16_t* pcm, int num_samples, int sample_rate,
                        char* out_text, int text_capacity, float* out_conf);
int kylin_asr_recognize_stream(KylinAsrHandle* h,
                               const int16_t* pcm, int num_samples, int sample_rate,
                               char* out_text, int text_capacity,
                               long long* timestamps_ms, int max_segments,
                               float* out_conf);
int kylin_asr_probe(int backend);  // KYLIN_BACKEND_* -> KYLIN_BACKEND_{AVAILABLE,UNAVAILABLE}
int kylin_asr_recognize_v2(KylinAsrHandle* h,
                           const int16_t* pcm, int num_samples, int sample_rate,
                           char* out_language, int language_capacity,
                           long long* out_duration_ms,
                           KylinSegment* segments, int max_segments);
```

`model_path` may be `NULL` to use the built-in `DemoAsrModel` (deterministic,
model-free — used for CI and offline verification). `recognize_stream` runs the
combined VAD→ASR pipeline and fills per-segment `timestamps_ms`.

`config_json` also supports `{"language": "zh", "min_confidence": 0.5,
"preferred": ["local"]}`. `min_confidence` filters segments below the threshold
and applies to every recognition path (`recognize`, `recognize_stream`, v2) —
at the default `0.0` it is a no-op. `preferred` is the privacy-first provider
fallback chain (default `[local]`, never auto-falls back to cloud). Backend
kinds: `0` system, `1` local, `2` cloud. Note: as of v0.1.x `preferred` is
informational for the strategy layer — `Local` is the only implemented backend,
so recognition always runs on-device regardless of the configured chain.

`kylin_asr_recognize_v2` returns the number of segments written (≤ `max_segments`)
and fills `language` ("zh"/"en"/"auto"), total `duration_ms`, and a
caller-provided `KylinSegment` array — field-for-field matching RecXia's
`AsrResult` contract.

## Error model

All functions return `0` on success and a negative code on failure
(`-1` truncated, `-2` invalid arg). Handles are `NULL` on failure to create. No
exceptions cross the FFI boundary.

## Wrapper API surface

| Lang | Facade | Delegates to |
| --- | --- | --- |
| python | `kylin_asr` (`Vad` / `Asr`) | `core/local` C ABI |
| c | `kylin_asr.h` + `examples/c_example` | `core/local` C ABI |
| go / java / cpp / ts | thin bindings (skeleton) | `core/local` C ABI |
