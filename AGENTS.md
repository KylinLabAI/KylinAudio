# AGENTS.md — KylinAudio

Behavioral guidelines and repo instructions for AI agents working in this SDK repo.

> Behavioral guidelines adapted from Karpathy's CLAUDE.md template.


<!-- ════════════════════════════════════════════════════════════════════════
     PART 1 — STANDARD (generated & maintained by repo-instruction-files skill)
     Do not hand-edit. Regenerate via the skill instead.
     ════════════════════════════════════════════════════════════════════════ -->

## BLOCKING REQUIREMENT — READ THIS FIRST

Before doing any work in any session, your FIRST action MUST be to read
[README.md](README.md). README.md contains the project purpose, repository layout,
common commands, and development workflow — all of which OVERRIDE your default
assumptions about this repo. Do not skip this step.


## BLOCKING REQUIREMENT — Read Engineering Docs First

Before implementing ANY feature, read the design from the central draft
(`kylin_app/draft/KylinAudio/docs/`). Start at `docs/references.md`, then
`engineering/solution.md` → `engineering/core_module_design.md` → `engineering/api.md`.

| Task Type | Docs to Read |
|-----------|--------------|
| New feature | `engineering/requirement.md` → `engineering/solution.md` → `engineering/core_module_design.md` |
| C ABI / core change | `engineering/core_module_design.md` → `engineering/api.md` |
| Wrapper change | `engineering/core_module_design.md` (module boundary) → `engineering/solution.md` §wrappers |
| Binary / distribution change | `engineering/binary-distribution.md` |
| Architecture change | `engineering/solution.md` → `engineering/core_module_design.md` |


## Behavioral Guidelines

### 1. Think Before Coding
*Don't assume. Don't hide confusion. Surface tradeoffs.*

### 2. Simplicity First
*Minimum code that solves the problem. Nothing speculative.*

### 3. Surgical Changes
*Touch only what you must.*

### 4. Goal-Driven Execution
*Define success criteria. Loop until verified.*

### 5. Document First, Then Implement
*Docs lead, code follows. Update the draft before implementing.*


## Editing Rules

- Run the relevant tests after changes — through the single build entry, never a bare
  `cargo test` (that writes the forbidden root `target/`):
  `python3 scripts/build.py test --lang rust --strict`; Python E2E in `wrappers/python`.
  A direct `cargo test` is acceptable only with
  `CARGO_TARGET_DIR=build/host/release/obj`.
- Preserve existing code style.
- Core languages: `rust` (core), `python`/`c`/others (thin wrappers).


## Quality Bar

- All core + wrapper tests pass.
- Lint clean (core has no wrapper includes; wrappers have no recognition reimplementation).
- Public C ABI signatures are stable — do not break existing `kylin_audio_vad_*` /
  `kylin_audio_*` symbols without updating `engineering/api.md` and bumping the version
  per `engineering/binary-distribution.md`.


## Test Automation Layout (MANDATORY)

All committed test cases, fixtures, and test helpers MUST live under the
top-level `test/` tree. Keep the peer suites `unit/`, `integration/`, `e2e/`,
`performance/`, `fixtures/`, and `tools/` under `test/`, with `test/README.md`
as the suite map and one runner entry per suite. A missing suite is valid only
with a written reason in `test/README.md`. Do NOT create or keep a second
top-level `tests/` tree beside `test/`, even when a language's native tooling
discovers cases there — route discovery through the repo's single build/test
entrypoint documented in PART 2. If PART 2 declares no entry yet, flag the gap
and do not invent a second `tests/` tree.
Passing `check_test_layout.py` is not sufficient proof when a top-level `tests/`
exists; the canonical tree and its suite map are the contract.

This rule supersedes any `native-convention exception` in the referenced
guideline for source repos; aligning the checker and guideline is a separate
follow-up.

Reference: `repo-skeleton-creator` Test Automation Layout;
`KylinLab.OPC.Engineering/guidelines/test-folder-compliance.md`.


## Runtime & Temp Files (MANDATORY)

Any runtime-generated artifact MUST be written to the system temp folder
(`$TMPDIR` / `/tmp`), NEVER into the repository tree.


## Secrets In Config / Env Files (MANDATORY)

When the user supplies a config or env file containing secrets, never expose those
values in the chat session or as command-line arguments. Load them into the process
environment at runtime and use them silently; keep `.env` / credential files
gitignored and never commit them.

<!-- ────────────────────────────────────────────────────────────────────────
     END OF PART 1 — STANDARD
     ──────────────────────────────────────────────────────────────────────── -->

<!-- ════════════════════════════════════════════════════════════════════════
     PART 2 — REPO-SPECIFIC GUIDELINES
     Owned by the repo maintainer. Add repo-specific rules below this line.
     You may freely edit here; try to keep PART 1 untouched.
     ════════════════════════════════════════════════════════════════════════ -->

## Project Positioning

KylinAudio is a **cross-platform audio-processing SDK** (VAD / ASR / TTS / audio
utils) — the speech sibling of KylinOCR. Offline-first: one standalone Rust core
behind a stable C ABI, consumed directly or through thin language wrappers. It is
the successor of the speech-recognition seed repo KylinASR, which keeps its own
repo and `kylinasr` distribution unchanged.

## Architecture Constraints (SDK)

- **core/ MUST stay standalone** — it must NOT import or depend on any wrapper
  framework (C ABI / prebuilt library only). This is a hard lint + AGENTS constraint.
- **wrappers/ are thin bindings only** — channel registration + delegation to core/.
  Do NOT reimplement speech-recognition logic in a wrapper.
- **`build/` is the single artifact root** — `scripts/build.py` is the ONLY build
  entry point (local + CI share it). All module build outputs land under
  `build/<platform>/<config>/{bin,lib,stage,pkg}` and the staged packages under
  `build/dist/`. Do NOT scatter build output in source dirs. `build/` is the ONE
  artifact root: the legacy root-level `dist/`, `out/` and cargo's `target/` are
  gone (deleted, not gitignored — a `.gitignore` rule for a pre-existing root is
  not a fix, OutputFolder §0 / §9), and `scripts/build.py` redirects cargo with
  `CARGO_TARGET_DIR` into `build/<p>/<c>/obj`.
- **test/ is centralized** (core + wrappers layered) — not scattered per wrapper.
- **docs/ is a pointer only** — `docs/references.md` points at the centralized draft and
  `docs/engineering` / `docs/production` are machine-local symlinks into it, so the
  draft (`kylin_app/draft/KylinAudio/docs/`) is the single source of truth. There are no
  local `docs/architecture.md` / `docs/api.md` copies. Do NOT add standalone design docs
  that duplicate the draft.
- Do **NOT** reorganize/rename/flatten this generated tree.


## Runtime Dependencies (Toolchain)

- **Rust toolchain** (edition 2021) for the core + examples.
- **Python 3.8+** for the wrapper + E2E (`pytest` optional; inline validation works).
- **C compiler** for `examples/c_example`.


## Build script dev subcommand (`sdk` form)

KylinAudio is a multi-language **SDK library**, so `dev` (ScriptContract section 2.6)
builds the Rust core (debug) and ends at the staged-artifact banner. There is no app
or service to launch, so `DEV_PLAN.launch` is `None` by declaration. `dev --dry-run`
prints the plan with zero side effects. A cheap daily check for the release gates
remains `python3 scripts/build.py test --dry-run`.

## Unified Build

- Single entrypoint: `python3 scripts/build.py build` — run it from the repo root; do
  not hand-run the language toolchain per sub-project.

- CI parity: use the same script entrypoint CI calls in `.github/workflows/ci.yml` (and
  `release.yml` for release-shaped builds). CI adds its own selectors/flags (`--lang`,
  `--platform`, `--version`, `--strict`) — the shared part is the script and the build
  steps inside it, so changing those means changing both.

- Release-shaped build: `python3 scripts/build.py build` followed by
  `python3 scripts/build.py package`, as `release.yml` invokes them.

- Output lands in `build/` (the single artifact root, gitignored). Never `git add`
  build artifacts.

## SDK / Tool Detection & Install

- Required: the toolchains of the languages declared in `LANGS` (`scripts/build.py`): `rust`,
  `python`, `swift`, `cpp`, `dart`, `go`, `node`, `js-lite`, `kotlin`, `arkts`. A bare
  `build` builds all of them — narrow it with `--lang <language>`.

  External CLIs must resolve on `$PATH` (Windows `%PATH%`) at runtime, never via a
  hardcoded absolute path.

- Detect before build: `scripts/build.py` probes the toolchain of every language it is
  about to build and reports what is missing; without `--strict` it skips the affected
  language, so treat a `skip [lang]` line as a failure. There is no `doctor` subcommand.

- Install: language toolchains via the platform package manager / version manager;
  anything installed by hand goes to `~/dev-tools/<tool>-<version>` (one canonical
  version per tool — see the `dev-tools-policy` skill).
