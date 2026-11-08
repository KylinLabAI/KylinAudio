"""Release-gate semantics (sdk-wrapper-e2e-plan.md §7 Phase 5).

The gate must refuse to publish when a required E2E cell failed or has no report
for the exact version+commit being published, and it must print "not executable
here" cells distinctly from "passed here" ones so a green gate can never imply
that a CI-dependent cell ran.

These tests exercise `evaluate_gate` (pure) and the CLI wrapper; they need no
native library, no device, and no network.
"""
from __future__ import annotations

import importlib.util
import json
import os
import subprocess
import sys
from pathlib import Path

import pytest

REPO_ROOT = Path(__file__).resolve().parents[1]
HARNESS_PATH = REPO_ROOT / "test" / "conformance" / "run.py"
VERSION = "v0.1.0-rc1"
COMMIT = "0123456789abcdef0123456789abcdef01234567"


def _load_harness():
    spec = importlib.util.spec_from_file_location("conformance_gate", HARNESS_PATH)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


HARNESS = _load_harness()


def _report(platform, lang, status="pass", version=VERSION, commit=COMMIT, reason=""):
    return {
        "schema": 1,
        "kind": "kylin-e2e-cell",
        "platform": platform,
        "lang": lang,
        "runner": "test-runner",
        "status": status,
        "reason": reason,
        "version": version,
        "commit": commit,
        "worktree_dirty": False,
        "generated_at": "2026-11-08T00:00:00Z",
        "library": {"path": "/tmp/kylin_audio.dll", "sha256": "a" * 64},
        "summary": {"ok": status == "pass", "cases": 20, "failed": 0, "skipped": 0},
        "cases": [],
    }


def _all_reports(status="pass", skip_documented=True):
    out = []
    for platform, langs in HARNESS.REQUIRED_CELLS.items():
        for lang in langs:
            if skip_documented and (platform, lang) in HARNESS.DOCUMENTED_SKIP_CELLS:
                continue
            out.append(_report(platform, lang, status))
    return out


def _by_cell(result):
    return {row["cell"]: row for row in result["rows"]}


def test_complete_matrix_passes_and_documented_skip_is_never_green():
    result = HARNESS.evaluate_gate(_all_reports(), VERSION, COMMIT)
    assert result["exit_code"] == 0
    cells = _by_cell(result)
    # js-lite is a real, host-independent cell (emscripten wasm + Node) since
    # G-15 closed; it is no longer a documented skip anywhere.
    assert cells["any/js-lite"]["status"] == "pass"
    assert all(status != "documented-skip" for status in
               [row["status"] for row in result["rows"]])
    assert cells["win/python"]["status"] == "pass"
    assert cells["ios/swift"]["status"] == "pass"


def test_version_bump_without_rerun_is_missing_and_blocks():
    # The reports were produced for VERSION; publishing v0.1.0-rc2 must not reuse them.
    result = HARNESS.evaluate_gate(_all_reports(), "v0.1.0-rc2", COMMIT)
    assert result["exit_code"] == 1
    assert all(row["status"] == "missing"
               for row in result["rows"] if row["status"] != "documented-skip")
    assert "another version/commit" in _by_cell(result)["win/python"]["reason"]


def test_commit_mismatch_blocks():
    result = HARNESS.evaluate_gate(_all_reports(), VERSION, "f" * 40)
    assert result["exit_code"] == 1
    assert _by_cell(result)["win/node"]["status"] == "missing"


def test_dirty_worktree_reports_cannot_certify_a_release():
    reports = _all_reports()
    for entry in reports:
        entry["worktree_dirty"] = True
    result = HARNESS.evaluate_gate(reports, VERSION, COMMIT)
    assert result["exit_code"] == 1
    row = _by_cell(result)["win/python"]
    assert row["status"] == "missing"
    assert "dirty worktree" in row["reason"]


def test_failed_cell_blocks_even_when_other_reports_pass():
    reports = _all_reports()
    reports.append(_report("win", "node", status="fail",
                           reason="FUNC-05 segment text differs"))
    result = HARNESS.evaluate_gate(reports, VERSION, COMMIT)
    assert result["exit_code"] == 1
    row = _by_cell(result)["win/node"]
    assert row["status"] == "fail"
    assert "FUNC-05" in row["reason"]


def test_not_executable_is_reported_but_not_green():
    reports = [entry for entry in _all_reports()
               if not (entry["platform"] == "mac" and entry["lang"] == "cpp")]
    reports.append(_report("mac", "cpp", status="not-executable",
                           reason="no C/C++ compiler"))
    result = HARNESS.evaluate_gate(reports, VERSION, COMMIT)
    assert result["exit_code"] == 0
    assert _by_cell(result)["mac/cpp"]["status"] == "not-executable"
    text = HARNESS._format_gate(result, VERSION, COMMIT, "/tmp/e2e", len(reports))
    assert "NOT EXECUTED HERE (1)" in text
    assert "PASSED WITH GAPS" in text
    # The unexecuted cell must not appear in the PASSED HERE block.
    passed_block = text.split("NOT EXECUTED HERE")[0]
    assert "mac/cpp" not in passed_block


def test_gate_scope_excludes_other_platforms_but_never_greens_them():
    reports = [entry for entry in _all_reports() if entry["platform"] == "win"]
    result = HARNESS.evaluate_gate(reports, VERSION, COMMIT, scope=["win"])
    assert result["exit_code"] == 0
    cells = _by_cell(result)
    assert cells["win/python"]["status"] == "pass"
    assert cells["mac/python"]["status"] == "out-of-scope"
    assert cells["ohos/arkts"]["status"] == "out-of-scope"
    text = HARNESS._format_gate(result, VERSION, COMMIT, "/tmp/e2e", len(reports))
    assert "track scope: win" in text
    assert "OUT OF SCOPE FOR THIS TRACK" in text
    # scope is not a pass: nothing outside it may appear in the executed block.
    passed_block = text.split("NOT EXECUTED HERE")[0]
    assert "mac/python" not in passed_block
    assert "win/python" in passed_block


def test_gate_scope_still_blocks_a_missing_in_scope_cell():
    reports = [entry for entry in _all_reports()
               if not (entry["platform"] == "win" and entry["lang"] == "node")]
    result = HARNESS.evaluate_gate(reports, VERSION, COMMIT, scope=["win"])
    assert result["exit_code"] == 1
    cells = _by_cell(result)
    assert cells["win/node"]["status"] == "missing"
    assert cells["mac/python"]["status"] == "out-of-scope"


def test_publish_steps_never_disable_the_e2e_gate():
    repo = Path(HARNESS.__file__).resolve().parents[2]
    pipelines = (sorted((repo / ".woodpecker").glob("*.yaml"))
                 + sorted((repo / ".github" / "workflows").glob("*.yml")))
    assert pipelines, "no CI pipeline files found"
    for pipeline in pipelines:
        text = pipeline.read_text(encoding="utf-8")
        assert "--e2e-gate none" not in text, (
            "%s publishes with the E2E gate disabled (G-16)" % pipeline.name)


def test_woodpecker_hub_gates_publish_on_the_builder_reports():
    repo = Path(HARNESS.__file__).resolve().parents[2]
    hub = (repo / ".woodpecker" / "ci-hub.yaml").read_text(encoding="utf-8")
    assert "--e2e-gate build/e2e" in hub
    assert "--e2e-gate-scope mac,win,linux" in hub
    # The reports must arrive from both builders, not be regenerated on the hub.
    assert "$BRIDGE/macos/e2e" in hub
    assert "$BRIDGE/windows/e2e" in hub


def test_cli_gate_check_writes_report_and_exits_nonzero_on_missing(tmp_path):
    (tmp_path / "cells").mkdir()
    for entry in _all_reports():
        name = "%s-%s-%s.json" % (entry["platform"], entry["runner"], entry["lang"])
        (tmp_path / "cells" / name).write_text(json.dumps(entry), encoding="utf-8")
    cmd = [sys.executable, str(HARNESS_PATH), "--gate-check",
           "--version", VERSION, "--commit", COMMIT, "--gate-dir", str(tmp_path)]
    completed = subprocess.run(cmd, capture_output=True, text=True, check=False,
                               cwd=str(REPO_ROOT))
    assert completed.returncode == 0, completed.stdout + completed.stderr
    assert "E2E GATE: PASSED" in completed.stdout
    assert "PASSED HERE" in completed.stdout
    assert "NOT EXECUTED HERE (0)" in completed.stdout

    tuned = subprocess.run(cmd + ["--version", "v9.9.9-rc9"], capture_output=True,
                           text=True, check=False, cwd=str(REPO_ROOT))
    assert tuned.returncode == 1
    assert "E2E GATE: FAILED" in tuned.stdout


def test_gate_cells_cover_the_plan_matrix():
    # The required matrix is the plan's §6.1/§7 contract, not an ad-hoc subset.
    # Dart is a desktop row on all three platforms; Swift is macOS-only (G-18).
    assert set(HARNESS.REQUIRED_CELLS["win"]) == set(HARNESS.DESKTOP_LANGS) | {"dart"}
    assert set(HARNESS.REQUIRED_CELLS["mac"]) == (
        set(HARNESS.DESKTOP_LANGS) | {"dart", "swift"})
    assert set(HARNESS.REQUIRED_CELLS["linux"]) == set(HARNESS.DESKTOP_LANGS) | {"dart"}
    assert set(HARNESS.REQUIRED_CELLS["ios"]) == {"swift", "cpp"}
    assert set(HARNESS.REQUIRED_CELLS["android"]) == {"kotlin", "dart"}
    assert set(HARNESS.REQUIRED_CELLS["ohos"]) == {"arkts"}
    # js-lite is host-independent (wasm), so it is one `any` row, not per-desktop.
    assert set(HARNESS.REQUIRED_CELLS["any"]) == {"js-lite"}


def test_wrong_struct_field_order_is_caught_by_the_contract():
    # A wrapper that swaps start_ms/end_ms still emits type-correct JSON; the
    # v2 semantic guard must turn that into a failure (the plan's broken-wrapper
    # acceptance probe), while VAD [start, end] pairs stay untouched.
    contract = HARNESS.e2e_contract
    ok_stream = ('{"case":"FUNC-05","status":"pass","detail":'
                 '{"fullText":"hello","count":1,"segments":'
                 '[{"text":"hello","start_ms":0,"end_ms":1800,"confidence":0.9}]}}\n'
                 '{"ok":true,"cases":1,"failed":0,"skipped":0}\n')
    records, summary, problems = contract.validate_stream(
        ok_stream, expected=["FUNC-05"])
    assert summary is not None and not problems, problems

    swapped = ('{"case":"FUNC-05","status":"pass","detail":'
               '{"fullText":"hello","count":1,"segments":'
               '[{"text":"hello","start_ms":1800,"end_ms":0,"confidence":0.9}]}}\n'
               '{"ok":true,"cases":1,"failed":0,"skipped":0}\n')
    _records, _summary, problems = contract.validate_stream(
        swapped, expected=["FUNC-05"])
    assert any("field order/layout" in problem for problem in problems), problems

    vad = ('{"case":"FUNC-01","status":"pass","detail":'
           '{"segments":[[8000,20800]]}}\n'
           '{"ok":true,"cases":1,"failed":0,"skipped":0}\n')
    _records, _summary, problems = contract.validate_stream(vad, expected=["FUNC-01"])
    assert not problems, problems


REPORT_CLI = REPO_ROOT / "e2e" / "e2e_report.py"


def _mobile_log():
    cases = HARNESS.e2e_contract.load_contract()["sample_cases"]
    lines = [json.dumps({"case": case, "status": "pass", "detail": {}}) for case in cases]
    lines.append(json.dumps({"ok": True, "cases": len(cases), "failed": 0, "skipped": 0}))
    return "\n".join(lines) + "\n"


def _run_report_cli(tmp_path, log_text, extra=()):
    log = tmp_path / "e2e.jsonl"
    if log_text is not None:
        log.write_text(log_text, encoding="utf-8")
    cmd = [sys.executable, str(REPORT_CLI), "--platform", "android", "--lang", "kotlin",
           "--log", str(log), "--version", VERSION, "--commit", COMMIT,
           "--runner", "android-x64-emulator", "--report-dir", str(tmp_path),
           "--artifact", str(log)] + list(extra)
    return subprocess.run(cmd, capture_output=True, text=True, check=False,
                          cwd=str(REPO_ROOT))


def test_mobile_report_cli_writes_provenance_bound_pass(tmp_path):
    completed = _run_report_cli(tmp_path, _mobile_log())
    assert completed.returncode == 0, completed.stdout + completed.stderr
    report_path = tmp_path / "cells" / "android-android-x64-emulator-kotlin.json"
    report = json.loads(report_path.read_text(encoding="utf-8"))
    assert report["status"] == "pass"
    assert report["version"] == VERSION and report["commit"] == COMMIT
    assert len(report["library"]["sha256"]) == 64
    assert report["summary"]["cases"] == 20


def test_mobile_report_cli_missing_log_is_not_executable(tmp_path):
    completed = _run_report_cli(tmp_path, None, ["--reason", "no device attached"])
    assert completed.returncode == 0, completed.stdout + completed.stderr
    report = json.loads((tmp_path / "cells" / "android-android-x64-emulator-kotlin.json")
                        .read_text(encoding="utf-8"))
    assert report["status"] == "not-executable"
    assert "no device attached" in report["reason"]


def test_mobile_report_cli_failed_stream_fails_the_job(tmp_path):
    lines = _mobile_log().splitlines()
    lines[0] = json.dumps({"case": "ABI-01", "status": "fail",
                           "detail": {"error": "missing export"}})
    completed = _run_report_cli(tmp_path, "\n".join(lines) + "\n")
    assert completed.returncode == 1
    report = json.loads((tmp_path / "cells" / "android-android-x64-emulator-kotlin.json")
                        .read_text(encoding="utf-8"))
    assert report["status"] == "fail"
