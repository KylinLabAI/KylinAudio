#!/usr/bin/env python3
"""Drive sampleAndroidDartTest (Flutter) on a real Android device/emulator.

Pipeline (all artifacts under $TEMP, nothing written into the repo tree):
  1. scripts/build.py builds the Rust core for android-x64 / android-arm64;
  2. the .so (+ the NDK's libc++_shared.so) is staged into a temporary
     jniLibs/<abi>/ tree;
  3. the Flutter project is copied to $TEMP and `flutter build apk --release`
     assembles it there (so no build/ or .dart_tool/ appears in the repo);
  4. adb installs, launches MainActivity, and waits for the JSON-lines log,
     reading the app's external files dir (release APKs are not debuggable, so
     `run-as` cannot be used) with a logcat mirror as the last resort;
  5. the pulled stream is validated with e2e/e2e_contract.py.

Usage:
  python e2e/Android/Dart/run_android_dart_e2e.py [--abi x86_64|arm64-v8a]
                                                  [--serial SERIAL]
                                                  [--skip-build] [--debug]
                                                  [--flutter PATH] [--keep]
"""
from __future__ import annotations

import argparse
import hashlib
import os
import shutil
import subprocess
import sys
import tempfile
import time
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[3]
E2E_DIR = REPO_ROOT / "e2e"
PROJECT = Path(__file__).resolve().parent / "sampleAndroidDartTest"
PACKAGE = "com.kylin.e2e.sample_android_dart_test"
ACTIVITY = "%s/.MainActivity" % PACKAGE
PLATFORM_FOR_ABI = {"x86_64": "android-x64", "arm64-v8a": "android-arm64"}
TARGET_FOR_ABI = {"x86_64": "android-x64", "arm64-v8a": "android-arm64"}
# `run-as` (debug builds) reaches the private dirs; a release APK is not
# debuggable, so the app mirrors the stream to logcat instead (see pull_logcat).
LOG_CANDIDATES = ("files/e2e.jsonl", "cache/e2e.jsonl")
LOGCAT_PREFIX = "KYLIN_E2E "

sys.path.insert(0, str(E2E_DIR))
import e2e_contract  # noqa: E402


def find_sdk() -> Path:
    for key in ("ANDROID_SDK_ROOT", "ANDROID_HOME"):
        value = os.environ.get(key)
        if value and Path(value).is_dir():
            return Path(value)
    for candidate in (
        Path(os.environ.get("LOCALAPPDATA", "")) / "Android" / "Sdk",
        Path.home() / "Android" / "Sdk",
        Path.home() / "Library" / "Android" / "sdk",
        Path("/usr/lib/android-sdk"),
    ):
        if candidate.is_dir():
            return candidate
    raise SystemExit("Android SDK not found; set ANDROID_SDK_ROOT/ANDROID_HOME")


def find_ndk(sdk: Path) -> Path:
    value = os.environ.get("ANDROID_NDK_HOME")
    if value and Path(value).is_dir():
        return Path(value)
    ndks = sorted((sdk / "ndk").glob("*")) if (sdk / "ndk").is_dir() else []
    if not ndks:
        raise SystemExit("Android NDK not found; install one under <sdk>/ndk")
    return ndks[-1]


def find_llvm_home() -> str | None:
    value = os.environ.get("LLVM_HOME")
    if value and (Path(value) / "bin").is_dir():
        return value
    candidates = [Path("C:/Program Files/LLVM")]
    dev_tools = Path.home() / "dev-tools"
    candidates += sorted(dev_tools.glob("llvm-*")) if dev_tools.is_dir() else []
    for candidate in candidates:
        if any((candidate / "bin" / name).is_file()
               for name in ("libclang.dll", "libclang.so", "libclang.dylib")):
            return str(candidate)
    return None


def find_flutter() -> str:
    value = os.environ.get("FLUTTER")
    if value and Path(value).is_file():
        return value
    on_path = shutil.which("flutter")
    if on_path:
        return on_path
    dev_tools = Path.home() / "dev-tools"
    names = ("flutter.bat", "flutter") if os.name == "nt" else ("flutter",)
    for directory in sorted(dev_tools.glob("flutter-*")) if dev_tools.is_dir() else []:
        for name in names:
            candidate = directory / "bin" / name
            if candidate.is_file():
                return str(candidate)
    raise SystemExit("flutter not found; set FLUTTER or install Flutter under ~/dev-tools")


def run(cmd, **kwargs):
    print("+ " + " ".join(str(part) for part in cmd), flush=True)
    return subprocess.run(cmd, **kwargs)


def device_serial(adb: str, requested: str | None) -> str:
    if requested:
        return requested
    out = subprocess.run([adb, "devices"], capture_output=True, text=True, check=True).stdout
    attached = [line.split("\t")[0].strip() for line in out.splitlines()
                if "\t" in line and line.split("\t")[1].strip() == "device"]
    if not attached:
        raise SystemExit("no online Android device/emulator (adb devices is empty)")
    return attached[0]


def copy_project(target: Path) -> None:
    """Copy the sample sources, never the Flutter/Gradle scratch trees.

    A previous run's Gradle daemon can still hold `.gradle/` locks on Windows
    (WinError 32), so stale trees are removed best-effort and the copy is
    merged into whatever survives — Gradle invalidates caches by toolchain
    version anyway.
    """
    ignore = shutil.ignore_patterns("build", ".dart_tool", ".idea", ".gradle",
                                    "*.iml", "local.properties")
    if target.exists():
        shutil.rmtree(target, ignore_errors=True)
        for stale in ("build", ".dart_tool"):
            shutil.rmtree(target / stale, ignore_errors=True)
    shutil.copytree(PROJECT, target, ignore=ignore, dirs_exist_ok=True)


def digest(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def pull_log(adb: str, serial: str, candidate: str) -> str:
    """Read one log candidate: `run-as` first (debug builds), then plain cat.

    `exec-out` is binary-safe; `errors="replace"` keeps a partially written
    file from aborting the decode of a later, complete read.
    """
    for reader in (["run-as", PACKAGE, "cat", candidate], ["cat", candidate]):
        proc = subprocess.run([adb, "-s", serial, "exec-out"] + reader,
                              capture_output=True, text=True, errors="replace")
        if proc.returncode == 0 and (proc.stdout or "").strip():
            return proc.stdout
    return ""


def pull_logcat(adb: str, serial: str) -> str:
    """Last-resort read of the `KYLIN_E2E` mirror the app writes to logcat."""
    proc = subprocess.run([adb, "-s", serial, "logcat", "-d", "-v", "raw"],
                          capture_output=True, text=True, errors="replace")
    lines = [line[len(LOGCAT_PREFIX):] for line in (proc.stdout or "").splitlines()
             if line.startswith(LOGCAT_PREFIX)]
    return "\n".join(lines) + ("\n" if lines else "")


def is_complete(payload: str) -> bool:
    """A stream is usable only once its terminal summary line has landed."""
    lines = [line for line in (payload or "").splitlines() if line.strip()]
    return bool(lines) and '"cases"' in lines[-1] and '"ok"' in lines[-1]


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--abi", choices=sorted(PLATFORM_FOR_ABI), default="x86_64")
    parser.add_argument("--serial")
    parser.add_argument("--skip-build", action="store_true")
    parser.add_argument("--flutter")
    parser.add_argument("--debug", action="store_true",
                        help="assemble a debug APK instead of the default release APK")
    parser.add_argument("--keep", action="store_true", help="keep the APK installed")
    parser.add_argument("--timeout", type=int, default=240)
    args = parser.parse_args()

    sdk = find_sdk()
    ndk = find_ndk(sdk)
    adb = str(sdk / "platform-tools" / "adb.exe" if os.name == "nt" else sdk / "platform-tools" / "adb")
    flutter = args.flutter or find_flutter()
    serial = device_serial(adb, args.serial)
    platform = PLATFORM_FOR_ABI[args.abi]

    work = Path(tempfile.gettempdir()) / "kylinaudio-e2e" / "android-dart"
    copy_dir = work / "sampleAndroidDartTest"
    jnilibs = work / "jniLibs"
    if jnilibs.exists():
        shutil.rmtree(jnilibs, ignore_errors=True)
    (jnilibs / args.abi).mkdir(parents=True, exist_ok=True)
    work.mkdir(parents=True, exist_ok=True)

    if not args.skip_build:
        env = dict(os.environ)
        env["ANDROID_NDK_HOME"] = str(ndk)
        llvm = find_llvm_home()
        if llvm:
            env["LLVM_HOME"] = llvm
        code = run([sys.executable, str(REPO_ROOT / "scripts" / "build.py"),
                    "--config", "release", "build", "--lang", "rust",
                    "--platform", platform, "--allow-cross"],
                   cwd=REPO_ROOT, env=env).returncode
        if code != 0:
            raise SystemExit("core build failed for %s" % platform)

    so = REPO_ROOT / "build" / platform / "release" / "bin" / "libkylin_audio.so"
    if not so.is_file():
        candidates = sorted((REPO_ROOT / "build" / platform).rglob("libkylin_audio.so"))
        if not candidates:
            raise SystemExit("built core not found under build/%s" % platform)
        so = candidates[0]
    staged = jnilibs / args.abi / "libkylin_audio.so"
    shutil.copy2(so, staged)
    print("staged %s -> %s (sha256 %s)" % (so, staged, digest(staged)[:16]))

    # whisper.cpp is C++ and the core links the NDK's shared C++ runtime, so the
    # APK must carry it too: without it dlopen fails with
    # `library "libc++_shared.so" not found ... needed by libkylin_audio.so`.
    # The NDK files it under the full triple dir, not the bare ABI.
    ndk_triple = {"x86_64": "x86_64-linux-android", "arm64-v8a": "aarch64-linux-android"}[args.abi]
    host_tag = ("windows-x86_64" if os.name == "nt"
                else ("darwin-x86_64" if sys.platform == "darwin" else "linux-x86_64"))
    cxx_shared = (ndk / "toolchains" / "llvm" / "prebuilt" / host_tag / "sysroot"
                  / "usr" / "lib" / ndk_triple / "libc++_shared.so")
    if not cxx_shared.is_file():
        raise SystemExit("libc++_shared.so not found in the NDK at %s" % cxx_shared)
    shutil.copy2(cxx_shared, jnilibs / args.abi / "libc++_shared.so")
    print("staged %s" % cxx_shared)

    copy_project(copy_dir)
    print("project copy: %s" % copy_dir)

    build_env = dict(os.environ)
    build_env["ANDROID_HOME"] = str(sdk)
    build_env["ANDROID_SDK_ROOT"] = str(sdk)
    build_env["ANDROID_NDK_HOME"] = str(ndk)
    build_env["ORG_GRADLE_PROJECT_kylinJniLibs"] = str(jnilibs)
    # Release is the default: it is the shape the SDK actually ships, and its
    # AOT engine artifacts are the ones present in a normal Flutter cache.
    mode = "debug" if args.debug else "release"
    code = run([flutter, "build", "apk", "--" + mode,
                "--target-platform", TARGET_FOR_ABI[args.abi]],
               cwd=copy_dir, env=build_env).returncode
    if code != 0:
        raise SystemExit("flutter build apk --%s failed" % mode)

    apk = copy_dir / "build" / "app" / "outputs" / "flutter-apk" / ("app-%s.apk" % mode)
    if not apk.is_file():
        candidates = sorted((copy_dir / "build").rglob("app-%s.apk" % mode))
        if not candidates:
            raise SystemExit("no app-%s.apk produced under %s" % (mode, copy_dir / "build"))
        apk = candidates[0]
    print("apk: %s (sha256 %s)" % (apk, digest(apk)[:16]))

    run([adb, "-s", serial, "install", "-r", "-t", str(apk)], check=True)
    # Clear package data (drops stale logs in the private *and* external dirs)
    # and the logcat ring before launching, so a previous run cannot satisfy
    # the wait below.
    subprocess.run([adb, "-s", serial, "shell", "pm", "clear", PACKAGE],
                   capture_output=True, text=True)
    subprocess.run([adb, "-s", serial, "logcat", "-c"], capture_output=True, text=True)
    run([adb, "-s", serial, "shell", "am", "start", "-W", "-n", ACTIVITY], check=True)

    log_path = work / "e2e.jsonl"
    deadline = time.time() + args.timeout
    payload = ""
    source = ""
    last_seen = 0
    while time.time() < deadline:
        for candidate in LOG_CANDIDATES:
            probe = pull_log(adb, serial, candidate)
            if is_complete(probe):
                payload, source = probe, candidate
                break
        if payload:
            break
        probe = pull_logcat(adb, serial)
        if is_complete(probe):
            payload, source = probe, "logcat"
            break
        last_seen = max(last_seen, len(probe))
        time.sleep(2)
    else:
        raise SystemExit("timed out waiting for the e2e stream on %s "
                         "(files: %s; logcat carried %d bytes)"
                         % (serial, ", ".join(LOG_CANDIDATES), last_seen))
    print("pulled %d bytes from %s" % (len(payload), source), flush=True)

    log_path.write_text(payload, encoding="utf-8")
    records, summary, problems = e2e_contract.validate_stream(payload)
    print("log: %s" % log_path)
    print("cases: %d summary: %s" % (len(records), summary))
    if problems:
        for problem in problems:
            print("CONTRACT: %s" % problem)
        return 1
    if summary:
        print("E2E %s" % ("PASS" if summary.get("ok") else "FAIL"))
    if not args.keep:
        subprocess.run([adb, "-s", serial, "uninstall", PACKAGE], capture_output=True, text=True)
    return e2e_contract.required_exit_code(summary) if summary else 1


if __name__ == "__main__":
    sys.exit(main())
