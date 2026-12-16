# Unit suite

Fast, fully isolated, hermetic temp-dir I/O only and no network. One behaviour per test
(`test-automation-guide.md` §3).

```bash
python -m pytest test/unit -q
```

`test_sdk_standards.py` guards the contracts the E2E layer depends on: the small
C01–C09 case set and its reviewed fixed golden literals, canonical/byte-identical
serialization, the strict external-consumer guard, fail-closed sha256, the additive
manifest reader, the C ABI major version / threading declaration, the single-asset
size limit and the `--e2e` option of the single build entry.

`test_non_interactive_git_env.py` guards the TODO-027 dependency gate: the
process-scoped empty Git credential helper (including preserved `GIT_CONFIG_*`
pairs and the `KYLIN_ALLOW_GUI_CRED=1` opt-out), lock-verified readiness and
force/skip decision rules, scoped KyArt/tooling call sites, and the CI wrapper
contract.
