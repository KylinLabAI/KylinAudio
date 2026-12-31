#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Regression tests for `scripts/build.py` platform selection (stdlib unittest, no deps).

Replaces the old `tools/test_build_targets.py`, which guarded the same two behaviours
on the DELETED legacy `tools/build.py` entry (the contract has exactly one build entry,
`scripts/build.py` — Engine §2 "there is no `tools/` variant"). AGENTS.md keeps `test/`
as the centralized test tree, so the guard lives here now.

Guards the behaviours the release process depends on. The authoritative, itemised list is
`scripts/README.md` §Tests (12 items); the groups below map onto it, and the two are kept in
lockstep — a new guard is added to both or to neither:
  1. Platform selection: host-native default; a slug outside the host's Engine §3
     `HOST_MATRIX` row is a hard ERROR (never a silent fallback to something buildable,
     which built and published the wrong artifact); a non-native slug inside the row
     requires `--allow-cross`; `any` is host-independent.
  2. Cross-file workflow guards: every `--platform` / `--lang` a real workflow file asks
     for is registered, reachable from that host, and listed in `WORKFLOW_ROWS` (5).
  3. Store slots, the `cplusplus` token, and the completeness + thin-wrapper gates (6, 7).
  4. The release note and `--release-type` derivation (8, 9), including that `cmd_publish`
     really attaches the note to EVERY asset command.
  5. Gate ORDERING — a rejected asset never reaches `build/dist/` — and archive inspection
     for every format the contract accepts (10, 11).
  6. Toolchain-probe scope: which languages are exempt on `build`, and why (12).

Run: python3 test/test_build_targets.py
"""

from __future__ import annotations

import importlib.util
import os
import re
import shutil
import tempfile
import types
import unittest
from unittest import mock
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parent.parent
BUILD_PY = REPO_ROOT / "scripts" / "build.py"
_spec = importlib.util.spec_from_file_location("kylinaudio_build", BUILD_PY)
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
#
# This table is DERIVED FROM THE WORKFLOWS, not hand-picked: it must list every slug a
# `.woodpecker/*.yaml` row (and the `.github` matrices) asks its host for. It previously
# omitted `android-arm64` and `ohos-arm64` even though both are built, which is exactly
# how the missing `ohos-arm64` cargo triple shipped unnoticed — `test_every_rust_target_
# has_a_triple` only ever checked the slugs listed here, so the coverage gap and the bug
# hid each other. Keep this table and the workflow rows in lockstep.
WORKFLOW_ROWS = {
    # ci-macos.yaml / release-macos.yaml: three Apple core slices + the two iOS
    # simulator CI slices (Engine §3.2 — real cross builds, packaged into
    # build/dist/slices/, never publish assets) + android-arm64 (NDK, crossed
    # from the Intel macOS agent) + platform `any` for the python wheel. `any`
    # is host-independent, so it is deliberately not here.
    "darwin": ["darwin-arm64", "darwin-x64", "ios-arm64", "ios-sim-arm64",
               "ios-sim-x64", "android-arm64"],
    # ci-windows.yaml / release-windows.yaml: windows-x64 native + ohos-arm64 (the
    # DevEco SDK is Windows-only). `linux-x64` is built in WSL2, where the host key is
    # `linux`, so it is a linux row, not a windows one.
    "windows": ["windows-x64", "ohos-arm64"],
    # ci-hub.yaml / release-hub.yaml plus the `.github` e2e-android-kotlin and
    # e2e-android-dart jobs (ubuntu-latest): linux-x64 native + android-x64 (the
    # x86_64 emulator ABI those jobs compile the core for).
    "linux": ["linux-x64", "android-x64"],
}


def resolve(host: str, native: str, platform_arg, allow_cross: bool = False):
    """resolve_platform() against a simulated host. Returns the slug or raises SystemExit.

    The host simulation is applied with `mock.patch.object` so it is ALWAYS undone —
    permanently replacing `build.host_key` / `build.host_native` leaked a simulated host
    into every later test in the process, which made unrelated tests (e.g. the gate-order
    test, which calls the real `cmd_package`) pass or fail depending on test execution
    ORDER. The patches are stacked for the duration of the call only.
    """
    with mock.patch.object(build, "host_key", return_value=host), \
            mock.patch.object(build, "host_native", return_value=native):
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

    def test_build_stage_slugs_without_a_triple_fail_fast(self):
        # Engine §3 is a CAPABILITY envelope; this repo's PRODUCIBLE set is the subset it
        # can actually reach. The honest invariant is therefore two-sided, and it is
        # asserted here rather than by naming one slug:
        #   * every PUBLISHABLE slug in every HOST_MATRIX row has a cargo triple — a slug
        #     the workflows ask for with `--lang rust` and no triple dies in
        #     cargo_triple(), before cargo is ever invoked, instead of mid-build at a
        #     missing linker;
        #   * a BUILD_STAGE_ONLY slug that has no triple (`ios-sim-*`) must fail FAST
        #     when asked for with `--lang rust`, instead of dying mid-build at a missing
        #     linker or, worse, silently building the host triple.
        # `wasm32` is BUILD_STAGE_ONLY (it never enters an asset name) but DOES carry a
        # registered emscripten triple since G-15 compiles the core for js-lite, so it
        # belongs to the publishable/triple-bearing side of the check.
        for host, slugs in build.HOST_MATRIX.items():
            for slug in slugs:
                with self.subTest(host=host, slug=slug):
                    if slug in build.BUILD_STAGE_ONLY and slug not in build.CARGO_TARGETS:
                        with self.assertRaises(SystemExit):
                            build.cargo_triple(slug)
                    else:
                        self.assertIn(slug, build.CARGO_TARGETS)
                        self.assertEqual(build.cargo_triple(slug),
                                         build.CARGO_TARGETS[slug])
        # A build-stage slug never enters an asset name, with or without a triple.
        for slug in build.BUILD_STAGE_ONLY:
            with self.subTest(build_stage=slug):
                with self.assertRaises(SystemExit):
                    build.asset_name("v0.2.0", slug, ".zip")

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


def _workflow_files():
    """Every workflow file on BOTH tracks, both extensions.

    Scanning only `*.yaml` in `.woodpecker` and only `*.yml` in `.github` is the kind of
    silent gap that lets a renamed file drop out of every cross-file guard at once.
    """
    files = []
    for directory in (REPO_ROOT / ".woodpecker", REPO_ROOT / ".github" / "workflows"):
        for pattern in ("*.yaml", "*.yml"):
            files.extend(sorted(directory.glob(pattern)))
    return files


# GitHub runner -> host key; Woodpecker uses the workflow-level `labels.platform` instead.
RUNNER_HOST = {
    "ubuntu-latest": "linux", "ubuntu-22.04": "linux", "ubuntu-24.04": "linux",
    "macos-latest": "darwin", "macos-13": "darwin", "macos-14": "darwin",
    "macos-15": "darwin",
    "windows-latest": "windows", "windows-2022": "windows", "windows-2019": "windows",
}


def _workflow_command_lines():
    r"""(path, lineno, logical-line, host) for every command that invokes the build script.

    * `\`-continued lines are JOINED first: a YAML plain scalar folds the newline into a
      space, so the `--platform`/`--lang` of a multi-line call sits on its own physical
      line and would otherwise never be seen by the guards.
    * Only build-script lines are considered, so the guards cannot pick up the `--lang`
      of another program (the conformance harness takes `--lang all`, a different value
      set).
    * `host` is the host key of the runner/label in scope, or None when the runner is
      itself a matrix expression (the guard then skips the per-host assertion).
    """
    import re as _re
    runs_on = _re.compile(r"^\s*runs-on:\s*\S*\{\{\s*matrix\.\w+\s*\}\}|\s*runs-on:\s*([A-Za-z0-9_.-]+)\s*$")
    labels = _re.compile(r"labels:\s*\{\s*platform:\s*([a-z]+)/")
    for path in _workflow_files():
        # Encoding is pinned: these files carry bilingual comments, and the default locale
        # codec (LC_ALL=C on a Linux agent) would raise UnicodeDecodeError inside the
        # guard instead of reporting a workflow problem.
        text = path.read_text(encoding="utf-8", errors="replace")
        host = None
        pending, start = "", None
        for lineno, raw in enumerate(text.splitlines(), 1):
            labelled = labels.search(raw)
            if labelled:
                host = labelled.group(1)
            matched = runs_on.match(raw)
            if matched:
                host = RUNNER_HOST.get(matched.group(1) or "", None)
            code = raw.split("#")[0]
            if start is None:
                start = lineno
            if code.rstrip().endswith("\\"):
                pending += code.rstrip()[:-1].rstrip() + " "
                continue
            logical = pending + code
            pending = ""
            first, start = start, None
            if any(token in logical for token in ("build.py", "$SCRIPT", "%SCRIPT%")):
                yield path, first, logical, host
        if pending:  # a trailing continuation: never a complete command, but do not hide it
            yield path, start or 0, pending, host


class WorkflowPlatformTest(unittest.TestCase):
    """The REVERSE of `WorkflowMatrixTest`: parse the platforms out of the real workflow
    files and hold the hand-maintained table to them.

    `WORKFLOW_ROWS` is a table a human keeps in step with the workflows; asserting only
    "the table ⊆ HOST_MATRIX" means a NEW workflow row (or a new matrix entry) that the
    table does not list is never checked at all. That is the exact mechanism by which the
    missing `ohos-arm64` cargo triple survived: the table omitted ohos, and the guard
    only ever looked at the table.
    """

    @staticmethod
    def _job_lines(path, lineno):
        """Lines of the job block containing `lineno` (1-based).

        GitHub workflow jobs are the two-space-indented keys under `jobs:`. Scope a
        matrix lookup to its own job so an unrelated job with a same-named matrix key
        cannot leak into the guard: ci.yml's conformance job has a `platform:` matrix
        with `linux` / `mac` / `win`, but those values feed `test/conformance/run.py`,
        not a build.py `--platform` flag.
        """
        import re as _re
        lines = path.read_text(encoding="utf-8", errors="replace").splitlines()
        header = _re.compile(r"^  [A-Za-z0-9_.-]+:\s*$")
        start = 0
        for i in range(min(lineno, len(lines)) - 1, -1, -1):
            if header.match(lines[i]):
                start = i
                break
        end = len(lines)
        for i in range(start + 1, len(lines)):
            if header.match(lines[i]):
                end = i
                break
        return lines[start:end]

    @classmethod
    def _matrix_slugs(cls, path, lineno, key):
        """Literal values of `key` in the matrix of the job that contains `lineno`."""
        import re as _re
        keyed = _re.compile(r"^\s*%s:\s*\"?([A-Za-z0-9_.-]+)\"?\s*$" % _re.escape(key),
                            _re.MULTILINE)
        return set(keyed.findall("\n".join(cls._job_lines(path, lineno))))

    def test_every_platform_a_workflow_asks_for_is_reachable(self):
        import re as _re
        flag = _re.compile(
            r"""--platform(?:=|\s+)["']?(?:\$\{\{\s*matrix\.([A-Za-z0-9_]+)\s*\}\}|([A-Za-z0-9_.-]+))["']?""")
        tabled = {slug for slugs in WORKFLOW_ROWS.values() for slug in slugs}
        self.assertTrue(tabled, "WORKFLOW_ROWS is empty — the guard is vacuous")
        seen = 0
        host_checked = 0
        for path, lineno, code, host in _workflow_command_lines():
            if "wsl" in code:
                # The Windows agent builds linux-x64 inside WSL2, where the host key IS
                # `linux` — without this the row looks like a Windows host asking for a
                # linux target, which the matrix check would (correctly) reject.
                host = "linux"
            for matrix_key, literal in flag.findall(code):
                if matrix_key:
                    # matrix-driven: every literal the job's matrix can produce for that
                    # key is in scope
                    slugs = self._matrix_slugs(path, lineno, matrix_key)
                    self.assertTrue(
                        slugs, "%s:%d passes --platform from matrix.%s but no literal "
                               "%s: value was found in that job's matrix — extend this "
                               "guard instead of leaving the row unchecked"
                               % (path.name, lineno, matrix_key, matrix_key))
                else:
                    slugs = {literal}
                for slug in slugs:
                    seen += 1
                    with self.subTest(workflow=path.name, line=lineno, slug=slug):
                        self.assertIn(slug, build.PLATFORM_SLUGS,
                                      "%s:%d asks for --platform %s, which is not a "
                                      "registered slug" % (path.name, lineno, slug))
                        if slug == "any":
                            # host-independent; deliberately absent from the per-host table
                            continue
                        self.assertIn(slug, tabled,
                                      "%s:%d asks for --platform %s, which WORKFLOW_ROWS "
                                      "does not list — the per-host guards above cannot "
                                      "see it, so add it there" % (path.name, lineno, slug))
                        if slug not in build.BUILD_STAGE_ONLY:
                            self.assertIn(slug, build.CARGO_TARGETS,
                                          "%s:%d builds --platform %s with --lang rust but "
                                          "no cargo triple is registered"
                                          % (path.name, lineno, slug))
                        if host is not None:
                            host_checked += 1
                            self.assertIn(slug, build.HOST_MATRIX[host],
                                          "%s:%d asks a %s host for --platform %s, which "
                                          "is outside that host's Engine §3 row"
                                          % (path.name, lineno, host, slug))
        self.assertGreater(seen, 0, "no --platform values parsed — the guard is vacuous")
        self.assertGreater(host_checked, 0,
                           "no --platform could be attributed to a host — the per-host "
                           "half of this guard is vacuous")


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
        m = build.ASSET_NAME_RE.match("kylinaudio-v0.1.0-rc1-python-any.whl")
        self.assertIsNotNone(m)
        self.assertEqual(build.publish_slot(m.group("language"), m.group("platform")),
                         "python-any")

    def test_native_core_publishes_under_its_platform_slot(self):
        m = build.ASSET_NAME_RE.match("kylinaudio-v0.1.0-rc1-darwin-arm64.zip")
        self.assertIsNotNone(m)
        self.assertIsNone(m.group("language"))
        self.assertEqual(build.publish_slot(m.group("language"), m.group("platform")),
                         "darwin-arm64")

    def test_apple_double_sidecar_is_not_an_asset(self):
        # macOS rsync carries `._<asset>` sidecars to the bridge; they must be skipped
        # loudly by `publish`, never published as if they were assets.
        self.assertIsNone(
            build.ASSET_NAME_RE.match("._kylinaudio-v0.1.0-rc1-darwin-arm64.zip"))

    def test_cpp_binding_uses_the_cplusplus_token(self):
        # ScriptContract §3.1: `cpp` is only a CLI alias; the ASSET TOKEN is `cplusplus`.
        # `+` cannot appear in the store slot or in the asset filename on every consumer
        # path, so a `c++` asset either collapses onto the bare `any` slot (where every
        # language overwrites ONE stored asset) or is rejected by the filename gate.
        # `cplusplus` must therefore be the token AND a legal slot — if it were not, the
        # publish would warn "slot is not expressible".
        self.assertEqual(build.BINDING_TOKENS["cpp"], "cplusplus")
        # publish_slot() composes whatever TOKEN it is handed, so the asset must be built
        # from the token, never from the CLI alias — otherwise the asset name would carry
        # `cpp-any` alongside `cplusplus-any` (a synonym token split).
        slot = build.publish_slot(build.BINDING_TOKENS["cpp"], "any")
        self.assertEqual(slot, "cplusplus-any")
        self.assertNotIn("+", slot)
        # The CLI alias must never leak into a token: `cpp` and `cplusplus` would then
        # be two names for one deliverable (a synonym token split).
        self.assertNotIn("cpp", build.BINDING_TOKENS.values())
        m = build.ASSET_NAME_RE.match(
            "kylinaudio-v0.1.0-rc1-" + slot + ".tar.gz")
        self.assertIsNotNone(m)
        self.assertEqual(m.group("language"), "cplusplus")

    def test_every_binding_dir_contains_real_wrapper_sources(self):
        # G-02: `node` was mapped to wrappers/ts (only .gitkeep), so packaging staged an
        # empty Node asset while the real binding lived in wrappers/node. Guard every
        # declared directory so a token/directory mix-up cannot ship an empty asset.
        self.assertEqual(build.BINDING_DIRS["node"], "node")
        for lang, dirname in build.BINDING_DIRS.items():
            with self.subTest(lang=lang, dir=dirname):
                root = build.REPO_ROOT / "wrappers" / dirname
                files = [p for p in root.rglob("*")
                         if p.is_file() and p.name != ".gitkeep"]
                self.assertTrue(
                    files,
                    "--lang %s stages the empty wrapper dir wrappers/%s" % (lang, dirname))

    def test_every_declared_binding_token_is_a_legal_store_slot(self):
        # A registered token that the slot grammar cannot express is a LOUD warning at
        # publish time (never a silent fallback, never a re-spelled synonym). Assert it
        # here so a new language cannot be added with an inexpressible token.
        for lang, token in build.BINDING_TOKENS.items():
            with self.subTest(lang=lang, token=token):
                slot = build.publish_slot(token, "any")
                self.assertTrue(
                    slot == "any" or build.STORE_SLOT_RE.fullmatch(slot),
                    "%s -> slot '%s' is not expressible in the store grammar" % (lang, slot))

    def test_declared_langs_and_the_token_map_agree(self):
        # Every LANGS entry must be EITHER check-only (stages no asset) OR carry a token.
        # The completeness gate fails closed on a `--lang` with no registered token, so a
        # drift between LANGS and the token map would turn every CI row red. This is the
        # guard that must have caught the `swift` regression: `swift` was dropped from
        # LANGS while ci.yml's `swift-native` job still passed `--lang swift`, so the
        # job died on "unknown --lang" and the whole pre-release workflow was red.
        #
        # EQUALITY, not a one-way OR: a language that is BOTH check-only and token-mapped
        # satisfies the weaker form while the gate silently skips it — that is exactly how
        # `python` was exempted from a check it should have been passing.
        checked = set(build.LANGS) - set(build.CHECK_ONLY_LANGS)
        self.assertEqual(set(build.LANG_ASSET_TOKENS), checked,
                         "LANG_ASSET_TOKENS must be exactly LANGS minus CHECK_ONLY_LANGS")
        self.assertTrue(set(build.CHECK_ONLY_LANGS) <= set(build.LANGS),
                        "a check-only language that is not declared in LANGS is unspellable")
        for lang in checked:
            with self.subTest(lang=lang):
                self.assertTrue(build.LANG_ASSET_TOKENS[lang])

    def test_every_lang_a_workflow_asks_for_is_registered(self):
        # The guard that would have caught the `swift` regression at commit time: parse
        # EVERY `--lang` value out of the real workflow files and assert it is a
        # registered `--lang`. A workflow row that names an unregistered language dies
        # instantly with "unknown --lang" and turns the whole track red, and no unit
        # test on build.py alone can see it — the mismatch only exists across files.
        import re as _re
        # Optional quotes around the value: a workflow is free to write
        # `--lang "rust,python"`, and a parser that only accepts the bare form silently
        # stops seeing that row.
        # The value class is deliberately WIDER than a bare token (it admits `${{ … }}`),
        # so a matrix-driven value is CAPTURED and then reported as unparseable below
        # instead of being silently skipped by a regex that never matched it.
        pattern = _re.compile(r"""--lang[= ]+["']?([^\s"']+)["']?""")
        self.assertTrue(_workflow_files(), "no workflow files found — the guard is vacuous")
        seen = 0
        for path, lineno, code, _host in _workflow_command_lines():
                for raw in pattern.findall(code):
                    seen += 1
                    self.assertNotIn("${{", raw,
                                     "%s:%d passes a matrix-driven --lang; list the value "
                                     "literally or extend this guard" % (path.name, lineno))
                    for lang in [item.strip() for item in raw.split(",") if item.strip()]:
                        if lang == "all":
                            # `all` is a legal --lang value (select_langs expands it to
                            # LANGS), and ci.yml also passes it to the conformance
                            # harness, which is a different program.
                            continue
                        with self.subTest(workflow=path.name, line=lineno, lang=lang):
                            self.assertIn(
                                lang, build.LANGS,
                                "%s:%d asks for --lang %s, which is not in LANGS — "
                                "the row fails with 'unknown --lang' and reds the track"
                                % (path.name, lineno, lang))
        self.assertGreater(seen, 0, "no --lang values parsed — the guard is vacuous")


class CompletenessGateTest(unittest.TestCase):
    """The staged asset set must equal the declared language set, and every `<language>`
    -any wrapper must be THIN. Both are gates rather than prose because a release that
    ships a partial language set, or a fat wrapper, is green in CI and wrong for QA.
    """

    class _Args:
        strict = True
        platform = "darwin-x64"
        lang = ""

    def _staged(self, names):
        # `src` is a path the thin gate will try to open; completeness only needs names.
        # It points into the temp dir, never into the repo tree, so nothing here can
        # leave a stray file behind (Runtime & Temp Files).
        return {name: Path(tempfile.gettempdir()) / "does-not-exist" for name in names}

    def test_a_complete_language_set_passes(self):
        args = self._Args()
        args.lang = "swift,cpp,dart,go,node,js-lite,java,kotlin,arkts"
        build.assert_complete(self._staged([
            "kylinaudio-v0.1.0-rc1-swift-any.tar.gz",
            "kylinaudio-v0.1.0-rc1-cplusplus-any.tar.gz",
            "kylinaudio-v0.1.0-rc1-dart-any.tar.gz",
            "kylinaudio-v0.1.0-rc1-go-any.tar.gz",
            "kylinaudio-v0.1.0-rc1-ts-any.tar.gz",
            "kylinaudio-v0.1.0-rc1-wasm-any.tar.gz",
            "kylinaudio-v0.1.0-rc1-java-any.tar.gz",
            "kylinaudio-v0.1.0-rc1-kotlin-any.tar.gz",
            "kylinaudio-v0.1.0-rc1-arkts-any.tar.gz",
        ]), args)

    def test_a_missing_language_fails_closed_under_strict(self):
        args = self._Args()
        args.lang = "cpp,go"
        with self.assertRaises(SystemExit):
            build.assert_complete(self._staged(["kylinaudio-v0.1.0-rc1-cplusplus-any.tar.gz"]), args)

    def test_a_declared_language_with_no_token_fails_closed(self):
        # The synonym-token-split guard: a LANGS entry with no token has no checkable asset.
        args = self._Args()
        args.lang = "cpp,notalanguage"
        with self.assertRaises(SystemExit):
            build.assert_complete(self._staged(["kylinaudio-v0.1.0-rc1-cplusplus-any.tar.gz"]), args)

    def test_local_best_effort_only_warns(self):
        # Local must WARN, not pass silently: assert on the printed warning, or a gate
        # that stopped reporting anything at all would still satisfy this test.
        import contextlib
        import io
        args = self._Args()
        args.strict = False
        args.lang = "cpp,go"
        buf = io.StringIO()
        with contextlib.redirect_stdout(buf):
            build.assert_complete(
                self._staged(["kylinaudio-v0.1.0-rc1-cplusplus-any.tar.gz"]), args)
        self.assertIn("Warning", buf.getvalue())
        self.assertIn("go", buf.getvalue())

    def test_a_core_slice_is_never_treated_as_a_missing_language(self):
        # `rust` is CHECK-ONLY: its asset is the bare `<platform>` slice, which carries
        # no language segment, so the gate cannot and must not look for one.
        args = self._Args()
        args.lang = "rust"
        build.assert_complete(self._staged(["kylinaudio-v0.1.0-rc1-darwin-x64.zip"]), args)

    def test_the_python_wheel_is_checked_not_exempt(self):
        # Regression guard for the classification itself: `python` stages
        # `kylinaudio-<v>-python-any.whl`, a real deliverable WITH a language segment, so
        # it is NOT check-only — a declared `--lang python` that produced no wheel is the
        # missing-asset defect this gate exists to catch. Listing python in
        # CHECK_ONLY_LANGS made LANG_ASSET_TOKENS["python"] dead code and let a
        # wheel-less publish through green.
        self.assertNotIn("python", build.CHECK_ONLY_LANGS)
        self.assertEqual(build.LANG_ASSET_TOKENS["python"], "python")
        args = self._Args()
        args.lang = "python"
        build.assert_complete(self._staged(["kylinaudio-v0.1.0-rc1-python-any.whl"]), args)
        with self.assertRaises(SystemExit):
            build.assert_complete(self._staged(["kylinaudio-v0.1.0-rc1-darwin-x64.zip"]), args)

    def test_a_core_slice_is_never_inspected_by_the_thin_gate(self):
        # The thin gate is SDK-only by construction: a per-platform core slice carries no
        # `<language>` segment, so it is skipped even though it legitimately embeds a lib.
        build._assert_thin(self._staged(["kylinaudio-v0.1.0-rc1-darwin-x64.zip"]), True)


class ReleaseNotesTest(unittest.TestCase):
    """`publish` must attach the annotated tag message as the store release body.

    Without it the store writes "<product> <version> for <first platform>" and never
    refreshes it, so a multi-platform release page advertises one platform and carries no
    changelog — a green pipeline and a useless page.
    """

    def test_a_missing_notes_file_is_a_hard_failure(self):
        with self.assertRaises(SystemExit):
            build.read_release_notes("v0.1.0-rc1", str(REPO_ROOT / "no-such-notes.md"))

    def test_an_empty_notes_file_is_a_hard_failure(self):
        import tempfile
        with tempfile.NamedTemporaryFile("w", suffix=".md", delete=False,
                                         encoding="utf-8") as handle:
            handle.write("   \n")
            empty = handle.name
        try:
            with self.assertRaises(SystemExit):
                build.read_release_notes("v0.1.0-rc1", empty)
        finally:
            Path(empty).unlink()

    def test_notes_file_is_read_as_the_body(self):
        import tempfile
        with tempfile.NamedTemporaryFile("w", suffix=".md", delete=False,
                                         encoding="utf-8") as handle:
            handle.write("Release: v0.1.0-rc1\n\n- 中文说明\n")
            path = handle.name
        try:
            text, source = build.read_release_notes("v0.1.0-rc1", path)
        finally:
            Path(path).unlink()
        self.assertIn("中文说明", text)
        self.assertIn(path, source)

    @unittest.skipUnless(shutil.which("git"), "git is not available")
    def test_an_unresolvable_version_warns_and_continues(self):
        # Never a silent fallback and never a hard failure: the description must not be
        # able to block the artifacts, so this returns "" and `cmd_publish` warns loudly.
        # The reason must name the version — without git (a source tarball) this returns
        # "no git repository" and would pass for the wrong reason.
        version = "v99.99.99-rc1"
        text, source = build.read_release_notes(version)
        self.assertEqual(text, "")
        self.assertTrue(source)
        self.assertIn(version, source,
                      "expected the tag-lookup branch, got '%s'" % source)

    def test_release_type_is_derived_from_the_version_shape(self):
        # PackageConfig §8, the single derivation. Driven through build.release_type()
        # so it is the IMPLEMENTATION that is guarded: a plain "-rc" substring test is
        # not the contract form and would mis-classify e.g. `v1.0.0-rc-notes`.
        for version, expected in (("v1.2.3", "official"), ("v0.1.0-rc1", "non-official"),
                                  ("v0.1.0-rc12", "non-official"), ("v1.0.0-rc", "official")):
            with self.subTest(version=version):
                self.assertEqual(build.release_type(version), expected)

    @unittest.skipUnless(shutil.which("git"), "git is not available")
    def test_an_empty_annotated_message_is_unresolved_not_a_blank_body(self):
        # `git tag -a -m ""` yields exactly "\n" from `%(contents)`, which is TRUTHY.
        # Returning it verbatim attached a blank `--notes` body AND suppressed the loud
        # warning — strictly worse than publishing with no note, because the store then
        # overwrites its own default text with whitespace. An empty message must be
        # reported as unresolved so the warning fires, matching the `--notes-file` branch
        # which already hard-fails on identical input.
        import subprocess
        with tempfile.TemporaryDirectory() as scratch:
            def git(*args):
                # Every setup call is checked: an unchecked `git init` that failed
                # (no git, no user template, read-only FS) used to surface much later as
                # an assertion about tag messages, hiding the real cause.
                #
                # `-c` isolation: the host's global config (commit.gpgSign / tag.gpgSign /
                # an init template with hooks) is inherited by default, and any of those
                # can fail a commit or tag on a machine that is otherwise fine — the test
                # would then report a git problem that is really a host-config problem.
                result = subprocess.run(
                    ["git", "-C", scratch,
                     "-c", "commit.gpgSign=false", "-c", "tag.gpgSign=false", *args],
                    capture_output=True, text=True,
                    encoding="utf-8", errors="replace", check=False)
                self.assertEqual(result.returncode, 0,
                                 "git %s failed: %s" % (" ".join(args), result.stderr))
                return result
            # An EMPTY template: no host hooks are copied into the scratch repo.
            git("init", "-q", "--template=")
            git("config", "user.email", "t@example.invalid")
            git("config", "user.name", "t")
            (Path(scratch) / "f").write_text("x")
            git("add", "f")
            git("commit", "-qm", "the commit message")
            git("tag", "-a", "v1.0.0", "-m", "")
            git("tag", "v2.0.0")

            saved_root, saved_git = build.REPO_ROOT, build._git

            def fake_git(args):
                result = subprocess.run(["git", "-C", scratch, *args],
                                        capture_output=True, text=True,
                                        encoding="utf-8", errors="replace", check=False)
                return result.returncode, result.stdout
            try:
                build.REPO_ROOT = Path(scratch)
                build._git = fake_git

                empty_note, empty_src = build.read_release_notes("v1.0.0")
                self.assertEqual(empty_note, "", "an empty tag message must not be a note")
                self.assertIn("EMPTY", empty_src)

                light_note, light_src = build.read_release_notes("v2.0.0")
                self.assertEqual(light_note, "")
                self.assertIn("LIGHTWEIGHT", light_src)
                # ...and the reason must name the object type it actually found, so a
                # "tag not found" and a "lightweight tag" cannot be confused: the two
                # have different remedies (fetch the tag vs re-annotate it).
                self.assertIn("'commit'", light_src)

                # Both unresolved cases must be FALSY so cmd_publish takes the
                # warn-and-continue branch rather than attaching a blank body.
                self.assertFalse(empty_note)
                self.assertFalse(light_note)
            finally:
                build.REPO_ROOT, build._git = saved_root, saved_git


class PublishNoteAttachmentTest(unittest.TestCase):
    """`cmd_publish` must put the resolved note on EVERY asset command.

    Testing `read_release_notes` alone proves the note can be found, not that it reaches
    the store: the store keeps ONE release per product+version and never refreshes the body
    afterwards, so whichever asset arrives first owns the description forever unless every
    command carries it.
    """

    def test_every_asset_command_carries_the_note_and_the_derived_release_type(self):
        import shutil
        import tempfile
        scratch = Path(tempfile.mkdtemp())
        try:
            dist = scratch / "dist"
            dist.mkdir()
            for name in ("kylinaudio-v0.1.0-darwin-arm64.zip",
                         "kylinaudio-v0.1.0-python-any.whl"):
                (dist / name).write_bytes(b"payload")
            notes = scratch / "notes.md"
            notes.write_text("- 中文说明\n", encoding="utf-8")

            saved = (build.BUILD_ROOT, build.DIST_ROOT, build.CACHE_ROOT)
            captured = []
            try:
                build.BUILD_ROOT = scratch
                build.DIST_ROOT = dist
                build.CACHE_ROOT = scratch / ".cache"
                args = types.SimpleNamespace(
                    version="v0.1.0", notes_file=str(notes), strict=True, lang="all",
                    platform="auto", allow_cross=False, config="release")

                def fake_run(cmd, **_kwargs):
                    captured.append(cmd)

                with mock.patch.object(build, "kyart_cli",
                                       return_value=(scratch, scratch / "kyart.py")), \
                        mock.patch.object(build, "run", side_effect=fake_run):
                    build.cmd_publish(args)
            finally:
                build.BUILD_ROOT, build.DIST_ROOT, build.CACHE_ROOT = saved

            self.assertEqual(len(captured), 2, "one publish command per staged asset")
            for cmd in captured:
                with self.subTest(cmd=cmd[2:5]):
                    self.assertIn("--notes", cmd)
                    self.assertEqual(cmd[cmd.index("--notes") + 1], "- 中文说明\n")
                    self.assertIn("--release-type", cmd)
                    self.assertEqual(cmd[cmd.index("--release-type") + 1], "official")
                    # the note is never echoed in the argv the log prints instead
                    self.assertNotIn("--notes", cmd[cmd.index("--notes") + 2:])
        finally:
            shutil.rmtree(scratch, ignore_errors=True)


class GateOrderingTest(unittest.TestCase):
    """The package gates must run BEFORE anything is copied into build/dist/.

    Copying first leaves a rejected asset sitting in the delivery staging root, where a
    later run that merely deletes the offending wrapper source does NOT remove it —
    nothing re-copies or prunes build/dist/ — so `publish` would upload it.
    """

    def test_a_fat_wrapper_never_reaches_the_delivery_staging_root(self):
        import contextlib
        import io
        import shutil
        import tarfile
        import tempfile
        scratch = Path(tempfile.mkdtemp())
        try:
            # A wrapper that illegally embeds a core lib, staged the way cmd_package
            # expects to find it: build/<platform>/<config>/pkg/<asset>.
            stage = scratch / "fat" / "lib" / "darwin-arm64"
            stage.mkdir(parents=True)
            (stage / "libkylin_audio.dylib").write_bytes(b"\xcf\xfa\xed\xfe")
            pkg = scratch / "darwin-x64" / "release" / "pkg"
            pkg.mkdir(parents=True)
            wrapper = pkg / ("%s-v0.1.0-rc1-go-any.tar.gz" % build.PRODUCT)
            with tarfile.open(wrapper, "w:gz") as tar:
                tar.add(str(scratch / "fat" / "lib"), arcname="lib")

            # Redirect the whole artifact root so nothing touches the real build/.
            saved = (build.BUILD_ROOT, build.DIST_ROOT, build.CACHE_ROOT)
            try:
                build.BUILD_ROOT = scratch
                build.DIST_ROOT = scratch / "dist"
                build.CACHE_ROOT = scratch / ".cache"
                args = types.SimpleNamespace(
                    platform="darwin-x64", version="v0.1.0-rc1", config="release",
                    allow_cross=True, strict=True, lang="go")
                # Pin the host for this call: cmd_package runs the REAL
                # resolve_platform, so without this the outcome depends on whatever
                # simulated host another test happened to leave installed.
                with mock.patch.object(build, "host_key", return_value="darwin"), \
                        mock.patch.object(build, "host_native",
                                          return_value="darwin-x64"):
                    # Capture the failure text of THIS call: asserting only "it exited"
                    # would also pass if cmd_package died for an unrelated reason (or
                    # stopped calling the thin gate at all).
                    buf = io.StringIO()
                    with contextlib.redirect_stderr(buf), self.assertRaises(SystemExit):
                        build.cmd_package(args)
                self.assertIn("thin-wrapper gate FAILED", buf.getvalue(),
                              "cmd_package must exit BECAUSE the thin gate rejected the "
                              "wrapper, not for some unrelated reason")
                # cmd_package aborted, so the staging root must hold NOTHING — a later
                # run that merely deletes the wrapper SOURCE would not remove a copy
                # that had already been made here. (The directory itself is created
                # before the gates run, so assert on its contents, not its absence.)
                self.assertEqual(sorted(p.name for p in build.DIST_ROOT.iterdir()), [],
                                 "a gate-rejected asset must not be copied into the "
                                 "delivery staging root")
                self.assertTrue(wrapper.is_file(),
                                "the source asset must be left in place for diagnosis")
            finally:
                build.BUILD_ROOT, build.DIST_ROOT, build.CACHE_ROOT = saved
        finally:
            shutil.rmtree(scratch, ignore_errors=True)

    def test_the_gate_actually_ran_and_rejected_the_fat_wrapper(self):
        # Guards the guard: if `assert_complete`/the thin gate stopped firing, the test
        # above would pass for the wrong reason (e.g. an unrelated hard failure). Assert
        # the rejection message names the offending core-lib path.
        import io
        import contextlib
        import shutil
        import tarfile
        import tempfile
        scratch = Path(tempfile.mkdtemp())
        try:
            stage = scratch / "lib" / "darwin-arm64"
            stage.mkdir(parents=True)
            (stage / "libkylin_audio.dylib").write_bytes(b"\xcf\xfa\xed\xfe")
            wrapper = scratch / ("%s-v0.1.0-rc1-go-any.tar.gz" % build.PRODUCT)
            with tarfile.open(wrapper, "w:gz") as tar:
                tar.add(str(scratch / "lib"), arcname="lib")
            buf = io.StringIO()
            with contextlib.redirect_stderr(buf), self.assertRaises(SystemExit):
                build._assert_thin({wrapper.name: wrapper}, True)
            self.assertIn("thin-wrapper gate FAILED", buf.getvalue())
            self.assertIn("lib/darwin-arm64", buf.getvalue())
        finally:
            shutil.rmtree(scratch, ignore_errors=True)


class ArchiveFormatTest(unittest.TestCase):
    """`_archive_members` must genuinely INSPECT every legal wrapper archive format.

    An extension that `COMPOUND_EXTS` accepts but the inspector does not recognise
    returns [], which `_assert_thin` reports as "cannot inspect wrapper — unsupported
    archive format". That is a FALSE failure: it reads like a bug report rather than
    naming the real problem, and under `--strict` it aborts the release.

    These tests call the function for real against archives built on disk. An earlier
    version of them only asserted on a literal list inside the test (and grepped
    build.py's source text for ".tar.zst", which also appears in COMPOUND_EXTS), so they
    passed even with the extension removed from the inspector.
    """

    def _members(self, name, builder):
        import shutil
        import tempfile
        scratch = Path(tempfile.mkdtemp())
        try:
            archive = scratch / name
            builder(archive, scratch)
            members = build._archive_members(archive)
            self.assertTrue(members, "%s returned no members" % name)
            return members
        finally:
            shutil.rmtree(scratch, ignore_errors=True)

    @staticmethod
    def _tar(archive, scratch):
        import tarfile
        payload = scratch / "hello.txt"
        payload.write_text("hi")
        with tarfile.open(archive, "w:gz") as tar:
            tar.add(str(payload), arcname="hello.txt")

    @staticmethod
    def _zip(archive, scratch):
        import zipfile
        with zipfile.ZipFile(str(archive), "w") as zf:
            zf.writestr("hello.txt", "hi")

    def test_tar_gz_wrapper_is_inspected(self):
        members = self._members("%s-v0.1.0-rc1-go-any.tar.gz" % build.PRODUCT,
                                self._tar)
        self.assertIn("hello.txt", members)

    def test_a_real_binding_bundle_layout_is_inspected(self):
        # The shape the thin gate actually has to open — what `binding_build` really
        # stages: a NESTED tree (`./kylinaudio.json`, `./include/…`,
        # `./wrappers/<dir>/…`), not a flat member. A flat-only test would pass on an
        # inspector that mishandled nested arcnames, which is the real risk here.
        import tarfile as _tarfile
        import shutil
        import tempfile
        scratch = Path(tempfile.mkdtemp())
        try:
            payload = scratch / "src"
            (payload / "wrappers" / "go").mkdir(parents=True)
            (payload / "include").mkdir()
            (payload / "kylinaudio.json").write_text('{"product": "kylinaudio"}')
            (payload / "include" / "kylin_audio.h").write_text("/* c abi */")
            (payload / "wrappers" / "go" / "kylin_audio.go").write_text("package kylinaudio")
            archive = scratch / ("%s-v0.1.0-rc1-go-any.tar.gz" % build.PRODUCT)
            with _tarfile.open(str(archive), "w:gz") as tar:
                tar.add(str(payload), arcname=".")
            members = build._archive_members(archive)
            self.assertTrue(members)
            # The nested in-package metadata and the nested header must both be visible:
            # the thin gate's whole job is to walk this tree looking for core-lib paths.
            self.assertTrue(
                any(m.endswith(build.PRODUCT + ".json") for m in members), members)
            self.assertTrue(any(m.endswith("include/kylin_audio.h") for m in members), members)
            self.assertTrue(
                any("wrappers/go/kylin_audio.go" in m for m in members), members)
            # And it is genuinely THIN: no core-lib path anywhere in the tree.
            build._assert_thin({archive.name: archive}, True)
        finally:
            shutil.rmtree(scratch, ignore_errors=True)

    def test_zip_family_wrapper_is_inspected(self):
        # The python wheel path is a .whl, i.e. the ZIP branch — previously untested.
        members = self._members("%s-v0.1.0-rc1-python-any.whl" % build.PRODUCT,
                                self._zip)
        self.assertIn("hello.txt", members)

    def test_every_tar_extension_the_contract_accepts_is_recognised(self):
        # A .tar.bz2 / .tar.xz wrapper must not fall through to the "unsupported archive
        # format" branch purely because the inspector forgot it. Every extension the
        # stdlib can WRITE is built here and must return members; an empty result is
        # never accepted silently.
        #
        # `.tar.zst` is deliberately NOT covered: the stdlib `tarfile` has no zstd
        # codec, so it cannot produce a sample and cannot open one either. It stays in
        # COMPOUND_EXTS because the contract accepts it, but its inspection path can
        # only be exercised by a fixture built with an external zstd.
        import tarfile
        import shutil
        for ext, mode in ((".tar", "w"), (".tar.gz", "w:gz"), (".tgz", "w:gz"),
                          (".tar.bz2", "w:bz2"), (".tar.xz", "w:xz")):
            with self.subTest(ext=ext):
                scratch = Path(tempfile.mkdtemp())
                try:
                    archive = scratch / ("kylinaudio-v0.1.0-rc1-go-any" + ext)
                    payload = scratch / "hello.txt"
                    payload.write_text("hi")
                    with tarfile.open(str(archive), mode) as tar:
                        tar.add(str(payload), arcname="hello.txt")
                    self.assertTrue(build._archive_members(archive),
                                    "%s is a legal asset extension the inspector "
                                    "does not recognise" % ext)
                finally:
                    shutil.rmtree(scratch, ignore_errors=True)

    def test_an_unreadable_archive_returns_empty_rather_than_raising(self):
        # The fail-closed contract: the inspector never raises out, it returns [] and
        # lets _assert_thin decide (fatal under --strict, warn locally).
        import tempfile
        import shutil
        scratch = Path(tempfile.mkdtemp())
        try:
            corrupt = scratch / ("%s-v0.1.0-rc1-go-any.tar.gz" % build.PRODUCT)
            corrupt.write_bytes(b"this is not a gzip stream")
            self.assertEqual(build._archive_members(corrupt), [])
        finally:
            shutil.rmtree(scratch, ignore_errors=True)


class ThinPackagingProbeTest(unittest.TestCase):
    """Which languages the `build` phase exempts from the toolchain probe, and why.

    The exemption exists because thin-wrapper packaging is a pure source copy: probing it
    silently DROPPED `arkts` (probe `hvigorw`/`ohpm`, neither installed on the macOS
    agent) from an otherwise complete staging, so a declared language produced no asset.

    It must NOT extend to languages whose build step genuinely compiles or resolves
    packages: `cpp` builds the C ABI example with `cc`, and `dart` runs
    `flutter pub get` + `flutter analyze`. Exempting them meant a host without those
    tools sailed past the probe and then died deep inside the step with a bare
    "toolchain executable 'flutter' not found" instead of this script's actionable
    "missing toolchain for --lang dart".
    """

    def test_pure_source_copy_wrappers_are_exempt_on_build(self):
        for lang in ("swift", "go", "node", "js-lite", "java", "kotlin", "arkts"):
            with self.subTest(lang=lang):
                self.assertIn(lang, build.SOURCE_COPY_ONLY_LANGS)
                self.assertIn(lang, build.BINDING_TOKENS)

    def test_compiling_wrappers_are_not_exempt_even_though_they_stage_a_bundle(self):
        for lang in ("cpp", "dart"):
            with self.subTest(lang=lang):
                self.assertIn(lang, build.BINDING_TOKENS,
                              "%s does stage a binding bundle" % lang)
                self.assertNotIn(lang, build.SOURCE_COPY_ONLY_LANGS,
                                 "%s compiles/typechecks first, so it needs the probe"
                                 % lang)

    def test_a_missing_toolchain_is_skipped_locally_and_fatal_under_strict(self):
        # The two-tier semantics, driven through the real selector with the probe forced
        # to "absent" — this is the behaviour the CI rows depend on.
        import contextlib
        import io
        for lang, exempt in (("arkts", True), ("dart", False)):
            with self.subTest(lang=lang, exempt=exempt):
                with mock.patch.object(build, "toolchain_present", return_value=False):
                    # build phase: an exempt language survives, a probed one is skipped
                    buf = io.StringIO()
                    with contextlib.redirect_stdout(buf):
                        got = build.select_langs(lang, strict=False, phase="build")
                    self.assertEqual(got, [lang] if exempt else [])
                    # The local tier must SAY it skipped — a silent drop is the defect
                    # this two-tier contract exists to prevent ("green but missing").
                    self.assertEqual(("skip [%s]" % lang) in buf.getvalue(), not exempt,
                                     "expected a printed skip for a probed language and "
                                     "none for an exempt one: %r" % buf.getvalue())
                    if not exempt:
                        with self.assertRaises(SystemExit):
                            build.select_langs(lang, strict=True, phase="build")
                    # test phase: the probe ALWAYS applies, exemption or not
                    self.assertEqual(build.select_langs(lang, strict=False,
                                                        phase="test"), [])
                    with self.assertRaises(SystemExit):
                        build.select_langs(lang, strict=True, phase="test")

    def test_an_unknown_lang_is_rejected(self):
        with self.assertRaises(SystemExit):
            build.select_langs("notalanguage", strict=False, phase="build")


class CrossToolchainFlagTest(unittest.TestCase):
    """Every cross-compiler flag we emit must survive a path with spaces.

    A cross SDK can be installed under a path containing spaces (the DevEco native
    SDK is `C:\\Program Files\\Huawei\\DevEco Studio\\...`). Interpolated bare, the
    compiler splits the path and the sysroot silently stops applying — the build
    then fails much later with `fatal error: 'stdbool.h' file not found`, or with
    clang warnings about `...: 'linker' input unused`, which reads like a missing
    toolchain rather than a malformed flag.

    This is a pure-function guard, so it needs no SDK on the host: it pins the flag
    FORMAT. It is the cheap regression net for the two real failures it was written
    for (ohos-arm64 on the Windows agent), and it covers the android branch too,
    whose NDK path has no space today and would otherwise regress silently the day
    someone installs it under `C:\\Program Files`.
    """

    def test_a_space_free_path_is_not_quoted(self):
        # No gratuitous quoting: the bare form is what every existing, working
        # toolchain expects, and changing it would churn every build for nothing.
        self.assertEqual(build._sysroot_flag("/opt/ndk/toolchains/sysroot"),
                         "--sysroot=/opt/ndk/toolchains/sysroot")

    def test_a_path_with_a_space_is_quoted(self):
        got = build._sysroot_flag(r"C:\Program Files\Huawei\DevEco Studio\native\sysroot")
        self.assertEqual(got,
                         '--sysroot="C:\\Program Files\\Huawei\\DevEco Studio\\native\\sysroot"')
        # The whole point: the flag must parse as ONE argument, so the quoted run
        # has to start and end at the extremities of the string.
        self.assertTrue(got.startswith('--sysroot="'))
        self.assertTrue(got.endswith('"'))
        self.assertEqual(got.count('"'), 2)

    def test_a_tab_is_treated_as_a_separator_too(self):
        self.assertIn('"', build._sysroot_flag("/opt/a b\tc/sysroot"))

    def test_a_path_with_a_double_quote_fails_loudly(self):
        # Cannot be passed through a shell flag safely, and a silently dropped
        # sysroot is exactly the failure this whole guard exists to prevent.
        with self.assertRaises(SystemExit):
            build._sysroot_flag('/opt/we"ird/sysroot')

    def test_no_emitted_sysroot_flag_is_unquoted_when_the_path_has_a_space(self):
        # End-to-end over BOTH cross branches, so a future edit that re-introduces a
        # bare `--sysroot=%s` in either one is caught here rather than on the agent.
        # The tree is built under a real temp dir whose NAME contains a space (that is
        # the condition under test) rather than a literal Windows path string, which
        # on a POSIX host would just create a bizarrely-named directory in the repo.
        spacey = "Program Files"
        for triple, env_var in (("aarch64-unknown-linux-ohos", "OHOS_SDK_ROOT"),
                                ("aarch64-linux-android", "ANDROID_NDK_HOME")):
            with self.subTest(triple=triple):
                base = Path(tempfile.mkdtemp()) / spacey
                self.addCleanup(shutil.rmtree, base.parent, ignore_errors=True)
                if triple == "aarch64-unknown-linux-ohos":
                    root = base / "sdk"
                    bindir = root / "native" / "llvm" / "bin"
                    bindir.mkdir(parents=True)
                    (root / "native" / "sysroot").mkdir(parents=True)
                    for name in ("aarch64-unknown-linux-ohos-clang",
                                 "aarch64-unknown-linux-ohos-clang++",
                                 "llvm-ar"):
                        (bindir / name).write_text("")
                else:
                    root = base / "ndk"
                    prebuilt = root / "toolchains" / "llvm" / "prebuilt" / "darwin-x86_64"
                    bindir = prebuilt / "bin"
                    bindir.mkdir(parents=True)
                    # The NDK sysroot is a SIBLING of bin (prebuilt/<host>/sysroot).
                    (prebuilt / "sysroot").mkdir()
                    for name in ("aarch64-linux-android35-clang",
                                 "aarch64-linux-android35-clang++",
                                 "llvm-ar"):
                        (bindir / name).write_text("")

                with mock.patch.dict(os.environ, {env_var: str(root)}, clear=False), \
                        mock.patch.object(build, "host_key", return_value="darwin"):
                    env = build._cross_c_toolchain(triple)
                self.assertTrue(env, "expected a toolchain for %s" % triple)
                for key, value in env.items():
                    if not value.startswith("--sysroot"):
                        continue
                    # A FLAG must be exactly `--sysroot="<path ending in sysroot>"`:
                    # the quoted form is what keeps the spacey path in one piece.
                    # Matching the quoted tail (rather than the SDK root) is what makes
                    # this catch a regression in either branch. Values that carry a bare
                    # path with no flag (CMAKE_SYSROOT, and any absolute path CMake or
                    # cc-rs takes as a path) are legitimately UNQUOTED — quoting those
                    # would embed literal quote characters into a path, so they are out
                    # of scope here and deliberately not asserted.
                    self.assertRegex(
                        value,
                        r'^--sysroot="[^"]*Program Files[^"]*sysroot"',
                        "%s did not emit a quoted spacey sysroot: %r" % (key, value))

    def test_the_ohos_branch_names_all_three_cmake_compilers(self):
        # CMake picks its C/C++ compiler from PATH unless told otherwise, and on the
        # Windows agent PATH contains MSVC — so a build that pins only the ASM
        # compiler silently compiles the arm64 C sources with cl.exe and dies at
        # `project()` claiming cl.exe "is not able to compile a simple test program".
        base = Path(tempfile.mkdtemp()) / "Program Files"
        self.addCleanup(shutil.rmtree, base.parent, ignore_errors=True)
        root = base / "ohos-sdk"
        bindir = root / "native" / "llvm" / "bin"
        bindir.mkdir(parents=True)
        (root / "native" / "sysroot").mkdir(parents=True)
        (bindir / "aarch64-unknown-linux-ohos-clang").write_text("")
        (bindir / "aarch64-unknown-linux-ohos-clang++").write_text("")
        (bindir / "llvm-ar").write_text("")
        with mock.patch.dict(os.environ, {"OHOS_SDK_ROOT": str(root)}, clear=False), \
                mock.patch.object(build, "host_key", return_value="darwin"):
            env = build._cross_c_toolchain("aarch64-unknown-linux-ohos")
        for var in ("CMAKE_C_COMPILER", "CMAKE_CXX_COMPILER", "CMAKE_ASM_COMPILER"):
            self.assertIn(var, env, "%s must name the ohos toolchain" % var)
        self.assertIn("ohos-clang", env["CMAKE_C_COMPILER"])
        self.assertIn("ohos-clang++", env["CMAKE_CXX_COMPILER"])
        # The sysroot reaches CMake as a PATH-valued CMAKE_SYSROOT, never inside the
        # *_FLAGS strings — CMake re-splits those on whitespace and a spacey path is
        # torn apart again (verified on the agent).
        self.assertEqual(env["CMAKE_SYSROOT"], str(root / "native" / "sysroot"))
        # cc-rs gets NO --sysroot at all: the ohos clang wrapper bakes it in, and cc-rs
        # splits CFLAGS on whitespace rather than parsing shell quotes, so passing a
        # spacey sysroot there breaks the build (verified on the agent — compilation
        # fails with it, and produces a real aarch64-linux-ohos object without it).
        self.assertNotIn("CFLAGS_aarch64_unknown_linux_ohos", env)
        self.assertNotIn("CXXFLAGS_aarch64_unknown_linux_ohos", env)
        # bindgen still gets it explicitly, since it drives libclang directly rather
        # than through the wrapper.
        self.assertIn("--sysroot=", env["BINDGEN_EXTRA_CLANG_ARGS_aarch64-unknown-linux-ohos"])


    def test_a_cmake_compiler_path_carries_no_backslash(self):
        # CMake writes CMAKE_<LANG>_COMPILER into a generated CMake<LANG>Compiler.cmake
        # as a CMake STRING LITERAL, where a backslash is an escape character — so a
        # native Windows path fails to parse with "Invalid character escape '\U'".
        # Forward slashes are accepted everywhere Windows takes a path, so they are
        # the correct form for these variables specifically.
        win = r"C:\Users\kylin\dev-tools\ohos-sdk\native\llvm\bin\aarch64-unknown-linux-ohos-clang.cmd"
        self.assertEqual(build._cmake_compiler(win),
                         "C:/Users/kylin/dev-tools/ohos-sdk/native/llvm/bin/"
                         "aarch64-unknown-linux-ohos-clang.cmd")
        # A POSIX path is already in the right shape and must not be mangled.
        self.assertEqual(build._cmake_compiler("/opt/ohos/llvm/bin/clang"), "/opt/ohos/llvm/bin/clang")
        self.assertNotIn("\\", build._cmake_compiler(win))

    def test_no_cmake_compiler_var_is_emitted_with_a_backslash(self):
        # End-to-end over both cross branches: every CMAKE_*_COMPILER we emit must be
        # re-serializable by CMake, whichever host the branch runs on. A windows-style
        # SDK tree is simulated on this POSIX host by handing the branch a path that
        # *looks* native-Windows (backslashes), which is exactly the shape that used
        # to reach CMake unnormalised.
        for triple, env_var, sub in (
                ("aarch64-unknown-linux-ohos", "OHOS_SDK_ROOT", "native/llvm/bin"),
                ("aarch64-linux-android", "ANDROID_NDK_HOME",
                 "toolchains/llvm/prebuilt/windows-x86_64/bin")):
            with self.subTest(triple=triple):
                base = Path(tempfile.mkdtemp()) / "sdk root"
                self.addCleanup(shutil.rmtree, base.parent, ignore_errors=True)
                bindir = base / sub
                bindir.mkdir(parents=True)
                (bindir.parent / "sysroot").mkdir()
                # host_key is mocked to "windows" below, so both SDK layouts come from
                # the Windows toolchains: `.cmd` wrappers plus `llvm-ar.exe` on android
                # (the NDK's extension-less script is not a CreateProcess image), and the
                # `.cmd` wrappers of the DevEco SDK on ohos.
                names = (("aarch64-unknown-linux-ohos-clang.cmd",
                          "aarch64-unknown-linux-ohos-clang++.cmd", "llvm-ar.exe")
                         if "ohos" in triple else
                         ("aarch64-linux-android35-clang.cmd",
                          "aarch64-linux-android35-clang++.cmd", "llvm-ar.exe"))
                for name in names:
                    (bindir / name).write_text("")

                with mock.patch.dict(os.environ, {env_var: str(base)}, clear=False), \
                        mock.patch.object(build, "host_key", return_value="windows"):
                    env = build._cross_c_toolchain(triple)
                compiler_vars = [k for k in env if k.startswith("CMAKE_") and k.endswith("COMPILER")]
                self.assertTrue(compiler_vars, "expected CMAKE_*_COMPILER for %s" % triple)
                for key in compiler_vars:
                    self.assertNotIn("\\", env[key],
                                     "%s must be forward-slashed for CMake: %r"
                                     % (key, env[key]))

    def test_every_cmake_compiler_emission_goes_through_the_helper(self):
        # A behavioural test CANNOT catch a regressed emission site on a POSIX host: the
        # temp tree it builds has no backslashes, so `str(path)` and
        # `_cmake_compiler(path)` are indistinguishable there. So this reads the source
        # instead: every `env["CMAKE_..."] = ` line must be routed through the helper.
        # Crude, but it is the only check on this host that actually fails when someone
        # "simplifies" one of those assignments back to `str(...)` — which is precisely
        # the bug that shipped. The assignment may wrap onto the next line (the
        # TOOLCHAIN_FILE one does), so the RHS is the join of this line and the next.
        lines = BUILD_PY.read_text(encoding="utf-8").splitlines()
        targets = ("CMAKE_C_COMPILER", "CMAKE_CXX_COMPILER",
                   "CMAKE_ASM_COMPILER", "CMAKE_TOOLCHAIN_FILE")
        seen = 0
        for i, line in enumerate(lines):
            m = re.search(r'env\["(CMAKE_[A-Z_]+)"\]\s*=\s*(.*)$', line)
            if not m or m.group(1) not in targets:
                continue
            seen += 1
            # Look at THIS line only, plus the next one ONLY when the RHS wrapped.
            # Blending in the following line unconditionally would let a neighbouring
            # `_cmake_compiler(` satisfy an un-normalised assignment.
            rhs = m.group(2)
            if not rhs.strip() and i + 1 < len(lines):
                rhs = lines[i + 1]
            self.assertIn("_cmake_compiler(", rhs,
                          "%s is assigned without _cmake_compiler()" % m.group(1))
        self.assertGreaterEqual(seen, 5, "expected 5 CMAKE_* emissions, found %d" % seen)

    def test_the_flag_paths_keep_their_native_form(self):
        # The counterpart to the rule above: a shell-style flag takes a RAW path, so
        # it must keep the platform's own separators. Only the CMake variables get
        # normalised — normalising these too would hand cc-rs a path shape it was
        # never asked to accept.
        raw = r"C:\Users\kylin\dev-tools\ndk\toolchains\llvm\prebuilt\windows-x86_64\sysroot"
        self.assertIn("\\", build._sysroot_flag(raw))
        self.assertNotIn("\\", build._cmake_compiler(raw))


if __name__ == "__main__":
    unittest.main()
