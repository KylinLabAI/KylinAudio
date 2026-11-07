#!/usr/bin/env python3
"""Drive sampleAndroidKotlinTest on a real Android device/emulator.

Pipeline (all artifacts under $TEMP, nothing written into the repo tree):
  1. scripts/build.py builds the Rust core for android-x64 / android-arm64;
  2. the .so is staged into a temporary jniLibs/<abi>/ tree;
  3. Gradle assembles the debug APK (build dir also under $TEMP);
  4. adb installs, launches MainActivity, waits for filesDir/e2e.jsonl;
  5. the pulled stream is validated with e2e/e2e_contract.py.

Usage:
  python e2e/Android/Kotlin/run_android_kotlin_e2e.py [--abi x86_64|arm64-v8a]
                                                       [--serial SERIAL]
                                                       [--skip-build]
                                                       [--gradle PATH] [--keep]
"""
from __future__ import annotations

import argparse
import glob
import os
import shutil
import subprocess
import sys
import tempfile
import time
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[3]
E2E_DIR = REPO_ROOT / "e2e"
PROJECT = Path(__file__).resolve().parent / "sampleAndroidKotlinTest"
PACKAGE = "com.kylin.e2e.android"
ACTIVITY = "%s/com.kylin.e2e.MainActivity" % PACKAGE
PLATFORM_FOR_ABI = {"x86_64": "android-x64", "arm64-v8a": "android-arm64"}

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
    candidates += sorted(Path.home().joinpath("dev-tools").glob("llvm-*")) if Path.home().joinpath("dev-tools").is_dir() else []
    for candidate in candidates:
        if any((candidate / "bin" / name).is_file()
               for name in ("libclang.dll", "libclang.so", "libclang.dylib")):
            return str(candidate)
    return None


def find_gradle() -> str:
    value = os.environ.get("GRADLE")
    if value and Path(value).is_file():
        return value
    on_path = shutil.which("gradle")
    if on_path:
        return on_path
    pattern = str(Path.home() / ".gradle" / "wrapper" / "dists"
                  / "gradle-8.11.1-bin" / "*" / "gradle-8.11.1" / "bin" / "gradle*")
    hits = sorted(glob.glob(pattern))
    if os.name == "nt":
        # The distribution ships an extension-less POSIX script next to
        # `gradle.bat`; CreateProcess cannot run the former (WinError 193).
        batch = [p for p in hits if p.endswith(".bat")]
        hits = batch or hits
    if hits:
        return hits[0]
    raise SystemExit("Gradle not found; set GRADLE or install gradle 8.11.1")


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


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--abi", choices=sorted(PLATFORM_FOR_ABI), default="x86_64")
    parser.add_argument("--serial")
    parser.add_argument("--skip-build", action="store_true")
    parser.add_argument("--gradle")
    parser.add_argument("--keep", action="store_true", help="keep APK installed")
    parser.add_argument("--timeout", type=int, default=240)
    args = parser.parse_args()

    sdk = find_sdk()
    ndk = find_ndk(sdk)
    adb = str(sdk / "platform-tools" / "adb.exe" if os.name == "nt" else sdk / "platform-tools" / "adb")
    gradle = args.gradle or find_gradle()
    serial = device_serial(adb, args.serial)
    platform = PLATFORM_FOR_ABI[args.abi]

    work = Path(tempfile.gettempdir()) / "kylinaudio-e2e" / "android-kotlin"
    build_dir = work / "gradle-build"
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
    shutil.copy2(so, jnilibs / args.abi / "libkylin_audio.so")
    print("staged %s -> %s" % (so, jnilibs / args.abi / "libkylin_audio.so"))

    # whisper.cpp is C++ and the core links the NDK's shared C++ runtime, so the
    # APK must carry it too: without it dlopen fails with
    # `library "libc++_shared.so" not found ... needed by libkylin_audio.so`
    # and the whole app dies before the first case runs. The NDK files it under
    # the full triple dir (`x86_64-linux-android`), not the bare ABI.
    ndk_triple = {"x86_64": "x86_64-linux-android", "arm64-v8a": "aarch64-linux-android"}[args.abi]
    host_tag = ("windows-x86_64" if os.name == "nt"
                else ("darwin-x86_64" if sys.platform == "darwin" else "linux-x86_64"))
    cxx_shared = (ndk / "toolchains" / "llvm" / "prebuilt" / host_tag / "sysroot"
                  / "usr" / "lib" / ndk_triple / "libc++_shared.so")
    if not cxx_shared.is_file():
        raise SystemExit("libc++_shared.so not found in the NDK at %s" % cxx_shared)
    shutil.copy2(cxx_shared, jnilibs / args.abi / "libc++_shared.so")
    print("staged %s" % cxx_shared)

    gradle_env = dict(os.environ)
    gradle_env["ANDROID_HOME"] = str(sdk)
    gradle_env["ANDROID_SDK_ROOT"] = str(sdk)
    gradle_env["KYLIN_SAMPLE_BUILD_DIR"] = str(build_dir)
    gradle_env["KYLINAUDIO_JNILIBS"] = str(jnilibs)
    code = run([gradle, "-p", str(PROJECT), ":assembleDebug", "--no-daemon"],
               cwd=PROJECT, env=gradle_env).returncode
    if code != 0:
        raise SystemExit("gradle assembleDebug failed")

    apks = sorted(build_dir.rglob("*.apk"))
    if not apks:
        raise SystemExit("no APK produced under %s" % build_dir)
    apk = apks[0]
    print("apk: %s" % apk)

    run([adb, "-s", serial, "install", "-r", "-t", str(apk)], check=True)
    subprocess.run([adb, "-s", serial, "shell", "run-as", PACKAGE, "rm", "-f", "files/e2e.jsonl"],
                   capture_output=True, text=True)
    run([adb, "-s", serial, "shell", "am", "start", "-W", "-n", ACTIVITY], check=True)

    log_path = work / "e2e.jsonl"
    deadline = time.time() + args.timeout
    payload = ""
    while time.time() < deadline:
        cat = subprocess.run([adb, "-s", serial, "exec-out", "run-as", PACKAGE,
                              "cat", "files/e2e.jsonl"],
                             capture_output=True, text=True)
        payload = cat.stdout or ""
        if payload.strip() and payload.rstrip().splitlines()[-1].strip().startswith("{"):
            lines = [line for line in payload.splitlines() if line.strip()]
            if lines and '"cases"' in lines[-1] and '"ok"' in lines[-1]:
                break
        time.sleep(2)
    else:
        raise SystemExit("timed out waiting for files/e2e.jsonl on %s" % serial)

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
