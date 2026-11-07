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

Usage:
    python test/conformance/run.py --lang python
    python test/conformance/run.py --lang all
    python test/conformance/run.py --lang python --suite real --model <ggml>

Gate: needs a built `libkylin_audio` (KYLINAUDIO_LIB) and, for the real suite, a
downloaded ggml model (KYLINAUDIO_WHISPER_MODEL); otherwise the
run is skipped.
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
    """Resolve the built cdylib so every adapter points at the same binary."""
    override = os.environ.get("KYLINAUDIO_LIB")
    if override:
        # An explicit override is authoritative: if it is wrong, skip loudly
        # instead of silently falling back to a different binary.
        if os.path.exists(override):
            return override
        sys.stderr.write("warning: KYLINAUDIO_LIB=%s does not exist; "
                         "no subprocess adapter will run\n" % override)
        return None
    build_root = os.path.join(REPO_ROOT, "build")
    if not os.path.isdir(build_root):
        return None
    entries = [_platform_slug()] + sorted(os.listdir(build_root))
    for entry in entries:
        for sub in ("lib", "stage/lib", "bin"):
            candidate = os.path.join(build_root, entry, "release", sub, _lib_name())
            if os.path.exists(candidate):
                return candidate
    return None


def _adapter_env(lib_path):
    """Environment shared by every adapter (binary path + cgo link flags)."""
    env = dict(os.environ)
    # Keep compiled-adapter output out of the repo tree (build/ is the only
    # artifact root; a stray adapters/*/target/ must never appear in git status).
    env["CARGO_TARGET_DIR"] = os.path.join(_temp_root(), "cargo-target")
    if lib_path:
        env["KYLINAUDIO_LIB"] = lib_path
        lib_dir = os.path.dirname(lib_path)
        header_dir = os.path.join(REPO_ROOT, "core", "local", "include")
        # Our flags go FIRST so an inherited value cannot shadow the resolved
        # library or include directory.
        env["CGO_CFLAGS"] = ("-I" + header_dir + " "
                             + env.get("CGO_CFLAGS", "")).strip()
        env["CGO_LDFLAGS"] = ("-L%s -Wl,-rpath,%s " % (lib_dir, lib_dir)
                              + env.get("CGO_LDFLAGS", "")).strip()
    return env


def _subprocess_runner(argv, cwd=None, tool=None, requires=None, lib_path=None,
                       prepare=None, timeout=300):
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
    proc = subprocess.run(
        [shutil.which("c++"), "-std=c++17", "-O2",
         "-I", os.path.join(REPO_ROOT, "core", "local", "include"),
         os.path.join(ADAPTER_DIR, "cpp", "adapter.cpp"),
         "-L", lib_dir, "-lkylin_audio", "-Wl,-rpath," + lib_dir,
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

    # node — koffi loads the cdylib; guard on koffi resolving from the adapter's
    # own directory, which is the resolution the adapter gets at run time.
    node = shutil.which("node")
    koffi_ok = False
    if node is not None:
        koffi_ok = subprocess.run(
            [node, "-e", "require.resolve('koffi')"],
            cwd=os.path.join(ADAPTER_DIR, "node"),
            capture_output=True).returncode == 0
    register("node", _subprocess_runner(
        [node or "node", os.path.join(ADAPTER_DIR, "node", "adapter.js")],
        tool="node", requires=lambda: koffi_ok and lib is not None, lib_path=lib))

    # js-lite — emscripten WASM build is fetched, not compiled here.
    wasm = os.environ.get("KYLINAUDIO_WASM")
    register("js-lite", _subprocess_runner(
        [node or "node", os.path.join(ADAPTER_DIR, "js-lite", "adapter.mjs")],
        tool="node", requires=lambda: bool(wasm) and os.path.exists(wasm)))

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


def main():
    ap = argparse.ArgumentParser(description="KylinAudio cross-language conformance")
    ap.add_argument("--lang", default="all", help="wrapper language(s) or 'all'")
    ap.add_argument("--suite", default="real", help="fixture suite (real)")
    ap.add_argument("--model", default="",
                    help="ggml model path (real suite); also read from "
                         "KYLINAUDIO_WHISPER_MODEL")
    args = ap.parse_args()

    RUNNERS = _discover_runners()

    if not os.environ.get("KYLINAUDIO_LIB") and not os.path.exists(
        os.path.join(REPO_ROOT, "build")
    ):
        print("SKIP: no libkylin_audio (set KYLINAUDIO_LIB or build first)")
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
