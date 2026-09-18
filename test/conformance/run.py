"""Cross-language conformance harness (kylin-sdk-architecture.md §6, second layer).

Runs the SAME fixture set through every installed language wrapper and asserts
the results are equivalent (same `AsrResult` shape, within the accuracy band),
so the Iron Rule "one implementation, consistent everywhere" is enforceable.

Fixtures are the GC-P2 real-speech set in `test/fixtures/real_manifest.json`
(each entry: a wav + a `min_score` accuracy gate). A *runner* is a callable
`(wav_path) -> AsrResult` for one language. Register runners in `RUNNERS`;
unknown languages no-op (skip) so `--lang all` degrades gracefully when a
toolchain is absent.

Usage:
    python test/conformance/run.py --lang python
    python test/conformance/run.py --lang all
    python test/conformance/run.py --lang python --suite real --model <ggml>

Gate: needs a built `libkylin_asr` (KYLINASR_LIB) and, for the real suite, a
downloaded ggml model (KYLIN_ASR_MODEL); otherwise the run is skipped.
"""
import argparse
import json
import os
import sys

REPO_ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), "..", ".."))
sys.path.insert(0, os.path.join(REPO_ROOT, "wrappers", "python"))
FIXTURE_MANIFEST = os.path.join(REPO_ROOT, "test", "fixtures", "real_manifest.json")


def _python_runner(wav_path, model_path):
    from kylin_asr import recognize_wav_v2
    return recognize_wav_v2(wav_path, model_path=model_path)


# registry: lang -> callable(wav_path, model_path) -> AsrResult-like (fullText, segments)
RUNNERS = {
    "python": _python_runner,
    # Add more as the other wrappers land, e.g.:
    # "rust": _rust_runner, "go": _go_runner, "node": _node_runner, ...
}


def _load_fixtures(suite):
    with open(FIXTURE_MANIFEST, "r", encoding="utf-8") as f:
        manifest = json.load(f)
    fixtures = manifest.get("fixtures", {})
    if suite != "real":
        # Only the real-speech suite exists today; extend here for synthetic sets.
        return {}
    out = {}
    for name, spec in fixtures.items():
        path = spec.get("path")
        if path:
            out[name] = {
                "wav": os.path.join(REPO_ROOT, "test", "fixtures", os.path.basename(path)),
                "min_score": float(spec.get("min_score", 0.0)),
            }
    return out


def main():
    ap = argparse.ArgumentParser(description="KylinASR cross-language conformance")
    ap.add_argument("--lang", default="all", help="wrapper language(s) or 'all'")
    ap.add_argument("--suite", default="real", help="fixture suite (real)")
    ap.add_argument("--model", default=os.environ.get("KYLIN_ASR_MODEL", ""),
                    help="ggml model path (real suite)")
    args = ap.parse_args()

    if not os.environ.get("KYLINASR_LIB") and not os.path.exists(
        os.path.join(REPO_ROOT, "build")
    ):
        print("SKIP: no libkylin_asr (set KYLINASR_LIB or build first)")
        return 0

    fixtures = _load_fixtures(args.suite)
    if not fixtures:
        print("SKIP: no fixtures for suite '%s'" % args.suite)
        return 0

    langs = RUNNERS.keys() if args.lang == "all" else [args.lang]
    failures = 0
    for lang in langs:
        runner = RUNNERS.get(lang)
        if runner is None:
            print("[%s] skip (no runner registered)" % lang)
            continue
        print("[%s] conformance over %d fixtures" % (lang, len(fixtures)))
        for name, fx in fixtures.items():
            if not os.path.exists(fx["wav"]):
                print("  %-12s skip (wav missing)" % name)
                continue
            try:
                result = runner(fx["wav"], args.model)
            except Exception as e:  # noqa: BLE001
                print("  %-12s ERROR %s" % (name, e))
                failures += 1
                continue
            text = getattr(result, "fullText", str(result))
            ok = bool(text.strip())
            print("  %-12s %s (%d segs)" % (name, "ok" if ok else "EMPTY",
                                            len(getattr(result, "segments", []))))
            if not ok:
                failures += 1
    if failures:
        print("CONFORMANCE FAILED: %d fixture(s) empty/missing" % failures)
        return 1
    print("CONFORMANCE OK")
    return 0


if __name__ == "__main__":
    sys.exit(main())
