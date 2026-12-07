# Cross-language conformance harness

Implements the **second layer** of the Kylin SDK architecture's two-layer test
strategy (§6): a single fixture set run through *every* language wrapper, with
results compared so divergence is caught (Iron Rule #3 — one implementation,
consistent everywhere).

## Layout

```
test/conformance/
  run.py            # the harness (--lang python | all)
  manifest.json     # (this directory's view of) the fixture contract
  adapters/         # one executable adapter per language wrapper
    rust/  go/  node/  js-lite/  kotlin/  arkts/  cpp/  dart/  swift/
```

Fixtures themselves live in `test/fixtures/` (the GC-P2 real-speech set,
described by `real_manifest.json`): each fixture is a wav + a `min_score`
accuracy gate. `run.py` reads that manifest.

## Contract every wrapper must satisfy

For a given wav, every wrapper's recognizer returns the same `AsrResult` shape:

- `fullText` — re-joined segment texts (KylinAudio `AsrResult`)
- `language` — BCP-47-ish tag (e.g. `zh`/`en`)
- `durationMs` — total audio duration in ms
- `segments[]` — `{text, start_ms, end_ms, confidence}` matching
  `KylinSegment` (core field-for-field)

Divergent types/field names are conformance failures.

## Adapters (the eight non-Python wrappers)

Every wrapper is PCM-level, so each language ships a small executable adapter in
`adapters/<lang>/`. The harness decodes the WAV **once** with Python's `wave`
module into a mono s16le sidecar under `$TMPDIR`, then runs:

```
<adapter> <wav_path> <model_path> <pcm_path> <sample_rate>
```

The adapter calls its wrapper's PCM-level recognizer — the Rust/Go/Node/Kotlin/
Swift/ArkTS/js-lite wrappers use `recognize_v2`, the C++ adapter calls
`kylin_audio_asr_recognize_v2`, and Dart uses the wrapper's unified
`Audio('asr').process` because its typed engine path is WAV-level — and prints one
line of JSON:

```json
{"fullText":"...","language":"zh","durationMs":1234,
 "segments":[{"text":"...","start_ms":0,"end_ms":500,"confidence":0.9}]}
```

Adapters contain no recognition logic and no WAV parsing. They are build glue
around the published wrappers.

Host prerequisites (checked by `_discover_runners()`, never assumed):

| language | runs when | runtime prerequisite |
|----------|-----------|----------------------|
| rust | `cargo` | built cdylib |
| go | `go` | cgo + built cdylib |
| node | `node` + `npm` | `koffi@2.9.0` installed in the app-owned temp bundle (real and sample suites) |
| js-lite | `node` | a staged emscripten build is passed as an explicit adapter argument |
| kotlin | `kotlinc` + `java` | JNA jar in the Gradle/Maven cache |
| cpp | `c++` | C ABI header + built cdylib |
| dart | `dart` | `ffi` package in the pub cache |
| swift | `swift` | built cdylib |
| arkts | never on a host | OHOS runtime only (`_SOURCE_ONLY`); adapter source ships, no runner |

Last verified run (2026-11-07, macOS x86_64, `darwin-x64` cdylib, `ggml-base`):
`python`, `rust`, `go`, `node`, `kotlin`, `cpp`, `dart`, `swift` passed the shape
check on all four `test/fixtures/real/` fixtures. `js-lite` and `arkts` ship as
adapter source only and are not executed on this host (no WASM build, no OHOS
toolchain) — they are reported as skipped, never as passed. The final line names
the exercised and skipped languages so a partial run cannot be mistaken for full
cross-language coverage.

## Adding / enabling a language

Runners are built by `_discover_runners()` (a callable
`(wav_path, model_path) -> AsrResult`). Each adapter registration is guarded by
`shutil.which(<tool>)` plus an optional prerequisite (a Node bundle with `koffi` installed by the harness, a staged wasm32 build,
a JNA jar, a pub-cache `ffi` package). A language with no
registered runner is simply not exercised — it does not fail the run, so
`--lang all` stays green when a toolchain is absent. Add a language by dropping an
adapter under `adapters/<lang>/` and registering it the same way. A language with
no host-runnable command (e.g. ArkTS, which needs the OHOS runtime) belongs in
`_SOURCE_ONLY` instead of a fabricated subprocess entry.

## CI gate

`build.py test --lang all` invokes this harness as the second test layer
(kylin-sdk-architecture.md §6 / Iron Rule #3). `.github/workflows/ci.yml` carries
a dedicated `conformance` job (tag-only, `v*-rc*`) that builds + stages the native
lib, fetches `ggml-base`, and runs `python3 test/conformance/run.py --lang all`.
The harness self-skips (exit 0) when no native lib or real-speech model is
present, so a green run still means "no wrapper diverged". The job calls the
harness directly (not via `build.py test --lang all`) so it does not pull in
uninstalled `cpp`/`dart`/`swift` toolchains under `--strict`.

The harness reads the model from `--model`, then `KYLINAUDIO_WHISPER_MODEL` (the
SDK's default-model env var).

## Status

Phase 3 (kylin-sdk-architecture conformance): the Python runner is live and the
harness is wired into CI; the other eight wrappers plug in as their toolchains
land (Phase 4). Fixtures resolve from `test/fixtures/<stem>.wav` (the flat
`real_manifest.json` form: `{stem: min_score}`).
