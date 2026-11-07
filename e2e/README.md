# Cross-language E2E samples

Implements the sample-app layer of
[`sdk-wrapper-e2e-plan.md`](../../projects/plan/sdk-wrapper-e2e-plan.md) §4–§5: one
consumer-shaped program per (language, platform) cell, all emitting the same
machine-parseable result stream.

## Layout

```
e2e/
├── contract.json          # machine-readable output contract + shared fixture
├── e2e_contract.py        # validator for a sample's stdout stream
├── fixtures/
│   └── gen_fixture.py     # canonical fixture generator (reference implementation)
└── <Platform>/<Lang>/sample<Platform><Lang>Test/    # one directory per cell
```

`<Platform>` is one of `Win`, `Mac`, `Linux`, `IOS`, `Android`, `Ohos`; `<Lang>`
is one of `Cpp`, `Rust`, `Python`, `Go`, `Node`, `Java`, `Kotlin`, `Dart`,
`Swift`, `ArkTs`, `JsLite`. The directory name is exactly
`sample<Platform><Lang>Test`.

## Output contract

Every sample prints one JSON object per executed case on **stdout**, then exactly
one terminal summary as the last line. Diagnostics go to **stderr**. `ok:false`
exits non-zero.

```json
{"case":"ABI-04","status":"pass","detail":{"segments":1}}
{"case":"FUNC-01","status":"skip","reason":"VAD unavailable in this build"}
{"ok":false,"cases":20,"failed":0,"skipped":1}
```

- `status` is `pass`, `fail` or `skip`; a skip never counts as a pass.
- `ok` is `true` only when every id in `contract.json.sample_cases` was emitted
  in order with status `pass`.
- `cases` counts emitted case records (including skips); `failed` and `skipped`
  count their statuses.
- A failing case carries `detail.error`; a skipped case carries a non-empty
  `reason`.
- Mobile apps write the same stream to a log file that CI pulls via
  `simctl` / `adb` / `hdc`.

The canonical rules live in [`contract.json`](contract.json). Validate a sample's
stdout with `e2e/e2e_contract.py`:

```python
from e2e_contract import validate_stream
records, summary, problems = validate_stream(captured_stdout)
```

`sample_cases` is the ordered 20-id per-sample set from plan §5.2
(`ABI-01…05`, `FUNC-01…11`, `ERR-01…03`, `LIFE-01`). `PARITY-01…04` are computed
by the conformance harness from multiple samples, so a single sample does not
emit them.

## Phase 1 samples (Mac)

Seven desktop language cells implement the same 20 cases against one core:

| Language | Sample directory | Build / run |
| --- | --- | --- |
| C++ | `Mac/Cpp/sampleMacCppTest` | `cmake -S <dir> -B <tmp>/cpp && cmake --build <tmp>/cpp` |
| Rust | `Mac/Rust/sampleMacRustTest` | `cargo run --release --manifest-path <dir>/Cargo.toml` |
| Python | `Mac/Python/sampleMacPythonTest` | `python <dir>/sample.py` |
| Go | `Mac/Go/sampleMacGoTest` | `CGO_ENABLED=1 go run .` (needs a C compiler for cgo) |
| Node | `Mac/Node/sampleMacNodeTest` | `npm install && node index.js` (koffi ≥ 2.9) |
| Java | `Mac/Java/sampleMacJavaTest` | `gradle run` (or `javac` + `java` with JNA 5.14.0 on the classpath) |
| Kotlin | `Mac/Kotlin/sampleMacKotlinTest` | `gradle run` (Kotlin JVM 1.9.24, JNA 5.14.0) |

Every sample resolves the core by the documented order and accepts
`KYLINAUDIO_LIB` as a concrete file; `KYLINAUDIO_DIR` and the local `build/`
tree are honored as well (the Java/Kotlin cells go through the JNA wrapper's
resolver).

### Detail schemas used by parity

The harness compares the `detail` objects, so these keys are contractual:

- `FUNC-05` (ASR `recognize_v2`): `fullText`, `language`, `durationMs`,
  `segments[]`, `count`; each segment carries `text`, `start_ms`, `end_ms`,
  `confidence`. This is the PARITY-03 shape.
- `FUNC-08` (TTS tone): `bytes`, `sha256`, `head`, `sample_rate`, `channels`,
  `encoding`. `sha256`/`bytes` must match byte-for-byte across languages
  (PARITY-02) because the tone engine is deterministic.
- `FUNC-03`/`FUNC-04`/`FUNC-06` expose the demo transcript
  (`kylin-audio-demo://…`) plus timestamps/confidence used by PARITY-01.

### Documented deviations from plan §5.2

- **ERR-02 capacity.** Plan §5.2 lists `recognize_v2` with capacity `0` as an
  invalid-argument case. The shipped core treats capacity `0` as a valid "no
  segments requested" call and returns `0`, so every sample asserts `-2` using
  a negative capacity (`-1`, or a `NULL` segment buffer) instead.
  `process(handle, NULL, &result)` still returns `-2` exactly as specified. The
  ABI is intentionally unchanged.
- **FUNC-10 stream finalize payload.** The unified TTS stream synthesizes during
  `feed_text` and leaves nothing pending, so `finalize` returns an empty WAV
  (`tts_final_bytes: 0`) even though plan §5.2 says "chunks/final result
  non-empty". Samples therefore assert a non-empty TTS *feed* chunk and a
  successful (`0`) finalize, and require the ASR feed *and* finalize texts to be
  non-empty. This is streaming behaviour, not a dropped payload.

## Conformance harness

`test/conformance/run.py --suite sample` builds and runs the seven runners,
validates each stdout stream against `contract.json`, and computes
`PARITY-01…PARITY-03` from the samples' own details:

```bash
export KYLINAUDIO_LIB=/path/to/libkylin_audio        # concrete file
python test/conformance/run.py --suite sample --lang all
python test/conformance/run.py --suite sample --lang python,rust,java
python test/conformance/run.py --suite sample --lang all --strict
```

- A language whose toolchain is absent prints `skip (<reason>)`; it is a hard
  failure only with `--strict` (plan §6.3).
- Any stream that violates `contract.json`, any non-zero exit that disagrees
  with the summary, or any parity divergence fails the run.
- `PARITY-01` compares normalized `fullText`, segment count, `start_ms`/`end_ms`
  (±1 ms) and `confidence` (±0.01). `PARITY-02` compares WAV bytes/sha256 and
  sample rate/channels/encoding. `PARITY-03` compares the `recognize_v2`
  field names against the contract and across languages.
- `PARITY-04` (error-string parity) is reported as an explicit `skip` until the
  Phase 4 full runnable matrix registers it.

`test/test_e2e_samples.py` guards the static layout/case ids and executes the
Python sample through the contract validator in CI (`build.py test` passes
`KYLINAUDIO_LIB`); it skips cleanly when no core artifact is staged.

## Shared fixture

Plan §5.1 requires one synthetic input, generated **in-process** (no file
dependency): 16 kHz, mono, 16-bit PCM little-endian, `0.5 s silence + 0.8 s
440 Hz tone + 0.5 s silence` = 28 800 samples / 57 600 bytes / 1 800 ms.

`e2e/fixtures/gen_fixture.py` is the reference implementation. Each language
sample re-implements the same arithmetic. `contract.json.fixture.sha256` pins
the reference generator's bytes: `test/test_e2e_contract.py` recomputes the
metadata and fails if the generator and the pin diverge. Cross-language
divergence of a sample's own generator is caught by PARITY-01, which compares
the normalized transcript produced from the fixture (the TTS "hello" WAV does
not depend on the input PCM). The reference quantizes
each tone sample as `int(amplitude * sin(...) * 32767)` — truncation toward
zero, then clamped to `[-32768, 32767]`; a sample using a different rounding
rule will produce a different transcript and fail parity.

```bash
# Print the canonical metadata (samples, bytes, duration, sha256)
python e2e/fixtures/gen_fixture.py

# Optionally materialize it outside the repository tree (debugging only)
python e2e/fixtures/gen_fixture.py --out "$TEMP/kylin-e2e-fixture.wav" --wav
```

## Rules for sample authors

- Resolve the native core by the documented order (`KYLINAUDIO_LIB` →
  `KYLINAUDIO_DIR`/`vendor/` → local `build/` → system), never by a hard-coded
  repository path.
- A load failure is a hard `fail` (ABI-01), never a language-native fallback.
- Do not add recognition/synthesis logic; delegate to the core C ABI.
- Keep stdout JSON-only; use stderr for progress and diagnostics.
- Do not write artifacts into the repository tree; use the system temp folder.
