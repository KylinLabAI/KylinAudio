"""Executable form of the E2E JSON output contract (sdk-wrapper-e2e-plan.md §4.4).

A sample prints one JSON object per executed case on stdout, then a terminal
summary object. Diagnostics go to stderr. This module validates that stream so
the conformance harness (and any sample's own self-check) applies the same rules
everywhere instead of re-implementing them.

The authoritative machine-readable description is `e2e/contract.json`.
"""
from __future__ import annotations

import json
from pathlib import Path

CONTRACT_PATH = Path(__file__).resolve().parent / "contract.json"
STATUSES = ("pass", "fail", "skip")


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
