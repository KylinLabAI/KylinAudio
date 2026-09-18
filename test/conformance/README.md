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

- `fullText` — re-joined segment texts (KylinASR `AsrResult`)
- `language` — BCP-47-ish tag (e.g. `zh`/`en`)
- `durationMs` — total audio duration in ms
- `segments[]` — `{text, start_ms, end_ms, confidence}` matching
  `KylinSegment` (core field-for-field)

Divergent types/field names are conformance failures.

## Adding a language

Register a runner in `RUNNERS` (a callable `(wav_path, model_path) -> AsrResult`).
Unknown languages `skip` so `--lang all` stays green when a toolchain is absent.
Once a wrapper's toolchain wiring lands in `scripts/build.py`, its runner can be
invoked from CI (`build.py test --lang all` should eventually call this harness).

## Status

Phase 3 (kylin-sdk-architecture conformance): the Python runner is live; the
harness is structured so the other eight wrappers plug in as they land.
