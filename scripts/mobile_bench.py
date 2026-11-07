#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
mobile_bench.py — mobile deployment benchmark runner (GC-P3).

Reference methodology for validating offline ASR latency/memory on mobile
hardware. On a desktop host this reuses the Python wrapper's ctypes binding
(same library path conventions as ``kylin_audio._find_library``: KYLINAUDIO_LIB ->
the assembled store slot ``<version>/lib/<slug>/`` -> KYLINAUDIO_DIR ->
vendor/kylinaudio -> build/<platform>/<config>/{bin,lib,stage/lib} -> system). On
Android/iOS a thin native
host must take the same measurements (see docs/mobile-deployment.md) — the
metric definitions below are the contract.

Measured per run set (N recognitions of one 16 kHz mono WAV):
  * cold load  — time to load the native lib (module import, includes
                 ctypes.CDLL) + time to create the engine (whisper.cpp
                 ggml model load on device; Demo backend is near-instant)
  * wall time  — per-``kylin_audio_asr_recognize`` call, mean / min / max
  * RTF        — audio_secs / wall_secs (mean). > 1.0 means faster than
                 real time. Reciprocal of the classic (proc/audio) RTF.
  * peak RSS   — host process high-water memory:
                   - Python host: resource.getrusage(RUSAGE_SELF).ru_maxrss
                     (macOS: bytes, Linux: KiB — normalized to MB below)
                   - Android (thin Java/Kotlin host): Debug.getMemoryInfo()
                     or VmHWM in /proc/self/status
                   - iOS (thin Swift/C host): no Python on device — read
                     task_vm_info.phys_footprint via mach task_info
                     (Darwin equivalent of peak RSS; includes compressed
                     and IOKit-backed memory).

Usage:
  python3 scripts/mobile_bench.py --wav test/fixtures/zh_short.wav \\
      --model models/whisper/ggml-tiny.bin --runs 10 --json /tmp/mobile_bench.json

``--model`` omitted -> deterministic Demo backend (hermetic smoke, NOT a
perf baseline). Fetch real ggml weights via ``scripts/fetch_model.sh``.
"""
from __future__ import annotations

import argparse
import importlib
import json
import os
import resource
import statistics
import sys
import time

REPO_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))

# Default fixture: hermetic, committed to git (test/fixtures/zh_short.wav).
DEFAULT_WAV = os.path.join(REPO_ROOT, "test", "fixtures", "zh_short.wav")


def _peak_rss_mb():
    """Peak resident set size in MB for the current process (see module doc)."""
    raw = resource.getrusage(resource.RUSAGE_SELF).ru_maxrss
    if sys.platform == "darwin":
        return raw / (1024.0 * 1024.0)  # macOS reports bytes
    return raw / 1024.0                 # Linux reports KiB


def run(args):
    """Execute the benchmark; returns the summary dict (also printed)."""
    # --- cold load stage 1: native library via the Python wrapper ---------
    # The wrapper resolves the dylib at import time (ctypes.CDLL in
    # kylin_audio._find_library), so import cost == dylib cold load.
    wrapper_dir = os.path.join(REPO_ROOT, "wrappers", "python")
    sys.path.insert(0, wrapper_dir)
    t0 = time.perf_counter()
    kylin_audio = importlib.import_module("kylin_audio")
    lib_load_s = time.perf_counter() - t0

    # --- cold load stage 2: engine / model load ---------------------------
    sr, pcm = kylin_audio.read_wav_pcm(args.wav)
    if not pcm:
        raise SystemExit("error: %s contains no audio samples" % args.wav)
    cfg = '{"language": "%s"}' % args.language if args.language != "auto" else None
    t0 = time.perf_counter()
    asr = kylin_audio.Asr(model_path=args.model, config_json=cfg)
    model_load_s = time.perf_counter() - t0

    # --- warmup (excluded from stats; absorbs first-touch / loader noise) --
    for _ in range(max(0, args.warmup)):
        asr.recognize(pcm, sr)

    # --- timed recognitions ------------------------------------------------
    walls = []
    text = ""
    for _ in range(args.runs):
        t0 = time.perf_counter()
        text, _conf = asr.recognize(pcm, sr)
        walls.append(time.perf_counter() - t0)

    audio_secs = len(pcm) / float(sr)
    mean_wall = statistics.mean(walls)
    summary = {
        "schema": "kylin.mobile_bench/1",
        "wav": args.wav,
        "model": args.model or "demo",
        "language": args.language,
        "sample_rate": sr,
        "audio_secs": round(audio_secs, 6),
        "runs": args.runs,
        "cold_load_s": {
            "lib_load": round(lib_load_s, 6),
            "model_load": round(model_load_s, 6),
            "total": round(lib_load_s + model_load_s, 6),
        },
        "wall_s": {
            "mean": round(mean_wall, 6),
            "min": round(min(walls), 6),
            "max": round(max(walls), 6),
            "values": [round(w, 6) for w in walls],
        },
        # Task-specified RTF: audio_secs / wall_secs (>1 = faster than real time).
        "rtf": round(audio_secs / mean_wall, 6) if mean_wall > 0 else None,
        "peak_rss_mb": round(_peak_rss_mb(), 3),
        "transcript_head": text[:80],
    }
    return summary


def main():
    p = argparse.ArgumentParser(
        prog="mobile_bench.py",
        description="Offline ASR benchmark for mobile deployment validation (GC-P3).",
    )
    p.add_argument("--wav", default=DEFAULT_WAV,
                   help="16 kHz mono PCM WAV input (default: test/fixtures/zh_short.wav)")
    p.add_argument("--model", default=None,
                   help="whisper.cpp ggml model path (omit for hermetic Demo backend)")
    p.add_argument("--language", default="zh",
                   help="language hint for the core config (default: zh; 'auto' omits it)")
    p.add_argument("--runs", type=int, default=10,
                   help="number of timed kylin_audio_asr_recognize calls (default: 10)")
    p.add_argument("--warmup", type=int, default=1,
                   help="untimed warmup recognitions before the measured runs (default: 1)")
    p.add_argument("--json", dest="json_out", default=None,
                   help="write the summary dict as JSON to this path")
    args = p.parse_args()
    if args.runs < 1:
        p.error("--runs must be >= 1")

    summary = run(args)

    print(json.dumps(summary, ensure_ascii=False, indent=2))
    if args.json_out:
        out_path = os.path.abspath(args.json_out)
        with open(out_path, "w", encoding="utf-8") as f:
            json.dump(summary, f, ensure_ascii=False, indent=2)
        print("summary written to %s" % out_path)


if __name__ == "__main__":
    main()
