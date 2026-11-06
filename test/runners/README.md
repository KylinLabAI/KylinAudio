# test/runners/

Per-platform test runners, all delegating to the shared, SDK-level infra:

- `../run_test.py`  — single / regression / benchmark + accuracy threshold
  (`compare_text.py` scores transcripts; `test/fixtures/` holds the inputs).
- `python_runner.sh` — canonical Python runner (what CI calls).

Platform runners (KylinAudio `test/runners/*` analogue) can wrap the same harness for
their language: load the fixtures + reference `.txt`, drive the native lib (or
system backend), and run `compare_text.py` on the output. Android/HarmonyOS/Windows
runners will be added when their native wrappers (P3/P6 core/native) land — the
contract is identical, so the accuracy gates port as-is.