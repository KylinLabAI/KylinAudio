# Development Workflow (end-to-end)

KylinASR is built following the KylinAgents 9-agent autonomous engineering workflow
(`KylinLab.OPC/KylinAgents/workflows/main_workflow.md`). This document records the
stages executed to take the SDK from conception to the official v0.1.0 GitHub release.

## Stage → deliverable map

| Stage | Owner (agent) | Deliverable | Location |
| --- | --- | --- | --- |
| A · Requirement | PM | PRD | `kylin_app/draft/KylinASR/docs/engineering/requirement.md` |
| B · Architecture | Eng-Arch | solution + core module design | `.../solution.md`, `.../core_module_design.md`, `architecture.md`, `api.md` |
| C · UI/UX (API) | UI/UX | C-ABI contract (SDK has no UI) | `.../api.md` |
| D · Detailed Design | Full-Stack | tech design | `.../tech_design.md` |
| E · Test Strategy | QA | E2E strategy + plan | `.../ta_solution.md`, `.../ta_plan.md` |
| F · Impl Planning | Full-Stack | feature→I plan | `.../plan.md` |
| H · Repo Scaffold | Eng-Arch | SDK skeleton | `repo-skeleton-creator --repo-type sdk --sdk-core-lang rust` |
| I · Implementation | Full-Stack | code + tests | `core/`, `wrappers/`, `examples/`, `test/` |
| J · QA/E2E + CI | QA + CI | internal-test CI + E2E | `.github/workflows/ci.yml`, Python E2E |
| K · Release | QA + Release | official GitHub release | `.github/workflows/release.yml`, tag `v0.1.0` |
| L · Operations | Ops | tutoring/runbook | `kylin_app/apps/KylinASR/reports/ops-tutoring-report.md` |
| M · User Growth | Growth | launch posts | `kylin_app/apps/KylinASR/reports/user-growth-report.md` |

## Key conventions enforced (SDK rules)
- **core/ standalone** — zero wrapper dependency, exposed via C ABI (`kylin_vad_*` /
  `kylin_asr_*`).
- **wrappers/ thin** — delegate only, no recognition reimplemented.
- **dist/ centralized** — lib + include staged for distribution.
- **docs/ pointer** — `kylin_app/draft/KylinASR/docs/` is the single source of truth.

## Release result (v0.1.0)
- GitHub (public, CI+release): https://github.com/KylinLabAI/KylinASR
  - Release `v0.1.0` published with `kylin_asr_{macos,ubuntu,windows}-latest.zip`.
- Gitee (origin mirror): https://gitee.com/KylinLab/KylinASR
- CI green on ubuntu/macos/windows (build + `cargo test` + Python E2E).
- R1 internal package: `kylin_app/apps/KylinASR/package/v0.1.0/` (`ReleaseNotes.md` + `package.zip`).

## Notes / scope
- `DemoAsrModel` is a deterministic, model-free reference recognizer so the full
  pipeline runs offline in CI/E2E. Real models implement the `AsrModel` trait.
- `wrappers/python` + `examples/c_example` are implemented; Go/Java/C++/TS are thin
  skeletons following the same delegation contract (follow-up to v0.1.0).
- `core/cloud` (cloud ASR) is a placeholder; v0.1.0 is offline-only.
