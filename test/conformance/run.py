"""Cross-language conformance harness (kylin-sdk-architecture.md §6, second layer).

Runs the SAME fixture set through every installed language wrapper and asserts
the results share the same `AsrResult` shape (fullText/language/durationMs/
segments, with KylinSegment field-level typing). It enforces cross-language
*shape/contract* equivalence, NOT accuracy: the per-fixture `min_score` accuracy
band is owned by `test/run_test.py` (the GC-P2 gate), so the Iron Rule "one
implementation, consistent everywhere" is enforceable at the contract level here.

Fixtures are the GC-P2 real-speech set in `test/fixtures/real_manifest.json`
(the authoritative fixture data; `manifest.json` in this directory is only a
contract view). A *runner* is a callable `(wav_path, model_path) -> AsrResult`
for one language. Register runners in `_discover_runners()`; a language with no
registered runner is simply not exercised, so `--lang all` degrades gracefully
when a toolchain is absent.

Usage:
    python test/conformance/run.py --lang python
    python test/conformance/run.py --lang all
    python test/conformance/run.py --lang python --suite real --model <ggml>

Gate: needs a built `libkylin_audio` (KYLINAUDIO_LIB) and, for the real suite, a
downloaded ggml model (KYLIN_ASR_MODEL / KYLINAUDIO_WHISPER_MODEL); otherwise the
run is skipped.
"""
import argparse
import json
import os
import sys

REPO_ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), "..", ".."))
sys.path.insert(0, os.path.join(REPO_ROOT, "wrappers", "python"))
FIXTURE_MANIFEST = os.path.join(REPO_ROOT, "test", "fixtures", "real_manifest.json")


def _python_runner(wav_path, model_path):
    from kylin_audio import recognize_wav_v2
    return recognize_wav_v2(wav_path, model_path=model_path)


# registry: lang -> callable(wav_path, model_path) -> AsrResult-like (fullText, segments)
# Built by _discover_runners() so a missing wrapper toolchain degrades to a clean
# "skip" instead of a hard failure (kylin-sdk-architecture.md §6, two-layer test).
def _discover_runners():
    runners = {"python": _python_runner}
    # Extension point — register a runner the moment a wrapper exposes a
    # `recognize(wav_path, model_path=None)` entrypoint. Imports are guarded so a
    # wrapper whose toolchain is not installed in this environment simply does not
    # register (the harness then reports "[lang] skip (no runner registered)").
    #   runners["rust"]  = _rust_runner     # wrappers/rust  (-sys crate, libloading)
    #   runners["go"]    = _go_runner       # wrappers/go
    #   runners["node"]  = _node_runner     # wrappers/node
    #   runners["js-lite"] = _jslite_runner
    #   runners["kotlin"] = _kotlin_runner
    #   runners["arkts"]  = _arkts_runner
    #   runners["cpp"]   = _cpp_runner
    #   runners["dart"]  = _dart_runner
    #   runners["swift"] = _swift_runner
    return runners


def _load_fixtures(suite):
    with open(FIXTURE_MANIFEST, "r", encoding="utf-8") as f:
        manifest = json.load(f)
    # Accept either {"fixtures": {...}} or a flat {stem: min_score} shape
    # (test/fixtures/real_manifest.json is the flat form). The per-fixture
    # min_score accuracy band is owned by test/run_test.py (the GC-P2 gate), NOT
    # this cross-language harness, so it is intentionally NOT parsed here.
    fixtures = manifest.get("fixtures", manifest)
    if suite != "real":
        # Only the real-speech suite exists today; extend here for synthetic sets.
        return {}
    out = {}
    for name, spec in fixtures.items():
        if name.startswith("_"):
            continue  # documentation keys (e.g. "_comment")
        # Fixtures live directly under test/fixtures/ (stem == manifest key); a
        # "real/" subdir is a tolerated alternative location.
        wav = os.path.join(REPO_ROOT, "test", "fixtures", name + ".wav")
        if not os.path.exists(wav):
            wav = os.path.join(REPO_ROOT, "test", "fixtures", "real", name + ".wav")
        out[name] = wav
    return out


def _check_shape(result):
    """Validate the cross-language AsrResult contract (kylin-sdk-architecture §6).

    Every wrapper must return the same shape: fullText (non-empty str),
    language (str), durationMs (int >= 0), segments (list). Returns a list of
    human-readable problems (empty == conformant).
    """
    problems = []
    full_text = getattr(result, "fullText", None)
    if not isinstance(full_text, str) or not full_text.strip():
        problems.append("fullText missing/empty (got %r)" % type(full_text).__name__)
    language = getattr(result, "language", None)
    if not isinstance(language, str):
        problems.append("language not a str (got %r)" % type(language).__name__)
    duration = getattr(result, "durationMs", None)
    if not isinstance(duration, int) or isinstance(duration, bool) or duration < 0:
        problems.append("durationMs not a non-negative int (got %r)" % type(duration).__name__)
    segments = getattr(result, "segments", None)
    if not isinstance(segments, list):
        problems.append("segments not a list (got %r)" % type(segments).__name__)
    else:
        # Field-for-field match against KylinSegment (manifest.json result_contract).
        for i, seg in enumerate(segments):
            text = getattr(seg, "text", None)
            if not isinstance(text, str):
                problems.append("segments[%d].text not a str" % i)
            start = getattr(seg, "start_ms", None)
            if not isinstance(start, int) or isinstance(start, bool):
                problems.append("segments[%d].start_ms not an int" % i)
            end = getattr(seg, "end_ms", None)
            if not isinstance(end, int) or isinstance(end, bool):
                problems.append("segments[%d].end_ms not an int" % i)
            conf = getattr(seg, "confidence", None)
            if not isinstance(conf, (int, float)) or isinstance(conf, bool):
                problems.append("segments[%d].confidence not a number" % i)
    return problems


def main():
    ap = argparse.ArgumentParser(description="KylinAudio cross-language conformance")
    ap.add_argument("--lang", default="all", help="wrapper language(s) or 'all'")
    ap.add_argument("--suite", default="real", help="fixture suite (real)")
    ap.add_argument("--model", default="",
                    help="ggml model path (real suite); also read from "
                         "KYLIN_ASR_MODEL / KYLINAUDIO_WHISPER_MODEL")
    args = ap.parse_args()

    RUNNERS = _discover_runners()

    if not os.environ.get("KYLINAUDIO_LIB") and not os.path.exists(
        os.path.join(REPO_ROOT, "build")
    ):
        print("SKIP: no libkylin_audio (set KYLINAUDIO_LIB or build first)")
        return 0

    fixtures = _load_fixtures(args.suite)
    if not fixtures:
        print("SKIP: no fixtures for suite '%s'" % args.suite)
        return 0

    # Resolve the model once: explicit --model wins, else the standard env vars
    # the SDK uses for default model resolution.
    model = (args.model
             or os.environ.get("KYLIN_ASR_MODEL")
             or os.environ.get("KYLINAUDIO_WHISPER_MODEL") or "")

    # The "real" suite needs a whisper ggml model to exercise the real backend.
    # Without it the run would silently fall back to the hermetic Demo backend and
    # report a false green, so skip explicitly (kylin-sdk-architecture.md §6).
    if args.suite == "real" and not model:
        print("SKIP: no real-speech model (set --model / KYLIN_ASR_MODEL / "
              "KYLINAUDIO_WHISPER_MODEL); Demo backend is not a conformance target")
        return 0

    langs = RUNNERS.keys() if args.lang == "all" else [args.lang]
    failures = 0
    ran = 0
    attempted = 0
    for lang in langs:
        runner = RUNNERS.get(lang)
        if runner is None:
            print("[%s] skip (no runner registered)" % lang)
            continue
        attempted += 1
        print("[%s] conformance over %d fixtures" % (lang, len(fixtures)))
        for name, wav in fixtures.items():
            if not os.path.exists(wav):
                print("  %-12s skip (wav missing)" % name)
                continue
            try:
                result = runner(wav, model)
            except Exception as e:  # noqa: BLE001
                print("  %-12s ERROR %s" % (name, e))
                failures += 1
                continue
            ran += 1
            problems = _check_shape(result)
            if problems:
                print("  %-12s SHAPE FAIL %s" % (name, "; ".join(problems)))
                failures += 1
                continue
            print("  %-12s ok (%d segs, lang=%s, %dms)" % (
                name, len(result.segments), result.language, result.durationMs))
    if attempted == 0:
        # Every requested language has no registered runner (e.g. `run.py --lang rust`
        # today) — not a failure, just nothing to exercise (README: "does not fail
        # the run").
        print("SKIP: no registered runner for the requested language(s)")
        return 0
    if failures:
        print("CONFORMANCE FAILED: %d fixture(s) failed" % failures)
        return 1
    if ran == 0:
        # We had a lib + model + at least one runner, but executed zero fixtures — a
        # misconfiguration (e.g. every wav missing), not a successful conformance run.
        print("CONFORMANCE FAILED: no fixture was actually executed")
        return 1
    print("CONFORMANCE OK")
    return 0


if __name__ == "__main__":
    sys.exit(main())
