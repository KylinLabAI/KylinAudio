#!/usr/bin/env python3
"""Drive sampleOhosArkTsTest on an OHOS device/emulator.

Pipeline (all generated files under $TEMP; nothing is written into the repo tree):
  1. scripts/build.py cross-builds the Rust core for ohos-arm64;
  2. the sample project is copied to a scratch directory and the core slice +
     public header are staged into it (entry/libs/<abi>/, entry/src/main/cpp/include/);
  3. hvigor assembles the HAP (ArkTS compile + CMake/Ninja for the NAPI module);
  4. hap-sign-tool signs a debug profile (valid for the attached device's UDID)
     with the OpenHarmony default material and signs the HAP;
  5. if an `hdc` target is attached: install, launch, pull files/e2e.jsonl (or the
     `KYLIN_E2E` hilog mirror), and validate with e2e/e2e_contract.py.

Without an attached target the driver still builds, signs and verifies the HAP and
reports the artifacts' hashes; that unexecuted runtime part is printed as an explicit
caveat and the exit code is 2 (distinct from a real failure).

Usage:
  python e2e/Ohos/ArkTs/run_ohos_arkts_e2e.py [--abi arm64-v8a]
                                              [--skip-build] [--serial SERIAL]
                                              [--timeout SECONDS]
                                              [--require-device] [--keep]
"""
from __future__ import annotations

import argparse
import json
import os
import shutil
import subprocess
import sys
import tempfile
import time
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[3]
E2E_DIR = REPO_ROOT / "e2e"
PROJECT = Path(__file__).resolve().parent / "sampleOhosArkTsTest"
BUNDLE = "com.kylin.e2e.ohos"
ABILITY = "EntryAbility"
SANDBOX_FILES = "/data/app/el2/100/base/%s/haps/entry/files" % BUNDLE
PLATFORM = "ohos-arm64"

sys.path.insert(0, str(E2E_DIR))
import e2e_contract  # noqa: E402


# --------------------------------------------------------------------- tools


def find_deveco_home() -> Path:
    for key in ("DEVECO_HOME", "DEVECO_STUDIO_HOME"):
        value = os.environ.get(key)
        if value and Path(value).is_dir():
            return Path(value)
    candidates = [
        Path("C:/Program Files/Huawei/DevEco Studio"),
        Path("/Applications/DevEco-Studio.app/Contents"),
        Path.home() / "DevEco Studio",
    ]
    for candidate in candidates:
        if (candidate / "sdk").is_dir():
            return candidate
    raise SystemExit(
        "DevEco Studio not found; set DEVECO_HOME to the install directory "
        "(the one containing sdk/ and tools/)")


def find_ohos_sdk(deveco: Path) -> Path:
    # The DevEco-bundled SDK is authoritative: hvigor validates it against
    # DEVECO_SDK_HOME, and its native/ tree is what build.py cross-compiles with.
    # OHOS_SDK_ROOT is only a fallback for a standalone native SDK.
    candidate = deveco / "sdk" / "default" / "openharmony"
    if candidate.is_dir():
        return candidate
    value = os.environ.get("OHOS_SDK_ROOT")
    if value and Path(value).is_dir():
        return Path(value)
    raise SystemExit("OHOS SDK not found; set OHOS_SDK_ROOT to the native SDK root")


def find_hvigorw(deveco: Path) -> str:
    candidates = [
        deveco / "tools" / "hvigor" / "bin" / ("hvigorw.bat" if os.name == "nt" else "hvigorw"),
        deveco / "tools" / "hvigor" / "bin" / "hvigorw",
    ]
    for candidate in candidates:
        if candidate.is_file():
            return str(candidate)
    on_path = shutil.which("hvigorw")
    if on_path:
        return on_path
    raise SystemExit("hvigorw not found under %s/tools/hvigor/bin" % deveco)


def find_hdc(sdk: Path) -> str:
    candidates = [
        sdk / "toolchains" / ("hdc.exe" if os.name == "nt" else "hdc"),
        sdk / "default" / "openharmony" / "toolchains" / ("hdc.exe" if os.name == "nt" else "hdc"),
    ]
    for candidate in candidates:
        if candidate.is_file():
            return str(candidate)
    on_path = shutil.which("hdc")
    if on_path:
        return on_path
    raise SystemExit("hdc not found in the OHOS SDK toolchains")


def find_java(deveco: Path) -> str:
    value = os.environ.get("JAVA_HOME")
    if value and (Path(value) / "bin").is_dir():
        for name in ("java.exe", "java"):
            if (Path(value) / "bin" / name).is_file():
                return str(Path(value) / "bin" / name)
    candidate = deveco / "jbr" / "bin" / ("java.exe" if os.name == "nt" else "java")
    if candidate.is_file():
        return str(candidate)
    on_path = shutil.which("java")
    if on_path:
        return on_path
    raise SystemExit("java not found; set JAVA_HOME")


def find_keytool(java: str) -> str:
    candidate = Path(java).parent / ("keytool.exe" if os.name == "nt" else "keytool")
    if candidate.is_file():
        return str(candidate)
    on_path = shutil.which("keytool")
    if on_path:
        return on_path
    raise SystemExit("keytool not found next to java; install a full JDK")


def find_libclang() -> str:
    """bindgen (whisper-rs-sys) needs a HOST libclang; the cross SDK does not ship one."""
    value = os.environ.get("LIBCLANG_PATH")
    if value and Path(value).is_dir():
        return value
    candidate = os.environ.get("LLVM_HOME")
    if candidate and (Path(candidate) / "bin").is_dir():
        return str(Path(candidate) / "bin")
    candidates = [Path("C:/Program Files/LLVM/bin")]
    dev_tools = Path.home() / "dev-tools"
    if dev_tools.is_dir():
        candidates += [p / "bin" for p in sorted(dev_tools.glob("llvm-*"))]
    for candidate in candidates:
        if any((candidate / name).is_file()
               for name in ("libclang.dll", "libclang.so", "libclang.dylib")):
            return str(candidate)
    raise SystemExit(
        "libclang not found (bindgen needs it): set LIBCLANG_PATH to the LLVM bin "
        "directory containing libclang.dll/.so/.dylib")


def run(cmd, **kwargs):
    print("+ " + " ".join(str(part) for part in cmd), flush=True)
    return subprocess.run([str(part) for part in cmd], **kwargs)


def sha256(path: Path) -> str:
    import hashlib
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for chunk in iter(lambda: handle.read(1 << 20), b""):
            digest.update(chunk)
    return digest.hexdigest()


# --------------------------------------------------------------------- stages


def build_core(sdk: Path, abi: str, skip: bool) -> Path:
    core = REPO_ROOT / "build" / PLATFORM / "release" / "bin" / "libkylin_audio.so"
    if skip and core.is_file():
        print("= reusing %s (%s)" % (core, sha256(core)[:16]))
        return core
    env = dict(os.environ)
    env.setdefault("OHOS_SDK_ROOT", str(sdk))
    env.setdefault("LIBCLANG_PATH", find_libclang())
    run([sys.executable, str(REPO_ROOT / "scripts" / "build.py"), "--config", "release",
         "build", "--lang", "rust", "--platform", PLATFORM, "--allow-cross"],
        cwd=str(REPO_ROOT), env=env, check=True)
    if not core.is_file():
        raise SystemExit("core build produced no %s" % core)
    return core


def stage_project(scratch: Path, core: Path) -> tuple[Path, str]:
    """Copy the sample into scratch and stage the core slice + public header."""
    project = scratch / "project"
    if project.exists():
        shutil.rmtree(project)
    shutil.copytree(PROJECT, project,
                    ignore=shutil.ignore_patterns("build", ".hvigor", "oh_modules",
                                                  ".idea", ".cxx"))
    abi_dir = project / "entry" / "libs" / "arm64-v8a"
    abi_dir.mkdir(parents=True, exist_ok=True)
    shutil.copy2(core, abi_dir / "libkylin_audio.so")
    include_dir = project / "entry" / "src" / "main" / "cpp" / "include"
    include_dir.mkdir(parents=True, exist_ok=True)
    shutil.copy2(REPO_ROOT / "core" / "local" / "include" / "kylin_audio.h",
                 include_dir / "kylin_audio.h")
    return project, str(abi_dir / "libkylin_audio.so")


def assemble_hap(project: Path, hvigorw: str, sdk: Path) -> Path:
    env = dict(os.environ)
    env["DEVECO_SDK_HOME"] = str(sdk.parent.parent)
    run([hvigorw, "assembleHap", "--mode", "module", "-p", "product=default",
         "-p", "buildMode=debug", "--no-daemon"],
        cwd=str(project), env=env, check=True)
    hap = project / "entry" / "build" / "default" / "outputs" / "default" / \
        "entry-default-unsigned.hap"
    if not hap.is_file():
        raise SystemExit("hvigor produced no %s" % hap)
    return hap


def device_udid(hdc: str, serial: str | None) -> str | None:
    cmd = [hdc]
    if serial:
        cmd += ["-t", serial]
    targets = subprocess.run(cmd + ["list", "targets"], capture_output=True, text=True)
    attached = [line.strip() for line in targets.stdout.splitlines()
                if line.strip() and not line.strip().startswith("[")]
    if not attached:
        return None
    out = subprocess.run(cmd + ["shell", "bm", "get", "-u"], capture_output=True,
                         text=True)
    for line in out.stdout.splitlines():
        if ":" in line and "udid" in line.lower():
            return line.split(":", 1)[1].strip()
    return None


def sign_hap(hap: Path, lib: Path, java: str, keytool: str, udid: str | None,
             work: Path) -> Path:
    """Sign a debug HAP with the OpenHarmony default material.

    The shipped debug profile template pins the device UDIDs, so the profile is
    regenerated per run with the attached device's UDID (or the template's list
    when nothing is attached).
    """
    sign_tool = lib / "hap-sign-tool.jar"
    if not sign_tool.is_file():
        raise SystemExit("hap-sign-tool.jar not found under %s" % lib)
    template = json.loads((lib / "UnsgnedDebugProfileTemplate.json").read_text("utf-8"))
    profile = dict(template)
    profile["bundle-info"] = dict(template["bundle-info"])
    profile["bundle-info"]["bundle-name"] = BUNDLE
    profile["validity"] = {"not-before": 1577808000, "not-after": 4102444800}
    if udid:
        profile["debug-info"] = {"device-ids": [udid], "device-id-type": "udid"}
    profile_path = work / "profile.json"
    profile_path.write_text(json.dumps(profile, indent=2), encoding="utf-8")

    # The app certificate chain is not shipped as a file; it is the template's
    # development certificate followed by the CA and root certificates.
    certs = [profile["bundle-info"]["development-certificate"]]
    for alias in ("openharmony application ca", "openharmony application root ca"):
        pem = work / (alias.replace(" ", "_") + ".pem")
        run([keytool, "-exportcert", "-rfc", "-alias", alias,
             "-keystore", str(lib / "OpenHarmony.p12"), "-storepass", "123456",
             "-storetype", "PKCS12", "-file", str(pem)], check=True)
        certs.append(pem.read_text("utf-8"))
    chain = work / "app-chain.pem"
    chain.write_text("".join(certs), encoding="utf-8")

    signed_profile = work / "profile.p7b"
    run([java, "-jar", str(sign_tool), "sign-profile", "-mode", "localSign",
         "-keyAlias", "openharmony application profile debug", "-keyPwd", "123456",
         "-keystorePwd", "123456", "-keystoreFile", str(lib / "OpenHarmony.p12"),
         "-profileCertFile", str(lib / "OpenHarmonyProfileDebug.pem"),
         "-inFile", str(profile_path), "-outFile", str(signed_profile),
         "-signAlg", "SHA256withECDSA"], check=True)

    signed_hap = work / "entry-default-signed.hap"
    run([java, "-jar", str(sign_tool), "sign-app", "-mode", "localSign",
         "-keyAlias", "openharmony application release", "-keyPwd", "123456",
         "-keystorePwd", "123456", "-keystoreFile", str(lib / "OpenHarmony.p12"),
         "-appCertFile", str(chain), "-profileFile", str(signed_profile),
         "-inFile", str(hap), "-outFile", str(signed_hap),
         "-signAlg", "SHA256withECDSA"], check=True)
    run([java, "-jar", str(sign_tool), "verify-app", "-inFile", str(signed_hap),
         "-outCertChain", str(work / "verify-chain.cer"),
         "-outProfile", str(work / "verify-profile.p7b")], check=True)
    return signed_hap


# --------------------------------------------------------------------- device


def shell(hdc: str, serial: str | None, command: list[str]) -> subprocess.CompletedProcess:
    cmd = [hdc]
    if serial:
        cmd += ["-t", serial]
    return subprocess.run(cmd + ["shell"] + command, capture_output=True, text=True)


def read_log(hdc: str, serial: str | None) -> str | None:
    for path in ("%s/e2e.jsonl" % SANDBOX_FILES,
                 "%s/cache/e2e.jsonl" % SANDBOX_FILES):
        out = shell(hdc, serial, ["cat", path])
        if out.returncode == 0 and '"ok":' in (out.stdout or ""):
            return out.stdout
    cmd = [hdc]
    if serial:
        cmd += ["-t", serial]
    out = subprocess.run(cmd + ["hilog", "-x"], capture_output=True, text=True)
    collected = []
    for line in out.stdout.splitlines():
        marker = line.find("KYLIN_E2E")
        if marker < 0:
            continue
        payload = line[marker + len("KYLIN_E2E"):].strip()
        if payload.startswith("{"):
            collected.append(payload)
    if collected and '"ok":' in collected[-1]:
        return "\n".join(collected) + "\n"
    return None


def run_on_device(hdc: str, serial: str | None, hap: Path, timeout: float) -> str:
    install = [hdc]
    if serial:
        install += ["-t", serial]
    # Uninstall first: keystore changes between runs invalidate the old signature.
    shell(hdc, serial, ["bm", "uninstall", BUNDLE])
    run(install + ["install", str(hap)], check=True)
    shell(hdc, serial, ["aa", "start", "-a", ABILITY, "-b", BUNDLE])
    deadline = time.time() + timeout
    while time.time() < deadline:
        payload = read_log(hdc, serial)
        if payload and payload.strip().splitlines()[-1].strip().startswith('{"ok"'):
            return payload
        time.sleep(3)
    payload = read_log(hdc, serial)
    if payload:
        return payload
    raise SystemExit("no complete e2e.jsonl appeared within %.0fs" % timeout)


# --------------------------------------------------------------------- main


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--abi", default="arm64-v8a", choices=["arm64-v8a"])
    parser.add_argument("--serial", help="hdc target key (default: the only attached one)")
    parser.add_argument("--skip-build", action="store_true",
                        help="reuse build/ohos-arm64/release/bin/libkylin_audio.so")
    parser.add_argument("--timeout", type=float, default=180.0,
                        help="seconds to wait for the app's log on device")
    parser.add_argument("--require-device", action="store_true",
                        help="fail (instead of caveat + exit 2) when no hdc target is attached")
    parser.add_argument("--keep", action="store_true", help="keep the scratch tree")
    args = parser.parse_args()

    deveco = find_deveco_home()
    sdk = find_ohos_sdk(deveco)
    scratch = Path(tempfile.gettempdir()) / "kylinaudio" / "ohos-arkts"
    scratch.mkdir(parents=True, exist_ok=True)
    work = scratch / "sign"
    work.mkdir(parents=True, exist_ok=True)

    core = build_core(sdk, args.abi, args.skip_build)
    project, staged_core = stage_project(scratch, core)
    hap = assemble_hap(project, find_hvigorw(deveco), sdk)

    hdc = find_hdc(sdk)
    java = find_java(deveco)
    udid = device_udid(hdc, args.serial)
    signed = sign_hap(hap, sdk / "toolchains" / "lib", java, find_keytool(java), udid, work)

    print()
    print("artifacts")
    print("  core   %s  sha256=%s  bytes=%d" % (core, sha256(core), core.stat().st_size))
    print("  staged %s  sha256=%s" % (staged_core, sha256(Path(staged_core))))
    print("  hap    %s  sha256=%s  bytes=%d" % (hap, sha256(hap), hap.stat().st_size))
    print("  signed %s  sha256=%s  bytes=%d" % (signed, sha256(signed), signed.stat().st_size))
    print("  scratch %s" % scratch)

    if udid is None:
        message = ("no OHOS target attached (hdc list targets is empty) and no emulator "
                   "image is installed: the HAP was built and signature-verified but the "
                   "20 cases were not executed on a device")
        print()
        print("CAVEAT: " + message)
        if args.require_device:
            return 1
        return 2

    stdout = run_on_device(hdc, args.serial, signed, args.timeout)
    log = scratch / "e2e.jsonl"
    log.write_text(stdout, encoding="utf-8")
    print("= pulled stream: %s" % log)
    records, summary, problems = e2e_contract.validate_stream(stdout)
    for record in records:
        print(json.dumps(record))
    print(json.dumps(summary))
    if problems:
        for problem in problems:
            print("PROBLEM: " + problem)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
