#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Regression tests for `scripts/build.py` platform selection (stdlib unittest, no deps).

Replaces the old `tools/test_build_targets.py`, which guarded the same two behaviours
on the DELETED legacy `tools/build.py` entry (the contract has exactly one build entry,
`scripts/build.py` — Engine §2 "there is no `tools/` variant"). AGENTS.md keeps `test/`
as the centralized test tree, so the guard lives here now.

Guards the behaviours the release process depends on:
  1. Default (no `--platform`) resolves to the HOST-NATIVE target only.
  2. A slug outside the host's Engine §3 `HOST_MATRIX` row is a hard ERROR — it must
     never silently fall back to something buildable (that built/published the wrong
     artifact).
  3. A slug INSIDE the matrix that is not host-native requires `--allow-cross`.
  4. `any` is host-independent and never needs `--allow-cross`.
  5. Every platform slug the repo's own CI matrices ask a host for is inside that
     host's matrix row — the row/workflow drift that makes a pipeline fail mid-build.

Run: python3 test/test_build_targets.py
"""

from __future__ import annotations

import importlib.util
import unittest
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parent.parent
BUILD_PY = REPO_ROOT / "scripts" / "build.py"
_spec = importlib.util.spec_from_file_location("kylinasr_build", BUILD_PY)
build = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(build)

# What each agent in this fleet actually is (woodpecker-info.md §3/§4). The macOS agent
# is an amd64 binary on an Intel Mac, so its native target is darwin-x64, not darwin-arm64.
HOSTS = {
    "darwin": ("darwin-x64", "darwin-arm64"),
    "windows": ("windows-x64", "windows-x64"),
    "linux": ("linux-x64", "linux-x64"),
}

# The per-host rows the repo's own workflows build (ci-macos / ci-windows / ci-hub and
# the release mirrors), as (host, [slugs]). A row here that is NOT in HOST_MATRIX would
# fail `resolve_platform` mid-pipeline.
WORKFLOW_ROWS = {
    "darwin": ["darwin-arm64", "darwin-x64", "ios-arm64"],
    "windows": ["windows-x64"],
    "linux": ["linux-x64"],
}


def resolve(host: str, native: str, platform_arg, allow_cross: bool = False):
    """resolve_platform() against a simulated host. Returns the slug or raises SystemExit."""
    build.host_key = lambda: host
    build.host_native = lambda: native
    return build.resolve_platform(platform_arg, allow_cross)


class HostMatrixTest(unittest.TestCase):
    def test_default_is_host_native_only(self):
        for host, (native, _) in HOSTS.items():
            with self.subTest(host=host):
                self.assertEqual(resolve(host, native, "auto"), native)
                self.assertEqual(resolve(host, native, ""), native)

    def test_slug_outside_the_host_row_errors_instead_of_falling_back(self):
        # `windows-x64` is not in the macOS row and no --allow-cross opens it.
        with self.assertRaises(SystemExit):
            resolve("darwin", "darwin-x64", "windows-x64", allow_cross=True)
        # `linux-x64` is not in the WINDOWS row (it is built through WSL2 there, where
        # the host key is `linux`), so asking a Windows host for it must also fail.
        with self.assertRaises(SystemExit):
            resolve("windows", "windows-x64", "linux-x64", allow_cross=True)

    def test_slug_with_no_registered_triple_dies_fast(self):
        # The Engine §3 envelope is a CAPABILITY table, not a promise that THIS repo can
        # produce every slug in it: `ohos-arm64` is in the macOS row, but the repo
        # registers no `ohos-*` cargo triple, so a rust row asking for it must die with a
        # one-line reason in `cargo_triple()` — before cargo is ever invoked — instead of
        # mid-build at a missing linker.
        self.assertIn("ohos-arm64", build.HOST_MATRIX["darwin"])
        self.assertNotIn("ohos-arm64", build.CARGO_TARGETS)
        with self.assertRaises(SystemExit):
            build.cargo_triple("ohos-arm64")

    def test_unknown_slug_errors(self):
        with self.assertRaises(SystemExit):
            resolve("darwin", "darwin-x64", "darwin-x86", allow_cross=True)

    def test_non_native_target_requires_allow_cross(self):
        with self.assertRaises(SystemExit):
            resolve("darwin", "darwin-x64", "darwin-arm64", allow_cross=False)
        self.assertEqual(resolve("darwin", "darwin-x64", "darwin-arm64", allow_cross=True),
                         "darwin-arm64")
        # Host-native never needs the flag.
        self.assertEqual(resolve("darwin", "darwin-x64", "darwin-x64", allow_cross=False),
                         "darwin-x64")

    def test_any_is_host_independent(self):
        for host, (native, _) in HOSTS.items():
            with self.subTest(host=host):
                self.assertEqual(resolve(host, native, "any", allow_cross=False), "any")


class WorkflowMatrixTest(unittest.TestCase):
    def test_every_workflow_row_is_inside_the_host_matrix(self):
        for host, slugs in WORKFLOW_ROWS.items():
            for slug in slugs:
                with self.subTest(host=host, slug=slug):
                    self.assertIn(slug, build.HOST_MATRIX[host])

    def test_every_slug_the_repo_names_is_a_registered_slug(self):
        for _, slugs in WORKFLOW_ROWS.items():
            for slug in slugs:
                with self.subTest(slug=slug):
                    self.assertIn(slug, build.PLATFORM_SLUGS)

    def test_every_rust_target_has_a_triple(self):
        # Engine §4.2: the slug -> triple mapping lives in the script; a slug the
        # workflows ask for with --lang rust and no triple dies at build time.
        for _, slugs in WORKFLOW_ROWS.items():
            for slug in slugs:
                with self.subTest(slug=slug):
                    self.assertIn(slug, build.CARGO_TARGETS)


class CargoTargetDirTest(unittest.TestCase):
    """OutputFolder §0 / §9: cargo's tree is `build/<p>/<c>/obj`, and BOTH the
    CARGO_TARGET_DIR switch and the output-dir probe must read it from the same place.

    They had drifted once (the switch was updated, the probe was not), which makes
    `rust_build` fail with "cargo produced no output directory". The depth is also
    load-bearing on Windows — a redundant level pushed an MSVC FileTracker tlog path
    past MAX_PATH (262 > 260).
    """

    BASE = build.BUILD_ROOT / "windows-x64" / "release"
    TRIPLE = "x86_64-pc-windows-msvc"

    def test_target_dir_is_obj_under_the_single_artifact_root(self):
        self.assertEqual(build.cargo_target_dir(self.BASE), self.BASE / "obj")

    def test_env_switch_and_output_probe_agree(self):
        env = build.cargo_env(self.BASE, self.TRIPLE)
        out = build.cargo_out_dir(self.BASE, self.TRIPLE, "release")
        self.assertEqual(env["CARGO_TARGET_DIR"], str(build.cargo_target_dir(self.BASE)))
        self.assertTrue(str(out).startswith(env["CARGO_TARGET_DIR"]))
        self.assertEqual(out, self.BASE / "obj" / self.TRIPLE / "release")

    def test_target_dir_stays_inside_the_single_artifact_root(self):
        # No second root: everything resolves under build/.
        self.assertTrue(str(build.cargo_target_dir(self.BASE)).startswith(str(build.BUILD_ROOT)))


class AssetSlotTest(unittest.TestCase):
    def test_language_binding_publishes_under_a_composite_slot(self):
        # PackageConfig §2.2 / §4: a binding must NOT collapse onto the bare platform.
        m = build.ASSET_NAME_RE.match("kylinasr-v0.1.0-rc1-python-any.whl")
        self.assertIsNotNone(m)
        self.assertEqual(build.publish_slot(m.group("language"), m.group("platform")),
                         "python-any")

    def test_native_core_publishes_under_its_platform_slot(self):
        m = build.ASSET_NAME_RE.match("kylinasr-v0.1.0-rc1-darwin-arm64.zip")
        self.assertIsNotNone(m)
        self.assertIsNone(m.group("language"))
        self.assertEqual(build.publish_slot(m.group("language"), m.group("platform")),
                         "darwin-arm64")

    def test_apple_double_sidecar_is_not_an_asset(self):
        # macOS rsync carries `._<asset>` sidecars to the bridge; they must be skipped
        # loudly by `publish`, never published as if they were assets.
        self.assertIsNone(
            build.ASSET_NAME_RE.match("._kylinasr-v0.1.0-rc1-darwin-arm64.zip"))


if __name__ == "__main__":
    unittest.main()
