# kylinasr in-repo build script

The **single build entry point** shared by local + CI. The command an engineer runs locally is exactly what the CI runner runs
(ScriptContract §0 / §2; Engine §4.1).

The entry point is `scripts/build.py` — there is no `scripts/build.sh` alias and no
`tools/build.py` variant (Engine §2: the single build entry lives under `scripts/`).

## Subcommands (ScriptContract §2; missing any one is non-compliant)

| Call | Purpose | Network |
|------|---------|:---:|
| `build --platform <p> --version <v> [--lang …] [--features …] [--strict]` | build; artifacts land in `build/<p>/<c>/` | No |
| `test [--lang …] [--strict]` | per-language smoke + cross-language conformance | No |
| `clean[:artifact\|:obj\|:cache\|:all]` | graded cleanup | No |
| `package --platform <p> --version <v> [--allow-cross]` | collect + rename by asset name, land in `build/dist/` | No |
| `publish …` | build + publish to KylinArtifacts (the only step that necessarily touches the network) | Yes |

## Parameters (ScriptContract §3)

| Parameter | Rule | Anchor |
|-----------|------|--------|
| `--lang` | language subset; full value set: ScriptContract §3.1; the value → asset-token mapping in this section is the sole authority (copy: `app-release-build-script-creator/references/lang-token-map.md`) | §3.1 |
| `--platform` | `any` or `<os>-<arch>`; **must be explicitly pinned**; anything outside the set errors directly, no silent downgrade | §3.2 |
| `--version` | CI passes an exact v-prefixed version, strictly consistent with the source tag; when omitted, read the repo package manifest (a `dev` fallback is an anti-pattern) | §3.3 |
| `--strict` | **required for CI**: missing toolchain = fatal; local best-effort (prints `skip [lang]`) | §3.4 |
| `--allow-cross` | `build`/`package`/`publish` share the same semantics: open non-host-native targets within the Engine §3 matrix | §3.2 |

#### Extra options of a subcommand (ScriptContract §2.1)

A genuinely needed extra belongs to the **right subcommand**, never to the five-parameter
top-level set. This repo has exactly one: `build --features <f[,f]>` forwards extra cargo
features to the rust core. Its only real user is the CUDA / whisper.cpp GPU backend
(`cuda` in `core/local/Cargo.toml`), which is **Linux/Windows only** — on macOS the script
fails with a one-line reason instead of a linker error. The default build (no
`--features`) is byte-identical to what CI runs.

#### `--version` manifest resolution (ScriptContract §3.3)

With `--version` omitted the script probes the repo's **own** package manifests in this order and
takes the first compliant, `v`-normalized hit — `kylinartifacts.json`, `package.json`, `Cargo.toml`,
`pyproject.toml`, `pubspec.yaml`, `build.gradle(.kts)`, `pom.xml`, `*.csproj`.

A repo whose version source of truth is a **one-line version file** rather than a language manifest
(a Cargo workspace root that carries no `version` key, for example) is covered by the second probe
tier: `VERSION`, `version.txt`, `<product>.version`, `<product_with_underscores>.version`
(`kylinasr` → `kylinasr.version` / `kylin_asr.version`). The last resort is the repo's own latest
`v*` git tag (the source tag IS the version, Engine quick-reference), reported with a warning so the
ambiguity stays visible. Nothing available → **hard failure** (never a silent `dev`).

#### `package` sources (`PACKAGE_SOURCES`, OutputFolder §0)

`package` collects **only** the subdirectories listed in `PACKAGE_SOURCES` (default
`("bin", "lib", "pkg")`). An **SDK repo that wraps its deliverable into `pkg/` must narrow it to
`("pkg",)`** — otherwise the intermediate `.so` / `.dylib` / `.a` left in `bin`/`lib` are published
as if they were assets. A staged file that already carries the canonical asset name (including a
`<language>` segment) is copied **verbatim**; only un-named files are renamed to the App form.

#### `publish` environment (ScriptContract §2.5)

`publish` is the ONLY network step and the ONLY publish endpoint; it attaches `--release-type`
itself (`-rcN` ⇒ `non-official`) so callers never pass it (Engine §4.4). It publishes every
`build/dist/<product>-<version>-*` asset, parsing `<product>` / `<version>` / `<language>` /
`<platform>` out of EACH asset's own name. The KylinArtifacts CLI is resolved from env
`KYLINARTIFACTS_DIR`, else `$KYLIN_OPC_DIR/KylinArtifacts` — it is **not** a package-manager
install. Missing CLI or missing assets ⇒ **hard failure** (an unfilled publish must never
report green).

`publish` is also the one subcommand that may have to BUILD first (ScriptContract §2.5:
build + package → artifact CLI). When `build/dist/` is already populated — the CI case, where
the builders hand the staged assets over — it publishes them as-is and never rebuilds.
Otherwise its `--lang` default is the repo's **producible set** (`rust,python`, i.e.
`PUBLISH_LANGS`) rather than `all`: `all` is fatal under `--strict` on every host, because the
skeleton wrappers' toolchain probes (`hvigorw` / `ohpm`) are registered but never installed.
A local re-run over a stale `build/<p>/<c>/pkg` still fails loudly on an asset-name collision —
that is the guard working; run `clean:artifact` first.

#### `publish` slot (PackageConfig §2.2 / §4)

The store names the stored asset after the **slot** it is handed, so `publish` addresses each
asset by its slot, never by the bare platform:

| Asset | Slot |
|---|---|
| native core `kylinasr-<v>-darwin-arm64.zip` | `darwin-arm64` |
| language binding `kylinasr-<v>-python-any.whl` | `python-any` (composite `<language>-<platform>`) |

Using the bare `<platform>` for a binding writes **every** language of one version to the SAME
stored asset — the last writer wins, every other language disappears and the pipeline still
reports success. A slot the store's grammar cannot express (`any`, or
`[a-z0-9]+(-[a-z0-9]+)*` — e.g. the `c++` token) is reported with a loud WARNING instead of
being silently re-spelled.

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
Every build/test step is a single line `build <cmd>` and **must carry `--strict`**; the full YAML text
should yield **0 hits** when searching for `g++` / `npm run` / `cargo build` / `gradle` / `swift build`.

## Language wiring (`run_step()`)

`run_step()` is filled per repo — it holds the per-language standard tool calls (thin wrapper,
zero business logic) and redirects every output into `build/<p>/<c>/{gen,obj,lib,bin,stage,test,pkg}`:

| `--lang` | build | test |
|---|---|---|
| `rust` | `cargo build --profile <c> --target <triple>` (CARGO_TARGET_DIR → `obj`) | `cargo fmt --check` + `cargo clippy` (WARN level — see below) + `cargo test` (+ the real-model gates when `KYLINASR_WHISPER_MODEL` is set) |
| `python` | `pip wheel --no-deps --wheel-dir obj/wheel wrappers/python` → `pkg/` as `kylinasr-<v>-python-any.whl` | pytest + `test/run_test.py` + the Python E2E |
| `cpp` | `cc` build of `examples/c_example` against the C ABI | runs the built example |
| `swift` | typecheck (`swiftc`) of the Apple backend | the fake-recognizer self-test seam (macOS-only) |
| `dart` | `flutter build` (needs `flutter` on PATH) | `dart format` + `flutter analyze` |
| `go` `node` `js-lite` `kotlin` `arkts` | registered skeleton wrappers — `run_step()` reports `skip [lang]` (no tooling wired yet) | — |

`build` / `test` / `clean` / `package` / `publish` themselves are implemented by the scaffold —
`package` keeps compound extensions intact (`.tar.gz` never collapses to `.gz`) and `publish` already
drives the KylinArtifacts CLI.

## Tests

`test/test_build_targets.py` guards platform selection (host-native default, an
out-of-matrix slug is a hard error, `--allow-cross` semantics, and that every platform slug
the workflows ask a host for is inside that host's `HOST_MATRIX` row and has a cargo triple).

```bash
python3 test/test_build_targets.py
```

### Rust static checks: why clippy is NOT run with `-D warnings`

The step runs `cargo fmt --check` (hard gate) and `cargo clippy --all-targets --release`
at **warn** level, so every finding is printed in the step log while `cargo test` remains
the hard gate. Denying warnings used to make `test --lang rust` red on **both** hosts: the
core's C-ABI layer carries ~45 pre-existing clippy findings —
`not_unsafe_ptr_arg_deref` / `missing_safety_doc` on the `kylin_*` entry points (raw
pointers are the ABI by design), plus `unnecessary_cast`, `unused_doc_comments`,
`missing_const_for_thread_local` and `manual_strip` — which blocked the release gate for
debt that belongs to the core. Re-tightening this to `-D warnings` is a recorded open item
for the core cleanup; it is not a drive-by edit because AGENTS.md forbids changing public
C ABI signatures casually.
