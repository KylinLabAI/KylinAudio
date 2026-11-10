"""Shared SDK contract helpers for the test tool layer and the E2E consumer cells.

Single source of truth for the canonical result payload, the separate environment
report, the byte-identical conformance comparison, the strict external-consumer
guard, fail-closed sha256 verification, the additive-only manifest reader and the
single-asset size limit consumed by ``scripts/build.py``.

Contracts: ``sdk-e2e-sample-app-matrix.md`` §5.1/§5.3/§6/§7,
``kylin-sdk-architecture.md`` §7.1/§7.3/§7.4, ``test-automation-guide.md`` §2.
"""
from __future__ import annotations

import hashlib
import json
import re
from pathlib import Path
from typing import Any, Iterable, Mapping

# Architecture §7.1: one asset may never exceed 2 GB.
MAX_ASSET_BYTES = 2 * 1024 * 1024 * 1024

RESULT_FIELDS = ("case_id", "ok", "error_code", "value")
ENV_FIELDS = (
    "product", "sdk_version", "platform", "language", "binding",
    "native_loaded", "runner", "device",
)

# A strict external consumer resolves the SDK through published-artifact tooling.
# It must never reach into the producer's own source or build trees, nor link the
# producer's private library-path override (matrix doc §5.1/§7, anti-patterns §11).
_FORBIDDEN_CONSUMER = (
    re.compile(r"(?<![\w])(?:core|wrappers|third_party|build|include)/", re.I),
    re.compile(r"kylin_audio\.h", re.I),
    re.compile(r"KYLINAUDIO_(?:LIB|DIR)", re.I),
)


class ContractError(RuntimeError):
    """A contract violation that must fail the run, never degrade to a skip."""


def canonical_bytes(payload: Mapping[str, Any]) -> bytes:
    """UTF-8, sorted keys, fixed separators, no NaN, trailing LF.

    No timestamps, absolute paths, host names or unnormalized floats are ever
    written into the compared payload (matrix doc §5.3, anti-patterns §11).
    """
    return (
        json.dumps(
            payload, ensure_ascii=False, sort_keys=True,
            separators=(",", ":"), allow_nan=False,
        ) + "\n"
    ).encode("utf-8")


def results_payload(rows: Iterable[Mapping[str, Any]]) -> dict:
    """Build the one canonical payload that the conformance gate compares."""
    out = []
    for row in rows:
        missing = [key for key in RESULT_FIELDS if key not in row]
        if missing:
            raise ContractError("result row missing: " + ", ".join(missing))
        out.append({key: row[key] for key in RESULT_FIELDS})
    return {"results": out}


def _write(path: Any, data: bytes) -> bytes:
    target = Path(path)
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_bytes(data)
    return data


def write_results(path: Any, rows: Iterable[Mapping[str, Any]]) -> bytes:
    """Write ``results.json`` — the ONLY file compared across cells."""
    return _write(path, canonical_bytes(results_payload(rows)))


def write_environment(path: Any, **fields: Any) -> bytes:
    """Write the separate environment report (never part of the compared bytes)."""
    unknown = sorted(set(fields) - set(ENV_FIELDS))
    if unknown:
        raise ContractError("undeclared environment fields: " + ", ".join(unknown))
    return _write(path, canonical_bytes(fields))


def compare_results(golden: bytes, actual: bytes) -> bool:
    """Byte-identical conformance gate — no tolerance, no text similarity."""
    return golden == actual


def assert_external_consumer(text: str, origin: str = "") -> None:
    """Fail closed on any producer-internal reference in a consumer input."""
    for pattern in _FORBIDDEN_CONSUMER:
        match = pattern.search(text)
        if match:
            raise ContractError(
                "%s: consumer input references producer internals (%r); resolve "
                "the SDK through published-artifact tooling only"
                % (origin or "consumer", match.group(0))
            )


def sha256_bytes(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def validate_sha256_digest(expected: str, origin: str = "") -> str:
    """Fail closed on a missing or malformed digest before any byte is consumed."""
    digest = (expected or "").lower()
    if len(digest) != 64 or any(ch not in "0123456789abcdef" for ch in digest):
        raise ContractError("%s: missing or malformed sha256 in the lock" % origin)
    return digest


def verify_sha256(data: bytes, expected: str, origin: str = "") -> None:
    """Fail-closed verification: a missing, malformed or mismatched digest fails."""
    digest = validate_sha256_digest(expected, origin)
    if sha256_bytes(data) != digest:
        raise ContractError("%s: sha256 mismatch — refusing to consume the asset" % origin)


def read_additive_manifest(raw: bytes) -> dict:
    """Read a product manifest as an additive-only public API.

    Unknown fields are preserved verbatim for the consumer; depended-upon fields
    are never renamed or dropped (Architecture §7.3).
    """
    doc = json.loads(raw.decode("utf-8"))
    if not isinstance(doc, dict):
        raise ContractError("product manifest must be a JSON object")
    missing = [key for key in ("product", "version") if key not in doc]
    if missing:
        raise ContractError("product manifest missing: " + ", ".join(missing))
    return doc


def assert_asset_size(path: Any) -> None:
    """Single-asset 2 GB guard (Architecture §7.1)."""
    size = Path(path).stat().st_size
    if size > MAX_ASSET_BYTES:
        raise ContractError(
            "%s is %d bytes, above the %d-byte single-asset limit; split by "
            "component" % (Path(path).name, size, MAX_ASSET_BYTES)
        )
