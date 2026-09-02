#!/usr/bin/env python3
"""run_test.py — KylinASR test harness (P6).

Discovers fixtures under `test/fixtures/` ({lang}_{length}.wav + .txt), runs each
through the ASR backend, and reports accuracy / timing. Mirrors RecXia's
`test/run_test.py` (single / regression / benchmark + accuracy threshold).

Backends:
  * Demo (default) — deterministic, hermetic, no weights. Validates the whole
    harness (fixture load -> WAV parse -> recognize -> compare) end-to-end, but
    the token transcript is not human-readable, so accuracy vs the reference
    `.txt` is reported as N/A (threshold NOT enforced).
  * Real whisper.cpp — `--model <ggml path>`. The transcript is compared against
    the reference `.txt` with `compare_text.py`; a `--threshold` (e.g. 0.5)
    enforces the accuracy gate.

Modes:
  single <stem>    run one fixture (e.g. `single zh_short`)
  regression       run every fixture, enforce --threshold when --model is set
  benchmark        regression + per-fixture latency, JSON summary to --out

Requires a built native lib (`cargo build --release`), like the Python wrapper.

Examples:
  python3 test/run_test.py regression                      # demo, hermetic
  python3 test/run_test.py regression --model ggml-base.bin --threshold 0.5
  python3 test/run_test.py benchmark --out /tmp/kylin_bench.json
"""
import argparse
import json
import os
import sys
import time

sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(__file__), "..", "wrappers", "python")))
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

from kylin_asr import WhisperASR, WhisperCppEngine  # noqa: E402
import compare_text  # noqa: E402

FIXTURES_DIR = os.path.join(os.path.dirname(os.path.abspath(__file__)), "fixtures")


def _list_fixtures():
    """Return [(stem, wav_path, ref_path), ...] discovered in fixtures/."""
    out = []
    for name in sorted(os.listdir(FIXTURES_DIR)):
        if name.endswith(".wav"):
            stem = name[:-4]
            txt = stem + ".txt"
            out.append((stem, os.path.join(FIXTURES_DIR, name), os.path.join(FIXTURES_DIR, txt)))
    return out


def _stem_to_lang(stem):
    return stem.split("_", 1)[0] if "_" in stem else "zh"


def _run_one(engine_builder, stem, wav_path, ref_path, lang):
    """Run one fixture. Returns dict {stem, ok, accuracy|None, dur_ms, text}."""
    with open(wav_path, "rb") as f:
        wav = f.read()
    asr = engine_builder(lang)
    try:
        t0 = time.perf_counter()
        result = asr.recognize(wav)
        dur_ms = (time.perf_counter() - t0) * 1000.0
    finally:
        asr.close()
    text = result.fullText or ""
    with open(ref_path, encoding="utf-8") as f:
        ref = f.read()
    is_demo = text.startswith("kylin-asr-demo://")
    acc = None if is_demo else compare_text.score(ref, text)
    return {"stem": stem, "ok": bool(text), "demo": is_demo, "accuracy": acc,
            "duration_ms": round(dur_ms, 1), "text": text[:60]}


def _engine_builder(model_path, language_default="zh"):
    def build(language):
        lang = language or language_default
        if model_path:
            # Real whisper.cpp backend on an explicit model.
            return WhisperASR(engine=WhisperCppEngine(model_path=model_path, language=lang))
        # None -> deterministic Demo backend (hermetic, no weights needed).
        return WhisperASR(engine=WhisperCppEngine(language=lang))
    return build


def _print_row(row):
    acc = "N/A(demo)" if row["accuracy"] is None else "%.2f" % row["accuracy"]
    flag = "PASS" if row["ok"] else "FAIL"
    print("[%s] %-10s acc=%s dur=%.0fms %r" % (flag, row["stem"], acc, row["duration_ms"], row["text"]))


def main(argv=None):
    p = argparse.ArgumentParser(prog="run_test.py", description=__doc__,
                                formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("mode", choices=["single", "regression", "benchmark"])
    p.add_argument("target", nargs="?", help="fixture stem for `single` mode")
    p.add_argument("--model", default=None, help="ggml model path; unset = Demo backend")
    p.add_argument("--threshold", type=float, default=None,
                   help="min accuracy gate (only meaningful with --model)")
    p.add_argument("--out", default=None, help="benchmark JSON output path")
    p.add_argument("--language", default="zh")
    args = p.parse_args(argv)

    fixtures = _list_fixtures()
    if not fixtures:
        print("no fixtures in %s — run gen_fixtures.py first" % FIXTURES_DIR, file=sys.stderr)
        return 2

    if args.mode == "single":
        if not args.target:
            p.error("`single` mode requires a fixture stem (e.g. zh_short)")
        fixtures = [f for f in fixtures if f[0] == args.target]
        if not fixtures:
            p.error("unknown fixture: %s" % args.target)

    build = _engine_builder(args.model, args.language)
    if args.model:
        if not os.path.isfile(args.model):
            p.error("model not found: %s" % args.model)
        print("backend: whisper.cpp model=%s (threshold=%s)" % (args.model, args.threshold))
        if args.threshold is None:
            print("  (no --threshold — accuracy reported but not enforced)")
    else:
        print("backend: deterministic DEMO (hermetic) — accuracy enforced only with --model")

    rows = []
    for stem, wav_path, ref_path in fixtures:
        row = _run_one(build, stem, wav_path, ref_path, _stem_to_lang(stem))
        rows.append(row)
        _print_row(row)

    non_demo = [r for r in rows if r["accuracy"] is not None]
    acc_list = [r["accuracy"] for r in non_demo]
    mean_acc = sum(acc_list) / len(acc_list) if acc_list else None

    print("\nsummary: %d fixture(s), %d real-backend, mean accuracy=%s"
          % (len(rows), len(non_demo), ("%.3f" % mean_acc) if mean_acc is not None else "N/A(demo)"))

    if args.threshold is not None:
        fails = [r for r in non_demo if r["accuracy"] < args.threshold]
        if fails:
            print("FAIL: %d fixture(s) below %.2f threshold: %s"
                  % (len(fails), args.threshold, ", ".join(r["stem"] for r in fails)))
            return 1
        print("PASS: accuracy gate (%.2f) satisfied" % args.threshold)

    if args.mode == "benchmark":
        summary = {"fixtures": rows, "mean_accuracy": mean_acc, "real_backend": bool(args.model)}
        if args.out:
            with open(args.out, "w") as f:
                json.dump(summary, f, ensure_ascii=False, indent=2)
            print("benchmark summary written to %s" % args.out)
        else:
            print(json.dumps(summary, ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    sys.exit(main())