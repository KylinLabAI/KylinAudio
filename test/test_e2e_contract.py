"""Tests for the cross-language E2E output contract and shared fixture.

Covers `e2e/contract.json`, the reference fixture generator
(`e2e/fixtures/gen_fixture.py`) and the stream validator
(`e2e/e2e_contract.py`). Pure Python — no native library required.
"""
from __future__ import annotations

import io
import json
import struct
import subprocess
import sys
import wave
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[1]
E2E_DIR = REPO_ROOT / "e2e"
FIXTURES_DIR = E2E_DIR / "fixtures"
for path in (E2E_DIR, FIXTURES_DIR):
    if str(path) not in sys.path:
        sys.path.insert(0, str(path))

import e2e_contract  # noqa: E402
import gen_fixture  # noqa: E402

CONTRACT = e2e_contract.load_contract()
# Independently recomputed pins (not derived from gen_fixture at test time), so a
# generator change that also rewrites contract.json still fails this guard.
PCM_SHA256 = "d64c4099c356ce9572031229748f2785bd5d814ccef2aff267de52a3beabdd8f"
WAV_SHA256 = "04ab2230c62fafcadd800bba290c54ed5dece6720b28e813d9b9d8499ce41241"
EXPECTED_CASES = [
    "ABI-01", "ABI-02", "ABI-03", "ABI-04", "ABI-05",
    "FUNC-01", "FUNC-02", "FUNC-03", "FUNC-04", "FUNC-05", "FUNC-06",
    "FUNC-07", "FUNC-08", "FUNC-09", "FUNC-10", "FUNC-11",
    "ERR-01", "ERR-02", "ERR-03",
    "LIFE-01",
]


def _case_record(case, status="pass", detail=None, reason=None):
    record = {"case": case, "status": status}
    if detail is not None:
        record["detail"] = detail
    elif status != "skip":
        record["detail"] = {}
    if reason is not None:
        record["reason"] = reason
    return record


def _summary(records):
    return {
        "ok": all(record["status"] == "pass" for record in records),
        "cases": len(records),
        "failed": sum(record["status"] == "fail" for record in records),
        "skipped": sum(record["status"] == "skip" for record in records),
    }


def _stream(records, summary=None):
    summary = summary or _summary(records)
    lines = [json.dumps(record) for record in records]
    lines.append(json.dumps(summary))
    return "\n".join(lines) + "\n"


def _conforming_records():
    return [_case_record(case) for case in EXPECTED_CASES]


# --------------------------- contract description ---------------------------


def test_contract_declares_ordered_sample_cases():
    assert CONTRACT["sample_cases"] == EXPECTED_CASES
    assert len(set(EXPECTED_CASES)) == len(EXPECTED_CASES)


def test_contract_declares_parity_cases_and_layout():
    assert CONTRACT["parity_cases"] == ["PARITY-01", "PARITY-02", "PARITY-03", "PARITY-04"]
    assert CONTRACT["layout"]["pattern"] == "e2e/<Platform>/<Lang>/sample<Platform><Lang>Test/"
    assert CONTRACT["case_record"]["status"] == ["pass", "fail", "skip"]
    assert CONTRACT["summary_record"]["required"] == ["ok", "cases", "failed", "skipped"]


# ------------------------------- shared fixture -----------------------------


def test_fixture_generator_matches_contract():
    pcm = gen_fixture.generate_s16le()
    fixture = CONTRACT["fixture"]
    assert fixture["sample_rate"] == gen_fixture.SAMPLE_RATE == 16000
    assert fixture["channels"] == gen_fixture.CHANNELS == 1
    assert fixture["encoding_tag"] == gen_fixture.ENCODING_TAG == 0
    assert fixture["samples"] == gen_fixture.TOTAL_SAMPLES == 28800
    assert fixture["bytes"] == len(pcm) == 57600
    assert fixture["duration_ms"] == gen_fixture.DURATION_MS == 1800
    assert fixture["sha256"] == PCM_SHA256
    assert gen_fixture.metadata()["sha256"] == PCM_SHA256


def test_fixture_edges_are_silent_and_tone_is_nonzero():
    pcm = gen_fixture.generate_s16le()
    samples = struct.unpack("<%dh" % gen_fixture.TOTAL_SAMPLES, pcm)
    edge = gen_fixture.SILENCE_SAMPLES
    assert samples[:edge] == (0,) * edge
    assert samples[-edge:] == (0,) * edge
    tone = samples[edge:edge + gen_fixture.TONE_SAMPLES]
    assert max(tone) > 0 and min(tone) < 0


def test_fixture_wav_matches_contract():
    wav_bytes = gen_fixture.generate_wav()
    fixture = CONTRACT["fixture"]
    assert wav_bytes[:4] == b"RIFF"
    assert len(wav_bytes) - len(gen_fixture.generate_s16le()) == fixture["wav_header_bytes"]
    assert fixture["wav_sha256"] == WAV_SHA256
    assert gen_fixture.metadata()["wav_sha256"] == WAV_SHA256
    with wave.open(io.BytesIO(wav_bytes), "rb") as reader:
        assert reader.getnchannels() == 1
        assert reader.getsampwidth() == 2
        assert reader.getframerate() == 16000
        assert reader.getnframes() == gen_fixture.TOTAL_SAMPLES


def test_fixture_metadata_matches_contract():
    metadata = gen_fixture.metadata()
    for field in ("sample_rate", "channels", "encoding", "encoding_tag", "amplitude",
                  "silence_seconds", "tone_hz", "tone_seconds", "samples", "bytes",
                  "duration_ms", "sha256", "wav_header_bytes", "wav_sha256"):
        assert metadata[field] == CONTRACT["fixture"][field], field


def test_generator_cli_prints_metadata():
    result = subprocess.run(
        [sys.executable, str(FIXTURES_DIR / "gen_fixture.py")],
        capture_output=True, text=True, cwd=str(REPO_ROOT),
    )
    assert result.returncode == 0, result.stderr
    printed = json.loads(result.stdout)
    assert printed["sha256"] == CONTRACT["fixture"]["sha256"]
    assert printed["samples"] == CONTRACT["fixture"]["samples"]


# --------------------------------- validator --------------------------------


def test_validator_accepts_conforming_stream():
    records, summary, problems = e2e_contract.validate_stream(
        _stream(_conforming_records())
    )
    assert problems == []
    assert len(records) == len(EXPECTED_CASES)
    assert summary["ok"] is True
    assert e2e_contract.required_exit_code(summary) == 0


def test_validator_rejects_skip_marked_ok():
    records = _conforming_records()
    records[0] = _case_record("ABI-01", status="skip", reason="toolchain absent")
    summary = _summary(records)
    summary["ok"] = True  # a skip must never be reported as a pass
    _records, _parsed_summary, problems = e2e_contract.validate_stream(_stream(records, summary))
    assert any("inconsistent" in problem for problem in problems)


def test_required_exit_code_follows_summary_ok():
    assert e2e_contract.required_exit_code({"ok": True}) == 0
    assert e2e_contract.required_exit_code({"ok": False}) == 1


def test_validator_rejects_skip_without_reason():
    records = _conforming_records()
    records[0] = _case_record("ABI-01", status="skip")
    _records, _parsed_summary, problems = e2e_contract.validate_stream(_stream(records))
    assert any("without a non-empty reason" in problem for problem in problems)


def test_validator_rejects_fail_without_error():
    records = _conforming_records()
    records[0] = _case_record("ABI-01", status="fail", detail={"msg": "boom"})
    _records, _parsed_summary, problems = e2e_contract.validate_stream(_stream(records))
    assert any("without a non-empty detail.error" in problem for problem in problems)


def test_validator_rejects_non_json_stdout():
    text = "loading native library...\n" + _stream(_conforming_records())
    _records, _summary, problems = e2e_contract.validate_stream(text)
    assert any("not JSON" in problem for problem in problems)


def test_validator_requires_summary_last():
    stream = _stream(_conforming_records())
    stream += json.dumps(_case_record("ABI-01")) + "\n"
    _records, _summary, problems = e2e_contract.validate_stream(stream)
    assert any("must be the last line" in problem for problem in problems)


def test_validator_rejects_duplicate_case():
    records = _conforming_records()
    records[1] = _case_record("ABI-01")
    _records, _summary, problems = e2e_contract.validate_stream(_stream(records))
    assert any("more than once" in problem for problem in problems)


def test_validator_rejects_summary_count_mismatch():
    records = _conforming_records()
    summary = _summary(records)
    summary["cases"] = len(records) - 1
    _records, _parsed_summary, problems = e2e_contract.validate_stream(_stream(records, summary))
    assert any("summary cases" in problem for problem in problems)


def test_validator_requires_terminal_summary():
    text = "\n".join(json.dumps(record) for record in _conforming_records()) + "\n"
    _records, summary, problems = e2e_contract.validate_stream(text)
    assert summary is None
    assert any("missing terminal summary" in problem for problem in problems)
