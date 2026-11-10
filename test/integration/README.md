# Integration suite

Component/contract interactions with real files on disk, no network and no
published-artifact download (`test-automation-guide.md` §3).

```bash
python -m pytest test/integration -q
```

`test_consumer_contract.py` verifies that the `test/e2e/` subtree is a **strict
external consumer**: declaration + committed lock agree on the pin, every consumer
input is free of producer-internal references, and the in-package product manifest
produced by `scripts/build.py` survives a producer→consumer round-trip with its
unknown fields intact while a wrong digest fails closed.
