"""KylinAudio script-level non-interactive dependency bootstrap tests (TODO-027).

All I/O is hermetic (temp directories and mocked subprocesses). The tests cover
the scoped Git credential environment, lock-verified readiness decisions, real
KyArt/tooling call sites, and the CI wrapper contract.
"""
import importlib.util
import io
import json
import os
import re
import shutil
import sys
import tempfile
import unittest
from contextlib import contextmanager, redirect_stderr, redirect_stdout
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parents[2]


def load(name, rel):
    spec = importlib.util.spec_from_file_location(name, ROOT / rel)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


BUILD = load("kylinaudio_build", "scripts/build.py")
WRAPPER = load("kylinaudio_with_git_env", "scripts/with_git_env.py")
PULL = load("kylinaudio_pull", "scripts/pull-kylinaudio.py")
RUN = load("kylinaudio_e2e_run", "test/e2e/scripts/run.py")
MODULES = (BUILD, WRAPPER, PULL, RUN)


@contextmanager
def clean_git_env(**extra):
    """Isolate a test from ambient CI GIT_CONFIG_* entries."""
    with mock.patch.dict(os.environ, {}, clear=False):
        for key in list(os.environ):
            if key.startswith("GIT_CONFIG_") or key == "KYLIN_ALLOW_GUI_CRED":
                os.environ.pop(key, None)
        os.environ.update(extra)
        yield


class EnvTests(unittest.TestCase):
    def test_helpers_append_and_preserve_git_config(self):
        env = {
            "GIT_CONFIG_COUNT": "2",
            "GIT_CONFIG_KEY_0": "http.proxy",
            "GIT_CONFIG_VALUE_0": "http://proxy.invalid",
            "GIT_CONFIG_KEY_1": "https.proxy",
            "GIT_CONFIG_VALUE_1": "http://proxy.invalid",
        }
        for module in MODULES:
            with self.subTest(module=module.__name__):
                got = module.non_interactive_git_env(dict(env), allow_gui_cred=False)
                self.assertEqual(got["GIT_CONFIG_COUNT"], "3")
                self.assertEqual(got["GIT_CONFIG_KEY_0"], "http.proxy")
                self.assertEqual(got["GIT_CONFIG_KEY_1"], "https.proxy")
                self.assertEqual(got["GIT_CONFIG_KEY_2"], "credential.helper")
                self.assertEqual(got["GIT_CONFIG_VALUE_2"], "")
                self.assertEqual(got["GIT_TERMINAL_PROMPT"], "0")

    def test_opt_out_removes_static_empty_helper(self):
        env = {
            "GIT_CONFIG_COUNT": "1",
            "GIT_CONFIG_KEY_0": "credential.helper",
            "GIT_CONFIG_VALUE_0": "",
        }
        for module in MODULES:
            with self.subTest(module=module.__name__):
                got = module.non_interactive_git_env(dict(env), allow_gui_cred=True)
                self.assertEqual(got["GIT_CONFIG_COUNT"], "0")
                self.assertNotIn("GIT_CONFIG_KEY_0", got)
                self.assertEqual(got["GIT_TERMINAL_PROMPT"], "0")

    def test_run_install_env_honours_explicit_and_ambient_opt_out(self):
        with clean_git_env():
            env = RUN.install_env()
            self.assertEqual(env["GIT_CONFIG_KEY_0"], "credential.helper")
            self.assertEqual(env["GIT_CONFIG_VALUE_0"], "")
        with clean_git_env(**{RUN.GUI_CRED_OPT_OUT: "1"}):
            self.assertNotIn("credential.helper", str(RUN.install_env().get(
                "GIT_CONFIG_KEY_0", "")))
            self.assertEqual(RUN.install_env(allow_gui_cred=False)[
                "GIT_CONFIG_VALUE_0"], "")
        with clean_git_env(GIT_CONFIG_COUNT="3", GIT_CONFIG_KEY_0="http.proxy",
                           GIT_CONFIG_VALUE_0="http://proxy.invalid",
                           GIT_CONFIG_KEY_1="https.proxy",
                           GIT_CONFIG_VALUE_1="http://proxy.invalid",
                           GIT_CONFIG_KEY_2="remote.origin.promisor",
                           GIT_CONFIG_VALUE_2="true"):
            env = RUN.install_env()
            self.assertEqual(env["GIT_CONFIG_COUNT"], "4")
            self.assertEqual(env["GIT_CONFIG_KEY_3"], "credential.helper")

    def test_host_platform_normalizes_windows_amd64(self):
        self.assertEqual(RUN.normalize_platform("Windows", "AMD64"), "windows-x64")
        self.assertEqual(RUN.normalize_platform("Darwin", "arm64"), "darwin-arm64")
        self.assertEqual(RUN.normalize_platform("Linux", "x86_64"), "linux-x64")


HOST = "darwin-arm64"
PRODUCT = "kylinaudio"
VERSION = "v0.1.0"
SLOT_PY = "python-any"
SLOT_WIN = "windows-x64"
PY_SHA = "a" * 64
WIN_SHA = "b" * 64


class ReadyTree:
    """A temp lock/store/vendor tree that proves the committed lock locally."""

    def __init__(self, root):
        self.root = Path(root)
        self.suite = self.root / "suite"
        self.store = self.root / "store-root"
        self.repo = self.root / "repo"
        self.entry = self.store / "store" / PRODUCT / VERSION
        self.suite.mkdir(parents=True)
        self.repo.mkdir(parents=True)
        self.entry.mkdir(parents=True)
        (self.entry / "python").mkdir()
        (self.entry / "python" / "package.json").write_text("{}\n", encoding="utf-8")
        (self.entry / "lib" / "windows-x64").mkdir(parents=True)
        (self.entry / "lib" / "windows-x64" / "libkylinaudio.dll").write_text(
            "core\n", encoding="utf-8")
        self.write_index({SLOT_PY: PY_SHA, SLOT_WIN: WIN_SHA})
        self.write_manifest()
        self.write_lock()
        (self.repo / "vendor").mkdir()
        self.link = self.repo / "vendor" / PRODUCT
        os.symlink(self.entry, self.link)

    def write_index(self, slots):
        payload = {"slots": {slot: {"sha256": sha} for slot, sha in slots.items()}}
        (self.entry / ".kyart-store.json").unlink(missing_ok=True)
        (self.entry / ".kyart-store.json").write_text(json.dumps(payload), encoding="utf-8")

    def write_manifest(self, version=VERSION):
        payload = {"schema_version": "1.0.0", "dependencies": [{
            "product": PRODUCT, "version": version,
            "link": "vendor/%s" % PRODUCT}]}
        (self.suite / "kylinartifacts.json").write_text(json.dumps(payload), encoding="utf-8")

    def write_lock(self, version=VERSION, proof_slot=SLOT_PY, proof_sha=PY_SHA,
                   slots=None, store_entry=None, proof_host=HOST):
        entry = {
            "product": PRODUCT, "version": version,
            "link": "vendor/%s" % PRODUCT,
            "link_mode": "softlink",
            "store_entry": store_entry or "store/%s/%s" % (PRODUCT, version),
            "platforms": {
                proof_host: {
                    "proof_slot": proof_slot,
                    "sha256": proof_sha,
                    "slots": list(slots or [SLOT_PY]),
                },
                SLOT_WIN: {
                    "proof_slot": SLOT_WIN,
                    "sha256": WIN_SHA,
                    "slots": [SLOT_PY, SLOT_WIN],
                },
            },
        }
        payload = {
            "schema_version": "2.0.0",
            "product": PRODUCT,
            "version": version,
            "resolved": [
                {"filename": "kylinaudio-v0.1.0-python-any.whl",
                 "platform": SLOT_PY, "layer": "wrapper", "sha256": PY_SHA},
                {"filename": "kylinaudio-v0.1.0-windows-x64.zip",
                 "platform": SLOT_WIN, "layer": "core", "sha256": WIN_SHA},
            ],
            "dependencies": [entry],
        }
        (self.suite / "kylinartifacts.lock").write_text(json.dumps(payload), encoding="utf-8")

    def readiness(self):
        return RUN.dependency_readiness(self.suite, HOST, self.store, self.repo)

    def action(self, force=False, skip=False):
        return RUN.dependency_action(force, skip, self.suite, HOST,
                                     self.store, self.repo)


class ReadinessTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.tree = ReadyTree(self.tmp.name)

    def tearDown(self):
        self.tmp.cleanup()

    def test_ready_tree_is_proven(self):
        self.assertEqual(self.tree.readiness(), (True, "ready"))

    def test_missing_manifest_lock_and_store_fail_closed(self):
        (self.tree.suite / "kylinartifacts.json").unlink()
        self.assertFalse(self.tree.readiness()[0])
        self.tree.write_manifest()
        (self.tree.suite / "kylinartifacts.lock").unlink()
        self.assertFalse(self.tree.readiness()[0])
        self.tree.write_lock()
        shutil.rmtree(self.tree.entry)
        self.assertFalse(self.tree.readiness()[0])

    def test_wrong_version_proof_sha_and_slot_fail_closed(self):
        self.tree.write_manifest(version="v0.1.1")
        self.assertIn("disagrees", self.tree.readiness()[1])
        self.tree.write_manifest()
        self.tree.write_lock(proof_sha="c" * 64)
        self.assertIn("sha256", self.tree.readiness()[1])
        self.tree.write_lock()
        self.tree.write_index({SLOT_PY: PY_SHA, SLOT_WIN: "d" * 64})
        self.assertIn("does not prove locked slot", self.tree.readiness()[1])

    def test_missing_index_slot_bytes_and_link_fail_closed(self):
        self.tree.write_lock(slots=[SLOT_PY, "wasm-any"])
        self.assertIn("lacks locked slot", self.tree.readiness()[1])
        self.tree.write_lock()
        shutil.rmtree(self.tree.entry / "python")
        self.assertIn("bytes missing", self.tree.readiness()[1])
        shutil.rmtree(self.tree.entry / "python", ignore_errors=True)
        (self.tree.entry / "python").mkdir()
        (self.tree.entry / "python" / "package.json").write_text("{}\n", encoding="utf-8")
        self.tree.link.unlink()
        shutil.copytree(self.tree.entry, self.tree.link)
        self.assertIn("does not resolve", self.tree.readiness()[1])

    def test_force_skip_and_conflict_decisions(self):
        self.assertEqual(self.tree.action(), ("skip", "ready"))
        self.assertEqual(self.tree.action(force=True)[0], "install")
        self.assertEqual(self.tree.action(skip=True)[0], "skip")
        self.assertIn("--skip-install", self.tree.action(skip=True)[1])
        with self.assertRaises(RUN.ContractError):
            self.tree.action(force=True, skip=True)


class CallSiteTests(unittest.TestCase):
    def setUp(self):
        self._clean_env = clean_git_env()
        self._clean_env.__enter__()

    def tearDown(self):
        self._clean_env.__exit__(None, None, None)

    def test_build_run_scopes_kyart_calls_only(self):
        with mock.patch.object(BUILD, "DRY_RUN", False), \
                mock.patch.object(BUILD.subprocess, "run",
                                  return_value=mock.Mock(returncode=0,
                                                         stdout="")) as proc:
            BUILD.run([sys.executable, "scripts/kyart.py", "install", "--frozen"],
                      cwd=ROOT)
            self.assertEqual(proc.call_args.kwargs["env"]["GIT_CONFIG_KEY_0"],
                             "credential.helper")
            proc.reset_mock()
            BUILD.run([sys.executable, "-c", "pass"], cwd=ROOT)
            env = proc.call_args.kwargs.get("env") or {}
            self.assertNotIn("credential.helper", str(env.get("GIT_CONFIG_KEY_0", "")))

    def test_build_kyart_failure_artifact_is_redacted(self):
        with tempfile.TemporaryDirectory() as tmp:
            proc = mock.Mock(
                returncode=2,
                stdout="fatal: https://oauth2:SECRET_TOKEN@gitee.com/x failed",
            )
            with mock.patch.object(BUILD, "DRY_RUN", False), \
                    mock.patch.object(BUILD.subprocess, "run", return_value=proc), \
                    mock.patch.object(BUILD.tempfile, "gettempdir", return_value=tmp), \
                    redirect_stdout(io.StringIO()):
                with self.assertRaises(SystemExit):
                    BUILD.run([sys.executable, "scripts/kyart.py", "publish",
                               "--notes", "fix/platform"], cwd=ROOT)
            logs = list((Path(tmp) / "kylinaudio-bootstrap-logs").glob("*.log"))
            self.assertEqual(len(logs), 1)
            self.assertEqual(logs[0].name, "kyart-publish.log")
            body = logs[0].read_text(encoding="utf-8")
            self.assertNotIn("SECRET_TOKEN", body)
            self.assertIn("***@", body)

    def test_pull_install_failure_artifact_is_redacted(self):
        with tempfile.TemporaryDirectory() as tmp:
            cli = Path(tmp) / "scripts" / "kyart.py"
            cli.parent.mkdir(parents=True)
            cli.write_text("pass\n", encoding="utf-8")
            proc = mock.Mock(
                returncode=2, stdout="",
                stderr="fatal: https://oauth2:SECRET_TOKEN@gitee.com/x failed",
            )
            with mock.patch.object(PULL, "dependency_readiness",
                                   return_value=(False, "unit-unready")), \
                    mock.patch.object(PULL, "resolve_kyart", return_value=cli), \
                    mock.patch.object(PULL, "ensure_manifest"), \
                    mock.patch.object(PULL.subprocess, "run", return_value=proc), \
                    mock.patch.object(PULL.tempfile, "gettempdir", return_value=tmp), \
                    mock.patch("sys.argv", ["pull-kylinaudio.py"]), \
                    redirect_stderr(io.StringIO()):
                self.assertEqual(PULL.main(), 2)
            body = (Path(tmp) / "kylinaudio-bootstrap-logs"
                    / "pull-kylinaudio-install.log").read_text(encoding="utf-8")
            self.assertNotIn("SECRET_TOKEN", body)
            self.assertIn("***@", body)

    def test_provision_clone_and_pull_install_are_scoped(self):
        with tempfile.TemporaryDirectory() as tmp:
            cache = Path(tmp) / "build-cache"
            with mock.patch.object(BUILD, "CACHE_ROOT", cache), \
                    mock.patch.object(BUILD.shutil, "which", return_value="/usr/bin/git"), \
                    mock.patch.object(BUILD.subprocess, "run",
                                      return_value=mock.Mock(returncode=0,
                                                             stdout="", stderr="")) as proc, \
                    mock.patch.dict(os.environ, {"KYLINARTIFACTS_DIR": "",
                                                 "KYLIN_OPC_DIR": ""}):
                BUILD.provision_kyart()
                self.assertTrue(proc.called)
                self.assertEqual(proc.call_args.kwargs["env"]["GIT_CONFIG_KEY_0"],
                                 "credential.helper")
            cli = Path(tmp) / "scripts" / "kyart.py"
            cli.parent.mkdir(parents=True)
            cli.write_text("pass\n", encoding="utf-8")
            with mock.patch.object(PULL, "dependency_readiness",
                                   return_value=(False, "unit-unready")), \
                    mock.patch.object(PULL, "resolve_kyart", return_value=cli), \
                    mock.patch.object(PULL, "ensure_manifest"), \
                    mock.patch.object(PULL.subprocess, "run",
                                      return_value=mock.Mock(returncode=0,
                                                             stdout="", stderr="")) as proc, \
                    mock.patch("sys.argv", ["pull-kylinaudio.py"]):
                self.assertEqual(PULL.main(), 0)
            self.assertEqual(proc.call_args.kwargs["env"]["GIT_CONFIG_KEY_0"],
                             "credential.helper")

    def test_restore_uses_scoped_env_and_writes_no_secret(self):
        with tempfile.TemporaryDirectory() as tmp:
            proc = mock.Mock(returncode=0, stdout="", stderr="")
            with mock.patch.object(RUN, "kyart_command",
                                   return_value=[sys.executable, "kyart.py"]), \
                    mock.patch.object(RUN, "install_env",
                                      return_value={"KYLIN_SCOPED": "1"}), \
                    mock.patch.object(RUN.subprocess, "run", return_value=proc) as run_mock, \
                    mock.patch.object(RUN.tempfile, "gettempdir", return_value=tmp):
                RUN.restore_published_bytes(VERSION, False, "unit")
            self.assertEqual(run_mock.call_args.kwargs["env"], {"KYLIN_SCOPED": "1"})
            log = (Path(tmp) / "kylinaudio-e2e" / "logs" / "kyart-install.log").read_text(
                encoding="utf-8")
            self.assertIn("gui_cred_helper=disabled", log)
            self.assertNotIn("token", log.lower())

    def test_restore_failure_redacts_url_credentials(self):
        proc = mock.Mock(returncode=2, stdout="",
                         stderr="fatal: https://oauth2:SECRET_TOKEN@gitee.com/x failed")
        with tempfile.TemporaryDirectory() as tmp:
            with mock.patch.object(RUN, "kyart_command", return_value=[sys.executable]), \
                    mock.patch.object(RUN.subprocess, "run", return_value=proc), \
                    mock.patch.object(RUN.tempfile, "gettempdir", return_value=tmp), \
                    self.assertRaises(RUN.ContractError) as caught:
                RUN.restore_published_bytes(VERSION, False, "unit")
        self.assertNotIn("SECRET_TOKEN", str(caught.exception))
        self.assertIn("***@", str(caught.exception))
        for sample in ("Authorization: Bearer SECRET_TOKEN",
                       "token: Bearer SECRET_TOKEN",
                       "Authorization: token SECRET_TOKEN",
                       '"Authorization": "Bearer SECRET_TOKEN"',
                       "'authorization': 'Bearer SECRET_TOKEN'",
                       '"GITHUB_TOKEN": "Bearer SECRET_TOKEN"',
                       'token="Bearer SECRET_TOKEN"'):
            masked = WRAPPER.redact_process_output(sample)
            self.assertNotIn("SECRET_TOKEN", masked)
            self.assertIn("***", masked)
        self.assertNotIn("abc123",
                         WRAPPER.redact_process_output("GITHUB_TOKEN=abc123"))
        self.assertNotIn(
            "SECRET_TOKEN",
            WRAPPER.redact_process_output('"GITHUB_TOKEN": "SECRET_TOKEN"'))

    def test_pull_ready_tree_skips_kyart_and_git(self):
        with mock.patch.object(PULL, "dependency_readiness",
                               return_value=(True, "ready")), \
                mock.patch.object(PULL, "resolve_kyart",
                                  side_effect=AssertionError("tooling resolved")), \
                mock.patch("sys.argv", ["pull-kylinaudio.py"]):
            self.assertEqual(PULL.main(), 0)

    def test_pull_readiness_uses_committed_e2e_lock_shape(self):
        with tempfile.TemporaryDirectory() as tmp:
            tree = ReadyTree(tmp)
            tree.write_lock(proof_host=RUN.HOST_PLATFORM)
            for rel in ("test/e2e/scripts/run.py", "test/tools/sdk_contract.py",
                        "scripts/with_git_env.py"):
                dest = tree.repo / rel
                dest.parent.mkdir(parents=True, exist_ok=True)
                shutil.copy2(ROOT / rel, dest)
            for name in ("kylinartifacts.json", "kylinartifacts.lock"):
                shutil.copy2(tree.suite / name, tree.repo / "test" / "e2e" / name)
            (tree.repo / "kylinartifacts.json").write_text(json.dumps({
                "schema_version": "1.0.0",
                "dependencies": [{"product": PRODUCT, "version": VERSION}],
            }), encoding="utf-8")
            # KyArt-generated root lock: no top-level product/version or proof_slot.
            (tree.repo / "kylinartifacts.lock").write_text(json.dumps({
                "schema_version": "1.0.0",
                "dependencies": [{
                    "product": PRODUCT, "version": VERSION,
                    "platforms": {HOST: {"sha256": PY_SHA, "slots": [SLOT_PY]}},
                }],
            }), encoding="utf-8")
            with mock.patch.dict(os.environ,
                                 {"KYLIN_ARTIFACTS_STORE": str(tree.store)}):
                self.assertTrue(PULL.dependency_readiness(tree.repo)[0])
            (tree.repo / "kylinartifacts.json").write_text(json.dumps({
                "schema_version": "1.0.0",
                "dependencies": [{"product": PRODUCT, "version": "v9.9.9"}],
            }), encoding="utf-8")
            self.assertFalse(PULL.dependency_readiness(tree.repo)[0])
            (tree.repo / "kylinartifacts.json").write_text(json.dumps({
                "schema_version": "1.0.0",
                "dependencies": [{"product": PRODUCT, "version": VERSION}],
            }), encoding="utf-8")
            e2e_lock_path = tree.repo / "test" / "e2e" / "kylinartifacts.lock"
            e2e_lock = json.loads(e2e_lock_path.read_text(encoding="utf-8"))
            e2e_lock["product"] = "other-product"
            e2e_lock_path.write_text(json.dumps(e2e_lock), encoding="utf-8")
            self.assertFalse(PULL.dependency_readiness(tree.repo)[0])

    def test_pull_tooling_clone_is_scoped(self):
        with tempfile.TemporaryDirectory() as tmp:
            with mock.patch("pathlib.Path.cwd", return_value=Path(tmp)), \
                    mock.patch.object(PULL.shutil, "which", return_value="/usr/bin/git"), \
                    mock.patch.object(PULL.subprocess, "run",
                                      return_value=mock.Mock(returncode=0,
                                                             stderr="")) as proc, \
                    mock.patch.dict(os.environ, {"KYLINARTIFACTS_DIR": "",
                                                 "KYLIN_OPC_DIR": ""}):
                PULL.resolve_kyart(None)
            self.assertTrue(proc.called)
            self.assertEqual(proc.call_args.kwargs["env"]["GIT_CONFIG_KEY_0"],
                             "credential.helper")

    def test_ready_resolve_never_invokes_installer_even_under_strict(self):
        with tempfile.TemporaryDirectory() as tmp:
            repo = Path(tmp)
            marker = repo / "vendor" / PRODUCT / "kylinaudio.json"
            marker.parent.mkdir(parents=True)
            marker.write_text("{}\n", encoding="utf-8")
            with mock.patch.object(RUN, "REPO_ROOT", repo), \
                    mock.patch.object(RUN, "dependency_action",
                                      return_value=("skip", "ready")), \
                    mock.patch.object(RUN, "verify_published_assets") as verify, \
                    mock.patch.object(RUN, "restore_published_bytes",
                                      side_effect=AssertionError("install ran")):
                buffer = io.StringIO()
                with redirect_stdout(buffer):
                    self.assertEqual(RUN.resolve_published_sdk(VERSION, strict=True), marker)
            self.assertIn("==> deps already satisfy test/e2e/kylinartifacts.lock; "
                          "skip kyart install", buffer.getvalue())
            verify.assert_called_once()

    def test_conflicting_flags_fail_before_contract_checks(self):
        with mock.patch.object(RUN, "lock", side_effect=AssertionError("read lock")), \
                mock.patch("sys.stderr", new_callable=io.StringIO) as stderr:
            self.assertEqual(RUN.main(["--force-install", "--skip-install"]), 2)
        self.assertIn("mutually exclusive", stderr.getvalue())


class ContractTests(unittest.TestCase):
    def test_ci_tooling_uses_git_env_wrapper(self):
        paths = [
            ".github/workflows/ci.yml",
            ".github/workflows/release.yml",
            ".github/workflows/cleanup.yml",
            ".woodpecker/ci-hub.yaml",
            ".woodpecker/ci-macos.yaml",
            ".woodpecker/release-hub.yaml",
            ".woodpecker/release-macos.yaml",
        ]
        for rel in paths:
            path = ROOT / rel
            with self.subTest(path=rel):
                text = path.read_text(encoding="utf-8")
                for line in text.splitlines():
                    if ("git clone" in line and "KYLINARTIFACTS" in line) or \
                            "git fetch --tags --force origin" in line:
                        self.assertIn("with_git_env.py", line)
        ci_text = (ROOT / ".github" / "workflows" / "ci.yml").read_text(encoding="utf-8")
        self.assertIn("kylinaudio-e2e/logs/kyart-install.log", ci_text)
        self.assertIn("TMPDIR: ${{ runner.temp }}", ci_text)
        self.assertIn("TEMP: ${{ runner.temp }}", ci_text)
        self.assertIn("TMP: ${{ runner.temp }}", ci_text)

    def test_operator_docs_state_contract(self):
        scripts = (ROOT / "scripts" / "README.md").read_text(encoding="utf-8")
        e2e = (ROOT / "test" / "e2e" / "README.md").read_text(encoding="utf-8")
        self.assertIn("deps already satisfy test/e2e/kylinartifacts.lock; "
                      "skip kyart install", scripts)
        self.assertIn("KYLIN_ALLOW_GUI_CRED=1", scripts)
        match = re.search(
            r"\[non-interactive dependency bootstrap best practice\]\(([^)]+)\)",
            scripts)
        self.assertIsNotNone(match)
        # Contract-level: CI clones only this repo, so do not require the
        # sibling Engineering checkout to exist on the runner.
        self.assertEqual(
            match.group(1),
            "../../../../KylinLab.OPC/KylinLab.OPC.Engineering/best_practice/"
            "non-interactive-dependency-bootstrap-keychain-popups.md")
        self.assertIn("lock-verified", e2e)
        self.assertIn("--force-install", e2e)

    def test_committed_lock_carries_readiness_proof(self):
        locked = json.loads((ROOT / "test" / "e2e" / "kylinartifacts.lock").read_text(
            encoding="utf-8"))
        self.assertIn("dependencies", locked)
        entry = locked["dependencies"][0]
        self.assertEqual(entry["store_entry"], "store/kylinaudio/v0.1.0")
        self.assertEqual(entry["link"], "vendor/kylinaudio")
        self.assertTrue(entry["platforms"])


if __name__ == "__main__":
    unittest.main()
