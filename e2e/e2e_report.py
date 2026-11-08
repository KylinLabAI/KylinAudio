"""Turn a mobile sample's JSON-lines log into a release-gate cell report.

The desktop cells get their reports directly from `test/conformance/run.py`.
On-device cells (iOS simulator, Android emulator, OHOS device) are executed by
their own drivers, which pull `e2e.jsonl` off the device; this CLI validates that
pulled stream with the same contract and writes the same `kylin-e2e-cell` report,
so the release gate consumes mobile evidence in exactly one format.

Usage (CI):
    python3 e2e/e2e_report.py --platform android --lang kotlin \
        --log "$RUNNER_TEMP/kylinaudio-e2e/android-kotlin/e2e.jsonl" \
        --artifact "build/android-x64/release/bin/libkylin_audio.so" \
        --version "$TAG" --runner android-x64-emulator

Exit code is non-zero only when the report status is `fail`. A missing log is a
`not-executable` report (never a pass); use `--reason` to record why.
"""
import argparse
import glob
import os
import sys
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(Path(__file__).resolve().parent))
import e2e_contract  # noqa: E402


def _git_state():
    return e2e_contract.git_state(REPO_ROOT)


def _expand(patterns):
    paths = []
    for pattern in patterns:
        if any(char in pattern for char in "*?["):
            paths.extend(sorted(glob.glob(pattern, recursive=True)))
        else:
            paths.append(pattern)
    return [path for path in paths if os.path.isfile(path)]


def main():
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--platform", required=True)
    parser.add_argument("--lang", required=True)
    parser.add_argument("--log", default="", help="pulled e2e.jsonl from the device")
    parser.add_argument("--version", required=True,
                        help="exact version the run was executed for")
    parser.add_argument("--commit", default="", help="default: git HEAD")
    parser.add_argument("--runner", default="", help="runner label (e.g. android-x64-emulator)")
    parser.add_argument("--artifact", action="append", default=[],
                        help="artifact path or glob whose sha256 is provenance (repeatable)")
    parser.add_argument("--report-dir", default=str(REPO_ROOT / "build" / "e2e"))
    parser.add_argument("--status", choices=("auto", "pass", "fail", "not-executable"),
                        default="auto", help="override only when the reference is real")
    parser.add_argument("--reason", default="", help="why this cell is not green")
    args = parser.parse_args()

    records, summary, problems = [], None, []
    if args.log and os.path.isfile(args.log):
        text = Path(args.log).read_text(encoding="utf-8", errors="replace")
        records, summary, problems = e2e_contract.validate_stream(text)
    elif args.status == "auto":
        problems = ["no e2e.jsonl at %s" % args.log]

    if args.status == "auto":
        if not (args.log and os.path.isfile(args.log)):
            # Nothing was executed: this is not a pass, it is a not-executable cell.
            status = "not-executable"
        else:
            status = "fail" if problems else "pass"
    else:
        status = args.status
    reason = args.reason or "; ".join(problems[:4])
    artifacts = _expand(args.artifact)
    head, dirty = _git_state()
    path = e2e_contract.write_cell_report(
        args.report_dir, args.platform, args.lang, status, reason, records, summary,
        artifacts, args.version, args.commit or head, runner=args.runner,
        worktree_dirty=dirty)
    print("[report] %s/%s status=%s report=%s" % (args.platform, args.lang, status,
                                                  path or "<not written>"))
    if summary is not None:
        print("[report] cases=%s failed=%s skipped=%s"
              % (summary.get("cases"), summary.get("failed"), summary.get("skipped")))
    for problem in problems[:6]:
        print("[report] problem: %s" % problem)
    return 1 if status == "fail" else 0


if __name__ == "__main__":
    sys.exit(main())
