# Unit suite

Fast, fully isolated, no real I/O and no network. One behaviour per test
(`test-automation-guide.md` §3).

```bash
python -m pytest test/unit -q
```

`test_sdk_standards.py` guards the contracts the E2E layer depends on: the small
C01–C09 case set and its reviewed fixed golden literals, canonical/byte-identical
serialization, the strict external-consumer guard, fail-closed sha256, the additive
manifest reader, the C ABI major version / threading declaration, the single-asset
size limit and the `--e2e` option of the single build entry.
