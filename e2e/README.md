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

## Shared fixture

Plan §5.1 requires one synthetic input, generated **in-process** (no file
dependency): 16 kHz, mono, 16-bit PCM little-endian, `0.5 s silence + 0.8 s
440 Hz tone + 0.5 s silence` = 28 800 samples / 57 600 bytes / 1 800 ms.

`e2e/fixtures/gen_fixture.py` is the reference implementation. Each language
sample re-implements the same arithmetic; `contract.json.fixture.sha256` pins the
expected bytes so a divergent generator is caught. The reference quantizes each
tone sample as `int(amplitude * sin(...) * 32767)` — truncation toward zero, then
clamped to `[-32768, 32767]`; a sample using a different rounding rule will not
match the pin.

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
