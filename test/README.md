# Test suite map

All test automation lives under `test/`. Suites are **peer directories**; each owns
its own runner entry and its own manifest/config. `test-automation-guide.md` §2 is
the source of truth for this layout; `sdk-e2e-sample-app-matrix.md` §7 owns the
SDK-specific strict-external-consumer rule for `test/e2e/`.

| Suite | Layer / purpose | Runner entry | Needs |
|---|---|---|---|
| `test/unit/` | Unit: the SDK contract helpers, case set, golden payload, C ABI header contract, build-entry options, asset-size guard and the TODO-027 non-interactive dependency gate. Hermetic; temp-dir I/O only, no network. | `python -m pytest test/unit -q` | Python 3.8+ |
| `test/integration/` | Integration: strict external-consumer isolation, committed declaration + lock, producer→consumer manifest round-trip and fail-closed sha256 verification. | `python -m pytest test/integration -q` | Python 3.8+ |
| `test/e2e/` | **E2E**: strict external consumer of the **published** SDK, driven through the single build entry. Eleven-app N+M matrix, shared C01–C09 case set, byte-identical conformance. | `python scripts/build.py test --e2e --version <v> --strict` | published `kylinaudio` bytes, `kyart`, simulator/emulator/device for mobile cells |
| `test/conformance/` | Cross-language conformance of the locally built wrappers (offline, no artifact store). | `python test/conformance/run.py --lang all` | local native lib, per-language toolchains |
| `test/real_audio/` | Functional correctness on **real recorded audio** against the corpus' measured expectations (format facts, levels, endpoints). Missing prerequisites skip with an explicit per-case reason and a separate count; nothing is reported as passed without running. | `python test/real_audio/run.py` / `python scripts/build.py test --real-audio` | provisioned corpus (`KYLINAUDIO_AUDIO_DATA`), local native lib |
| `test/core/`, `test/wrappers/`, `test/case_lists/` | Reserved peer suites for core / wrapper / case-list layers. | not yet populated | — |
| `test/runners/`, `test/tools/`, `test/fixtures/` | Shared runners, shared assertion/serialization helpers and shared fixtures — reusable data lives here, never duplicated per suite. | imported by the suites above | — |
| `test/test_*.py`, `test/run_test.py`, `test/compare_text.py` | Legacy top-level guards retained for backwards compatibility; the build entry still exercises them. | `python scripts/build.py test --lang python --strict` | local native lib |

## One entry per layer

CI calls only `scripts/build.py` — never an inlined per-language command. The
offline PR gate is `build.py test --lang all --strict`; the E2E gate is the same
script with the sanctioned `test --e2e` option, run **after a publish** as its own
stage. `--strict` turns a missing toolchain, device or published byte into a hard
failure, never a silent green cell.

## Deliberately omitted suites

- `test/performance/` — not part of this SDK's acceptance contract; the benchmark
  pipeline lives in `.github/workflows/benchmark.yml`.
- Real-device, iOS Simulator and Android Emulator E2E cells — these need attached
  devices / emulator images and a published `-rcN` artifact. They are listed with
  their runner cells in `test/e2e/README.md` and are release-stage gates; no
  local suite pretends to cover them.
