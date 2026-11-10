# Shared test tools

`sdk_contract.py` is the single implementation of the contracts shared by the unit,
integration and E2E suites (and of the asset-size guard used by
`scripts/build.py`). Keeping them here avoids a second drifting copy in each suite
(`test-automation-guide.md` §2).

| Helper | Contract |
|---|---|
| `canonical_bytes` / `results_payload` / `write_results` | canonical `results.json`; only `results` is compared |
| `write_environment` | separate environment report, `native_loaded` asserted from the runtime |
| `compare_results` | byte-identical comparison — no time/score tolerance |
| `assert_external_consumer` | no producer source/build tree, internal header or private library override |
| `verify_sha256` | fail-closed verification of a locked published asset |
| `read_additive_manifest` | additive-only public API: unknown fields survive a producer→consumer round-trip |
| `MAX_ASSET_BYTES` / `assert_asset_size` | 2 GB single-asset limit (`kylin-sdk-architecture.md` §7.1) |

No test-only dependency leaks into a published artifact: this directory is never
staged into `build/dist/`.
