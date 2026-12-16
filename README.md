# KylinAudio

KylinAudio is a **brand-agnostic, cross-platform, offline-first audio-processing
SDK** covering **VAD, ASR and TTS**. It is the speech sibling of
[KylinOCR](https://github.com/KylinLabAI/KylinOCR) in the **KylinLab
multimodal-perception SDK family** (KylinAudio hears and speaks, KylinOCR sees).
A standalone Rust core exposes a stable C ABI — the unified capability API
(`kylin_audio_create` / `kylin_audio_process` / `kylin_audio_stream_*`) plus the
typed convenience surface (`kylin_audio_asr_*`, `kylin_audio_vad_*`,
`kylin_audio_tts_*`) — that runs identically on iOS, macOS, Android, Windows and
HarmonyOS NEXT, and can be consumed directly (prebuilt library / FFI) or through
thin language wrappers.

**It is an SDK, not an app** — no App System Logger, no bundle id. Consumers
integrate the binary/core artifact (core library + chosen wrapper package).

## Features

- **One C ABI, one capability contract** — `vad`, `asr`, `tts` and the DSP
  utilities (`resample`, `convert`, `probe`, `level`, `trim`, `denoise`, `agc`) are reached through one
  handle/buffer/result contract
  (`kylin_audio_capabilities()` advertises what the build supports), called via
  C interop (iOS/macOS), JNI (Android), P/Invoke (Windows) and NAPI (HarmonyOS
  NEXT).
- **Offline by default** — end-side inference and OS/system speech synthesis, no
  network dependency; audio data never leaves the device.
- **Thin wrappers only** — Rust / Python / (C / Go / Java / C++ / TS skeletons)
  just delegate to the core; no recognition or synthesis logic is reimplemented.
- **Streaming and whole-buffer** — `kylin_audio_stream_*` for incremental ASR/VAD/
  TTS, `kylin_audio_process` for whole-file work.
- **Centrally distributed** — build artifacts land in `build/dist/`
  (lib + include, per platform), produced by `scripts/build.py`.

## Repository layout

```
KylinAudio/
├── core/            # standalone package (zero wrapper dependency; C ABI / prebuilt lib)
│   ├── local/       #   cross-platform Rust shared core (vad / asr / tts / dsp) + C header
│   ├── native/      #   per-platform FFI glue (ios/macos/android/ohos/windows)
│   └── cloud/       #   cloud ASR (placeholder, v0.1.0 not implemented)
├── wrappers/        # thin per-language packages, delegate to core
├── examples/        # integration demos (core_only, c_example, e2e_app, python_example, tts_example)
├── test/            # centralized tests (suite map: test/README.md)
│   └── e2e/         # strict external consumer of the PUBLISHED SDK
├── e2e/             # in-repo developer examples only (not release evidence)
├── docs/            # architecture + API docs (pointer to draft)
├── scripts/         # build / package / publish -> build/ (single artifact root)
└── build/           # single artifact root (gitignored): build/<platform>/<config>/{bin,lib,stage,pkg} + build/dist
```

## Which integration path should I use?

| If you… | Use | What you get |
| --- | --- | --- |
| Control the platform, want zero runtime deps | `core/` C ABI / prebuilt lib | Full vad/asr control, no wrapper |
| Use Python | `wrappers/python` (`kylin_audio`) | `Audio` unified facade + `Vad` / `Asr` / `TTS` |
| Use C/C++ | `examples/c_example` + `kylin_audio.h` | Direct FFI (unified + typed) |
| Other languages | `wrappers/<lang>/` (skeleton) | Thin delegation layer |

## Getting started

```bash
# Build the core (produces libkylin_audio + header) and stage a platform package.
# scripts/build.py is the single build entry point (local + CI share it).
# `--lang` is EXPLICIT in the examples below. The default is `all`, which is fatal under
# `--strict` on a host missing one of the still-probed toolchains (`cpp` → cc,
# `dart` → flutter, `swift` → xcrun); the pure source-copy wrappers are exempt from the
# `build`-phase probe and are not what makes it fatal.
PLATFORM=darwin-arm64          # host slug: darwin-arm64 | darwin-x64 | linux-x64 | windows-x64
VERSION=v0.1.0
python3 scripts/build.py build   --lang rust,python --platform "$PLATFORM" --version "$VERSION" --strict
python3 scripts/build.py package --lang rust,python --platform "$PLATFORM" --version "$VERSION" --strict
#   -> build/$PLATFORM/release/{bin,lib,stage} and build/dist/kylinaudio-$VERSION-$PLATFORM.zip
# Add --allow-cross when $PLATFORM is not the host's native target (e.g. darwin-arm64
# on an Intel Mac, ios-arm64 anywhere).

# The Python wrapper auto-discovers the native lib under
# build/<platform>/<config>/{bin,stage/lib,lib} — no env var and no setup step needed.

# Rust (core_only example) — keep cargo's output inside the single artifact root
# (`cargo run` on its own writes the forbidden `target/`).
CARGO_TARGET_DIR=build/host/release/obj cargo run -p core_only

# Python (ASR + unified capabilities + TTS demo)
python3 examples/python_example/main.py
python3 examples/tts_example/main.py "hello kylin audio"
```

See `docs/engineering/api.md` for the C ABI, `docs/engineering/architecture.md`
for the module design, and `docs/engineering/capabilities.md` for the capability
enum, `config_json` schemas, and engine/backend selection rules.

## Capabilities (unified API)

One handle type drives every capability. `kylin_audio_capabilities()` returns
`{"capabilities":["vad","asr","tts","resample","convert","probe","level","trim","denoise","agc"],...}`; `kylin_audio_probe("tts")` returns
`0` when available.

```c
/* TTS: text in, WAV out. */
KylinAudioHandle *tts = kylin_audio_create("tts", "{\"engine\":\"auto\"}");
KylinAudioResult out = {0};
kylin_audio_process_text(tts, "hello", &out);   /* out.data = WAV bytes */
kylin_audio_result_free(&out);
kylin_audio_destroy(tts);

/* ASR: same contract, audio in. */
KylinAudioHandle *asr = kylin_audio_create("asr", "{\"model_path\":\"ggml-base.bin\"}");
KylinAudioBuffer in = {pcm_bytes, pcm_len, 16000, 1, KYLIN_AUDIO_ENCODING_PCM_S16LE};
KylinAudioResult r = {0};
kylin_audio_process(asr, &in, &r);              /* r.text + r.meta_json */
kylin_audio_result_free(&r);
```

```python
import kylin_audio as ka

print(ka.capabilities()["capabilities"])       # ['vad', 'asr', 'tts', 'resample', 'convert', 'probe', 'level', 'trim', 'denoise', 'agc']
wav = ka.TTS(engine="auto").synthesize("你好，世界")
text = ka.Asr().recognize_stream(pcm, 16000)[0]
```

TTS engines are offline: `system` uses the OS synthesizer (Windows WinRT
`SpeechSynthesizer`, macOS `NSSpeechSynthesizer`, Linux `espeak-ng`), `model` is
the pure-Rust offline speech model (no external weights), and `tone` is a
deterministic test fixture. `auto` picks `system` when the host probe succeeds
and `model` otherwise; it never falls back to `tone`.

## Consuming the published SDK (KylinArtifacts)

The `libkylin_audio` binary is a published Kylin SDK artifact (`kylinaudio`). On a
host with a published asset it is obtained prebuilt — never built from source by a
consumer. Obtain it from the KylinArtifacts central repo through `kyart` (the
`artifact-cli`):

```bash
# 1) Declares + pulls + links + locks kylinaudio@v0.1.0 into vendor/kylinaudio/
python3 scripts/pull-kylinaudio.py
# 2) The pull stages the package under vendor/kylinaudio/; no loader setup is needed.
```

`kylinaudio` is published: `KylinArtifacts/manifest.json` records the official
`v0.1.0` release with two assets — `kylinaudio-v0.1.0-python-any.whl` and
`kylinaudio-v0.1.0-windows-x64.zip` — which is what `kylinartifacts.json` pins.
Only those two assets exist, so the pull resolves on `windows-x64` today; on other
hosts (e.g. `darwin-arm64`) it finds no matching asset, and you build from source
until a host asset is published. `kylinartifacts.lock` (the pinned closure,
sha256-verified by `kyart`) is produced locally by the pull and is **gitignored** —
it is never committed, so run `scripts/pull-kylinaudio.py` to create it (`vendor/`
is gitignored too).

Wrappers resolve the binary only from app-owned bundle paths: an explicit
call-site path where the wrapper exposes one, the package slot
`<version>/lib/<slug>/` next to the published wrapper, `<repo>/vendor/kylinaudio/`,
and the local `build/` tree for contributors. There is no system-library fallback
and no module-location environment variable. When no pulled package is present
the build uses the tree it just built.

> Contributors building the core from source: `python3 scripts/build.py build ...`
> populates `build/` and is for *publishing* `kylinaudio`, not for consumers.

### Standard declare-and-install flow (consumer-side E2E)

A strict external consumer declares **which SDK and which version**, then restores
the pinned bytes from the committed lock — it never builds the SDK from source and
never links a locally staged library:

```bash
artifact-cli add kylinaudio --version v0.1.0 --lang python   # declaration (intent)
artifact-cli install --frozen                                 # committed lock (pin), sha256 fail-closed
python3 scripts/build.py test --e2e --app sampleWinGoTest --version v0.1.0 --strict
```

The E2E entry is non-interactive by default. It first verifies the committed lock
against the local KylinArtifacts store and vendor link; when the tree is already
ready it prints `==> deps already satisfy test/e2e/kylinartifacts.lock; skip kyart install`
and invokes neither KyArt nor Git. An unproven tree restores with a process-scoped
empty Git credential helper. `--force-install` restores a ready tree,
`--skip-install` is a hard no-restore override, and `KYLIN_ALLOW_GUI_CRED=1` is
the explicit opt-out for a private mirror that needs configured helper auth.
See `scripts/README.md` for the shared best-practice link.

`test/e2e/` holds the committed `kylinartifacts.json` + `kylinartifacts.lock`, the
eleven-app N+M matrix, the shared C01–C09 case set with reviewed goldens, and the
`run.py` / `compare.py` helpers that `scripts/build.py test --e2e` drives. See
[`test/e2e/README.md`](test/e2e/README.md) for the matrix, runner cells and the
justified omissions. The root `e2e/` tree stays as in-repo developer examples and
is **not** release evidence.

## License

MIT — see [LICENSE](LICENSE).

KylinAudio is a multi-language SDK library (C/C++/Rust engine + bindings), so `dev`
uses the `sdk` form: it builds the Rust core (debug) and ends at the staged-artifact
banner. There is no app or service to launch, so `DEV_PLAN.launch` is `None` by
declaration. `python3 scripts/build.py dev --dry-run` prints the plan and executes
nothing. A cheap daily check for the release gates remains
`python3 scripts/build.py test --dry-run` (print commands, zero side effects).
