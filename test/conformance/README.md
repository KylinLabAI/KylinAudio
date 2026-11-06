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

## Adding a language

Runners are discovered by `_discover_runners()` (a callable
`(wav_path, model_path) -> AsrResult`). A language with no registered runner is
simply not exercised — it produces no output, it does not fail the run, so
`--lang all` stays green when a toolchain is absent. Register a runner the moment
a wrapper exposes a `recognize(wav_path, model_path=None)` entrypoint; the guarded
import means a wrapper whose toolchain is not installed simply does not register.
The Python runner is live today; the other eight wrappers plug in as their
toolchains land (Phase 4).

## CI gate

`build.py test --lang all` invokes this harness as the second test layer
(kylin-sdk-architecture.md §6 / Iron Rule #3). `.github/workflows/ci.yml` carries
a dedicated `conformance` job (tag-only, `v*-rc*`) that builds + stages the native
lib, fetches `ggml-base`, and runs `python3 test/conformance/run.py --lang all`.
The harness self-skips (exit 0) when no native lib or real-speech model is
present, so a green run still means "no wrapper diverged". The job calls the
harness directly (not via `build.py test --lang all`) so it does not pull in
uninstalled `cpp`/`dart`/`swift` toolchains under `--strict`.

The harness reads the model from `--model`, then `KYLIN_ASR_MODEL`, then
`KYLINAUDIO_WHISPER_MODEL` (the SDK's default-model env var), in that order.

## Status

Phase 3 (kylin-sdk-architecture conformance): the Python runner is live and the
harness is wired into CI; the other eight wrappers plug in as their toolchains
land (Phase 4). Fixtures resolve from `test/fixtures/<stem>.wav` (the flat
`real_manifest.json` form: `{stem: min_score}`).
