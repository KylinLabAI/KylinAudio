#!/usr/bin/env python3
"""Internal E2E helper: byte-identical conformance comparison.

Called by ``scripts/build.py test --e2e`` after the selected cells have written
their canonical results. A payload that is not itself canonical (timestamps,
absolute paths, unnormalized floats, unsorted keys) is rejected rather than
normalized into a pass.
"""
from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

TEST_DIR = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(TEST_DIR / "tools"))

from sdk_contract import canonical_bytes, compare_results  # noqa: E402

EXIT_OK = 0
EXIT_MISMATCH = 1


def compare(golden_path, result_paths, strict=False):
    if not result_paths:
        print("no result payload to compare — refusing a green but empty gate",
              file=sys.stderr)
        return EXIT_MISMATCH
    golden = Path(golden_path).read_bytes()
    try:
        golden_payload = json.loads(golden.decode("utf-8"))
    except (UnicodeDecodeError, ValueError) as exc:
        print("GOLDEN is not valid JSON (%s)" % exc, file=sys.stderr)
        return EXIT_MISMATCH
    if "results" not in golden_payload:
        print("GOLDEN has no 'results' array", file=sys.stderr)
        return EXIT_MISMATCH
    if not compare_results(golden, canonical_bytes(golden_payload)):
        print("GOLDEN is not a canonical payload", file=sys.stderr)
        return EXIT_MISMATCH
    if strict and len({str(p) for p in result_paths}) != len(result_paths):
        print("duplicate result payloads under --strict — refusing a padded gate",
              file=sys.stderr)
        return EXIT_MISMATCH
    for path in result_paths:
        raw = Path(path).read_bytes()
        try:
            payload = json.loads(raw.decode("utf-8"))
        except (UnicodeDecodeError, ValueError) as exc:
            print("%s: not a JSON result payload (%s)" % (path, exc), file=sys.stderr)
            return EXIT_MISMATCH
        if not compare_results(raw, canonical_bytes(payload)):
            print("%s: result payload is not canonical" % path, file=sys.stderr)
            return EXIT_MISMATCH
        if "results" not in payload:
            print("%s: result payload has no 'results' array" % path, file=sys.stderr)
            return EXIT_MISMATCH
        if not compare_results(golden, raw):
            print("%s: byte mismatch against the reviewed golden" % path,
                  file=sys.stderr)
            return EXIT_MISMATCH
    print("CONFORMANCE OK: %d payload(s) byte-identical" % len(result_paths))
    return EXIT_OK


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--golden", required=True)
    parser.add_argument("--results", nargs="+", required=True)
    parser.add_argument("--strict", action="store_true",
                        help="a missing payload is a hard failure (no silent skip)")
    args = parser.parse_args(argv)
    missing = [p for p in args.results if not Path(p).is_file()]
    if missing:
        print("missing result payload(s): %s%s" % (
            ", ".join(missing), " (fatal under --strict)" if args.strict else ""),
            file=sys.stderr)
        return EXIT_MISMATCH
    return compare(args.golden, args.results, strict=args.strict)


if __name__ == "__main__":
    sys.exit(main())
