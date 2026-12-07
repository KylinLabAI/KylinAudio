"""Cross-language conformance harness (kylin-sdk-architecture.md §6, second layer).

Runs the SAME fixture set through every installed language wrapper and asserts
the results share the same `AsrResult` shape (fullText/language/durationMs/
segments, with KylinSegment field-level typing). It enforces cross-language
*shape/contract* equivalence, NOT accuracy: the per-fixture `min_score` accuracy
band is owned by `test/run_test.py` (the GC-P2 gate), so the Iron Rule "one
implementation, consistent everywhere" is enforceable at the contract level here.

Fixtures are the GC-P2 real-speech set in `test/fixtures/real_manifest.json`
(the authoritative fixture data; `manifest.json` in this directory is only a
contract view). A *runner* is a callable `(wav_path, model_path) -> AsrResult`
for one language. Register runners in `_discover_runners()`; a language with no
registered runner is simply not exercised, so `--lang all` degrades gracefully
when a toolchain is absent.

Two suites are available:

- `real` (default) — the GC-P2 real-speech accuracy/contract layer above.
- `sample` — builds and runs the `e2e/<Platform>/<Lang>/sample<Platform><Lang>Test`
  programs from sdk-wrapper-e2e-plan.md §5, validates each sample's JSON-lines
  stream against `e2e/contract.json`, and computes the cross-language
  `PARITY-01…PARITY-03` cases from the samples' own outputs. A language whose
  toolchain is absent is a visible `skip` with a reason (a hard failure under
  `--strict`), never a silent pass.

Usage:
    python test/conformance/run.py --lang python
    python test/conformance/run.py --lang all
    python test/conformance/run.py --lang python --suite real --model <ggml>
    python test/conformance/run.py --suite sample --lang all
    python test/conformance/run.py --suite sample --lang python,rust,java
    python test/conformance/run.py --suite sample --lang all --strict

Gate: needs a built/staged `libkylin_audio` from the app-owned bundle and, for
the real suite, a downloaded ggml model (KYLINAUDIO_WHISPER_MODEL); otherwise
the run is skipped. No module-location environment variable is read.
"""
import argparse
import glob
import json
import os
import platform
import re
import shutil
import struct
import subprocess
import sys
import tempfile
import wave

REPO_ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), "..", ".."))
sys.path.insert(0, os.path.join(REPO_ROOT, "wrappers", "python"))
_E2E_DIR = os.path.join(REPO_ROOT, "e2e")
if _E2E_DIR not in sys.path:
    sys.path.insert(0, _E2E_DIR)
import e2e_contract  # noqa: E402
_SCRIPTS_DIR = os.path.join(REPO_ROOT, "scripts")
if _SCRIPTS_DIR not in sys.path:
    sys.path.insert(0, _SCRIPTS_DIR)
import module_contract as modules  # noqa: E402

FIXTURE_MANIFEST = os.path.join(REPO_ROOT, "test", "fixtures", "real_manifest.json")
ADAPTER_DIR = os.path.join(REPO_ROOT, "test", "conformance", "adapters")

# Temp workspace for adapter inputs (decoded PCM) and compiled adapter output.
# Runtime artifacts never land in the repository tree.
_TEMP_ROOT = None


def _temp_root():
    global _TEMP_ROOT
    if _TEMP_ROOT is None:
        _TEMP_ROOT = tempfile.mkdtemp(prefix="kylinaudio-conformance-")
    return _TEMP_ROOT


class _Segment:
    """Attribute view of one adapter segment (matches KylinSegment fields)."""

    __slots__ = ("text", "start_ms", "end_ms", "confidence")

    def __init__(self, text, start_ms, end_ms, confidence):
        self.text = text
        self.start_ms = start_ms
        self.end_ms = end_ms
        self.confidence = confidence


class _Result:
    """Attribute view of one adapter AsrResult (consumed by _check_shape)."""

    __slots__ = ("fullText", "language", "durationMs", "segments")

    def __init__(self, full_text, language, duration_ms, segments):
        self.fullText = full_text
        self.language = language
        self.durationMs = duration_ms
        self.segments = segments


def _decode_wav(wav_path):
    """Decode a fixture to a mono s16le sidecar under the temp folder.

    Adapters receive PCM instead of WAV so the harness owns the single WAV
    parser (kylin-sdk-architecture.md §6: one implementation, consistent
    everywhere). Stereo fixtures are downmixed by averaging.
    """
    with wave.open(wav_path, "rb") as handle:
        channels = handle.getnchannels()
        width = handle.getsampwidth()
        rate = handle.getframerate()
        raw = handle.readframes(handle.getnframes())
    if width != 2:
        raise ValueError("expected a 16-bit PCM WAV, got %d-byte samples" % width)
    if channels > 1:
        samples = struct.unpack("<%dh" % (len(raw) // 2), raw)
        mono = [sum(samples[i:i + channels]) // channels
                for i in range(0, len(samples), channels)]
        raw = struct.pack("<%dh" % len(mono), *mono)
    out = os.path.join(_temp_root(), "%s.%d.s16le" % (os.path.basename(wav_path), rate))
    if not os.path.exists(out):
        with open(out, "wb") as handle:
            handle.write(raw)
    return out, rate


def _lib_name():
    if sys.platform == "darwin":
        return "libkylin_audio.dylib"
    if sys.platform.startswith("win"):
        return "kylin_audio.dll"
    return "libkylin_audio.so"


def _platform_slug():
    machine = platform.machine().lower()
    arch = "arm64" if machine in ("arm64", "aarch64") else "x64"
    system = {"darwin": "darwin", "linux": "linux"}.get(platform.system().lower(), "windows")
    return "%s-%s" % (system, arch)


def _resolve_lib():
    """Resolve the built cdylib from the app-owned bundle only."""
    try:
        return str(modules.resolve_library(root=REPO_ROOT,
                                           platform_slug=_platform_slug()))
    except modules.ContractError:
        return None


def _adapter_env(lib_path):
    """Environment shared by every adapter; never a module locator."""
    env = modules.clean_environment()
    # Keep compiled-adapter output out of the repo tree (build/ is the only
    # artifact root; a stray adapters/*/target/ must never appear in git status).
    env["CARGO_TARGET_DIR"] = os.path.join(_temp_root(), "cargo-target")
    return env


def _subprocess_runner(argv, cwd=None, tool=None, requires=None, lib_path=None,
                       prepare=None, timeout=300, extra_args=None):
    """Adapter runner: `(wav_path, model_path) -> AsrResult` via a subprocess.

    `tool` / `requires` guard discovery so an absent toolchain degrades to a
    clean skip instead of a hard failure. `prepare` runs once (compilation step
    for languages without a `run` wrapper) before the first fixture.
    """
    if tool is not None and shutil.which(tool) is None:
        return None
    if requires is not None and not requires():
        return None
    env = _adapter_env(lib_path)
    # Prepare at most once per language: a compile failure must not be retried
    # (and re-reported) once per fixture.
    prepare_state = {"done": False, "error": None}

    def run(wav_path, model_path):
        if prepare is not None and not prepare_state["done"]:
            if prepare_state["error"] is not None:
                raise prepare_state["error"]
            try:
                prepare()
            except Exception as exc:  # noqa: BLE001
                prepare_state["error"] = exc
                raise
            prepare_state["done"] = True
        pcm_path, sample_rate = _decode_wav(wav_path)
        cmd = list(argv) + [wav_path, model_path, pcm_path, str(sample_rate)]
        cmd += list(extra_args or [])
        proc = subprocess.run(cmd, cwd=cwd, env=env, capture_output=True,
                              text=True, timeout=timeout)
        if proc.returncode != 0:
            detail = (proc.stderr or proc.stdout or "").strip().splitlines()
            raise RuntimeError("adapter exited %d: %s" % (
                proc.returncode, detail[-1] if detail else "no output"))
        lines = [line for line in proc.stdout.splitlines() if line.strip()]
        if not lines:
            raise RuntimeError("adapter produced no stdout")
        payload = json.loads(lines[-1])
        segments = [_Segment(seg.get("text"), seg.get("start_ms"),
                             seg.get("end_ms"), seg.get("confidence"))
                    for seg in payload.get("segments") or []]
        return _Result(payload.get("fullText"), payload.get("language"),
                       payload.get("durationMs"), segments)

    return run


def _version_key(name):
    """Numeric sort key for `pkg-1.2.3` names (avoids the 10 < 9 lexical bug)."""
    match = re.search(r"(\d+(?:\.\d+)*)", name)
    if not match:
        return (0,)
    return tuple(int(part) for part in match.group(1).split("."))


def _find_jna():
    """Locate the JNA jar in the local Gradle/Maven caches (no network)."""
    patterns = [
        os.path.expanduser(
            "~/.gradle/caches/modules-2/files-2.1/net.java.dev.jna/jna/*/*/jna-*.jar"),
        os.path.expanduser("~/.m2/repository/net/java/dev/jna/jna/*/jna-*.jar"),
    ]
    for pattern in patterns:
        paths = [p for p in glob.glob(pattern)
                 if "sources" not in os.path.basename(p)
                 and "javadoc" not in os.path.basename(p)]
        paths.sort(key=lambda p: _version_key(os.path.basename(p)), reverse=True)
        if paths:
            return paths[0]
    return None


def _find_ffi_package():
    """Locate the pub-cache `ffi` package used by the Dart wrapper."""
    root = os.path.expanduser("~/.pub-cache/hosted/pub.dev")
    if not os.path.isdir(root):
        return None
    names = sorted((n for n in os.listdir(root) if n.startswith("ffi-")),
                   key=_version_key, reverse=True)
    for name in names:
        path = os.path.join(root, name)
        if os.path.isfile(os.path.join(path, "pubspec.yaml")):
            return path
    return None


def _python_runner(wav_path, model_path):
    from kylin_audio import recognize_wav_v2
    return recognize_wav_v2(wav_path, model_path=model_path)


def _prepare_kotlin(jna, output_jar):
    """Compile the Kotlin wrapper + adapter once (kotlinc has no `run` wrapper)."""
    source = os.path.join(REPO_ROOT, "wrappers", "kotlin", "src", "main", "kotlin",
                          "com", "kylin", "audio", "KylinAudio.kt")
    adapter = os.path.join(ADAPTER_DIR, "kotlin", "Adapter.kt")
    os.makedirs(os.path.dirname(output_jar), exist_ok=True)
    proc = subprocess.run(
        [shutil.which("kotlinc"), source, adapter, "-classpath", jna,
         "-include-runtime", "-d", output_jar],
        capture_output=True, text=True, timeout=600)
    if proc.returncode != 0:
        raise RuntimeError("kotlinc failed: %s" % (proc.stderr or proc.stdout).strip())


def _prepare_cpp(lib_path, output_bin):
    """Compile the C++ adapter against the C ABI header + built cdylib."""
    lib_dir = os.path.dirname(lib_path)
    os.makedirs(os.path.dirname(output_bin), exist_ok=True)
    staged_lib = os.path.join(os.path.dirname(output_bin), "lib")
    os.makedirs(staged_lib, exist_ok=True)
    shutil.copy2(lib_path, os.path.join(staged_lib, os.path.basename(lib_path)))
    rpath = "@loader_path/lib" if sys.platform == "darwin" else "$ORIGIN/lib"
    proc = subprocess.run(
        [shutil.which("c++"), "-std=c++17", "-O2",
         "-I", os.path.join(REPO_ROOT, "core", "local", "include"),
         os.path.join(ADAPTER_DIR, "cpp", "adapter.cpp"),
         "-L", lib_dir, "-lkylin_audio", "-Wl,-rpath," + rpath,
         "-o", output_bin],
        capture_output=True, text=True, timeout=300)
    if proc.returncode != 0:
        raise RuntimeError("c++ compile failed: %s" % (proc.stderr or proc.stdout).strip())


def _prepare_dart_ffi(ffi_pkg, package_config):
    """Write a minimal package_config.json exposing only the `ffi` package.

    The Dart adapter imports the wrapper's pure-`dart:ffi` module directly, so
    the Flutter SDK is not needed — but `package:ffi` still needs resolution.
    """
    os.makedirs(os.path.dirname(package_config), exist_ok=True)
    payload = {
        "configVersion": 2,
        "packages": [{
            "name": "ffi",
            "rootUri": "file://" + os.path.abspath(ffi_pkg),
            "packageUri": "lib/",
            # ffi 2.2.x opts into Dart >= 3.7; the local SDK is newer.
            "languageVersion": "3.7",
        }],
    }
    with open(package_config, "w", encoding="utf-8") as handle:
        json.dump(payload, handle)


# registry: lang -> callable(wav_path, model_path) -> AsrResult-like (fullText, segments)
# Built by _discover_runners() so a missing wrapper toolchain degrades to a clean
# "skip" instead of a hard failure (kylin-sdk-architecture.md §6, two-layer test).
#
# Each adapter is an executable under test/conformance/adapters/<lang>/ that takes
# `wav_path model_path pcm_path sample_rate`, calls the wrapper's PCM-level
# `recognize*` entrypoint, and prints one AsrResult JSON line (see README.md).

# Every adapter that ships in this directory, in a stable report order. A
# language missing from RUNNERS is still listed (as a skip) so `--lang all`
# always names what was and was not exercised.
_KNOWN_LANGS = ["python", "rust", "go", "node", "js-lite", "kotlin",
                "arkts", "cpp", "dart", "swift"]

# Adapters that ship as source but have no host-runnable command. They are
# declared here (never as a bogus subprocess) so `--lang all` reports a clean,
# explained skip instead of pretending to verify a language that cannot run.
_SOURCE_ONLY = {
    "arkts": "OHOS-only ArkTS runtime (NAPI); adapter source ships, no host runner",
}


def _discover_runners():
    runners = {"python": _python_runner}
    lib = _resolve_lib()

    def register(lang, runner):
        if runner is not None:
            runners[lang] = runner

    # rust — cargo build+run of the adapter crate (path dep on wrappers/rust).
    register("rust", _subprocess_runner(
        ["cargo", "run", "--quiet", "--offline", "--manifest-path",
         os.path.join(ADAPTER_DIR, "rust", "Cargo.toml"), "--"],
        tool="cargo", requires=lambda: lib is not None, lib_path=lib, timeout=600))

    # go — cgo links the cdylib; CGO_CFLAGS/CGO_LDFLAGS come from _adapter_env.
    register("go", _subprocess_runner(
        ["go", "run", "."], cwd=os.path.join(ADAPTER_DIR, "go"),
        tool="go", requires=lambda: lib is not None, lib_path=lib, timeout=600))

    # node — koffi loads the cdylib from an app-owned temp bundle. Both the real
    # and sample suites install the pinned binding into the bundle they execute;
    # no global install or NODE_PATH probe participates.
    node = shutil.which("node")
    if node is not None and shutil.which("npm") is not None and lib is not None:
        node_bundle, node_adapter = _stage_node_conformance(lib)
        register("node", _subprocess_runner(
            [node, node_adapter], cwd=node_bundle, tool="node", lib_path=lib,
            prepare=lambda: _install_node_conformance(node_bundle), timeout=600))

    # js-lite — the wasm32 artifact is resolved from the app-owned bundle and
    # passed explicitly to the adapter; no environment variable participates.
    try:
        wasm = str(modules.resolve_library(root=REPO_ROOT, platform_slug="wasm32"))
    except modules.ContractError:
        wasm = ""
    register("js-lite", _subprocess_runner(
        [node or "node", os.path.join(ADAPTER_DIR, "js-lite", "adapter.mjs")],
        tool="node", requires=lambda: bool(wasm) and os.path.exists(wasm),
        extra_args=[wasm] if wasm else None))

    # kotlin — kotlinc compile (once) + java run with the JNA jar.
    jna = _find_jna()
    kotlin_jar = os.path.join(_temp_root(), "kotlin", "adapter.jar")
    register("kotlin", _subprocess_runner(
        [shutil.which("java") or "java", "-cp",
         os.pathsep.join(p for p in (jna, kotlin_jar) if p), "AdapterKt"],
        tool="kotlinc",
        requires=lambda: jna is not None and shutil.which("java") is not None and lib is not None,
        lib_path=lib,
        prepare=(lambda: _prepare_kotlin(jna, kotlin_jar)) if jna else None,
        timeout=600))

    # cpp — the wrapper is the C ABI header; compile against it then run.
    cpp_bin = os.path.join(_temp_root(), "cpp", "adapter")
    register("cpp", _subprocess_runner(
        [cpp_bin], tool="c++", requires=lambda: lib is not None, lib_path=lib,
        prepare=(lambda: _prepare_cpp(lib, cpp_bin)) if lib else None, timeout=600))

    # dart — pure dart:ffi module; only `package:ffi` needs package resolution.
    ffi_pkg = _find_ffi_package()
    dart_config = os.path.join(_temp_root(), "dart", "package_config.json")
    register("dart", _subprocess_runner(
        [shutil.which("dart") or "dart", "--packages=" + dart_config,
         os.path.join(ADAPTER_DIR, "dart", "bin", "adapter.dart")],
        tool="dart",
        requires=lambda: ffi_pkg is not None and lib is not None, lib_path=lib,
        prepare=(lambda: _prepare_dart_ffi(ffi_pkg, dart_config)) if ffi_pkg else None,
        timeout=600))

    # swift — `swift run` builds the executable package (path dep on wrappers/swift).
    register("swift", _subprocess_runner(
        ["swift", "run", "--quiet",
         "--package-path", os.path.join(ADAPTER_DIR, "swift", "adapter"),
         "--scratch-path", os.path.join(_temp_root(), "swift-build"),
         "adapter"],
        tool="swift", requires=lambda: lib is not None, lib_path=lib, timeout=600))

    # arkts — deliberately NOT registered: ArkTS runs inside the OHOS runtime via
    # NAPI, and `hvigorw assembleHap` emits a HAP, not the stdout JSON this
    # harness parses. The adapter source ships under adapters/arkts/; the
    # language is listed in `_SOURCE_ONLY` so it reports as an explained skip.
    return runners


def _load_fixtures(suite):
    with open(FIXTURE_MANIFEST, "r", encoding="utf-8") as f:
        manifest = json.load(f)
    # Accept either {"fixtures": {...}} or a flat {stem: min_score} shape
    # (test/fixtures/real_manifest.json is the flat form). The per-fixture
    # min_score accuracy band is owned by test/run_test.py (the GC-P2 gate), NOT
    # this cross-language harness, so it is intentionally NOT parsed here.
    fixtures = manifest.get("fixtures", manifest)
    if suite != "real":
        # Only the real-speech suite exists today; extend here for synthetic sets.
        return {}
    out = {}
    for name in fixtures:
        if name.startswith("_"):
            continue  # documentation keys (e.g. "_comment")
        # Real speech only: the top-level test/fixtures/*.wav files are the older
        # synthetic tones, which transcribe to empty text and would turn a fixture
        # problem into a misleading shape failure.
        out[name] = os.path.join(REPO_ROOT, "test", "fixtures", "real", name + ".wav")
    return out


def _check_shape(result):
    """Validate the cross-language AsrResult contract (kylin-sdk-architecture §6).

    Every wrapper must return the same shape: fullText (non-empty str),
    language (str), durationMs (int >= 0), segments (list). Returns a list of
    human-readable problems (empty == conformant).
    """
    problems = []
    full_text = getattr(result, "fullText", None)
    if not isinstance(full_text, str) or not full_text.strip():
        problems.append("fullText missing/empty (got %r)" % type(full_text).__name__)
    language = getattr(result, "language", None)
    if not isinstance(language, str):
        problems.append("language not a str (got %r)" % type(language).__name__)
    duration = getattr(result, "durationMs", None)
    if not isinstance(duration, int) or isinstance(duration, bool) or duration < 0:
        problems.append("durationMs not a non-negative int (got %r)" % type(duration).__name__)
    segments = getattr(result, "segments", None)
    if not isinstance(segments, list):
        problems.append("segments not a list (got %r)" % type(segments).__name__)
    else:
        # Field-for-field match against KylinSegment (manifest.json result_contract).
        for i, seg in enumerate(segments):
            text = getattr(seg, "text", None)
            if not isinstance(text, str):
                problems.append("segments[%d].text not a str" % i)
            start = getattr(seg, "start_ms", None)
            if not isinstance(start, int) or isinstance(start, bool):
                problems.append("segments[%d].start_ms not an int" % i)
            end = getattr(seg, "end_ms", None)
            if not isinstance(end, int) or isinstance(end, bool):
                problems.append("segments[%d].end_ms not an int" % i)
            conf = getattr(seg, "confidence", None)
            if not isinstance(conf, (int, float)) or isinstance(conf, bool):
                problems.append("segments[%d].confidence not a number" % i)
    return problems


# ---------------------------- sample suite (§5) -----------------------------
#
# Phase 1 of sdk-wrapper-e2e-plan.md registers one runner per desktop language.
# A runner builds/starts the sample program in `e2e/<Platform>/<Lang>/` and its
# stdout is validated against `e2e/contract.json`; the same records then feed the
# cross-language PARITY cases. Missing toolchains are visible skips with a reason
# (hard failures under --strict, per plan §6.3), never silent passes.

PLATFORM_DIRS = {
    "mac": "Mac", "win": "Win", "linux": "Linux",
    "ios": "IOS", "android": "Android", "ohos": "Ohos",
    # Host-independent cell: the emscripten module runs wherever Node runs.
    "any": "Any",
}
LANG_DIRS = {
    "cpp": "Cpp", "rust": "Rust", "python": "Python", "go": "Go", "node": "Node",
    "java": "Java", "kotlin": "Kotlin", "dart": "Dart", "swift": "Swift",
    "arkts": "ArkTs", "js-lite": "JsLite",
}
# Desktop languages with a CLI sample. `dart` (desktop, dart:ffi) and `swift`
# (SwiftPM, macOS) are the plan §3 rows that were missing until G-18: Swift is
# macOS-only, so which languages `--lang all` means is per platform.
DESKTOP_SAMPLE_LANGS = ("cpp", "rust", "python", "go", "node", "java", "kotlin", "dart")
SAMPLE_LANGS = DESKTOP_SAMPLE_LANGS + ("js-lite",)
PLATFORM_SAMPLE_LANGS = {
    "win": DESKTOP_SAMPLE_LANGS,
    "linux": DESKTOP_SAMPLE_LANGS,
    "mac": DESKTOP_SAMPLE_LANGS + ("swift",),
    "any": ("js-lite",),
}
SAMPLE_TIMEOUT = 900
# Languages the plan requires but that cannot be exercised in this suite yet.
# Kept as an explicit, always-printed table instead of a silent omission: the
# plan's Phase 4 acceptance allows a *documented* skip, never an invisible one.
# Empty since G-15 closed: js-lite now runs against a real wasm32 artifact.
DOCUMENTED_SKIPS = {}
# ------------------------- release gate (§7 Phase 5) -------------------------
#
# Every executed cell writes one JSON report under `build/e2e/cells/`. The report
# is BOTH the per-cell baseline (case-level records) and the gate fragment: it
# records the version + commit it was executed against and the sha256 of the
# native library the sample loaded, so a report cannot be reused after a version
# bump or against a different artifact.
REPORT_KIND = e2e_contract.REPORT_KIND
REPORT_SCHEMA = e2e_contract.REPORT_SCHEMA
DEFAULT_REPORT_DIR = os.path.join(REPO_ROOT, "build", "e2e")
DESKTOP_LANGS = ("cpp", "rust", "python", "go", "node", "java", "kotlin")
# The architecture-required matrix (plan §6.1 + §7). The gate refuses to pass
# when any of these cells has no report for the version+commit being published.
# Desktop Dart is named in §3/§6.1 for every desktop platform; Swift is a macOS
# row only (G-18).
REQUIRED_CELLS = {
    "win": DESKTOP_LANGS + ("dart",),
    "mac": DESKTOP_LANGS + ("dart", "swift"),
    "linux": DESKTOP_LANGS + ("dart",),
    "ios": ("swift", "cpp"),
    "android": ("kotlin", "dart"),
    "ohos": ("arkts",),
    # js-lite is host-independent (emscripten wasm + Node), so it is one `any`
    # cell rather than a per-desktop-platform row.
    "any": ("js-lite",),
}
# Cells with no executable path at all yet. They are printed on EVERY gate run
# and are never counted as green; they do not make the gate fail because that is
# the accepted, documented deviation from Phase 4.
# Empty since G-15 closed: js-lite runs against the real wasm32 artifact.
DOCUMENTED_SKIP_CELLS = {}

PARITY_MS_TOLERANCE = 1
PARITY_CONF_TOLERANCE = 0.01
EXPECTED_V2_KEYS = {"fullText", "language", "durationMs", "segments", "count"}
EXPECTED_SEGMENT_KEYS = {"text", "start_ms", "end_ms", "confidence"}


def _sample_name(platform_dir, lang_dir):
    return "sample%s%sTest" % (platform_dir, lang_dir)


def _sample_path(platform, lang):
    # js-lite is host-independent, so it always lives under `e2e/Any/` — never
    # under the platform directory the surrounding run happens to use.
    if lang == "js-lite":
        platform = "any"
    platform_dir = PLATFORM_DIRS.get(platform)
    lang_dir = LANG_DIRS.get(lang)
    if not platform_dir or not lang_dir:
        return ""
    return os.path.join(REPO_ROOT, "e2e", platform_dir, lang_dir,
                        _sample_name(platform_dir, lang_dir))


def _lib_name(platform=None):
    if platform is None:
        platform = _platform_slug()
    return {
        "mac": "libkylin_audio.dylib",
        "win": "kylin_audio.dll",
        # The js-lite payload is the wasm binary; the sibling `kylin_audio.js`
        # is only the glue the runner derives. Hashing/reporting the wasm binds
        # a cell report to the actual module, not to a renamed script.
        "any": "kylin_audio.wasm",
    }.get(platform, "libkylin_audio.so")


def _find_lib_under(root, platform):
    """Return the platform library file under `root`, or '' when absent."""
    name = _lib_name(platform)
    if not root:
        return ""
    for sub in ("", "lib", os.path.join("lib", platform), "bin"):
        candidate = os.path.join(root, sub, name)
        if os.path.isfile(candidate):
            return candidate
    for dirpath, _dirs, files in os.walk(root):
        if name in files:
            return os.path.join(dirpath, name)
    return ""


def _pulled_library(platform):
    """Resolve the library from the app-owned `vendor/kylinaudio` bundle."""
    return _find_lib_under(os.path.join(REPO_ROOT, "vendor", "kylinaudio"), platform)


def _module_slug(platform_key):
    if platform_key == "win":
        return "windows-x64"
    if platform_key == "mac":
        return "darwin-arm64" if platform.machine().lower() in ("arm64", "aarch64") else "darwin-x64"
    if platform_key == "linux":
        return "linux-x64"
    if platform_key == "any":
        return "wasm32"
    return platform_key


def _resolve_library(platform, artifact="build", library=""):
    """Resolve the concrete library file from explicit paths or app-owned bundles.

    A pulled run deliberately does NOT fall back to the build tree: it must prove
    the published artifact works. No environment variable participates.
    """
    if library:
        return library if os.path.isfile(library) else ""
    if artifact == "pulled":
        return _pulled_library(platform)
    try:
        return str(modules.resolve_library(root=REPO_ROOT,
                                           platform_slug=_module_slug(platform)))
    except modules.ContractError:
        return ""


def _find_jna_jar():
    value = os.environ.get("JNA_JAR", "")
    if value and os.path.isfile(value):
        return value
    maven = os.path.expanduser(os.path.join(
        "~", ".m2", "repository", "net", "java", "dev", "jna", "jna",
        "5.14.0", "jna-5.14.0.jar"))
    if os.path.isfile(maven):
        return maven
    gradle = os.path.expanduser(os.path.join(
        "~", ".gradle", "caches", "modules-2", "files-2.1",
        "net.java.dev.jna", "jna"))
    if os.path.isdir(gradle):
        for root, _dirs, files in os.walk(gradle):
            for entry in sorted(files):
                if entry.startswith("jna-") and entry.endswith(".jar"):
                    return os.path.join(root, entry)
    return ""


def _skip_reason(lang, sample_path, platform=""):
    """Return a human reason when this host cannot run `lang`, else ''."""
    if lang == "python":
        return ""
    if lang == "dart":
        return "" if shutil.which("dart") else "dart not installed"
    if lang == "swift":
        if platform and platform != "mac":
            return "the Swift desktop cell is macOS-only (plan section 3)"
        return "" if shutil.which("swift") else "swift toolchain not installed"
    if lang == "cpp":
        if not shutil.which("cmake"):
            return "cmake not installed"
        if not any(shutil.which(name) for name in
                   ("cc", "gcc", "clang", "cl", "g++", "clang++")):
            return "no C/C++ compiler"
        return ""
    if lang == "rust":
        return "" if shutil.which("cargo") else "cargo not installed"
    if lang == "go":
        if not shutil.which("go"):
            return "go not installed"
        if not any(shutil.which(name) for name in ("gcc", "clang", "cc", "cl")):
            return "cgo needs a C compiler (gcc/clang/cl)"
        return ""
    if lang == "node":
        if not shutil.which("node"):
            return "node not installed"
        return "" if shutil.which("npm") else "npm not installed (koffi is installed per staged sample)"
    if lang == "js-lite":
        # No native dependency: the sample binds the emscripten module directly.
        return "" if shutil.which("node") else "node not installed"
    if lang == "java":
        if shutil.which("gradle"):
            return ""
        if not shutil.which("javac") or not shutil.which("java"):
            return "gradle/javac not installed"
        return "" if _find_jna_jar() else "JNA jar not found (set JNA_JAR)"
    if lang == "kotlin":
        return "" if shutil.which("gradle") else "gradle not installed"
    return ""


def _run_process(command, cwd, env):
    try:
        completed = subprocess.run(command, cwd=cwd, env=env, capture_output=True,
                                   text=True, timeout=SAMPLE_TIMEOUT, check=False)
        return {"returncode": completed.returncode, "stdout": completed.stdout,
                "stderr": completed.stderr}
    except subprocess.TimeoutExpired as exc:
        return {"returncode": 124, "stdout": "", "stderr": "timeout: %s" % exc}
    except OSError as exc:
        return {"returncode": 127, "stdout": "", "stderr": "cannot execute: %s" % exc}


def _find_built(build_dir, name):
    for root, _dirs, files in os.walk(build_dir):
        for entry in files:
            if entry == name:
                return os.path.join(root, entry)
    return ""


def _gradle_run(lang, sample_path, env, run_cwd=None):
    """Run a Gradle sample with a temp build dir and a caller-chosen runtime cwd."""
    root = os.path.join(tempfile.gettempdir(), "kylin-e2e")
    gradle_env = dict(env, KYLIN_SAMPLE_BUILD_DIR=os.path.join(root, "gradle-%s" % lang))
    return _run_process([shutil.which("gradle"), "run", "--quiet", "--no-daemon",
                         "--console=plain", "--project-dir", sample_path,
                         "--project-cache-dir", os.path.join(root, "gradle-cache-%s" % lang)],
                        run_cwd or sample_path, gradle_env)


def _stage_sample(sample_path, tag):
    """Copy a sample to $TEMP so pub/SwiftPM never write into the repo tree."""
    dest = os.path.join(tempfile.gettempdir(), "kylin-e2e", tag)
    if os.path.isdir(dest):
        shutil.rmtree(dest)
    shutil.copytree(sample_path, dest)
    return dest


def _stage_module(staged, library):
    """Copy the resolved module into the temp bundle; never into the repo."""
    if not library or not os.path.isfile(library):
        return
    name = os.path.basename(library)
    for relative in (name, os.path.join("lib", name), os.path.join("vendor", name)):
        target = os.path.join(staged, relative)
        os.makedirs(os.path.dirname(target), exist_ok=True)
        shutil.copy2(library, target)


def _stage_node_conformance(library):
    """Build an app-owned Node bundle for the real conformance suite.

    The adapter and wrapper are copied into the system temp folder; the native
    module goes into the sibling app-owned build tree that the copied wrapper
    actually resolves (`<T>/build`). `require('koffi')` resolves from that
    package's own node_modules. No global install, NODE_PATH, or repository-tree
    install is involved.
    """
    root = os.path.join(_temp_root(), "node-real")
    if os.path.isdir(root):
        shutil.rmtree(root)
    adapter_rel = os.path.join("test", "conformance", "adapters", "node", "adapter.js")
    wrapper_rel = os.path.join("wrappers", "node")
    staged_adapter = os.path.join(root, adapter_rel)
    os.makedirs(os.path.dirname(staged_adapter), exist_ok=True)
    shutil.copy2(os.path.join(REPO_ROOT, adapter_rel), staged_adapter)
    for name in ("index.js", "package.json"):
        source = os.path.join(REPO_ROOT, wrapper_rel, name)
        if not os.path.isfile(source):
            raise RuntimeError("Node conformance bundle is missing %s" % source)
        target = os.path.join(root, wrapper_rel, name)
        os.makedirs(os.path.dirname(target), exist_ok=True)
        shutil.copy2(source, target)
    if library and os.path.isfile(library):
        # wrappers/node/index.js resolves `<wrapper>/../../..` as the build root;
        # with the wrapper at <T>/node-real/wrappers/node that is <T>/build.
        native_dir = os.path.join(os.path.dirname(root), "build",
                                  _platform_slug(), "release", "lib")
        os.makedirs(native_dir, exist_ok=True)
        shutil.copy2(library, os.path.join(native_dir, os.path.basename(library)))
    return root, staged_adapter


def _install_node_conformance(root):
    """Install the pinned FFI binding inside the app-owned temp bundle."""
    env = modules.clean_environment()
    proc = subprocess.run(
        [shutil.which("npm") or "npm", "install", "--no-save", "--no-package-lock",
         "--no-audit", "--no-fund", "koffi@2.9.0"],
        cwd=root, env=env, capture_output=True, text=True, timeout=600)
    if proc.returncode != 0:
        detail = (proc.stderr or proc.stdout or "").strip()
        raise RuntimeError("npm install koffi@2.9.0 failed in the app-owned Node "
                           "bundle %s: %s" % (root, detail or "no output"))
    if not os.path.isfile(os.path.join(root, "node_modules", "koffi", "package.json")):
        raise RuntimeError("koffi@2.9.0 was not materialized in the app-owned Node "
                           "bundle %s" % root)


def _bundle_cwd(tag, library):
    """Create a fresh temp working directory containing the staged module."""
    bundle = os.path.join(tempfile.gettempdir(), "kylin-e2e", "bundle-%s" % tag)
    if os.path.isdir(bundle):
        shutil.rmtree(bundle)
    os.makedirs(bundle, exist_ok=True)
    _stage_module(bundle, library)
    return bundle


def _dart_run(platform, sample_path, env, library=""):
    """Resolve the package and run the CLI from a staged copy (no repo writes)."""
    staged = _stage_sample(sample_path, "dart-%s" % platform)
    _stage_module(staged, library)
    resolve = _run_process([shutil.which("dart"), "pub", "get", "--offline"],
                           staged, env)
    if resolve["returncode"] != 0:
        return resolve
    return _run_process([shutil.which("dart"), "run", "bin/main.dart"], staged, env)


def _swift_run(platform, sample_path, env, library=""):
    """Build with SwiftPM in a staged copy, then run the executable directly.

    `swift run` is avoided on purpose: its build progress can reach stdout and
    would be parsed as a non-JSON contract line. Package.swift links the dylib
    copied into the staged bundle's `lib/` directory.
    """
    staged = _stage_sample(sample_path, "swift-%s" % platform)
    _stage_module(staged, library)
    swift_env = dict(env)
    build = _run_process([shutil.which("swift"), "build", "--package-path", staged,
                          "-c", "release", "--quiet"], staged, swift_env)
    if build["returncode"] != 0:
        return build
    executable = os.path.join(staged, ".build", "release",
                              _sample_name(PLATFORM_DIRS[platform], "Swift"))
    if not os.path.isfile(executable):
        return {"returncode": 127, "stdout": "",
                "stderr": "built executable %s not found under %s"
                          % (os.path.basename(executable), staged)}
    return _run_process([executable], staged, swift_env)


def _execute_sample(lang, platform, sample_path, env, library="", wasm_library=""):
    """Build/start one sample. Returns {'skip': reason} or a process result."""
    platform_dir = PLATFORM_DIRS[platform]
    lang_dir = LANG_DIRS[lang]
    name = _sample_name(platform_dir, lang_dir)
    if lang == "python":
        argv = [sys.executable, os.path.join(sample_path, "sample.py")]
        if library:
            argv += ["--library", library]
        return _run_process(argv, sample_path, env)
    if lang == "dart":
        return _dart_run(platform, sample_path, env, library)
    if lang == "swift":
        return _swift_run(platform, sample_path, env, library)
    if lang == "rust":
        target = os.path.join(tempfile.gettempdir(), "kylin-e2e",
                              "rust-%s" % platform)
        rust_env = dict(env, CARGO_TARGET_DIR=target)
        manifest = os.path.join(sample_path, "Cargo.toml")
        bundle = _bundle_cwd("rust-%s" % platform, library)
        return _run_process([shutil.which("cargo"), "run", "--release", "--quiet",
                             "--manifest-path", manifest], bundle, rust_env)
    if lang == "go":
        bundle = _bundle_cwd("go-%s" % platform, library)
        binary_dir = os.path.join(tempfile.gettempdir(), "kylin-e2e",
                                  "go-bin-%s" % platform)
        os.makedirs(binary_dir, exist_ok=True)
        binary = os.path.join(binary_dir, name + (".exe" if platform == "win" else ""))
        go_env = dict(env)
        if library:
            go_env["CGO_LDFLAGS"] = "%s -L%s" % (go_env.get("CGO_LDFLAGS", ""), bundle)
        build = _run_process([shutil.which("go"), "build", "-o", binary, "."],
                             sample_path, go_env)
        if build["returncode"] != 0:
            return build
        return _run_process([binary], bundle, go_env)
    if lang == "node":
        staged = _stage_sample(sample_path, "node-%s" % platform)
        _stage_module(staged, library)
        install = _run_process([shutil.which("npm"), "install", "--no-save",
                                "--no-package-lock", "--no-audit", "--no-fund",
                                "koffi@2.9.0"], staged, env)
        if install["returncode"] != 0:
            return install
        return _run_process([shutil.which("node"), os.path.join(staged, "index.js")],
                            staged, env)
    if lang == "js-lite":
        runner = os.path.join(sample_path, "runner.mjs")
        if not os.path.isfile(runner):
            return {"returncode": 127, "stdout": "",
                    "stderr": "missing sample runner: %s" % runner}
        # The js-lite cell binds the wasm32 module, whose payload lives under a
        # build-stage-only directory (`build/wasm32/…`), not wherever the native
        # library of the platform under test was built. `--library` points at the
        # wasm payload; the runner loads its sibling `kylin_audio.js` glue, so
        # both stay tied to the artifact the report hashes.
        module = wasm_library
        if not module:
            return {"skip": "no wasm32 module (build with --platform wasm32)"}
        return _run_process([shutil.which("node"), runner,
                             "--library", module], sample_path, env)
    if lang == "cpp":
        bundle = _bundle_cwd("cpp-%s" % platform, library)
        build_dir = os.path.join(tempfile.gettempdir(), "kylin-e2e",
                                 "cpp-%s" % platform)
        os.makedirs(build_dir, exist_ok=True)
        configure_cmd = [shutil.which("cmake"), "-S", sample_path, "-B",
                         build_dir, "-DCMAKE_BUILD_TYPE=Release"]
        # Prefer an explicitly discoverable gcc/clang with Ninja (works on hosts
        # without MSVC). When no such compiler is on PATH, keep CMake's default
        # generator so Windows CI can use the Visual Studio toolchain.
        cc = shutil.which("gcc") or shutil.which("clang")
        cxx = shutil.which("g++") or shutil.which("clang++")
        if shutil.which("ninja") and cc and cxx:
            configure_cmd += ["-G", "Ninja",
                              "-DCMAKE_C_COMPILER=%s" % cc.replace("\\", "/"),
                              "-DCMAKE_CXX_COMPILER=%s" % cxx.replace("\\", "/")]
        configure = _run_process(configure_cmd, sample_path, env)
        if configure["returncode"] != 0:
            return configure
        build = _run_process([shutil.which("cmake"), "--build", build_dir,
                              "--config", "Release"], sample_path, env)
        if build["returncode"] != 0:
            return build
        executable = _find_built(build_dir, name + (".exe" if platform == "win" else ""))
        if not executable:
            return {"returncode": 127, "stdout": "",
                    "stderr": "built executable %s not found under %s" % (name, build_dir)}
        return _run_process([executable], bundle, env)
    if lang == "java":
        bundle = _bundle_cwd("java-%s" % platform, library)
        gradle = shutil.which("gradle")
        if gradle:
            return _gradle_run(lang, sample_path, env, run_cwd=bundle)
        jar = _find_jna_jar()
        classes = os.path.join(tempfile.gettempdir(), "kylin-e2e", "java")
        os.makedirs(classes, exist_ok=True)
        sources = []
        for root, _dirs, files in os.walk(sample_path):
            sources += [os.path.join(root, f) for f in files if f.endswith(".java")]
        wrapper_root = os.path.join(REPO_ROOT, "wrappers", "java", "src", "main", "java")
        for root, _dirs, files in os.walk(wrapper_root):
            sources += [os.path.join(root, f) for f in files if f.endswith(".java")]
        compile_step = _run_process([shutil.which("javac"), "-encoding", "UTF-8",
                                     "-d", classes, "-cp", jar] + sources,
                                    REPO_ROOT, env)
        if compile_step["returncode"] != 0:
            return compile_step
        main_class = "com.kylin.e2e.Sample%s%sTest" % (platform_dir, lang_dir)
        return _run_process([shutil.which("java"), "-cp", classes + os.pathsep + jar,
                             main_class], bundle, env)
    if lang == "kotlin":
        bundle = _bundle_cwd("kotlin-%s" % platform, library)
        return _gradle_run(lang, sample_path, env, run_cwd=bundle)
    return {"skip": "no sample runner registered for this language"}


def _case_detail(records, case):
    for record in records:
        if record.get("case") == case and record.get("status") == "pass":
            detail = record.get("detail")
            return detail if isinstance(detail, dict) else {}
    return None


def _norm_text(value):
    return " ".join(value.split()) if isinstance(value, str) else ""


def _parity_record(case, problems, detail, reason=None):
    if reason:
        return {"case": case, "status": "skip", "reason": reason}
    if problems:
        return {"case": case, "status": "fail",
                "detail": dict(detail, error="; ".join(problems))}
    return {"case": case, "status": "pass", "detail": detail}


def compute_parity(runs):
    """Compute PARITY-01…PARITY-03 from validated per-language sample runs.

    `runs` maps lang -> {'records': [...], 'summary': {...}, 'problems': [...]}.
    Only a language whose whole 20-case stream passed contributes; anything else
    was already reported as a sample failure/skip.
    """
    eligible = {}
    for lang in sorted(runs):
        run = runs[lang]
        summary = run.get("summary")
        if not summary or not summary.get("ok") or run.get("problems"):
            continue
        candidates = {}
        for case in ("FUNC-05", "FUNC-08", "ERR-01"):
            detail = _case_detail(run["records"], case)
            if detail is not None:
                candidates[case] = detail
        if candidates:
            eligible[lang] = candidates

    # PARITY-01 — ASR parity (fullText, segment count, timestamps, confidence).
    asr = [(lang, entry["FUNC-05"]) for lang, entry in eligible.items()
           if "FUNC-05" in entry]
    if len(asr) < 2:
        p01 = _parity_record("PARITY-01", [], {}, reason=(
            "needs >= 2 languages with a passed FUNC-05 (have %d)" % len(asr)))
    else:
        ref_lang, ref = asr[0]
        problems = []
        for lang, detail in asr[1:]:
            if _norm_text(ref.get("fullText")) != _norm_text(detail.get("fullText")):
                problems.append("%s fullText differs from %s" % (lang, ref_lang))
            ref_segments = ref.get("segments") if isinstance(ref.get("segments"), list) else []
            segments = detail.get("segments") if isinstance(detail.get("segments"), list) else []
            if len(ref_segments) != len(segments):
                problems.append("%s segment count %d != %d (%s)"
                                % (lang, len(segments), len(ref_segments), ref_lang))
                continue
            for index, (left, right) in enumerate(zip(ref_segments, segments)):
                if not isinstance(left, dict) or not isinstance(right, dict):
                    problems.append("%s segment %d is not an object" % (lang, index))
                    continue
                if _norm_text(right.get("text")) != _norm_text(left.get("text")):
                    problems.append("%s segment %d text differs from %s"
                                    % (lang, index, ref_lang))
                for field in ("start_ms", "end_ms"):
                    if abs(int(left.get(field, 0)) - int(right.get(field, 0))) > PARITY_MS_TOLERANCE:
                        problems.append("%s segment %d %s differs by > %d ms"
                                        % (lang, index, field, PARITY_MS_TOLERANCE))
                try:
                    delta = abs(float(left.get("confidence", 0))
                                - float(right.get("confidence", 0)))
                except (TypeError, ValueError):
                    delta = 1.0
                if delta > PARITY_CONF_TOLERANCE:
                    problems.append("%s segment %d confidence differs by > %.2f"
                                    % (lang, index, PARITY_CONF_TOLERANCE))
        p01 = _parity_record("PARITY-01", problems, {
            "languages": [lang for lang, _entry in asr],
            "fullText": _norm_text(ref.get("fullText")),
            "segments": len(ref.get("segments") or []),
        })

    # PARITY-02 — TTS parity (deterministic tone engine: identical WAV bytes).
    tts = [(lang, entry["FUNC-08"]) for lang, entry in eligible.items()
           if "FUNC-08" in entry]
    if len(tts) < 2:
        p02 = _parity_record("PARITY-02", [], {}, reason=(
            "needs >= 2 languages with a passed FUNC-08 (have %d)" % len(tts)))
    else:
        ref_lang, ref = tts[0]
        problems = []
        for lang, detail in tts[1:]:
            if detail.get("bytes") != ref.get("bytes"):
                problems.append("%s WAV bytes %r != %r (%s)"
                                % (lang, detail.get("bytes"), ref.get("bytes"), ref_lang))
            if detail.get("sha256") != ref.get("sha256"):
                problems.append("%s WAV sha256 differs from %s" % (lang, ref_lang))
            for field in ("sample_rate", "channels", "encoding"):
                if detail.get(field) != ref.get(field):
                    problems.append("%s %s %r != %r" % (lang, field, detail.get(field),
                                                        ref.get(field)))
        p02 = _parity_record("PARITY-02", problems, {
            "languages": [lang for lang, _entry in tts],
            "bytes": ref.get("bytes"),
            "sha256": ref.get("sha256"),
        })

    # PARITY-03 — recognize_v2 shape parity (no language-specific renaming).
    shapes = []
    problems = []
    for lang, entry in eligible.items():
        detail = entry.get("FUNC-05")
        if detail is None:
            continue
        keys = set(detail.keys())
        segment_keys = set()
        segments = detail.get("segments")
        if isinstance(segments, list) and segments and isinstance(segments[0], dict):
            segment_keys = set(segments[0].keys())
        shapes.append((lang, keys, segment_keys))
        if keys != EXPECTED_V2_KEYS:
            problems.append("%s FUNC-05 keys %s != contract %s"
                            % (lang, sorted(keys), sorted(EXPECTED_V2_KEYS)))
        if segment_keys != EXPECTED_SEGMENT_KEYS:
            problems.append("%s segment keys %s != contract %s"
                            % (lang, sorted(segment_keys), sorted(EXPECTED_SEGMENT_KEYS)))
    if len(shapes) < 2:
        p03 = _parity_record("PARITY-03", [], {}, reason=(
            "needs >= 2 languages with a passed FUNC-05 (have %d)" % len(shapes)))
    else:
        reference = shapes[0]
        for lang, keys, segment_keys in shapes[1:]:
            if keys != reference[1] or segment_keys != reference[2]:
                problems.append("%s shape differs from %s" % (lang, reference[0]))
        p03 = _parity_record("PARITY-03", problems, {
            "languages": [lang for lang, _keys, _segment_keys in shapes],
            "fields": sorted(reference[1]),
            "segment_fields": sorted(reference[2]),
        })

    # PARITY-04 — error-string parity. Every language triggers the SAME invalid
    # input (ERR-01: create() with an unknown capability) and must surface the
    # SAME core error text: a wrapper that rewrites, localizes or truncates the
    # message is a real divergence, because `last_error` is core-owned.
    errors = []
    for lang, entry in eligible.items():
        detail = entry.get("ERR-01")
        if detail is None:
            continue
        message = detail.get("error")
        errors.append((lang, _norm_text(message) if isinstance(message, str) else ""))
    if len(errors) < 2:
        p04 = _parity_record("PARITY-04", [], {}, reason=(
            "needs >= 2 languages with a passed ERR-01 (have %d)" % len(errors)))
    else:
        # An empty message is a divergence wherever it appears, including the
        # reference slot, so it is checked before picking a reference.
        problems = ["%s surfaced an empty error string" % lang
                    for lang, message in errors if not message]
        nonempty = [(lang, message) for lang, message in errors if message]
        if not nonempty:
            # Every language returned an empty last_error: a fail, not a skip.
            p04 = _parity_record("PARITY-04", problems, {})
        else:
            ref_lang, ref = nonempty[0]
            for lang, message in nonempty[1:]:
                if message != ref:
                    problems.append("%s error %r != %r (%s)" % (lang, message, ref, ref_lang))
            p04 = _parity_record("PARITY-04", problems, {
                "languages": [lang for lang, _message in nonempty],
                "error": ref,
            })

    return [p01, p02, p03, p04]


# --------------------------- per-cell baselines -----------------------------


def _git_commit():
    commit, _dirty = e2e_contract.git_state(REPO_ROOT)
    return commit


def _git_dirty():
    _commit, dirty = e2e_contract.git_state(REPO_ROOT)
    return dirty


def _write_cell_report(report_dir, platform, lang, status, reason, records, summary,
                       library, version, commit, runner=""):
    """Delegate to the shared writer (same schema the mobile report CLI uses)."""
    return e2e_contract.write_cell_report(
        report_dir, platform, lang, status, reason, records, summary,
        library, version, commit, runner=runner,
        worktree_dirty=_git_dirty())


# ------------------------------- gate check ---------------------------------


def _load_reports(root):
    reports = []
    if not root or not os.path.isdir(root):
        return reports
    for dirpath, _dirs, files in os.walk(root):
        for name in files:
            if not name.endswith(".json"):
                continue
            path = os.path.join(dirpath, name)
            try:
                with open(path, encoding="utf-8") as handle:
                    data = json.load(handle)
            except (OSError, ValueError):
                continue
            if isinstance(data, dict) and data.get("kind") == REPORT_KIND:
                data["_path"] = path
                reports.append(data)
    return reports


def evaluate_gate(reports, version, commit, scope=None):
    """Classify every required cell against the reports for `version`+`commit`.

    Pure (no printing, no I/O) so the release semantics are unit-testable.

    Statuses:
      pass            — at least one report executed the 20-case stream here
      fail            — a report says the stream/contract failed
      not-executable  — a runner was attempted but could not execute (reason)
      missing         — no report for this version+commit (the version-bump case)
      documented-skip — an accepted, architecture-level gap (never green)
      out-of-scope    — a publishing track that cannot execute this platform
                        declares it out of scope; never green, never counted as
                        executed, and never allowed to hide a failure inside the
                        declared scope

    Exit code is non-zero only for `fail`/`missing`: a runner that honestly says
    "not executable here" does not fake a pass, and the printed report keeps it
    visually distinct from an executed cell. `scope` narrows which platforms a
    track is responsible for; it is explicit, printed, and cannot turn a cell
    green — a cell outside the scope is reported as out-of-scope, not as pass.
    """
    scope_set = set(scope) if scope else None
    rows = []
    for platform in sorted(REQUIRED_CELLS):
        for lang in REQUIRED_CELLS[platform]:
            cell = "%s/%s" % (platform, lang)
            if scope_set is not None and platform not in scope_set:
                rows.append({"cell": cell, "status": "out-of-scope",
                             "reason": "this publishing track executes only %s cells"
                                       % ", ".join(sorted(scope_set))})
                continue
            skip_reason = DOCUMENTED_SKIP_CELLS.get((platform, lang))
            if skip_reason:
                rows.append({"cell": cell, "status": "documented-skip",
                             "reason": skip_reason})
                continue
            candidates = [entry for entry in reports
                          if entry.get("platform") == platform
                          and entry.get("lang") == lang]
            matching = [entry for entry in candidates
                        if entry.get("version") == version
                        and entry.get("commit") == commit]
            # Evidence produced before committing cannot certify the commit it
            # names: treat dirty-worktree reports exactly like stale ones.
            fresh = [entry for entry in matching if not entry.get("worktree_dirty")]
            stale = [entry for entry in candidates if entry not in fresh]
            dirty_only = bool(matching) and not fresh
            detail = ""
            if any(entry.get("status") == "fail" for entry in fresh):
                failed = [entry for entry in fresh if entry.get("status") == "fail"]
                detail = failed[0].get("reason") or "sample stream failed"
                status = "fail"
            elif any(entry.get("status") == "pass" for entry in fresh):
                status = "pass"
            elif fresh:
                status = "not-executable"
                detail = fresh[0].get("reason") or "runner could not execute"
            else:
                status = "missing"
                if dirty_only:
                    detail = "report(s) came from a dirty worktree — re-run after committing"
                else:
                    detail = ("only reports for another version/commit exist"
                              if stale else "no report for this version+commit")
            row = {"cell": cell, "status": status, "reason": detail}
            if status == "pass":
                executed = [entry for entry in fresh if entry.get("status") == "pass"][0]
                row["runner"] = executed.get("runner", "")
                row["library"] = executed.get("library", {})
                row["cases"] = executed.get("summary", {}).get("cases", 0)
            if stale:
                row["stale"] = len(stale)
            rows.append(row)
    buckets = {name: [row for row in rows if row["status"] == name]
               for name in ("pass", "fail", "not-executable", "missing",
                            "documented-skip", "out-of-scope")}
    return {"rows": rows, "buckets": buckets,
            "scope": sorted(scope_set) if scope_set is not None else None,
            "exit_code": 1 if (buckets["fail"] or buckets["missing"]) else 0}


def _format_gate(result, version, commit, report_root, report_count):
    buckets = result["buckets"]
    lines = ["[gate] E2E release gate — version %s commit %s" % (version, commit or "<unknown>"),
             "[gate] %d cell report(s) under %s" % (report_count, report_root)]
    if result.get("scope"):
        lines.append("[gate] track scope: %s — every other platform is reported "
                     "out-of-scope (NOT GREEN) and does not gate this track"
                     % ", ".join(result["scope"]))
    lines.append("")
    lines.append("PASSED HERE (%d) — the 20-case stream executed against the "
                 "recorded artifact:" % len(buckets["pass"]))
    for row in buckets["pass"]:
        library = row.get("library") or {}
        lines.append("  %-14s pass  runner=%-12s cases=%s  %s sha256=%s"
                     % (row["cell"], row.get("runner", ""), row.get("cases", 0),
                        os.path.basename(library.get("path", "")) or "<library>",
                        (library.get("sha256") or "")[:16]))
    lines.append("")
    lines.append("NOT EXECUTED HERE (%d) — NOT GREEN; this runner could not execute them:"
                 % len(buckets["not-executable"]))
    for row in buckets["not-executable"]:
        lines.append("  %-14s not-executable  %s" % (row["cell"], row["reason"]))
    lines.append("")
    lines.append("FAILED (%d):" % len(buckets["fail"]))
    for row in buckets["fail"]:
        lines.append("  %-14s fail  %s" % (row["cell"], row["reason"]))
    lines.append("")
    lines.append("MISSING (%d) — no report for THIS version+commit "
                 "(a version bump without re-running E2E lands here):"
                 % len(buckets["missing"]))
    for row in buckets["missing"]:
        lines.append("  %-14s missing  %s%s"
                     % (row["cell"], row["reason"],
                        " (%d stale report(s))" % row["stale"] if row.get("stale") else ""))
    lines.append("")
    lines.append("OUT OF SCOPE FOR THIS TRACK (%d) — NOT GREEN; this track does "
                 "not execute them:" % len(buckets["out-of-scope"]))
    for row in buckets["out-of-scope"]:
        lines.append("  %-14s out-of-scope  %s" % (row["cell"], row["reason"]))
    lines.append("")
    lines.append("DOCUMENTED SKIP (%d) — NOT GREEN; accepted architecture gap:"
                 % len(buckets["documented-skip"]))
    for row in buckets["documented-skip"]:
        lines.append("  %-14s documented-skip  %s" % (row["cell"], row["reason"]))
    lines.append("")
    executed = len(buckets["pass"])
    total = len(result["rows"])
    in_scope = total - len(buckets["out-of-scope"])
    if result["exit_code"]:
        lines.append("E2E GATE: FAILED — %d executed here, %d failed, %d missing, "
                     "%d not executable here, %d documented skip, %d out of scope "
                     "(of %d required cells; %d in scope)"
                     % (executed, len(buckets["fail"]), len(buckets["missing"]),
                        len(buckets["not-executable"]), len(buckets["documented-skip"]),
                        len(buckets["out-of-scope"]), total, in_scope))
    elif buckets["not-executable"] or buckets["out-of-scope"]:
        lines.append("E2E GATE: PASSED WITH GAPS — %d of %d in-scope cells executed here; "
                     "%d were NOT executable here and %d are out of scope for this "
                     "track — none of them are green (see the lists above)"
                     % (executed, in_scope, len(buckets["not-executable"]),
                        len(buckets["out-of-scope"])))
    else:
        lines.append("E2E GATE: PASSED — %d of %d required cells executed here "
                     "(the remainder are documented skips, printed above as NOT GREEN)"
                     % (executed, total))
    return "\n".join(lines)


def _gate_main(args):
    version = args.version
    if not version:
        print("ERROR: --gate-check needs --version (the exact version being published)")
        return 2
    scope = [part.strip() for part in (args.gate_scope or "").split(",") if part.strip()]
    unknown = [part for part in scope if part not in REQUIRED_CELLS]
    if unknown:
        print("ERROR: --gate-scope names unknown platform(s): %s (known: %s)"
              % (", ".join(unknown), ", ".join(sorted(REQUIRED_CELLS))))
        return 2
    report_root = args.gate_dir or DEFAULT_REPORT_DIR
    commit = args.commit or _git_commit()
    reports = _load_reports(report_root)
    result = evaluate_gate(reports, version, commit, scope=scope or None)
    print(_format_gate(result, version, commit, report_root, len(reports)))
    return result["exit_code"]


def _sample_main(args):
    library = _resolve_library(args.platform, artifact=args.artifact,
                               library=args.library)
    if not library:
        if args.artifact == "pulled":
            print("ERROR: --artifact pulled found no %s under the app-owned "
                  "vendor/kylinaudio bundle (run scripts/pull-kylinaudio.py first)"
                  % _lib_name(args.platform))
            return 1
        print("SKIP: no staged libkylin_audio (build or pull the SDK first)")
        return 1 if args.strict else 0
    langs = [entry.strip() for entry in args.lang.split(",") if entry.strip()]
    if args.lang == "all":
        langs = list(PLATFORM_SAMPLE_LANGS.get(args.platform, SAMPLE_LANGS))
    env = modules.clean_environment()
    # js-lite is host-independent: its artifact is the wasm32 module, resolved
    # from the build-stage-only directory regardless of the platform under test.
    wasm_library = ""
    if "js-lite" in langs:
        wasm_library = _resolve_library("any", artifact=args.artifact)
    report_dir = args.report_dir or DEFAULT_REPORT_DIR
    version = args.version
    commit = args.commit or _git_commit()
    print("[conformance] sample suite platform=%s artifact=%s library=%s"
          % (args.platform, args.artifact, library))

    runs = {}
    failures = 0
    skipped = 0
    for lang in langs:
        # A js-lite cell is keyed `any/js-lite` even inside a platform run: the
        # required matrix owns it under `any`, and its artifact is platform-free.
        cell_platform = "any" if lang == "js-lite" else args.platform
        sample_path = _sample_path(cell_platform, lang)
        cell_library = wasm_library if lang == "js-lite" else library
        if lang == "js-lite" and not wasm_library:
            print("[js-lite] skip (no wasm32 module: build with --platform wasm32)")
            skipped += 1
            failures += 1 if args.strict else 0
            _write_cell_report(report_dir, cell_platform, lang, "not-executable",
                               "no wasm32 module (build with --platform wasm32)",
                               None, None, library, version, commit)
            continue
        if lang not in SAMPLE_LANGS:
            print("[%s] skip (no sample registered for this language)" % lang)
            skipped += 1
            failures += 1 if args.strict else 0
            continue
        if not os.path.isdir(sample_path):
            print("[%s] skip (sample directory missing)" % lang)
            skipped += 1
            failures += 1 if args.strict else 0
            _write_cell_report(report_dir, cell_platform, lang, "not-executable",
                               "sample directory missing", None, None, cell_library,
                               version, commit)
            continue
        reason = _skip_reason(lang, sample_path, args.platform)
        if reason:
            print("[%s] skip (%s)" % (lang, reason))
            skipped += 1
            failures += 1 if args.strict else 0
            _write_cell_report(report_dir, cell_platform, lang, "not-executable",
                               reason, None, None, cell_library, version, commit)
            continue
        outcome = _execute_sample(lang, args.platform, sample_path, env,
                                  library=cell_library,
                                  wasm_library=wasm_library)
        if "skip" in outcome:
            print("[%s] skip (%s)" % (lang, outcome["skip"]))
            skipped += 1
            failures += 1 if args.strict else 0
            _write_cell_report(report_dir, cell_platform, lang, "not-executable",
                               outcome["skip"], None, None, cell_library, version, commit)
            continue
        records, summary, problems = e2e_contract.validate_stream(outcome["stdout"])
        if summary is None:
            problems.append("no terminal summary (exit %d)" % outcome["returncode"])
        else:
            required = e2e_contract.required_exit_code(summary)
            if outcome["returncode"] != required:
                problems.append("exit code %d != %d required by summary"
                                % (outcome["returncode"], required))
            if summary.get("ok") is not True or summary.get("failed", 0) != 0:
                problems.append("sample reported ok=%r with %s failed case(s)"
                                % (summary.get("ok"), summary.get("failed")))
        runs[lang] = {"records": records, "summary": summary, "problems": problems}
        # One report per cell: baseline (case records) + gate fragment (status,
        # version/commit, artifact sha256). Written even on failure so the gate
        # can distinguish "ran and broke" from "never ran".
        _write_cell_report(report_dir, cell_platform, lang,
                           "fail" if problems else "pass",
                           "; ".join(problems[:4]), records, summary,
                           cell_library, version, commit)
        if problems:
            failures += 1
            print("[%s] FAIL — stream does not match e2e/contract.json" % lang)
            for problem in problems[:8]:
                print("    %s" % problem)
            for line in (outcome.get("stderr") or "").strip().splitlines()[-6:]:
                print("    stderr: %s" % line)
        else:
            print("[%s] ok (%d cases, %d skipped)"
                  % (lang, summary["cases"], summary["skipped"]))

    for record in compute_parity(runs):
        status = record["status"]
        if status == "fail":
            failures += 1
        elif status == "skip":
            failures += 1 if args.strict else 0
        line = "%s %s" % (record["case"], status)
        if status in ("skip", "pending"):
            line += " (%s)" % record["reason"]
        elif status == "fail":
            line += " — %s" % record["detail"]["error"]
        else:
            line += " (%s)" % ", ".join(record["detail"].get("languages", []))
        print(line)

    if not runs:
        print("SKIP: no sample language is runnable on this host (%d skipped)" % skipped)
        for lang, reason in sorted(DOCUMENTED_SKIPS.items()):
            print("[%s] skip (documented: %s)" % (lang, reason))
        return 1 if failures else 0
    for lang, reason in sorted(DOCUMENTED_SKIPS.items()):
        print("[%s] skip (documented: %s)" % (lang, reason))
    if failures:
        print("SAMPLE SUITE FAILED: %d problem(s)" % failures)
        return 1
    print("SAMPLE SUITE OK (%d language(s) executed, %d skipped)"
          % (len(runs), skipped))
    return 0


def main():
    ap = argparse.ArgumentParser(description="KylinAudio cross-language conformance")
    ap.add_argument("--lang", default="all", help="wrapper language(s) or 'all'")
    ap.add_argument("--suite", default="real", help="fixture suite (real | sample)")
    ap.add_argument("--platform", default="mac",
                    help="platform cell for the sample suite (mac | win | linux | ...)")
    ap.add_argument("--strict", action="store_true",
                    help="treat a missing toolchain / parity skip as a failure (§6.3)")
    ap.add_argument("--artifact", choices=("build", "pulled"), default="build",
                    help="sample suite library source: the local build tree "
                         "(default) or a `kyart pull` checkout (vendor/kylinaudio)")
    ap.add_argument("--library", default="",
                    help="explicit library file (e.g. an extracted build/dist package)")
    ap.add_argument("--model", default="",
                    help="ggml model path (real suite); also read from "
                         "KYLINAUDIO_WHISPER_MODEL")
    ap.add_argument("--version", default="",
                    help="exact version this run is executed for (sample reports "
                         "and gate binding, e.g. v0.1.0-rc1)")
    ap.add_argument("--commit", default="",
                    help="commit the run is executed at (default: git HEAD)")
    ap.add_argument("--report-dir", default="",
                    help="per-cell baseline/gate report root (default build/e2e)")
    ap.add_argument("--gate-check", action="store_true",
                    help="evaluate the release gate over --gate-dir and exit non-zero "
                         "if any required cell failed or has no report for --version")
    ap.add_argument("--gate-dir", default="",
                    help="directory holding cell reports for --gate-check "
                         "(default build/e2e)")
    ap.add_argument("--gate-scope", default="",
                    help="comma-separated platforms this publishing track is "
                         "responsible for (default: the full required matrix). "
                         "Cells outside the scope are printed out-of-scope — NOT "
                         "green — and do not gate this track")
    args = ap.parse_args()

    if args.gate_check:
        return _gate_main(args)
    if args.suite == "sample":
        return _sample_main(args)

    RUNNERS = _discover_runners()

    try:
        modules.resolve_library(root=REPO_ROOT, platform_slug=_platform_slug())
    except modules.ContractError:
        print("SKIP: no staged libkylin_audio (build or pull the SDK first)")
        return 0

    fixtures = _load_fixtures(args.suite)
    if not fixtures:
        print("SKIP: no fixtures for suite '%s'" % args.suite)
        return 0

    # Resolve the model once: explicit --model wins, else the standard env vars
    # the SDK uses for default model resolution.
    model = (args.model
             or os.environ.get("KYLINAUDIO_WHISPER_MODEL") or "")

    # The "real" suite needs a whisper ggml model to exercise the real backend.
    # Without it the run would silently fall back to the hermetic Demo backend and
    # report a false green, so skip explicitly (kylin-sdk-architecture.md §6).
    if args.suite == "real" and not model:
        print("SKIP: no real-speech model (set --model / KYLINAUDIO_WHISPER_MODEL); "
              "the Demo backend is not a conformance target")
        return 0

    if args.lang == "all":
        langs = list(_KNOWN_LANGS)
    else:
        langs = [args.lang]
    failures = 0
    ran = 0
    attempted = 0
    exercised = []
    skipped = []
    for lang in langs:
        runner = RUNNERS.get(lang)
        if runner is None:
            reason = _SOURCE_ONLY.get(
                lang, "no runner registered (toolchain or prerequisite absent)")
            print("[%s] skip (%s)" % (lang, reason))
            skipped.append(lang)
            continue
        attempted += 1
        invoked = False
        print("[%s] conformance over %d fixtures" % (lang, len(fixtures)))
        for name, wav in fixtures.items():
            if not os.path.exists(wav):
                print("  %-12s skip (wav missing)" % name)
                continue
            try:
                invoked = True
                result = runner(wav, model)
            except Exception as e:  # noqa: BLE001
                print("  %-12s ERROR %s" % (name, e))
                failures += 1
                continue
            ran += 1
            problems = _check_shape(result)
            if problems:
                print("  %-12s SHAPE FAIL %s" % (name, "; ".join(problems)))
                failures += 1
                continue
            print("  %-12s ok (%d segs, lang=%s, %dms)" % (
                name, len(result.segments), result.language, result.durationMs))
        (exercised if invoked else skipped).append(lang)
    if attempted == 0:
        # Every requested language has no registered runner (e.g. `run.py --lang rust`
        # today) — not a failure, just nothing to exercise (README: "does not fail
        # the run").
        print("SKIP: no registered runner for the requested language(s)")
        return 0
    if failures:
        print("CONFORMANCE FAILED: %d fixture(s) failed" % failures)
        return 1
    if ran == 0:
        # We had a lib + model + at least one runner, but executed zero fixtures — a
        # misconfiguration (e.g. every wav missing), not a successful conformance run.
        print("CONFORMANCE FAILED: no fixture was actually executed")
        return 1
    print("CONFORMANCE OK (exercised: %s; skipped: %s)" % (
        ", ".join(exercised) or "none", ", ".join(skipped) or "none"))
    return 0


if __name__ == "__main__":
    sys.exit(main())
