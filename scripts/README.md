# kylinaudio in-repo build script

The **single build entry point** shared by local + CI. The command an engineer runs locally is exactly what the CI runner runs
(ScriptContract §0 / §2; Engine §4.1).

The entry point is `scripts/build.py` — there is no `scripts/build.sh` alias and no
`tools/build.py` variant (Engine §2: the single build entry lives under `scripts/`).

## Subcommands (ScriptContract §2; missing any of the six required is non-compliant — only `deps` is optional)

| Call | Purpose | Network |
|------|---------|:---:|
| `build --platform <p> --version <v> [--lang …] [--features …] [--strict] [--e2e]` | build; artifacts land in `build/<p>/<c>/` | No |
| `test [--lang …] [--strict] [--e2e]` | per-language smoke + cross-language conformance | No (`--e2e` needs the published bytes) |
| `clean[:artifact\|:obj\|:cache\|:all]` | graded cleanup | No |
| `package --platform <p> --version <v> [--allow-cross]` | collect + rename by asset name, land in `build/dist/` | No |
| `publish …` | build + publish to KylinArtifacts, attaching the release note as the store release body (the only step that necessarily touches the network) | Yes |

`test` also takes `--no-conformance`, which skips the cross-language conformance pass (the
default runs it whenever `--lang` is `all`).

`build --e2e` and `test --e2e` are the sanctioned SDK-specific E2E option of the
**existing** subcommands — never a second entry point. `build --e2e` restores the
selected strict external-consumer cells and does not run them; `test --e2e` builds
+ runs them and then delegates the byte-identical comparison to
`test/e2e/scripts/compare.py`. Both accept the standard `--app` / `--platform` /
`--lang` / `--version` / `--strict` selectors. `--strict` makes a missing
toolchain, device or pinned published byte a hard failure, never a green skip.
The stage runs **after a publish** as its own CI gate; CI YAML only calls this
script. See `test/e2e/README.md` for the matrix and the justified omissions.

## Parameters (ScriptContract §3)

| Parameter | Rule | Anchor |
|-----------|------|--------|
| `--lang` | language subset; full value set: ScriptContract §3.1; the value → asset-token mapping in this section is the sole authority (copy: `app-release-build-script-creator/references/lang-token-map.md`) | §3.1 |
| `--platform` | `any` or `<os>-<arch>`; default `auto` = the host-native target (CI pins it explicitly so the artifact's platform never depends on the runner); anything outside the set errors directly, no silent downgrade | §3.2 |
| `--version` | CI passes an exact v-prefixed version, strictly consistent with the source tag; when omitted, read the repo package manifest (a `dev` fallback is an anti-pattern) | §3.3 |
| `--strict` | **required for CI**: missing toolchain = fatal; local best-effort (prints `skip [lang]`) | §3.4 |
| `--allow-cross` | `build`/`package`/`publish` share the same semantics: open non-host-native targets within the Engine §3 matrix | §3.2 |

Plus one GLOBAL option that belongs to no subcommand: `--config <debug|release|relwithdebinfo|minsizerel>`
(default `release`, OutputFolder §3.3). It is accepted only BEFORE the subcommand
(`build.py --config debug build …`), which is why it is listed here rather than among the
per-subcommand extras below.

#### Extra options of a subcommand (ScriptContract §2.1)

A genuinely needed extra belongs to the **right subcommand**, never to the five-parameter
top-level set. This repo has exactly three:

1. `build --features <f[,f]>` forwards extra cargo
features to the rust core. Its only real user is the CUDA / whisper.cpp GPU backend
(`cuda` in `core/local/Cargo.toml`), which is **Linux/Windows only** — on macOS the script
fails with a one-line reason instead of a linker error. The default build (no
`--features`) is byte-identical to what CI runs.

2. `build --feature <vad,asr,tts>` compiles only the named
capabilities (capability-roadmap §3 Feature flag). It passes `--no-default-features`
plus the matching cargo features to the rust core, so a pruned capability is neither
compiled nor advertised by `kylin_audio_capabilities()`. Omit it to build every
capability, as CI does. `asr` implies `vad` (the recognizer segments on the VAD
boundary).

3. **`publish --notes-file <path>`**, the explicit override for the release-note source
   (see *`publish` release note* below). It is deliberately a *file* rather than an
   inline note argument: the body is routinely bilingual and multi-KB, so accepting it
   inline would leak it into `ps` on the caller's side and into the CI log. (The script
   then hands the body to `kyart publish --notes <body>` as one argv element — that is
   the CLI's own interface; the guarantee this repo makes is that *its* callers never
   type the body on a command line.)

#### `--version` manifest resolution (ScriptContract §3.3)

With `--version` omitted the script probes the repo's **own** package manifests in this order and
takes the first compliant, `v`-normalized hit — `kylinartifacts.json`, `package.json`, `Cargo.toml`,
`pyproject.toml`, `pubspec.yaml`, `build.gradle(.kts)`, `pom.xml`, `*.csproj`.

A repo whose version source of truth is a **one-line version file** rather than a language manifest
(a Cargo workspace root that carries no `version` key, for example) is covered by the second probe
tier: `VERSION`, `version.txt`, `<product>.version`, `<product_with_underscores>.version`
(`kylinaudio` → `kylinaudio.version`, then the actual `kylin_audio.version`). The last resort is the repo's own latest
`v*` git tag (the source tag IS the version, Engine quick-reference), reported with a warning so the
ambiguity stays visible. Nothing available → **hard failure** (never a silent `dev`).

#### `package` sources (`PACKAGE_SOURCES`, OutputFolder §0)

`package` collects **only** the subdirectories listed in `PACKAGE_SOURCES`. The scaffold's
default is `("bin", "lib", "pkg")`; **this repo narrows it to `("pkg",)`** because it is an
SDK that wraps its deliverable into `pkg/` — otherwise the intermediate `.so` / `.dylib` / `.a` left in `bin`/`lib` are published
as if they were assets. A staged file that already carries the canonical asset name (including a
`<language>` segment) is copied **verbatim**; only un-named files are renamed to the App form.

#### `publish` environment (ScriptContract §2.5)

`publish` is the ONLY network step and the ONLY publish endpoint; it attaches `--release-type`
itself (`-rcN` ⇒ `non-official`) so callers never pass it (Engine §4.4). It publishes every
`build/dist/<product>-<version>-*` asset, parsing `<product>` / `<version>` / `<language>` /
`<platform>` out of EACH asset's own name. The KylinArtifacts CLI is resolved in THREE tiers:
env `KYLINARTIFACTS_DIR`, else `$KYLIN_OPC_DIR/KylinArtifacts`, else a shallow clone of
`KYLINARTIFACTS_REPO` at `KYLINARTIFACTS_VERSION` into `build/.cache/KylinArtifacts` (a
network fetch — that is why an air-gapped runner should set one of the first two). It is
**not** a package-manager install. Missing CLI or missing assets ⇒ **hard failure** (an
unfilled publish must never report green).

#### Non-interactive dependency bootstrap (TODO-027)

KyArt install/pull and tooling Git clones inherit no GUI credential helper from
this repo. Every such subprocess runs with `GIT_TERMINAL_PROMPT=0` and a
process-scoped highest-priority empty `credential.helper`, so an ambient macOS
`osxkeychain` entry cannot open a keychain dialog. Existing `GIT_CONFIG_*`
pairs are preserved and the empty helper is appended at the next free index;
`KYLIN_ALLOW_GUI_CRED=1` is the explicit private-mirror opt-out and removes the
static empty helper. No token is ever placed on an argv, in a file or in a log.

The consumer E2E gate first proves the committed `test/e2e/kylinartifacts.lock`
against the local store (manifest/lock agreement, host proof, `.kyart-store.json`
slot index, sha256, real slot bytes and vendor-link provenance). A proven ready
tree prints `==> deps already satisfy test/e2e/kylinartifacts.lock; skip kyart install`
and makes no KyArt or Git invocation. `--force-install` restores even when ready,
`--skip-install` is a hard no-restore override, and the two flags together fail
closed. `pull-kylinaudio.py` applies the same proven-ready skip before resolving
KyArt or Git: it requires the root manifest to agree with the committed E2E lock
and proves the vendor tree against that lock. A fresh checkout without a proven
vendor tree is unproven and restores normally. See the shared
[non-interactive dependency bootstrap best practice](../../../../KylinLab.OPC/KylinLab.OPC.Engineering/best_practice/non-interactive-dependency-bootstrap-keychain-popups.md).

`publish` is also the one subcommand that may have to BUILD first (ScriptContract §2.5:
build + package → artifact CLI). When `build/dist/` is already populated — the CI case, where
the builders hand the staged assets over — it publishes them as-is and never rebuilds.
Otherwise its `--lang` default is the repo's **producible set** (`PUBLISH_LANGS` =
`rust,python,swift,cpp,dart,go,node,js-lite,java,kotlin,arkts`) rather than `all`, because a
language whose toolchain is registered but not installed on a given host is fatal under
`--strict`.
`CHECK_ONLY_LANGS` is `rust` alone and it is a DIFFERENT axis: it only exists so the
completeness gate does not go looking for a `<language>`-segmented asset that cannot exist
(the core ships as the bare `<platform>` slice). `rust` is therefore in BOTH sets —
check-only for the gate, publishable as the core slice. `python` is in neither exempt sense:
it stages a real deliverable, `kylinaudio-<v>-python-any.whl`, and is checked like any other
binding. Nothing else is exempt since `swift` gained a real SwiftPM wrapper in Phase 0.4.
Seven of the nine bindings below the core pair are a pure source copy needing no compiler
(`swift`, `go`, `node`, `js-lite`, `java`, `kotlin`, `arkts`); `cpp` and `dart`
compile/typecheck first, so they keep their toolchain probe and a host
without `cc` / `flutter` will fail `publish --strict` loudly rather than skip a declared
deliverable.
A local re-run over a stale `build/<p>/<c>/pkg` still fails loudly on an asset-name collision —
that is the guard working; run `clean:artifact` first.

#### `package` gates: thin-wrapper + completeness (SDK-only, fail closed)

`package` asserts three things before it reports success, because each defect class ships
green CI and wrong assets:

- **Thin-wrapper gate (`_assert_thin`).** Every language binding is a thin wrapper over the
  single core and MUST embed no core lib — the native core ships as a separate per-platform
  core slice the consumer resolves at install time. Any asset shaped
  `<product>-<version>-<language>-any.<ext>` that carries `lib/<os>-<arch>/`,
  `native/<os>-<arch>/` (hyphenated or segmented), or a compiled core lib inside an
  `<os>/<arch>/` directory **fails the build**. The gate is SDK-only *by construction*: it
  only inspects assets carrying a `<language>` segment **and** platform `any`, so the native
  core slices and every App asset are never touched.
- **Completeness gate (`assert_complete`).** Every language the invocation declared must
  have produced its asset: a declared `--lang` that produced nothing, or a declared language
  with no registered token at all (a `LANGS` ↔ token-map drift, i.e. a synonym token split
  waiting to happen), is a hard failure under `--strict` and a loud warning locally. A
  release must never ship a partial language set. Scope, stated honestly:
  * `--lang all` (i.e. a `package` row that passes no `--lang` — the default, and what most
    workflow rows do) does **not** participate, because such a row legitimately follows a
    `build` that produced only a subset (one platform's core slice, or just the wheel);
    expanding `all` would report work this invocation was never asked to do. The rows that
    DO get checked are the ones naming their languages explicitly.
  * `CHECK_ONLY_LANGS` (`rust`) is skipped: it stages the bare `<platform>` core slice,
    which carries no `<language>` segment.
  * It is a **one-way** check (declared ⊆ staged) — it does not flag a *stray* staged asset,
    because
  `build/<p>/<c>/pkg` legitimately accumulates across invocations for the same platform and
  the CI matrix merges several platforms into one `build/dist`. Stray-file and asset-name
  validation belong to `app-release-artifact-gate` (PackageConfig §8).

- **Single-asset size guard (`_assert_asset_sizes`).** No delivery-ready asset may
  exceed the 2 GB single-asset limit (`kylin-sdk-architecture.md` §7.1); an
  oversized archive must be split by component. The limit and the check live in
  the shared `test/tools/sdk_contract.py`, so there is no second copy to drift.

**All gates run BEFORE anything is copied into `build/dist/`.** That ordering is
load-bearing: copying first would leave a rejected asset sitting in the delivery staging
root, where a later run that merely deletes the offending wrapper *source* would not remove
it — nothing re-copies or prunes `build/dist/` — and `publish` would then upload it.

On the Woodpecker hub the two builder trees are merged with `cp -r`, which overwrites
silently, so the hub additionally asserts that **no asset name arrives from both builders**
before it publishes. `cmd_package`'s collision guard is per-invocation and never sees the
merged tree.

The `package` half of each `build` row is **not implied** — `package` only collects
`build/<p>/<c>/pkg` → `build/dist`, so a `build` row without its matching `package` row
stages assets that are never collected, never published, and never reach QA while the
pipeline stays green.

#### `publish` slot (PackageConfig §2.2 / §4)

The store names the stored asset after the **slot** it is handed, so `publish` addresses each
asset by its slot, never by the bare platform:

| Asset | Slot |
|---|---|
| native core `kylinaudio-<v>-darwin-arm64.zip` | `darwin-arm64` |
| language binding `kylinaudio-<v>-python-any.whl` | `python-any` (composite `<language>-<platform>`) |

Using the bare `<platform>` for a binding writes **every** language of one version to the SAME
stored asset — the last writer wins, every other language disappears and the pipeline still
reports success. A slot the store's grammar cannot express — i.e. one that is neither `any`
nor matches `[a-z0-9]+(-[a-z0-9]+)*` (a token containing `+`, such as `c++`) — is reported
with a loud WARNING instead of being silently re-spelled.

#### `--lang` → asset `<language>` token (ScriptContract §3.1 — the sole authority)

`--lang` is a CLI **alias**; the asset token is what appears in the filename and the slot.

| `--lang` | asset token | note |
|---|---|---|
| `rust` | — (no segment) | the core provider: its asset is the bare `<platform>` slice |
| `python` | `python` | `kylinaudio-<v>-python-any.whl` |
| `cpp` | **`cplusplus`** | `cpp` is only the CLI alias. The token is `cplusplus`, **never `c++`**: `+` cannot appear in the store slot or in the asset filename on every consumer path, so a `c++` asset either collapses onto the bare `any` slot — where every language overwrites ONE stored asset — or is rejected by the filename gate. Never emit both `cpp-any` and `cplusplus-any`. |
| `dart` | `dart` | |
| `go` | `go` | |
| `node` | `ts` | |
| `js-lite` | `wasm` | browser-only standalone package |
| `java` | `java` | standalone JNA module (`wrappers/java`) |
| `kotlin` | `kotlin` | |
| `arkts` | `arkts` | |

`swift` gained a real wrapper in Phase 0.4 (`wrappers/swift`, a SwiftPM package that loads
the core with `dlopen`), so it is now token-mapped (`swift`), in `PUBLISH_LANGS`, and no
longer check-only. Its `build` step is a pure source copy (no compiler), so `publish`
works on any host; `ci.yml`'s `swift-native` job still gates on
`build.py test --lang swift` (the Apple system-backend typecheck + self-test seam), which
is macOS-only and therefore skipped elsewhere by the toolchain probe.

#### `publish` release note (ScriptContract §2.5 / §6.4)

The store keeps **ONE release per product+version** holding every platform's asset, so its
description cannot be per-asset. `kyart publish` takes the body only from `--notes` and never
refreshes it afterwards — so `publish` attaches the note to **every** asset command, taken
from the **annotated tag message of `<version>`**:

1. `--notes-file <path>` — the explicit override. A wrong path or an empty file is a **hard
   failure before anything uploads**, so a typo can never publish a note-less release.
2. otherwise `git tag -l --format='%(contents)' <version>`.

A **lightweight** tag is *rejected* (its `git cat-file -t` is `commit`, not `tag`) rather than
quietly using the commit message as a changelog. "Could not read the tag" and "the tag has an
empty message" are reported **separately**, because their remedies differ and re-creating an
already-published tag is forbidden. When nothing resolves, the script **warns loudly and still
publishes** — the description must never be able to block the artifacts — but a silent fallback
is prohibited.

The note is decoded as UTF-8 with `errors="replace"` and is **never echoed** into the log (it
is attached once per asset); only its **size in bytes** and its source are reported.

```bash
# what CI runs — the annotated tag message is attached automatically
python3 scripts/build.py publish --version v0.1.0 --strict
# no annotated tag, or a hand-written changelog (a RELATIVE path is read from the repo root):
python3 scripts/build.py publish --version v0.1.0 --strict --notes-file /path/to/notes.md
```

### Lightweight switches (keep the single entry cheap enough to run daily)

The entry point stays single — heavy steps are switched off by flags, never bypassed
by hand-running the toolchain:

| Switch | Effect | Controls |
|--------|--------|----------|
| `--dry-run` | print every command, execute nothing (zero side effects: no install/write/delete/network) | `run()` / `rmtree()` / `copy2()` / `ensure_layout()` / `run_step` layout / `cmd_package` staging |

The per-language steps here have no separate install / SDK-consumption / packaging
phase, so `--no-install` / `--no-sdk` / `--no-package` are deliberately **not**
generated (skill plan B5: switches per B3 resolution).

`dev` is the `sdk` form: it runs the `DEV_PLAN` build (`cargo build` into `build/<platform>/debug/obj`) and ends at the staged-artifact banner. This is a pure client SDK with no app or service to launch, so `DEV_PLAN.launch` is `None` by declaration.
### `--strict` two-tier semantics (ScriptContract §3.4)

| Mode | When toolchain missing | Usage |
|------|------------------------|-------|
| default (local) | prints `skip [lang]`, continues with other languages | runs on any machine |
| `--strict` (CI) | **fatal error**, fails immediately | ensures CI is not "green but missing pieces" |

### `clean` gradient (OutputFolder §6.2)

| Form | Action | Clears `build/.cache` |
|------|--------|:---:|
| `clean` (default) | `rm -rf build/<p>/<c>` | **No** |
| `clean:artifact` | clears only `bin` / `lib` / `pkg` / `stage` | **No** |
| `clean:obj` | clears `obj` / `gen` | **No** |
| `clean:cache` | `rm -rf build/.cache` | Yes (only this tier, and explicit) |
| `clean:all` | `rm -rf build` | Yes (full restart) |

> Red line: the default `clean` **must not** delete `build/.cache`, otherwise every clean triggers a full re-download of dependencies.

## Output layout (OutputFolder §0 / §2)

```
build/
├─ .cache/<tool>/                      # dependency cache: the only directory that should be cached by default
├─ 3rd/<platform>/<config>/            # third-party dependency materialization prefix
├─ host/<config>/{obj,bin}             # build-machine tools (used during cross-compilation)
├─ <platform>/<config>/{gen,obj,lib,bin,stage,test,pkg}
└─ dist/                               # delivery staging root: output of package, input of publish
```

## host → target matrix (Engine §3 · sole authority)

| Build host | Buildable / publishable targets |
|---|---|
| macOS | `darwin-arm64` `darwin-x64` `ios-arm64` `ios-sim-*` `android-*` `linux-*` `ohos-arm64` `wasm32` |
| Windows | `windows-x64` `android-*` `ohos-arm64` |
| Linux | `linux-x64` `linux-arm64` `android-*` `ohos-arm64` `wasm32` |

`wasm32` / `ios-sim-*` are **build-time** slugs only, and **never enter asset names** (Engine §3 "build-time vs publish-time").

`any` (platform-independent assets, ScriptContract §4 / PackageConfig §2) is **host-independent**: every host
builds it and it never needs `--allow-cross`, so it is deliberately absent from the three rows above
(which list only `<os>-<arch>` targets).

## CI wiring (Engine §4.1 / §6.1)

The workflow YAML only does thin orchestration: triggers, matrix→script-parameter mapping, secrets, publish glue.
Every build/test step is a single line `build <cmd>` and **must carry `--strict`**; no step may
EXECUTE a toolchain command directly (a tool name appearing in a COMMENT is not an
invocation) — every compile/test path goes through `scripts/build.py`.

Every `build` row has a matching `package` row, and `publish` is a single call carrying only
`--version` and `--strict`:

```bash
python3 scripts/build.py publish --version "$TAG" --strict
```

It never takes `--lang` / `--platform` / `--release-type` (it derives `--release-type` itself
from `-rcN` and attaches the release note itself), and no workflow ever inlines
`kyart publish`. `--strict` is part of that call, not optional: without it an empty
`build/dist/` only warns.

### This repo runs TWO backends (they are complementary)

| Track | Files | Trigger | Platforms | Wrappers |
|---|---|---|---|---|
| **Woodpecker** (source of truth) | `.woodpecker/ci-{macos,windows,hub}.yaml` + `.woodpecker/release-{verify,macos,windows,hub}.yaml` | manual pipeline with `RELEASE_TAG`, or a tag event (`CI_COMMIT_TAG`) — no forge webhook on this fleet | linux-x64, darwin-x64, darwin-arm64, ios-arm64, android-arm64, windows-x64, ohos-arm64 | all 7 + `python-any` |
| **GitHub Actions** (private mirror) | `.github/workflows/{ci,release,cleanup,benchmark}.yml` | tag push to `KylinLabAI/KylinAudio` | linux-x64, darwin-x64, darwin-arm64, ios-arm64, windows-x64 | `python-any` only |

The repo is **Gitee-hosted** (`origin` → `gitee.com/KylinLab/KylinAudio`), which is why
Woodpecker is the source of truth: GitHub Actions only runs on GitHub, so the mirror track
exists purely as an independent quality gate. It **cannot** build `android-arm64` (needs the
agent's NDK) or `ohos-arm64` (the DevEco native SDK is Windows-only, and no GitHub-hosted
runner has it), which is why those two live only on the Woodpecker track. Both tracks publish
to the same KylinArtifacts product+version and both go through `build.py publish`.

On Woodpecker, one `.woodpecker/<name>.yaml` file is exactly **ONE** workflow (the filename is
the name), OS routing is the **workflow-level** `labels: { platform: <os>/<arch> }` map, and
`image:` is the step's **shell** (`bash` / `cmd`) — not a container tag. There is no
`build-linux` file: the Linux agent is the publish hub and never compiles. Cross-agent hand-off
is a zero-credential LAN Samba share (`macos/dist` + `windows/dist`), and the hub fails loudly
on a builder's **missing or EMPTY** `dist/` before it publishes anything.

## Language wiring (`run_step()`)

`run_step()` is filled per repo — it holds the per-language standard tool calls (thin wrapper,
zero business logic) and redirects every output into `build/<p>/<c>/{gen,obj,lib,bin,stage,test,pkg}`:

| `--lang` | build | test |
|---|---|---|
| `rust` | `cargo build --profile <c> --target <triple>` (CARGO_TARGET_DIR → `obj`) | `cargo fmt --all -- --check` + `cargo clippy` (WARN level — see below) + `cargo test` (+ the real-model gates when `KYLINAUDIO_WHISPER_MODEL` is set) |
| `python` | `pip wheel --no-deps --wheel-dir obj/wheel wrappers/python` → `pkg/` as `kylinaudio-<v>-python-any.whl` | pytest + `test/run_test.py` + the Python E2E |
| `cpp` | `cc` build of `examples/c_example` against the C ABI **+** the thin `cplusplus-any` bundle (the C ABI example is a CHECK — it stages nothing on its own, so `cpp` would otherwise never appear in `build/dist`) | runs the built example |
| `swift` | stages `swift-any` (SwiftPM source package, **no compiler**); `test` typechecks the Apple backend with `xcrun swiftc` (macOS-only) | the fake-recognizer self-test seam (macOS-only) |
| `dart` | `flutter pub get` + `flutter analyze` (needs `flutter` on PATH) | `flutter test` |
| `go` `node` `js-lite` `java` `kotlin` `arkts` | thin `<token>-any.tar.gz` — a pure source copy (wrapper glue + the C ABI header + in-package `kylinaudio.json`), **no compiler**, so it is NOT gated by a toolchain probe on `build` | — (the toolchain probe still applies on `test`) |

`SOURCE_COPY_ONLY_LANGS` is the exact set exempted from the `build`-phase toolchain probe —
`swift`, `go`, `node`, `js-lite`, `java`, `kotlin`, `arkts`. The exemption exists because probing a pure
source copy silently **dropped** `arkts` (probe `hvigorw`/`ohpm`, neither installed on the
macOS agent) from an otherwise complete staging, so a declared language produced no asset.

`cpp` and `dart` stage a binding bundle too but are deliberately **NOT** exempt: their build
steps compile/typecheck first (`cc` on `examples/c_example`; `flutter pub get` +
`flutter analyze`). Exempting them meant a host without those tools sailed past the probe
and then died inside the step with a bare `toolchain executable 'flutter' not found`,
instead of getting the actionable `missing toolchain for --lang dart`. The probe always
applies on `test`, where every toolchain is genuinely required.

`build` / `test` / `clean` / `package` / `publish` themselves are implemented by the scaffold —
`package` keeps compound extensions intact (`.tar.gz` never collapses to `.gz`), enforces the
thin-wrapper + completeness gates, and `publish` drives the KylinArtifacts CLI and attaches the
release note.

Every `BINDING_TOKENS` wrapper's staging tree (go / node / js-lite / java / kotlin / arkts /
cpp / dart) also gets an in-package **`kylinaudio.json`** (`write_product_metadata`, PackageConfig
§6.6): the asset's version, platform, a per-file
sha256 list, and this package's own `dependencies` read from the repo's `kylinartifacts.json`
(reduced to the `{product, version}` REQUIREMENT shape — consumer placement keys never travel
inside a package). It is written **LAST**, after every other file is staged, so the digest list
covers them all and excludes itself. That is what lets a consumer's `kyart install` resolve the
whole closure from its own top-level declaration alone; a package with no runtime requirement
omits the field, so older consumers keep working. The python wheel is the one exception: it is
`pip wheel`'s own output copied into `pkg/`, so the script does not inject package metadata
into it.

## Tests

`test/test_build_targets.py` (stdlib `unittest`, no deps) guards what the release process
depends on:

1. Default (no `--platform`) resolves to the **host-native** target only.
2. A slug outside the host's `HOST_MATRIX` row is a hard **error** — never a silent fallback to
   something buildable, which would build and publish the wrong artifact.
3. A slug inside the matrix that is not host-native requires `--allow-cross`.
4. `any` is host-independent and never needs `--allow-cross`.
5. Every platform slug the workflows ask a host for is inside that host's row, is a registered
   slug, and has a cargo triple — the `BUILD_STAGE_ONLY` slugs (`wasm32`, `ios-sim-*`) never
   enter an asset name; `wasm32` carries the emscripten triple (G-15, the js-lite core), while a
   build-stage slug without a registered triple (`ios-sim-*`) fails fast in `cargo_triple()`.
   (This guard previously *enforced* the missing `ohos-arm64` triple instead of catching it.)
6. Store slots: a language binding publishes under the composite `<language>-<platform>` slot,
   the native core under its bare platform slot, `cpp`'s token is `cplusplus` (never `c++`),
   every declared token is a legal slot, and an AppleDouble `._<asset>` sidecar is not an asset.
7. The completeness gate: a complete set passes; a missing language, a tokenless language, or
   a core slice are each classified correctly; `--strict` fails and local only warns; the
   thin-wrapper gate never inspects a core slice.
8. The release note: a missing or empty `--notes-file` is a hard failure, a valid one is read
   as the body (including non-ASCII), an unresolvable version warns and continues, and
   `--release-type` is derived from the version shape.
9. The release note again, against real git: an annotated tag with an **empty** message is
   reported unresolved (so the loud warning fires and no blank body is attached), and a
   lightweight tag is rejected without smuggling in the commit message.
10. Gate **ordering**: a fat wrapper rejected by the thin gate is never copied into
    `build/dist/`, and the gate genuinely fires (asserted on the rejection message, so the
    test cannot pass for an unrelated reason).
11. Archive inspection: `.tar` / `.tar.gz` / `.tgz` / `.tar.bz2` / `.tar.xz` and the zip
    family are really opened and really return members, and an unreadable archive returns
    empty rather than raising. (An extension the contract accepts but the inspector forgot
    would surface as a false "unsupported archive format" failure.) `.tar.zst` is the one
    accepted extension with no test: the stdlib `tarfile` has no zstd codec, so no sample
    can be built without an external `zstd`.
12. Toolchain-probe scope: the pure-source-copy wrappers are exempt on `build`, `cpp`/`dart`
    are not, the two-tier skip/fatal semantics hold, and an unknown `--lang` is rejected.

```bash
python3 test/test_build_targets.py
```

### Rust static checks: why clippy is NOT run with `-D warnings`

The step runs `cargo fmt --all -- --check` (hard gate) and `cargo clippy --all-targets --release`
at **warn** level, so every finding is printed in the step log while `cargo test` remains
the hard gate. Denying warnings used to make `test --lang rust` red on **both** hosts: the
core's C-ABI layer carries ~45 pre-existing clippy findings —
`not_unsafe_ptr_arg_deref` / `missing_safety_doc` on the `kylin_*` entry points (raw
pointers are the ABI by design), plus `unnecessary_cast`, `unused_doc_comments`,
`missing_const_for_thread_local` and `manual_strip` — which blocked the release gate for
debt that belongs to the core. Re-tightening this to `-D warnings` is a recorded open item
for the core cleanup; it is not a drive-by edit because AGENTS.md forbids changing public
C ABI signatures casually.
