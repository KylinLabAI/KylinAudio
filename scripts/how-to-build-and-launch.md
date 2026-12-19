# How to build and launch KylinAudio

This guide explains how to rebuild KylinAudio locally and exercise it, for feature verification and daily development.

All commands run from the repository root (the directory that contains `scripts/`). The single cross-platform entry point is `scripts/build.py` (stdlib-only Python 3; macOS / Linux / Windows). KylinAudio is a multi-language **SDK library** (Rust core + C ABI + language bindings), so `dev` uses the `sdk` form: it builds the core and ends at the staged-artifact banner. There is no app or service to launch, so `DEV_PLAN.launch` is `None` by declaration.

---

## What this repository is

- **Classification: SDK library** — no app, no bundle id, no server/daemon component, therefore no ports.
- Layers: `core/local` (Rust VAD + ASR, cdylib/staticlib, stable C ABI `kylin_audio_vad_*` / `kylin_audio_*`), `core/native` (per-platform FFI glue: iOS/macOS, Android JNI, Windows P/Invoke, OHOS NAPI), `core/cloud` (placeholder, not implemented in v0.1.0).
- Bindings: `wrappers/python` is the only implemented binding (ctypes); `wrappers/cpp` is a header plus the C example; `go` / `java` / `ts` / `dart` / `node` / `js-lite` / `kotlin` / `arkts` are thin skeletons or source-copy packages.
- Target platforms: `darwin-arm64`, `darwin-x64`, `linux-x64`, `linux-arm64`, `windows-x64`, `ios-arm64`, `ios-sim-*`, `android-arm64`, `android-x64`, `ohos-arm64`, `wasm32` (the last four are cross-built from the host types listed in `scripts/README.md`).

---

## 1. Build (most common = compile the core + stage the packages)

```bash
python3 scripts/build.py build --lang rust,python --version v0.1.0 --strict
```

`--platform` defaults to the host-native slug (`auto`), so no platform needs to be named for a local build; pass `--platform <slug>` when staging a different target.

Steps performed:

1. `cargo build --profile release --target <triple>` with `CARGO_TARGET_DIR` redirected into `build/<platform>/release/obj`
2. C header + shared/static library staged into `build/<platform>/release/{lib,stage}`
3. Python wheel built by `pip wheel` into `build/<platform>/release/pkg/`
4. The script prints the staged native module path under
   `build/<platform>/<config>/{bin,stage/lib,lib}`

Key parameters:

- `--platform` defaults to `auto` = the host-native slug. Anything not host-native needs `--allow-cross` (e.g. `ios-arm64` on a Mac).
- `--version` defaults to the manifest probe (`kylin_audio.version` / `Cargo.toml`), i.e. `v0.1.0` here. Pass it explicitly to match a source tag.
- `--lang` defaults to `all` (rust, python, swift, cpp, dart, go, node, js-lite, kotlin, arkts). A bare `build --strict` will fail on any host missing one of the probed toolchains (`cpp` → `cc`, `dart` → `flutter`, `swift` → `xcrun`); narrow it with `--lang`. The pure source-copy wrappers (`go`, `node`, `js-lite`, `kotlin`, `arkts`) are exempt from the build-phase probe.
- `--strict` makes a missing toolchain fatal (CI semantics). Without it the script prints `skip [lang]` and continues; treat a `skip` line as a failure for release work.
- `--features cuda` enables the whisper.cpp CUDA backend; Linux/Windows only — on macOS the script refuses with a one-line reason.

Prerequisites for the core build (not all are preflighted by `scripts/build.py`):

- Rust with edition 2021 support (`cargo`, `rustc` on `PATH`).
- A C/C++ compiler and **CMake**: `whisper-rs-sys` builds whisper.cpp through the `cmake` crate, and `bindgen` also needs `libclang`.
- Python 3.8+ for the build entry and the Python wrapper.
- `cc` for `examples/c_example`; `flutter` for `--lang dart`; `xcrun` for `--lang swift`.

### Background run

The repo rule is that runtime artifacts never land in the tree. If you need a background log, write it under the system temp directory, outside the repository (per-platform temp variables are listed in Platform notes).

---

## 2. Quick checks without a full build

```bash
python3 scripts/build.py test --dry-run                  # print every command, zero side effects
python3 scripts/build.py build --lang rust               # core only
python3 scripts/build.py build --lang rust --platform auto
python3 test/test_build_targets.py                       # platform/asset-name guard (stdlib unittest)
```

Direct `cargo` calls are allowed only when the output stays inside the single artifact root:

```bash
cargo run -p core_only    # Rust example, no wrapper
cargo test                # only when CARGO_TARGET_DIR is set
```

Set `CARGO_TARGET_DIR=build/host/release/obj` in the environment for the session first (shell-specific syntax is in Platform notes), rather than prefixing each command.

`cargo` on its own writes the forbidden root `target/` — do not run it bare.

---

## 3. Exercise the SDK (no server to launch)

### Tests

```bash
python3 scripts/build.py test --lang rust,python --version v0.1.0 --strict
```

- `rust`: `cargo fmt --all -- --check`, `cargo clippy` at warn level, `cargo test`, plus the real-model gates when `KYLINAUDIO_WHISPER_MODEL` is set.
- `python`: pytest (`test/test_infra.py`, …), `test/run_test.py`, and the Python E2E in `wrappers/python/tests`.
- `test --lang all` additionally runs the cross-language conformance harness `test/conformance/run.py`; it self-skips (exit 0) when no native lib or no real-speech model is present, so a green skip does not certify cross-language consistency.
- `--no-conformance` suppresses that second layer.

### Python wrapper and example

```bash
# from the repo root, after a rust build
python3 examples/python_example/main.py
```

Run it with `PYTHONPATH=wrappers/python` set for the process (see Platform notes for the per-shell syntax).

`examples/python_example/main.py` inserts `../wrappers/python` relative to its own directory, which resolves to `examples/wrappers/python` — the committed path hint is wrong, so set `PYTHONPATH` as above (or install the built wheel) instead of relying on it. The script prints VAD segment count and a demo ASR result; no model file is required for this demo path.

For real speech, fetch a ggml model and point the wrapper at it:

```bash
./scripts/fetch_model.sh base      # -> models/whisper/ggml-base.bin (SHA256-verified)
```

Then point `KYLINAUDIO_WHISPER_MODEL` at the absolute path of that file.

`fetch_model.sh` is a bash script (curl + `sha256sum`/`shasum`), so it needs a POSIX shell; on Windows the same `ggml-*.bin` can be downloaded from `https://huggingface.co/ggerganov/whisper.cpp/resolve/main` and checked against the SHA256 listed in the script.

`WhisperASR` also resolves `<repo>/models/whisper/ggml-{size}.bin` by convention, or accepts `model_path=` explicitly.

Wrappers resolve native modules only from app-owned bundle paths: an explicit
call-site path where supported, the package slot `<version>/lib/<slug/>`,
`<repo>/vendor/kylinaudio/`, and `build/<platform>/<config>/{bin,stage/lib,lib}`.
No module-location environment variable is read and no system fallback is used.

### C example (direct C ABI, no wrapper)

```bash
python3 scripts/build.py build   --lang rust --version v0.1.0 --strict
python3 scripts/build.py package --lang rust --version v0.1.0 --strict
cd examples/c_example
make                 # links ../../build/<platform>/release/stage/lib
./c_example
```

`make LIBDIR=../../build/<platform>/release/stage/lib` overrides the stage directory for another platform/config. `python3 scripts/build.py test --lang cpp --version v0.1.0 --strict` builds and runs this example in one step. The example ships only this `Makefile` path; the repo documents no Windows/`cl.exe` build for it.

### Mobile artifacts

```bash
./scripts/build_android.sh                                   # arm64-v8a + x86_64 emulator, minSdk 24
TARGETS="aarch64-linux-android" ./scripts/build_android.sh
./scripts/package_apple.sh                # macOS universal dylib/.a + iOS slices + KylinAudio.xcframework
./scripts/package_apple.sh --macos-only   # macOS slices only
```

Android needs `rustup target add aarch64-linux-android x86_64-linux-android`, an NDK r25+ (`ANDROID_NDK_HOME` / `ANDROID_NDK_ROOT` / `ANDROID_HOME/ndk`), `cargo-ndk` preferred and CMake ≥ 3.22. Apple needs the four Rust targets plus Xcode with the iOS SDK; missing iOS SDK skips the iOS slices with instructions and still produces a macOS-only xcframework. Outputs land under `build/<platform>/release/stage/libkylin_audio.so` and `build/.../obj/apple/`.

### Benchmark (desktop methodology reference)

```bash
python3 scripts/mobile_bench.py --runs 10 --json <tmp-dir>/mobile_bench.json
python3 scripts/mobile_bench.py --model models/whisper/ggml-tiny.bin --runs 10
```

On-device numbers are still pending human verification (`docs/production/mobile-deployment.md` §5 baseline table is empty).

---

## 4. Release / production package

```bash
python3 scripts/build.py build   --lang rust,python --platform <slug> --version v0.1.0 --strict
python3 scripts/build.py package --lang rust,python --platform <slug> --version v0.1.0 --strict
#   -> build/<slug>/release/{bin,lib,stage,pkg} and build/dist/kylinaudio-v0.1.0-<slug>.zip
```

`build` and `package` are two separate invocations (one subcommand per call). `package` collects only `pkg/`, applies the thin-wrapper gate and the completeness gate before copying anything into `build/dist/`. Repeat per platform slug, or let the CI matrix do it.

`publish` is the only network step and takes neither `--lang` nor `--platform`:

```bash
python3 scripts/build.py publish --version v0.1.0 --strict
python3 scripts/build.py publish --version v0.1.0 --strict --notes-file <notes-file.md>
```

It attaches the annotated tag message of `<version>` as the store release body (a lightweight tag or empty message is reported, and a missing note only warns). Tooling resolves via `KYLINARTIFACTS_DIR`, then `<KYLIN_OPC_DIR>/KylinArtifacts`, then a shallow clone into `build/.cache/KylinArtifacts`.

Consumers do not build from source; they pull the published artifact:

```bash
python3 scripts/pull-kylinaudio.py
```

The pull stages the native module under `vendor/kylinaudio`; no environment setup is needed.

`kylinaudio@v0.1.0` is published in KylinArtifacts with two assets (`python-any` and `windows-x64`). The pull therefore resolves on `windows-x64`; on other host slugs (e.g. `darwin-arm64`) it finds no matching asset and you build from source instead. `kylinartifacts.lock` is created by the pull and gitignored — never committed.

---

## Key notes

- **`dev` is the `sdk` form, build-only.** It builds the core (debug); `python3 scripts/build.py dev --dry-run` prints the plan with zero side effects. A cheaper daily check for the release gates remains `python3 scripts/build.py test --dry-run`.
- **`build/` is the only artifact root.** `build/<platform>/<config>/{gen,obj,lib,bin,stage,test,pkg}` plus `build/dist/`; never `target/`, never a second `dist/`. Do not `git add` build output.
- **Version source** is `kylin_audio.version` (`v0.1.0`), with `Cargo.toml` as the manifest fallback.
- **Environment variables**: `KYLINAUDIO_WHISPER_MODEL` (real-model test gate) only.
  Native modules are never located through environment variables. There are no ports,
  daemons, config files or credentials involved.
- **Runtime files** must go to the system temp directory, never into the repository tree.
- **Caveats found while writing this doc**:
  - `README.md` tells you to run `cd wrappers/python && python3 examples/python_example/main.py`, but that file lives under `examples/python_example/`; use the `PYTHONPATH` invocation in §3.
  - `README.md` links `docs/engineering/api.md` / `docs/engineering/architecture.md`; those resolve through the machine-local `docs/engineering` symlink into the central draft, so on CI / a fresh clone follow `docs/references.md` instead.
  - `wrappers/README.md` lists only python/c/go/java/cpp/ts, while `scripts/build.py` registers ten `--lang` values; the build script is authoritative.
  - `swift` is check-only (`wrappers/swift` does not exist) and stages no asset.

---

## Platform notes

- **Python command name**: the repo uses `python3`; on Windows the same interpreter may be spelled `python`.
- **Environment variables in a shell**: POSIX shells use `VAR=value command` or `export VAR=value`; PowerShell uses `$env:VAR = "value"`. `scripts/build.py` and the wrappers read the variables themselves, so the syntax only affects the shell.
- **Temp directory**: `%TEMP%` on Windows, `$TMPDIR` on macOS, `/tmp` (or `$XDG_RUNTIME_DIR`) on Linux — use it for background logs, model downloads and benchmark JSON, never the repo tree.
- **POSIX-only repo scripts**: `scripts/fetch_model.sh`, `scripts/build_android.sh` and `scripts/package_apple.sh` are bash scripts (Android/Apple cross-builds are only meaningful on those hosts anyway). The C example builds through its `Makefile`, which is POSIX-only; the repo documents no Windows build for it.
- **Executable suffix**: binaries shown without an extension gain `.exe` on Windows; library filenames differ per OS (`libkylin_audio.dylib` on macOS, `.so` on Linux/Android, `.dll` on Windows), which is why docs refer to `<library>`.
- **`--features cuda`** is Linux/Windows only; macOS rejects it.
