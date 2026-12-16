# Consumer-side E2E — strict external consumer

This subtree is an **independent consumer** of the published SDK even though it is
colocated in the producer repository (`test-automation-guide.md` §2,
`sdk-e2e-sample-app-matrix.md` §7). It resolves `kylinaudio` **only** through the
published-artifact tooling:

```bash
artifact-cli add kylinaudio --version v0.1.0 --lang python   # declaration
artifact-cli install --frozen                                 # committed lock, sha256 fail-closed
python scripts/build.py test --e2e --cell sampleWinGoTest --version v0.1.0 --strict
```

`kylinartifacts.json` (intent) and `kylinartifacts.lock` (pin) are both committed.
The lock carries the real sha256 of the published `kylinaudio v0.1.0` assets; a
missing, malformed or mismatched digest is a hard failure. At run time `run.py`
first applies a lock-verified readiness gate over the committed lock and local
bytes: manifest/lock
agreement, host proof, `.kyart-store.json` slots, sha256, real slot bytes and
vendor-link provenance. A proven tree prints
`==> deps already satisfy test/e2e/kylinartifacts.lock; skip kyart install` and
invokes neither KyArt nor Git. An unproven tree restores through the same
standard entry with `GIT_TERMINAL_PROMPT=0` plus a process-scoped empty
`credential.helper`; `KYLIN_ALLOW_GUI_CRED=1` is the private-mirror opt-out.
`--force-install` restores even when ready, `--skip-install` is a hard
no-restore override, and the conflicting pair fails before app selection.
CI (`--strict`) still requires a prior `artifact-cli install --frozen`: if the
gate says restore, strict mode fails closed instead of silently repairing the
runner. Every restored asset is then sha256-verified against the lock
**fail-closed** before any case executes. No producer source,
internal header, wrapper source, build output, private library-path override or
committed binary may be referenced here. A missing native core is a **hard error**,
never a cue for a pure-language fallback.

## Matrix (N+M, 11 apps)

Six platform-primary + five language-primary cells, covering 6/6 platforms and
11/11 public language entry points. The complete cell list, with platform,
language, binding and runner, is `apps/matrix.json`.

**Status: DECLARED, not yet executable.** `apps/matrix.json` is the auditable
coverage contract (cells, runners, bindings); it is NOT proof that a cell has
passed. The per-language executables are not shipped in this change (see
*Justified omissions* below). `run.py` exits `2` for an unresolved cell, so a
declared-but-not-implemented cell can never be graded as a pass; until the cell
executables land, `test --e2e` therefore fails closed and writes **no** result
payload. `scripts/build.py test --e2e` is wired to clear stale payloads before
each run, collect one canonical payload per selected cell once executables exist,
and pass **all** of them to the byte-identical compare gate — an empty result set
is a hard failure.

| Axis | Cells |
|---|---|
| Platform-primary | `sampleWinGoTest`, `sampleMacNodeTest`, `sampleLinuxCppTest`, `sampleIOSSwiftTest`, `sampleAndroidKotlinTest`, `sampleOhosArkTSTest` |
| Language-primary | `sampleMacPythonTest`, `sampleMacRustTest`, `sampleMacJavaTest`, `sampleAndroidDartTest`, `sampleMacWasmTest` |

Extra runs of the same app cover architecture variants: macOS x64 + arm64, iOS
device + simulator, Android emulator + device. The Android cell uses an **arm64**
emulator image — the published slice is `android-arm64`, so an x86_64 emulator
cannot be release evidence. `sampleMacWasmTest` is a **headless-browser** cell; a
Node-only JS run does not cover the browser WASM branch.

## Contract

- One shared case set `cases/v1.json` (C01–C09) with reviewed fixed goldens;
  canonical expected payload `golden/v1.json`.
- Each cell writes a canonical `results.json` (UTF-8, sorted keys, fixed numeric
  formatting, no timestamps/paths/hostnames) and a **separate** `environment.json`
  carrying product, version, platform, language, binding, runner and
  `native_loaded` asserted from the runtime — never assumed.
- `scripts/compare.py` compares the results payload **byte-identically** across all
  cells. A mismatch fails the run even if every app individually returned 0.
- Exit codes: `0` all cases pass, `1` functional / conformance failure,
  `2` environment/setup failure (SDK not resolved, native lib not loaded, device
  unavailable). `--strict` never converts a missing cell into a green one.
- `scripts/run.py` and `scripts/compare.py` are **internal helpers** called by
  `scripts/build.py test --e2e`. There is no second build entry and no standalone
  workflow for this subtree.

## Justified omissions (no silent drops)

- **Cell executables for the ten non-host languages are not shipped in this
  change.** They need their per-language published thin-wrapper asset, toolchain,
  simulator/emulator or device, and a published `-rcN` artifact — all release-stage
  or environment-provisioning work, explicitly outside this item's scope. The
  cells are declared here with their runner assignments so coverage is auditable;
  `run.py` reports `exit 2` for an unresolved cell instead of a fake pass. Each
  cell's executable lands in the same PR as its published wrapper asset.
- **No `-dev` co-development link is used as release evidence**; it has no sha256
  anchor.
- Real-device and nightly trend runs belong to the release pipeline, not this tree.

## Cadence (CI calls only `scripts/build.py`)

| Stage | Entry |
|---|---|
| Every PR | `build.py test --lang all --strict` (offline smoke + conformance) |
| Candidate publish | `build.py test --e2e --version <rcN> --strict` across all runner cells |
| Nightly | full matrix including real devices and both macOS arches |
| Official release | `build.py test --e2e` smoke against the official bytes |

Failure artifacts (`results.json`, logs, crashes, screenshots) are collected by the
CI stage; API, case, golden and app changes land in the same PR.
