#!/usr/bin/env python3
"""Drive the iOS E2E cells (Swift and C) on an iOS Simulator.

Pipeline (artifacts live under $TEMP, nothing is written into the repo tree):
  1. scripts/build.py packages the core as KylinAudio.xcframework
     (macOS + iOS device + iOS simulator slices);
  2. the sample is compiled for the simulator with xcrun (swiftc / clang),
     linked **statically** against the simulator slice;
  3. the binary is spawned inside a booted simulator with `simctl spawn`;
  4. the stream it prints is validated with e2e/e2e_contract.py.

The cells are CLI harnesses rather than app bundles: they exercise the same
static link + C ABI path an app uses, without a hand-authored .pbxproj that
cannot be validated off a Mac.

Usage:
  python e2e/Ios/run_ios_e2e.py [--lang swift|cpp|both]
                                [--device "iPhone 16"] [--skip-build]
                                [--require-device] [--host-smoke]

Exit codes: 0 pass, 1 failure, 2 host caveat (no Xcode/simulator on this
machine). `--require-device` turns 2 into 1, which is what CI uses.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import os
import platform
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[2]
E2E_DIR = REPO_ROOT / "e2e"
HERE = Path(__file__).resolve().parent
SCRATCH = Path(tempfile.gettempdir()) / "kylinaudio" / "ios"
PLATFORMS = {
    "swift": HERE / "Swift" / "sampleIosSwiftTest" / "Sources" / "main.swift",
    "cpp": HERE / "Cpp" / "sampleIosCppTest" / "main.c",
}
HOST_PLATFORM = {"Darwin": "darwin", "Linux": "linux", "Windows": "windows"}


class Caveat(Exception):
    """The host cannot execute the cell; carries the reason for the report."""


def run(command, **kwargs):
    print("+ " + " ".join(str(part) for part in command), flush=True)
    return subprocess.run([str(part) for part in command], **kwargs)


def capture(command) -> str:
    return subprocess.run([str(part) for part in command], check=True,
                          capture_output=True, text=True).stdout


def digest(path: Path) -> str:
    hasher = hashlib.sha256()
    with path.open("rb") as handle:
        for chunk in iter(lambda: handle.read(1 << 20), b""):
            hasher.update(chunk)
    return hasher.hexdigest()


def host_platform() -> str:
    return HOST_PLATFORM.get(platform.system(), platform.system().lower())


# ------------------------------- toolchain -------------------------------


def require_xcode() -> None:
    if host_platform() != "darwin":
        raise Caveat("no Xcode: this host is %s, the iOS cells need macOS"
                     % host_platform())
    if platform.machine() != "arm64":
        # package_apple.sh only builds the arm64 simulator slice.
        raise Caveat("no arm64 simulator: host is %s, the xcframework ships an "
                     "arm64-only ios-simulator slice" % platform.machine())
    if shutil.which("xcrun") is None:
        raise Caveat("xcrun not found on PATH (install the Xcode command line tools)")


def sdk_path(xcrun: str) -> Path:
    return Path(capture([xcrun, "--sdk", "iphonesimulator", "--show-sdk-path"]).strip())


def package_core(skip_build: bool) -> Path:
    """Build/package the xcframework via the repo's single build entry."""
    existing = sorted(REPO_ROOT.glob("build/**/obj/apple/KylinAudio.xcframework"))
    if skip_build and existing:
        return existing[0]
    command = [sys.executable, "scripts/build.py", "package", "--lang", "rust",
               "--platform", "ios-arm64", "--allow-cross"]
    if run(command, cwd=REPO_ROOT).returncode != 0:
        raise SystemExit("scripts/build.py package --platform ios-arm64 failed")
    built = sorted(REPO_ROOT.glob("build/**/obj/apple/KylinAudio.xcframework"))
    if not built:
        raise SystemExit("no KylinAudio.xcframework under build/ after packaging")
    return built[0]


def simulator_slice(xcframework: Path) -> Path:
    for candidate in sorted(xcframework.iterdir()):
        if candidate.is_dir() and "simulator" in candidate.name and \
                (candidate / "libkylin_audio.a").is_file():
            return candidate
    raise SystemExit("xcframework has no ios simulator slice: %s" % xcframework)


def pick_simulator(xcrun: str, wanted: str | None) -> str:
    listing = json.loads(capture([xcrun, "simctl", "list", "devices", "available", "-j"]))
    devices = []
    for runtime, items in listing.get("devices", {}).items():
        if "SimRuntime.iOS-" not in runtime:
            continue
        for item in items:
            if item.get("isAvailable", True):
                devices.append(item)
    if not devices:
        raise Caveat("no iOS simulator runtime installed (xcrun simctl list devices is empty)")
    for item in devices:
        if item.get("state") == "Booted":
            return item["udid"]
    if wanted:
        for item in devices:
            if item["name"] == wanted:
                return item["udid"]
    for item in devices:
        if "iPhone" in item["name"]:
            return item["udid"]
    return devices[0]["udid"]


def boot(xcrun: str, udid: str) -> None:
    subprocess.run([xcrun, "simctl", "boot", udid], capture_output=True, text=True)
    if run([xcrun, "simctl", "bootstatus", udid, "-b"]).returncode != 0:
        raise SystemExit("simulator %s did not finish booting" % udid)


# ------------------------------- compiling -------------------------------


def compile_cell(lang: str, xcrun: str, sdk: Path, headers: Path, library: Path,
                 binary: Path) -> None:
    target = "arm64-apple-ios13.0-simulator"
    if lang == "cpp":
        command = [xcrun, "--sdk", "iphonesimulator", "clang", "-target", target,
                   "-isysroot", str(sdk), "-std=c11", "-O2", "-Wall", "-Wextra",
                   "-I", str(headers), str(PLATFORMS["cpp"]), str(library), "-o", str(binary)]
    else:
        command = [xcrun, "--sdk", "iphonesimulator", "swiftc", "-target", target,
                   "-sdk", str(sdk), "-O", "-import-objc-header",
                   str(headers / "kylin_audio.h"), str(PLATFORMS["swift"]),
                   str(library), "-o", str(binary)]
    if run(command).returncode != 0:
        raise SystemExit("%s cell failed to compile" % lang)


def run_cell(xcrun: str, udid: str, binary: Path) -> str:
    completed = subprocess.run([xcrun, "simctl", "spawn", udid, str(binary)],
                               capture_output=True, text=True)
    if completed.stdout:
        print(completed.stdout, end="")
    if completed.returncode != 0 and not completed.stdout.strip():
        raise SystemExit("simctl spawn failed for %s: %s"
                         % (binary.name, completed.stderr.strip()))
    return completed.stdout


# ------------------------------- host smoke ------------------------------


def host_core() -> tuple[Path, Path]:
    """Locate the host-native core (shared library + import/static library)."""
    slug = {"darwin": "darwin-arm64" if platform.machine() == "arm64" else "darwin-x64",
            "linux": "linux-x64", "windows": "windows-x64"}[host_platform()]
    bin_dir = REPO_ROOT / "build" / slug / "release" / "bin"
    lib_dir = REPO_ROOT / "build" / slug / "release" / "lib"
    shared = next(iter(sorted(bin_dir.glob("*kylin_audio*.dll"))
                       + sorted(bin_dir.glob("*kylin_audio*.so"))
                       + sorted(bin_dir.glob("*kylin_audio*.dylib"))), None)
    if shared is None:
        raise SystemExit("no host core in %s — run: python scripts/build.py build "
                         "--lang rust --platform %s" % (bin_dir, slug))
    linkables = sorted(lib_dir.glob("*kylin_audio*.lib")) + \
        sorted(lib_dir.glob("*kylin_audio*.a")) + [shared]
    return shared, linkables[0]


def host_smoke(out_dir: Path) -> int:
    """Compile and run the C cell natively — case-logic proof, not an iOS verdict."""
    import e2e_contract  # noqa: F401  (path added by main)

    shared, linkable = host_core()
    compiler = os.environ.get("CC") or shutil.which("gcc") or shutil.which("clang") or \
        shutil.which("cc")
    if not compiler:
        raise SystemExit("no host C compiler (set CC, or install gcc/clang)")
    out_dir.mkdir(parents=True, exist_ok=True)
    staged_lib = out_dir / "lib"
    staged_lib.mkdir(exist_ok=True)
    shutil.copy2(str(shared), str(staged_lib / shared.name))
    binary = out_dir / ("sample_ios_cpp_smoke" + (".exe" if os.name == "nt" else ""))
    command = [compiler, "-std=c11", "-O2", "-Wall", "-Wextra",
               "-I", str(REPO_ROOT / "core" / "local" / "include"),
               str(PLATFORMS["cpp"]), str(linkable), "-o", str(binary)]
    if host_platform() == "linux":
        command[5:5] = ["-Wl,-rpath,$ORIGIN/lib"]
    if run(command).returncode != 0:
        raise SystemExit("host smoke failed to compile")
    if os.name == "nt":
        shutil.copy2(str(shared), str(binary.parent / shared.name))
    completed = subprocess.run([str(binary)], capture_output=True, text=True)
    print(completed.stdout, end="")
    if completed.stderr.strip():
        print(completed.stderr, file=sys.stderr, end="")
    records, summary, problems = e2e_contract.validate_stream(completed.stdout)
    print("= host smoke: %d case records, summary=%s" % (len(records), summary))
    for problem in problems:
        print("! %s" % problem)
    return 0 if not problems and summary.get("ok") else 1


# --------------------------------- main ----------------------------------


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--lang", choices=["swift", "cpp", "both"], default="both")
    parser.add_argument("--device", help="simulator name, e.g. 'iPhone 16'")
    parser.add_argument("--skip-build", action="store_true")
    parser.add_argument("--require-device", action="store_true",
                        help="treat a host caveat as a failure (CI)")
    parser.add_argument("--host-smoke", action="store_true",
                        help="compile/run the C cell against the host core and exit")
    args = parser.parse_args()

    sys.path.insert(0, str(E2E_DIR))
    import e2e_contract

    SCRATCH.mkdir(parents=True, exist_ok=True)
    if args.host_smoke:
        return host_smoke(SCRATCH / "host-smoke")

    try:
        require_xcode()
    except Caveat as caveat:
        print("CAVEAT: %s" % caveat)
        print("CAVEAT: the iOS cells were not executed; no pass is claimed.")
        if args.host_smoke is False and args.require_device:
            return 1
        return 2

    xcrun = shutil.which("xcrun")
    sdk = sdk_path(xcrun)
    xcframework = package_core(args.skip_build)
    slice_dir = simulator_slice(xcframework)
    headers = slice_dir / "Headers"
    library = slice_dir / "libkylin_audio.a"
    print("= xcframework: %s" % xcframework)
    print("= simulator slice: %s (sha256 %s)" % (slice_dir.name, digest(library)))
    try:
        udid = pick_simulator(xcrun, args.device)
    except Caveat as caveat:
        print("CAVEAT: %s" % caveat)
        return 1 if args.require_device else 2
    boot(xcrun, udid)
    print("= simulator: %s" % udid)

    languages = ["swift", "cpp"] if args.lang == "both" else [args.lang]
    failures = 0
    for lang in languages:
        out_dir = SCRATCH / lang
        out_dir.mkdir(parents=True, exist_ok=True)
        binary = out_dir / ("sample_ios_" + lang)
        compile_cell(lang, xcrun, sdk, headers, library, binary)
        print("= %s binary sha256 %s" % (lang, digest(binary)))
        stream = run_cell(xcrun, udid, binary)
        (out_dir / "e2e.jsonl").write_text(stream, encoding="utf-8")
        records, summary, problems = e2e_contract.validate_stream(stream)
        print("= %s: %d records, summary=%s" % (lang, len(records), summary))
        for problem in problems:
            print("! %s: %s" % (lang, problem))
        if problems or not summary.get("ok"):
            failures += 1
        print("= %s stream: %s" % (lang, out_dir / "e2e.jsonl"))
    return 0 if failures == 0 else 1


if __name__ == "__main__":
    sys.exit(main())
