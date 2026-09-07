#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Regression tests for build.py target selection (stdlib unittest, no deps).

Guards the two behaviours the release process depends on:
  1. Default (no flags) builds host-native targets only.
  2. An explicit --os/--arch filter matching nothing is an ERROR — it must never
     silently fall back to the whole matrix (that built/published wrong artifacts).
Plus the per-host selections used by the release/pre-release local build.

Run: python3 -m unittest discover -s tools -p 'test_*.py'
"""

from __future__ import annotations

import argparse
import importlib.util
import unittest
from pathlib import Path

BUILD_PY = Path(__file__).resolve().parent / "build.py"
_spec = importlib.util.spec_from_file_location("kylinasr_build", BUILD_PY)
build = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(build)


def select(host_os: str, host_arch: str, os_flags=None, arch_flags=None, all_=False) -> list[str]:
    """Run select_targets against a simulated host; returns target names."""
    build.host_os = lambda: host_os
    build.host_arch = lambda: host_arch
    args = argparse.Namespace(os=os_flags, arch=arch_flags, all=all_, gpu=False)
    return [t["name"] for t in build.select_targets(args)]


class TargetMatrixTest(unittest.TestCase):
    def test_matrix_covers_desktop_and_mobile(self):
        self.assertEqual(
            [t["name"] for t in build.TARGETS],
            ["linux-x64", "darwin-x64", "darwin-arm64", "ios-arm64",
             "android-arm64", "windows-x64", "ohos-arm64"],
        )

    def test_ios_shares_goos_with_macos(self):
        ios = next(t for t in build.TARGETS if t["name"] == "ios-arm64")
        self.assertEqual(ios["goos"], "darwin")


class SelectionTest(unittest.TestCase):
    def test_default_is_host_native(self):
        self.assertEqual(select("darwin", "arm64"),
                         ["darwin-x64", "darwin-arm64", "ios-arm64"])
        self.assertEqual(select("windows", "x64"), ["windows-x64"])
        self.assertEqual(select("linux", "x64"), ["linux-x64"])

    def test_macos_host_release_selection(self):
        self.assertEqual(
            select("darwin", "arm64", ["darwin", "android", "linux"]),
            ["linux-x64", "darwin-x64", "darwin-arm64", "ios-arm64", "android-arm64"],
        )

    def test_windows_host_release_selection(self):
        self.assertEqual(select("windows", "x64", ["windows", "ohos"]),
                         ["windows-x64", "ohos-arm64"])

    def test_empty_filter_errors_instead_of_falling_back(self):
        with self.assertRaises(SystemExit):
            select("darwin", "arm64", ["android"], ["x64"])

    def test_all_selects_every_target(self):
        self.assertEqual(len(select("darwin", "arm64", all_=True)), len(build.TARGETS))

    def test_arch_filter_narrows(self):
        self.assertEqual(select("darwin", "arm64", ["darwin"], ["x64"]), ["darwin-x64"])


if __name__ == "__main__":
    unittest.main()
