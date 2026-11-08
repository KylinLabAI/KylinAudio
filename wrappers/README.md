# wrappers/

Thin per-language packages. Each wrapper only registers a channel and delegates to
`core/` (no speech-recognition logic reimplemented).

Every binding mirrors the same two surfaces from `core/local/include/kylin_audio.h`:
the unified capability API (`kylin_audio_capabilities` / `kylin_audio_probe` /
`kylin_audio_create` / `kylin_audio_process[_text]` / `kylin_audio_stream_*` /
`kylin_audio_tts_*`) and the typed convenience API (`kylin_audio_vad_*` /
`kylin_audio_asr_*`).

| Lang | Path | Status | Delegates to |
| --- | --- | --- | --- |
| python | `wrappers/python` | implemented (ctypes): unified + typed ASR/VAD | `core/local` C ABI |
| c | `wrappers/cpp/example.c` (+ `examples/c_example`) | implemented example: capabilities/probe, unified TTS, typed ASR | `core/local` C ABI |
| java | `wrappers/java` | implemented (JNA): unified + typed | `core/local` C ABI |
| kotlin | `wrappers/kotlin` | implemented (JNA, shares the java module): unified + typed | `core/local` C ABI |
| node | `wrappers/node` | implemented (koffi): unified + typed | `core/local` C ABI |
| js-lite | `wrappers/js-lite` | implemented (emscripten glue): unified + typed | wasm core |
| go | `wrappers/go` | implemented (cgo): unified + typed | `core/local` C ABI |
| rust | `wrappers/rust` | implemented (libloading): unified + typed | `core/local` C ABI |
| dart | `wrappers/dart` | implemented (dart:ffi): provider layer + unified API | `core/local` C ABI |
| arkts | `wrappers/arkts` | implemented (ETS + NAPI shim): unified + typed | `core/local` C ABI (OHOS) |
| swift | `wrappers/swift` | implemented (SwiftPM source bundle, dlopen) | `core/local` C ABI |
| cpp | `wrappers/cpp` | C binding header + example (no C++ wrapper) | `core/local` C ABI |
| ts | `wrappers/ts` | placeholder (`.gitkeep`) — TS types live in `wrappers/node` | — |

See each subfolder's README for the delegation contract.
