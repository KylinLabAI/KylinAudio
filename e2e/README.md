# Cross-language E2E samples

Implements the sample-app layer defined by [`contract.json`](contract.json): one
consumer-shaped program per (language, platform) cell, all emitting the same
machine-parseable result stream and covering the same 20 ids
(`contract.json` → `sample_cases`).

## Layout

```
e2e/
├── contract.json          # machine-readable output contract + shared fixture
├── e2e_contract.py        # validator for a sample's stdout stream
├── fixtures/
│   └── gen_fixture.py     # canonical fixture generator (reference implementation)
└── <Platform>/<Lang>/sample<Platform><Lang>Test/    # one directory per cell
```

`<Platform>` is one of `Win`, `Mac`, `Linux`, `IOS`, `Android`, `Ohos`; `<Lang>`
is one of `Cpp`, `Rust`, `Python`, `Go`, `Node`, `Java`, `Kotlin`, `Dart`,
`Swift`, `ArkTs`, `JsLite`. The directory name is exactly
`sample<Platform><Lang>Test`. (`JsLite` has no directory: no wasm32 core module
exists yet — plan §9 G-15. The gate records that cell as a documented skip,
never as a pass.)

## Output contract

Every sample prints one JSON object per executed case on **stdout**, then exactly
one terminal summary as the last line. Diagnostics go to **stderr**. `ok:false`
exits non-zero.

```json
{"case":"ABI-04","status":"pass","detail":{"segments":1}}
{"case":"FUNC-01","status":"skip","reason":"VAD unavailable in this build"}
{"ok":false,"cases":20,"failed":0,"skipped":1}
```

- `status` is `pass`, `fail` or `skip`; a skip never counts as a pass.
- `ok` is `true` only when every id in `contract.json.sample_cases` was emitted
  in order with status `pass`.
- `cases` counts emitted case records (including skips); `failed` and `skipped`
  count their statuses.
- A failing case carries `detail.error`; a skipped case carries a non-empty
  `reason`.
- Mobile apps write the same stream to a log file that CI pulls via
  `simctl` / `adb` / `hdc`.

The canonical rules live in [`contract.json`](contract.json). Validate a sample's
stdout with `e2e/e2e_contract.py`:

```python
from e2e_contract import validate_stream
records, summary, problems = validate_stream(captured_stdout)
```

`sample_cases` is the ordered 20-id per-sample set from plan §5.2
(`ABI-01…05`, `FUNC-01…11`, `ERR-01…03`, `LIFE-01`). `PARITY-01…04` are computed
by the conformance harness from multiple samples, so a single sample does not
emit them.

## Mobile samples (Android, iOS, Ohos)

Mobile cells run the same 20 cases on real devices/emulators. They are not
desktop binaries: the core ships inside the app package (`jniLibs` / `.framework`
/ `.har`) and the sample is a launcher app whose runner pulls a JSON-lines log.

| Language | Cell | Driver |
| --- | --- | --- |
| Kotlin | `e2e/Android/Kotlin/sampleAndroidKotlinTest` | `python e2e/Android/Kotlin/run_android_kotlin_e2e.py [--abi x86_64\|arm64-v8a]` |
| Dart (Flutter) | `e2e/Android/Dart/sampleAndroidDartTest` | `python e2e/Android/Dart/run_android_dart_e2e.py [--abi x86_64\|arm64-v8a]` |
| ArkTS (OHOS) | `e2e/Ohos/ArkTs/sampleOhosArkTsTest` | `python e2e/Ohos/ArkTs/run_ohos_arkts_e2e.py [--require-device]` |
| Swift (iOS) | `e2e/Ios/Swift/sampleIosSwiftTest` | `python e2e/Ios/run_ios_e2e.py --lang swift` |
| C (iOS) | `e2e/Ios/Cpp/sampleIosCppTest` | `python e2e/Ios/run_ios_e2e.py --lang cpp` |

The Android drivers build the Rust core through `scripts/build.py` with
`--platform android-<abi>` (cross-compiling with the NDK), stage the `.so`
and the NDK's `libc++_shared.so` into a `$TEMP` `jniLibs/<abi>/` tree,
assemble the app, install it on the selected `adb` device, launch the
launcher activity, wait for the JSON-lines log, and validate the stream with
`e2e/e2e_contract.py`. Nothing generated is written into the repo tree.

- Kotlin assembles with Gradle directly (AGP 8.9.1 / Gradle 8.11.1 / Kotlin
  2.1.10, JNA 5.14.0 `@aar`) and writes `filesDir/e2e.jsonl`, which the driver
  reads with `adb exec-out run-as`.
- Dart copies the Flutter project into `$TEMP` and runs `flutter build apk
  --release`, pointing `jniLibs.srcDir` at the staged tree through
  the Gradle property `kylinJniLibs`, then installs and launches it.
  Release is the default
  because it is the shape the SDK ships (AOT) and because the engine's debug
  jars are not part of a normal Flutter cache; `--debug` switches the driver
  back to a debug APK.
  A release APK is **not debuggable**, so `run-as` refuses it and the app's
  private `files/`/`cache/` copies are unreachable from `adb shell`. The app
  therefore mirrors every record to logcat as `KYLIN_E2E <json>`, and the
  driver falls back to `adb logcat -d -v raw` after the file candidates
  (`files/e2e.jsonl`, `cache/e2e.jsonl`) come up empty. The driver only
  accepts a payload whose last line is the terminal summary, so a partially
  flushed stream cannot be validated as complete.

**ABI coverage caveat.** Both drivers accept `--abi x86_64|arm64-v8a`, but the
20 cases have only been **executed on the x86_64 emulator**. The `arm64-v8a`
core slice builds (and the apps accept it), yet no arm64 device or emulator was
available on the development host, and the CI jobs pin `--abi x86_64`. An
arm64 APK that has never run is not arm64 evidence.

**OHOS (ArkTS).** ArkTS cannot call a C ABI directly, so the sample carries its
own thin NAPI module (`entry/src/main/cpp/kylin_e2e_napi.cpp`) that forwards to
the packaged core — the same kind of glue a consumer writes, and the reason the
shipped `wrappers/arkts` NAPI shim (ASR-only) is not the cell's entry point.
The driver builds the core with `--platform ohos-arm64`, stages it plus
`kylin_audio.h` into a `$TEMP` copy of the project, runs `hvigorw assembleHap`
(DevEco Studio's bundled SDK), then signs a **debug** HAP with the
OpenHarmony default material (`OpenHarmony.p12` +
`UnsgnedDebugProfileTemplate.json` from the SDK) after rewriting the profile's
`bundle-name` and the attached device's UDID. The signature is checked with
`hap-sign-tool verify-app` before anything is installed. On device the app
writes `files/e2e.jsonl` and mirrors every line to hilog as `KYLIN_E2E <json>`;
the driver pulls the file, falls back to `hdc hilog -x`, and validates the last
line as the terminal summary.

Without an attached `hdc` target (and with no emulator image installed) the
driver still builds, signs and verifies the HAP, prints the core/HAP hashes, and
exits **2** with an explicit caveat — it never reports a device pass it did not
observe. `--require-device` turns that caveat into a failure.

**iOS (Swift, C).** Both cells link the core **statically** against the
simulator slice of `KylinAudio.xcframework`; neither uses `dlopen`, which iOS
forbids for a bundled library. The Swift cell imports `kylin_audio.h` with
`-import-objc-header` rather than going through `wrappers/swift`, whose symbol
resolution is the macOS `dlopen` path. The C cell references every declared
export (ABI-04), so the static link itself proves the archive carries the whole
surface.
`run_ios_e2e.py` packages the xcframework through `scripts/build.py`, compiles
each sample for `arm64-apple-ios13.0-simulator` with `xcrun`, spawns it in a
booted simulator with `simctl spawn`, and validates the stream — no Xcode
project, no app bundle.
The cells are CLI harnesses, not the SwiftUI/XCTest apps plan §5.2 names: a
hand-authored `.pbxproj` cannot be validated on this Windows host, and an
XCTest bundle would run the same static link on the same simulator through an
extra runner. The deviation is recorded in
[`e2e/Ios/Swift/sampleIosSwiftTest/README.md`](Ios/Swift/sampleIosSwiftTest/README.md).
Without macOS on arm64 (the xcframework only carries an arm64 simulator slice)
the driver prints a CAVEAT and exits **2**; `--require-device` turns that into a
failure, which is what the `e2e-ios-sim` CI job uses. On such a host
`--host-smoke` still compiles the unchanged `main.c` against the host-native
core and runs the 20 cases, which proves the case logic but not the iOS link
path.

The **C cell has host-produced evidence** (that `--host-smoke` run); the
**Swift cell has never been type-checked** — this host has no `swiftc`, and it
cannot be installed offline. It is marked in three places that cannot be missed
(a `NOT TYPE-CHECKED` banner at the top of `Sources/main.swift`, the CI job name
itself, and a `::warning` step that runs on every invocation), and only a green
`e2e-ios-sim` stream may flip it. Do not read this cell as green.

**Windows host note.** Android and OHOS core builds on Windows must run from a
short root (e.g. `C:\kw`), the same rule the core build already states: the whisper.cpp
CMake scratch path adds ~185 characters, so a deep checkout makes ninja fail
with `mkdir(CMakeFiles/...): No such file or directory` even with
`LongPathsEnabled=1`. `scripts/build.py` now detects that failure and replaces
the raw CMake/ninja output with the short-root remedy. The OHOS driver also
needs a host `libclang` for bindgen (`LIBCLANG_PATH`); it discovers
`~/dev-tools/llvm-*` and `C:\Program Files\LLVM` automatically.

## Desktop samples (Mac, Win, Linux)

Eight desktop languages implement the same 20 cases against one core: seven on
every shipped desktop platform plus Dart (desktop `dart:ffi`) and a macOS-only
Swift cell (SwiftPM), so a platform runs eight cells on Win/Linux and nine on
macOS. `--lang all` resolves to that per-platform set. The directory name is the
cell identity: `e2e/<Platform>/<Lang>/sample<Platform><Lang>Test`.

| Language | Entry | Build / run |
| --- | --- | --- |
| C++ | `main.cpp` | `cmake -S <dir> -B <tmp>/cpp && cmake --build <tmp>/cpp` |
| Rust | `src/main.rs` | `cargo run --release --manifest-path <dir>/Cargo.toml` |
| Python | `sample.py` | `python <dir>/sample.py` |
| Go | `main.go` | `CGO_ENABLED=1 go run .` (needs a C compiler for cgo) |
| Node | `index.js` | `node index.js` (koffi ≥ 2.9 installed in the app-owned bundle) |
| Java | `Sample<Platform>JavaTest.java` | `gradle run` (or `javac` + `java` with JNA 5.14.0) |
| Kotlin | `Sample<Platform>KotlinTest.kt` | `gradle run` (Kotlin JVM, JNA 5.14.0) |
| Dart | `bin/main.dart` | `dart run bin/main.dart` (no package dependencies) |
| Swift (macOS) | `Sources/sampleMacSwiftTest/main.swift` | `swift run -c release` (SwiftPM; links `libkylin_audio.dylib`) |

The Dart and Swift runners stage the cell into `$TEMP` before resolving/building,
because `pub` and SwiftPM would otherwise write `.dart_tool/` and `.build/` into
the repo tree. The Swift package is built with `swift build` and the executable
is run directly, so SwiftPM's build output can never be mistaken for a contract
line. The Swift cell has **never been compiled** (see its README and the banner
in `main.swift`); only the macOS matrix row may flip it.

Cells are intentionally independent consumer apps: each platform gets the same
case logic against its own artifact, so a cell can be built/run on its own and a
broken cell cannot hide behind a shared harness. `e2e/README.md` and
`test/test_e2e_samples.py` pin the identical 20-case id set for every cell.

Every sample resolves the core from the app-owned bundle: the staged
`build/<platform>/<config>/{bin,stage/lib,lib}/` tree, a module beside the
executable or under `lib/`, or the pulled `vendor/kylinaudio/` bundle. Python
and JS-Lite additionally accept an explicit `--library` call-site path.
A path that does not load is a hard failure, never a silently-skipped sample:/ncells with a guarded loader (Python, Java, Kotlin) emit `ABI-01` `fail` with
the attempted path, the rest exit non-zero before the first record, which the
harness reports as a failure (no terminal summary).

### Detail schemas used by parity

The harness compares the `detail` objects, so these keys are contractual:

- `FUNC-05` (ASR `recognize_v2`): `fullText`, `language`, `durationMs`,
  `segments[]`, `count`; each segment carries `text`, `start_ms`, `end_ms`,
  `confidence`. This is the PARITY-03 shape.
- `FUNC-08` (TTS tone): `bytes`, `sha256`, `head`, `sample_rate`, `channels`,
  `encoding`. `sha256`/`bytes` must match byte-for-byte across languages
  (PARITY-02) because the tone engine is deterministic.
- `FUNC-03`/`FUNC-04`/`FUNC-06` expose the demo transcript
  (`kylin-audio-demo://…`) plus timestamps/confidence used by PARITY-01.

### Documented deviations from plan §5.2

- **ERR-02 capacity.** Plan §5.2 lists `recognize_v2` with capacity `0` as an
  invalid-argument case. The shipped core treats capacity `0` as a valid "no
  segments requested" call and returns `0`, so every sample asserts `-2` using
  a negative capacity (`-1`, or a `NULL` segment buffer) instead.
  `process(handle, NULL, &result)` still returns `-2` exactly as specified. The
  ABI is intentionally unchanged.
- **FUNC-10 stream finalize payload.** The unified TTS stream synthesizes during
  `feed_text` and leaves nothing pending, so `finalize` returns an empty WAV
  (`tts_final_bytes: 0`) even though plan §5.2 says "chunks/final result
  non-empty". Samples therefore assert a non-empty TTS *feed* chunk and a
  successful (`0`) finalize, and require the ASR feed *and* finalize texts to be
  non-empty. This is streaming behaviour, not a dropped payload.

## Conformance harness

`test/conformance/run.py --suite sample` builds and runs the platform's runners
(eight on Win/Linux, nine on macOS), validates each stdout stream against
`contract.json`, and computes `PARITY-01…PARITY-03` from the samples' own
details:

```bash
python test/conformance/run.py --suite sample --platform win --lang all
python test/conformance/run.py --suite sample --platform linux --lang python,rust,java
python test/conformance/run.py --suite sample --platform mac --lang all --strict
```

`--platform` selects the cell set (`mac`, `win`, `linux`) and therefore the
library file name the harness expects.

### Artifact consumption modes

A cell must pass against the shipped artifact, not only against the local build
tree. Two modes are supported:

```bash
# 1. packaged artifact: extract what `build/dist/` produced, pass the file
python test/conformance/run.py --suite sample --platform linux --lang all \
  --strict --library /tmp/kylinaudio-pkg/lib/libkylin_audio.so

# 2. pulled artifact: `scripts/pull-kylinaudio.py` populates vendor/kylinaudio
python scripts/pull-kylinaudio.py
python test/conformance/run.py --suite sample --platform linux --lang all \
  --strict --artifact pulled
```

`--artifact pulled` resolves the library only from the app-owned pulled bundle
under `vendor/kylinaudio`; it deliberately does not fall back to `build/`, so a
missing pull fails instead of passing on a stale local build. An explicit
`--library` path is exclusive, which is what makes the negative test
(`--library` pointing at a wrong file) fail loudly: the sample reports
`ABI-01` `fail` with the attempted path and exits non-zero
(`test/test_e2e_samples.py::test_wrong_explicit_library_path_fails_loudly`).

- A language whose toolchain is absent prints `skip (<reason>)`; it is a hard
  failure only with `--strict` (plan §6.3).
- Any stream that violates `contract.json`, any non-zero exit that disagrees
  with the summary, or any parity divergence fails the run.
- `PARITY-01` compares normalized `fullText`, segment count, `start_ms`/`end_ms`
  (±1 ms) and `confidence` (±0.01). `PARITY-02` compares WAV bytes/sha256 and
  sample rate/channels/encoding. `PARITY-03` compares the `recognize_v2`
  field names against the contract and across languages.
- `PARITY-04` compares the core-owned error text surfaced by every language's
  `ERR-01` (`create("bogus")` -> `kylin_audio_last_error`). A reworded, localized
  or empty message is a failure: `last_error` belongs to the core, not the
  wrapper. It is `skip` (with the reason) when fewer than two languages passed
  `ERR-01`.

`js-lite` is listed in `DOCUMENTED_SKIPS` and printed on every suite run: there
is no wasm32 build row in `scripts/build.py`, so no module exists to bind and a
harness would have to invent the export/marshalling contract. It stays a visible
skip, never a silent omission (plan §9 G-15).

`test/test_e2e_samples.py` guards the static layout/case ids and executes the
Python sample through the contract validator in CI (the staged app-owned bundle
is resolved without environment setup); it skips cleanly when no core artifact
is staged.

## Release gate, per-cell baselines and provenance

Every executed cell writes one JSON report under `build/e2e/cells/`
(`<platform>-<runner>-<lang>.json`). The same file is both the **per-cell
baseline** and the **release-gate fragment**:

| Field | Meaning |
| --- | --- |
| `status` | `pass`, `fail`, or `not-executable` (with `reason`) |
| `summary` / `cases` | the validated 20-case stream and its per-case records |
| `version`, `commit`, `runner`, `generated_at` | what the run was executed against, on which runner |
| `library.sha256`, `artifacts[]` | sha256 provenance of the artifact(s) the cell loaded |

Desktop cells are written by `test/conformance/run.py --suite sample`.
On-device cells are written from the pulled `e2e.jsonl` by
`e2e/e2e_report.py` (same schema), so mobile evidence enters the gate in one
format.

### Gate evaluation

```bash
python test/conformance/run.py --gate-check \
  --version v0.1.0-rc1 --gate-dir build/e2e
```

The output separates, and never blurs, these groups:

```text
PASSED HERE (N)        the 20-case stream ran here against the recorded artifact
NOT EXECUTED HERE (K)  a runner was attempted but could not execute — NOT GREEN
FAILED (F)             a stream/contract failed
MISSING (M)            no report for THIS version+commit (the version-bump case)
DOCUMENTED SKIP (1)    mac/js-lite, plan §9 G-15 — NOT GREEN
```

`build.py publish` runs this check for every `-rc` version and refuses to
continue unless each required cell is `pass` or has an explicit
`not-executable` reason. Report freshness is bound to the exact version **and**
commit, so re-publishing a bumped version without re-running the matrix lands in
`MISSING` and is refused. `--e2e-gate none` is the explicit, loud opt-out used
only by a track that does not run the matrix yet (`.woodpecker/ci-hub.yaml`,
tracked as G-16).

### Artifact provenance

The sha256 in `library.sha256` / `artifacts[]` is the artifact the cell actually
loaded (the extracted package on CI, never a stale `build/` tree). To audit a
published release:

```bash
sha256sum libkylin_audio.so            # compare with the cell report's library.sha256
python scripts/pull-kylinaudio.py      # kyart-pulled artifact into vendor/kylinaudio
python test/conformance/run.py --suite sample --platform linux --lang all \
  --strict --artifact pulled
```

A report is evidence for exactly one `(version, commit, artifact sha256)` triple.
Copying it to another version, commit, or artifact is a gate failure, not a
re-usable pass.

### CI wiring

- `ci.yml` runs each cell job, uploads `e2e-gate-*`, and the `-rc` publish job
  `needs:` every cell job, merges the reports into `build/e2e`, then publishes
  with `--e2e-gate build/e2e`. A failed cell blocks the publish before any
  upload — a version bump cannot bypass it.
- `.woodpecker/ci-hub.yaml` publishes with `--e2e-gate none` (G-16: that track
  does not run the matrix yet); `build.py` prints an UNGATED warning each time.
- `.github/workflows/nightly.yml` runs the real-model accuracy pass nightly
  (`test/run_test.py` via `build.py test --lang rust`); it is CI-produced
  evidence and is not part of the wrapper E2E gate.

`test/test_e2e_gate.py` covers the gate semantics, the version/commit binding,
the `not-executable` vs `pass` split, the mobile report CLI, and the
wrong-`KylinSegment`-field-order probe.

## Shared fixture

Plan §5.1 requires one synthetic input, generated **in-process** (no file
dependency): 16 kHz, mono, 16-bit PCM little-endian, `0.5 s silence + 0.8 s
440 Hz tone + 0.5 s silence` = 28 800 samples / 57 600 bytes / 1 800 ms.

`e2e/fixtures/gen_fixture.py` is the reference implementation. Each language
sample re-implements the same arithmetic. `contract.json.fixture.sha256` pins
the reference generator's bytes: `test/test_e2e_contract.py` recomputes the
metadata and fails if the generator and the pin diverge. Cross-language
divergence of a sample's own generator is caught by PARITY-01, which compares
the normalized transcript produced from the fixture (the TTS "hello" WAV does
not depend on the input PCM). The reference quantizes
each tone sample as `int(amplitude * sin(...) * 32767)` — truncation toward
zero, then clamped to `[-32768, 32767]`; a sample using a different rounding
rule will produce a different transcript and fail parity.

```bash
# Print the canonical metadata (samples, bytes, duration, sha256)
python e2e/fixtures/gen_fixture.py

# Optionally materialize it outside the repository tree (debugging only)
python e2e/fixtures/gen_fixture.py --out "$TEMP/kylin-e2e-fixture.wav" --wav
```

## Rules for sample authors

- Resolve the native core from the app-owned bundle (`vendor/` or the staged
  local `build/` tree), never from a module-location environment variable or a
  system library. An explicit call-site path (`--library`) is exclusive and
  must not fall through to the remaining candidates.
- A load failure is a hard `fail` (ABI-01, or no terminal summary), never a
  language-native fallback.
- Do not add recognition/synthesis logic; delegate to the core C ABI.
- Keep stdout JSON-only; use stderr for progress and diagnostics.
- Do not write artifacts into the repository tree; use the system temp folder.
