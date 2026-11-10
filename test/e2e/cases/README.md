# Shared basic case set — `v1`

One small deterministic set, defined once and run by **every** consumer cell
(`sdk-e2e-sample-app-matrix.md` §6). Detailed edge cases, error matrices and
accuracy scoring belong in the unit / integration suites, never here.

| ID | Public API | What the golden pins |
|---|---|---|
| C01 | create → version → last error | the pinned version is the one actually loaded; no pending error |
| C02 | capability advertisement | the primary happy-path output |
| C03 | UTF-8 string with an **explicit byte length** | non-ASCII round-trip, no NUL-termination assumption |
| C04 | POD byte buffer with explicit length | zero and the 57600-byte fixture boundary |
| C05 | invalid argument | the documented error code, with the handle still usable |
| C06 | create → use → destroy loop | lifecycle bridging over 100 iterations |
| C07 | two handles on concurrent callers | the threading convention declared with the ABI |
| C08 | missing native library (`--negative-missing-lib`) | a **hard load error**, never a pure-language fallback |
| C09 | loaded version under each pin | no stale machine-level store / version drift |

Rules:

- Goldens are fixed literals. They were generated once from the deterministic core
  and the committed fixture, then recorded here for human review; they are **never**
  regenerated to make a failing run pass.
- C08 runs in its own negative mode; a hard load error is recorded as `ok: true`,
  while a silent success or a fallback is a functional failure.
- The case set is tied to the C ABI major version (`abi_major`). Adding a case is
  additive and requires all eleven cells to pass in the same PR. Deleting or
  changing a C ABI signature forces a major bump, a new case-set version and
  reviewed goldens.
- Expected values are never computed by reimplementing core logic in the app.
- C09 currently lists the single published official version; a second published
  version extends the pins list in the same PR that ships it.

The compared payload contains only `results` — no timestamps, absolute paths, host
names or environment metadata. Environment facts live in the separate report.
