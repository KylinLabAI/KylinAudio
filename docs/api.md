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
```

`model_path` may be `NULL` to use the built-in `DemoAsrModel` (deterministic,
model-free — used for CI and offline verification). `recognize_stream` runs the
combined VAD→ASR pipeline and fills per-segment `timestamps_ms`.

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
