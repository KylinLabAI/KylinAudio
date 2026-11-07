"""Executable form of the E2E JSON output contract (sdk-wrapper-e2e-plan.md §4.4).

A sample prints one JSON object per executed case on stdout, then a terminal
summary object. Diagnostics go to stderr. This module validates that stream so
the conformance harness (and any sample's own self-check) applies the same rules
everywhere instead of re-implementing them.

The authoritative machine-readable description is `e2e/contract.json`.
"""
from __future__ import annotations

import hashlib
import json
import os
from datetime import datetime, timezone
from pathlib import Path

CONTRACT_PATH = Path(__file__).resolve().parent / "contract.json"
STATUSES = ("pass", "fail", "skip")

# Per-cell baseline / release-gate fragment (sdk-wrapper-e2e-plan.md §7 Phase 5).
REPORT_KIND = "kylin-e2e-cell"
REPORT_SCHEMA = 1


def sha256_file(path) -> str:
    if not path or not os.path.isfile(str(path)):
        return ""
    digest = hashlib.sha256()
    with open(str(path), "rb") as handle:
        for chunk in iter(lambda: handle.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def host_slug() -> str:
    import platform as _platform
    system = {"Windows": "windows", "Darwin": "macos", "Linux": "linux"}.get(
        _platform.system(), _platform.system().lower())
    machine = {"AMD64": "x64", "x86_64": "x64", "arm64": "arm64",
               "aarch64": "arm64"}.get(_platform.machine(), _platform.machine().lower())
    return "%s-%s" % (system, machine)


def git_state(repo_root) -> tuple:
    """(commit, dirty) for provenance.

    A report produced from a dirty worktree must NOT certify a release: it claims
    a commit that does not contain the code that produced the evidence. The gate
    treats such reports as missing, so evidence is always regenerated post-commit.
    """
    import subprocess
    try:
        head = subprocess.run(["git", "-C", str(repo_root), "rev-parse", "HEAD"],
                              capture_output=True, text=True, check=False)
        status = subprocess.run(["git", "-C", str(repo_root), "status", "--porcelain"],
                                capture_output=True, text=True, check=False)
    except OSError:
        return "", True
    if head.returncode != 0:
        return "", True
    return head.stdout.strip(), bool(status.stdout.strip())


def write_cell_report(report_dir, platform, lang, status, reason, records, summary,
                      artifacts, version, commit, runner="", worktree_dirty=False):
    """Write one version/commit-bound cell report (baseline + gate fragment).

    `artifacts` is a path or list of paths whose sha256 is recorded as provenance.
    Never raises into the caller's run: a report failure is a warning, not a
    reason to turn a real execution into an ambiguous result.
    """
    if not report_dir:
        return ""
    paths = artifacts if isinstance(artifacts, (list, tuple)) else [artifacts]
    paths = [str(path) for path in paths if path]
    directory = os.path.join(str(report_dir), "cells")
    try:
        os.makedirs(directory, exist_ok=True)
        report = {
            "schema": REPORT_SCHEMA,
            "kind": REPORT_KIND,
            "platform": platform,
            "lang": lang,
            "runner": runner or host_slug(),
            "status": status,
            "reason": reason or "",
            "version": version or "",
            "commit": commit or "",
            "worktree_dirty": bool(worktree_dirty),
            "generated_at": datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
            "library": {
                "path": paths[0] if paths else "",
                "sha256": sha256_file(paths[0]) if paths else "",
            },
            "artifacts": [{"path": path, "sha256": sha256_file(path)} for path in paths],
            "summary": summary or {},
            "cases": records or [],
        }
        path = os.path.join(directory, "%s-%s-%s.json"
                            % (platform, report["runner"], lang))
        with open(path, "w", encoding="utf-8") as handle:
            json.dump(report, handle, indent=2, sort_keys=True)
            handle.write("\n")
        return path
    except OSError as exc:
        print("WARNING: could not write the %s/%s cell report: %s" % (platform, lang, exc))
        return ""


def load_contract(path=None) -> dict:
    with open(path or CONTRACT_PATH, "r", encoding="utf-8") as handle:
        return json.load(handle)


def expected_cases(contract=None) -> list:
    contract = contract or load_contract()
    return list(contract["sample_cases"])


def required_exit_code(summary: dict) -> int:
    """The process exit code a sample must return for this summary."""
    return 0 if bool(summary.get("ok")) else 1


def _is_summary(record: dict) -> bool:
    return "ok" in record and "cases" in record


def _check_v2_payload(case: str, detail: dict, problems: list) -> None:
    """Field-order guard for recognize_v2 payloads (plan §7 Phase 5).

    A wrapper that decodes `KylinSegment` with the wrong field order still emits
    type-correct JSON (swapped start_ms/end_ms look like plausible integers), so
    a type-only check cannot catch it. The ABI guarantees chronological,
    non-negative segments; asserting that here makes the wrong layout a visible
    sample failure (and therefore a gate failure) instead of a silent pass.
    """
    segments = detail.get("segments")
    # Only recognize_v2 payloads carry fullText + object segments; VAD details
    # also use a "segments" key but as [start, end] pairs, which this guard must
    # not reinterpret.
    if "fullText" not in detail or not isinstance(segments, list):
        return
    count = detail.get("count")
    if isinstance(count, int) and not isinstance(count, bool) and count != len(segments):
        problems.append("%s: count %d != len(segments) %d" % (case, count, len(segments)))
    for index, segment in enumerate(segments):
        if not isinstance(segment, dict):
            problems.append("%s: segments[%d] is not an object" % (case, index))
            continue
        start = segment.get("start_ms")
        end = segment.get("end_ms")
        if not isinstance(start, int) or isinstance(start, bool):
            problems.append("%s: segments[%d].start_ms is not an integer" % (case, index))
            continue
        if not isinstance(end, int) or isinstance(end, bool):
            problems.append("%s: segments[%d].end_ms is not an integer" % (case, index))
            continue
        if start < 0 or end < 0:
            problems.append("%s: segments[%d] has a negative timestamp" % (case, index))
        elif start > end:
            problems.append("%s: segments[%d] start_ms %d > end_ms %d "
                            "(struct field order/layout?)" % (case, index, start, end))


def validate_stream(text: str, expected=None, contract=None):
    """Validate a sample's stdout JSON-lines stream against the contract.

    Returns ``(records, summary, problems)``. ``problems`` is empty when the
    stream conforms; ``summary`` is ``None`` when no terminal summary exists.
    """
    contract = contract or load_contract()
    expected = list(expected) if expected is not None else list(contract["sample_cases"])
    known = set(expected) | set(contract["parity_cases"])
    problems = []
    lines = [line for line in text.splitlines() if line.strip()]
    if not lines:
        return [], None, ["stdout is empty: expected case records and a terminal summary"]

    records = []
    summary = None
    for index, line in enumerate(lines, start=1):
        try:
            record = json.loads(line)
        except json.JSONDecodeError as exc:
            problems.append("line %d is not JSON: %s" % (index, exc))
            continue
        if not isinstance(record, dict):
            problems.append("line %d is not a JSON object" % index)
            continue
        if _is_summary(record):
            if summary is not None:
                problems.append("more than one summary record (line %d)" % index)
            if index != len(lines):
                problems.append("summary record must be the last line (found at line %d)" % index)
            summary = record
            continue
        records.append(record)

    counts = {status: 0 for status in STATUSES}
    seen = []
    for index, record in enumerate(records, start=1):
        case = record.get("case")
        status = record.get("status")
        if not isinstance(case, str) or not case:
            problems.append("case record %d has no 'case' id" % index)
            continue
        if case not in known:
            problems.append("case record %d has unknown case id %r" % (index, case))
        if status not in STATUSES:
            problems.append("case %s has invalid status %r" % (case, status))
        else:
            counts[status] += 1
        if case in seen:
            problems.append("case %s emitted more than once" % case)
        seen.append(case)
        detail = record.get("detail")
        if "detail" in record and not isinstance(detail, dict):
            problems.append("case %s detail is not an object" % case)
        if isinstance(detail, dict):
            _check_v2_payload(case, detail, problems)
        if status == "skip":
            reason = record.get("reason")
            if not isinstance(reason, str) or not reason.strip():
                problems.append("case %s is skip without a non-empty reason" % case)
        if status == "fail":
            if not isinstance(detail, dict):
                problems.append("case %s is fail without a detail object" % case)
            else:
                error = detail.get("error")
                if not isinstance(error, str) or not error.strip():
                    problems.append("case %s is fail without a non-empty detail.error" % case)

    if seen != expected:
        problems.append(
            "case ids/order mismatch: expected %s, got %s" % (expected, seen)
        )

    if summary is None:
        problems.append("missing terminal summary record")
        return records, summary, problems

    if not isinstance(summary.get("ok"), bool):
        problems.append("summary 'ok' is not a boolean")
    for field in ("cases", "failed", "skipped"):
        value = summary.get(field)
        if not isinstance(value, int) or isinstance(value, bool):
            problems.append("summary %r is not an integer" % field)
    if summary.get("cases") != len(records):
        problems.append(
            "summary cases=%r but %d case record(s) were emitted"
            % (summary.get("cases"), len(records))
        )
    if summary.get("failed") != counts["fail"]:
        problems.append(
            "summary failed=%r but %d case(s) failed"
            % (summary.get("failed"), counts["fail"])
        )
    if summary.get("skipped") != counts["skip"]:
        problems.append(
            "summary skipped=%r but %d case(s) were skipped"
            % (summary.get("skipped"), counts["skip"])
        )
    derived_ok = counts["fail"] == 0 and counts["skip"] == 0 and seen == expected
    if isinstance(summary.get("ok"), bool) and summary["ok"] != derived_ok:
        problems.append(
            "summary ok=%r is inconsistent with executed cases (derived ok=%r)"
            % (summary["ok"], derived_ok)
        )
    return records, summary, problems
