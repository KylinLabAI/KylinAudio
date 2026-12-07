#!/usr/bin/env python3
"""sampleLinuxPythonTest — E2E sample for the Python wrapper.

Implements every case in sdk-wrapper-e2e-plan.md §5.2 against the C ABI through
`wrappers/python`, and emits the JSON-lines contract from `e2e/contract.json`.
"""
from __future__ import annotations

import ctypes
import hashlib
import io
import json
import math
import os
import struct
import sys
import wave
from pathlib import Path

SAMPLE_RATE = 16000
SILENCE = 8000
TONE = 12800
TOTAL = 28800
CASES = [
    "ABI-01", "ABI-02", "ABI-03", "ABI-04", "ABI-05",
    "FUNC-01", "FUNC-02", "FUNC-03", "FUNC-04", "FUNC-05", "FUNC-06",
    "FUNC-07", "FUNC-08", "FUNC-09", "FUNC-10", "FUNC-11",
    "ERR-01", "ERR-02", "ERR-03",
    "LIFE-01",
]
SYMBOLS = [
    "kylin_audio_capabilities", "kylin_audio_probe", "kylin_audio_create",
    "kylin_audio_destroy", "kylin_audio_process", "kylin_audio_process_text",
    "kylin_audio_result_free", "kylin_audio_stream_create", "kylin_audio_stream_destroy",
    "kylin_audio_stream_feed", "kylin_audio_stream_feed_text", "kylin_audio_stream_finalize",
    "kylin_audio_tts_create", "kylin_audio_tts_synthesize",
    "kylin_audio_vad_create", "kylin_audio_vad_destroy", "kylin_audio_vad_detect",
    "kylin_audio_vad_stream_create", "kylin_audio_vad_stream_destroy",
    "kylin_audio_vad_stream_feed",
    "kylin_audio_asr_create", "kylin_audio_asr_destroy", "kylin_audio_asr_recognize",
    "kylin_audio_asr_recognize_stream", "kylin_audio_asr_probe",
    "kylin_audio_asr_recognize_v2", "kylin_audio_asr_stream_create",
    "kylin_audio_asr_stream_destroy", "kylin_audio_asr_stream_feed",
    "kylin_audio_asr_stream_partial", "kylin_audio_asr_stream_finalize",
    "kylin_audio_last_error",
]


def repo_root() -> Path:
    for parent in Path(__file__).resolve().parents:
        if (parent / "wrappers" / "python" / "kylin_audio").is_dir():
            return parent
    raise RuntimeError("cannot locate the KylinAudio repo root")


sys.path.insert(0, str(repo_root() / "wrappers" / "python"))
_LOAD_ERROR = ""


class _UnavailableCore:
    """Surface the real load error from every case that touches the core."""

    def __getattr__(self, name):
        raise RuntimeError("core library not loaded: %s" % _LOAD_ERROR)


def _mark_unavailable(exc):
    global _LOAD_ERROR, kylin_audio, impl
    _LOAD_ERROR = "%s: %s" % (type(exc).__name__, exc)
    kylin_audio = None
    impl = _UnavailableCore()


try:
    import kylin_audio  # noqa: E402
    import kylin_audio.kylin_audio as impl  # noqa: E402
except Exception as exc:  # noqa: BLE001 - a load failure is the ABI-01 case failure
    _mark_unavailable(exc)

def _library_argument() -> str:
    if "--library" in sys.argv:
        index = sys.argv.index("--library")
        if index + 1 < len(sys.argv):
            return sys.argv[index + 1]
    return ""

if _library_argument():
    try:
        kylin_audio.configure(library_path=_library_argument())
    except Exception as exc:  # noqa: BLE001 - a bad explicit path is ABI-01 failure
        _mark_unavailable(exc)


def fixture_pcm() -> list:
    tone = [int(0.5 * math.sin(2.0 * math.pi * 440.0 * i / SAMPLE_RATE) * 32767)
            for i in range(TONE)]
    return [0] * SILENCE + tone + [0] * SILENCE


def pcm_bytes(pcm) -> bytes:
    return struct.pack("<%dh" % len(pcm), *pcm)


def emit(case: str, status: str, detail=None, reason=None) -> None:
    record = {"case": case, "status": status}
    if detail is not None:
        record["detail"] = detail
    if reason is not None:
        record["reason"] = reason
    print(json.dumps(record, sort_keys=True))


def segments_payload(result) -> list:
    return [{"text": seg.text, "start_ms": int(seg.start_ms),
             "end_ms": int(seg.end_ms), "confidence": round(float(seg.confidence), 6)}
            for seg in result.segments]


def case_abi_01(_pcm):
    name = os.path.basename(getattr(impl._LIB, "_name", "kylin_audio"))
    return {"library": name, "loaded": True}


def case_abi_02(_pcm):
    manifest = kylin_audio.capabilities()
    capabilities = manifest.get("capabilities", [])
    missing = [cap for cap in ("vad", "asr", "tts") if cap not in capabilities]
    if missing:
        raise AssertionError("capabilities manifest is missing %s" % missing)
    return {"capabilities": capabilities, "version": manifest.get("version", "")}


def case_abi_03(_pcm):
    tts = impl._LIB.kylin_audio_probe(b"tts")
    unknown = impl._LIB.kylin_audio_probe(b"bogus")
    if tts != 0 or unknown != -2:
        raise AssertionError("probe results changed: tts=%r unknown=%r" % (tts, unknown))
    return {"tts": tts, "unknown": unknown}


def case_abi_04(_pcm):
    missing = [name for name in SYMBOLS if getattr(impl._LIB, name, None) is None]
    if missing:
        raise AssertionError("unresolved symbols: %s" % missing)
    return {"resolved": len(SYMBOLS), "missing": []}


def case_abi_05(_pcm):
    handle = impl._LIB.kylin_audio_create(b"bogus", None)
    if handle:
        impl._LIB.kylin_audio_destroy(handle)
        raise AssertionError("unknown capability unexpectedly created a handle")
    first = impl.last_error()
    buf = ctypes.create_string_buffer(64)
    rc = impl._LIB.kylin_audio_last_error(buf, 64)
    second = buf.value.decode("utf-8", "replace")
    if not first or rc != 1 or second:
        raise AssertionError("last_error did not clear: first=%r rc=%d second=%r"
                             % (first, rc, second))
    return {"first": first, "second_rc": rc, "second": second}


def case_func_01(pcm):
    segments = kylin_audio.Vad().detect(pcm, SAMPLE_RATE)
    if not segments:
        raise AssertionError("VAD returned no segment")
    previous_end = 0
    for start, end in segments:
        if not (0 <= start < end <= TOTAL and start >= previous_end):
            raise AssertionError("bad/non-monotonic segment %r" % ((start, end),))
        previous_end = end
    return {"segments": [[int(s), int(e)] for s, e in segments], "count": len(segments)}


def case_func_02(pcm):
    stream = kylin_audio.VadStream()
    events = []
    events += stream.feed(pcm[:SILENCE], SAMPLE_RATE)
    events += stream.feed(pcm[SILENCE:SILENCE + TONE], SAMPLE_RATE)
    events += stream.feed(pcm[SILENCE + TONE:], SAMPLE_RATE)
    opened = ordered = closed = False
    previous_start = -1
    for start, end in events:
        if start < 0 or start < previous_start:
            raise AssertionError("non-monotonic VAD stream event %r" % ((start, end),))
        previous_start = start
        if end == -1:
            opened = True
        if end > 0:
            closed = True
            ordered = ordered or opened
    if not (opened and closed and ordered):
        raise AssertionError("expected an open segment followed by a closed one, got %r"
                             % (events,))
    return {"events": [[int(s), int(e)] for s, e in events],
            "open": opened, "closed": closed}


def case_func_03(pcm):
    text, confidence = kylin_audio.Asr().recognize(pcm, SAMPLE_RATE)
    if not text.startswith("kylin-audio-demo://"):
        raise AssertionError("unexpected demo transcript %r" % text)
    return {"text": text, "confidence": round(float(confidence), 6)}


def case_func_04(pcm):
    text, timestamps, confidence = kylin_audio.Asr().recognize_stream(
        pcm, SAMPLE_RATE)
    if not text or not timestamps:
        raise AssertionError("segmented recognize returned no text/timestamp")
    if not 0.0 <= float(confidence) <= 1.0:
        raise AssertionError("confidence outside [0,1]: %r" % confidence)
    return {"text": text, "timestampsMs": [int(value) for value in timestamps],
            "confidence": round(float(confidence), 6)}


def case_func_05(pcm):
    result = kylin_audio.Asr().recognize_v2(pcm, SAMPLE_RATE)
    segments = segments_payload(result)
    if not segments:
        raise AssertionError("recognize_v2 returned no segment")
    if not result.language or int(result.durationMs) < 0:
        raise AssertionError("recognize_v2 returned a bad language/duration")
    if any(len(seg["text"].encode("utf-8")) > 256 for seg in segments):
        raise AssertionError("segment text exceeds the 256-byte ABI cap")
    if any(seg["start_ms"] < 0 or seg["end_ms"] < 0 for seg in segments):
        raise AssertionError("recognize_v2 returned a negative timestamp")
    return {"fullText": result.fullText, "language": result.language,
            "durationMs": int(result.durationMs), "segments": segments,
            "count": len(segments)}


def case_func_06(pcm):
    stream = kylin_audio.AsrStream()
    stream.feed(pcm, SAMPLE_RATE)
    partial = stream.partial()
    first = stream.finalize()
    stream.feed(pcm, SAMPLE_RATE)
    second = stream.finalize()
    if not first.fullText or not second.fullText:
        raise AssertionError("stream finalize produced no text")
    if first.fullText != second.fullText:
        raise AssertionError("reused stream produced a different transcript")
    if not first.segments:
        raise AssertionError("finalize returned no segment")
    if partial and not (first.fullText.startswith(partial)
                        or partial.startswith(first.fullText)):
        raise AssertionError("partial is neither a prefix nor a refinement of final")
    return {"partial": partial, "final": first.fullText,
            "segments": len(first.segments), "reused": True}


def case_func_07(_pcm):
    local = kylin_audio.probe_backend(kylin_audio.BACKEND_LOCAL)
    unknown = impl._LIB.kylin_audio_asr_probe(99)
    if local not in (0, 1) or unknown != -2:
        raise AssertionError("unexpected backend probes: local=%r unknown=%r" % (local, unknown))
    return {"local": local, "unknown": unknown}


def case_func_08(_pcm):
    pcm = kylin_audio.TTS(engine="tone").synthesize("hello")
    if not pcm or pcm[:4] != b"RIFF":
        raise AssertionError("TTS did not return a WAV payload")
    with wave.open(io.BytesIO(pcm), "rb") as reader:
        rate = reader.getframerate()
        channels = reader.getnchannels()
    return {"bytes": len(pcm), "sha256": hashlib.sha256(pcm).hexdigest(),
            "head": pcm[:4].decode("ascii"), "sample_rate": rate,
            "channels": channels, "encoding": 1}


def case_func_09(pcm):
    raw = pcm_bytes(pcm)
    vad = kylin_audio.Audio("vad").process(raw, sample_rate=SAMPLE_RATE)
    if not vad.meta:
        raise AssertionError("unified VAD returned no meta_json")
    asr = kylin_audio.Audio("asr", {"language": "zh"}).process(raw, sample_rate=SAMPLE_RATE)
    if not asr.text:
        raise AssertionError("unified ASR returned no text")
    tts = kylin_audio.Audio("tts", {"engine": "tone"}).process_text("hello")
    if not tts.data or tts.data[:4] != b"RIFF":
        raise AssertionError("unified TTS returned no WAV")
    return {"vad": 0, "asr": 0, "tts": 0, "asr_text": asr.text}


def case_func_10(pcm):
    tts_stream = kylin_audio.AudioStream("tts", {"engine": "tone"})
    feed = tts_stream.feed_text("hello")
    final = tts_stream.finalize()
    if not feed.data or feed.data[:4] != b"RIFF":
        raise AssertionError("unified TTS stream returned no WAV")
    asr_stream = kylin_audio.AudioStream("asr", {"language": "zh"})
    asr_feed = asr_stream.feed(pcm_bytes(pcm), sample_rate=SAMPLE_RATE)
    asr_final = asr_stream.finalize()
    if not asr_feed.text or not asr_final.text:
        raise AssertionError("unified ASR stream lost its transcript")
    return {"tts_feed_bytes": len(feed.data), "tts_final_bytes": len(final.data),
            "asr_feed_text": asr_feed.text, "asr_final_text": asr_final.text}


def case_func_11(_pcm):
    wav = kylin_audio.TTS(engine="tone").synthesize("hello")
    with wave.open(__import__("io").BytesIO(wav), "rb") as reader:
        frames = reader.readframes(reader.getnframes())
        rate = reader.getframerate()
    samples = list(struct.unpack("<%dh" % (len(frames) // 2), frames))
    segments = kylin_audio.Vad().detect(samples, rate)
    if not segments:
        raise AssertionError("TTS output produced no VAD segment")
    return {"wav_parsed": True, "sample_rate": rate, "segments": len(segments)}


def case_err_01(_pcm):
    handle = impl._LIB.kylin_audio_create(b"bogus", None)
    if handle:
        impl._LIB.kylin_audio_destroy(handle)
        raise AssertionError("invalid capability created a handle")
    error = impl.last_error()
    if not error:
        raise AssertionError("expected a surfaced last_error")
    return {"handle": False, "error": error}


def case_err_02(pcm):
    handle = impl._LIB.kylin_audio_create(b"tts", b'{"engine":"tone"}')
    if not handle:
        raise AssertionError("cannot create TTS handle")
    result = impl._C_AudioResult()
    null_rc = impl._LIB.kylin_audio_process(handle, None, ctypes.byref(result))
    impl._LIB.kylin_audio_destroy(handle)

    asr = impl._LIB.kylin_audio_asr_create(None, b'{"language":"zh"}')
    if not asr:
        raise AssertionError("cannot create ASR handle")
    arr = (ctypes.c_int16 * len(pcm))(*pcm)
    language = ctypes.create_string_buffer(64)
    duration = ctypes.c_int64(0)
    proto = impl._C_KylinSegment * 4
    segments = proto()
    bad_capacity = impl._LIB.kylin_audio_asr_recognize_v2(
        asr, arr, len(pcm), SAMPLE_RATE, language, 64, ctypes.byref(duration),
        segments, -1)
    usable = impl._LIB.kylin_audio_asr_recognize_v2(
        asr, arr, len(pcm), SAMPLE_RATE, language, 64, ctypes.byref(duration),
        segments, 4)
    impl._LIB.kylin_audio_asr_destroy(asr)
    if null_rc != -2 or bad_capacity != -2 or usable < 0:
        raise AssertionError("unexpected invalid-arg codes: null=%d cap=%d usable=%d"
                             % (null_rc, bad_capacity, usable))
    return {"process_null": null_rc, "v2_bad_capacity": bad_capacity, "usable": True}


def case_err_03(_pcm):
    impl._LIB.kylin_audio_destroy(None)
    result = impl._C_AudioResult()
    impl._LIB.kylin_audio_result_free(ctypes.byref(result))
    return {"destroy_null": "ok", "result_free_zeroed": "ok"}


def case_life_01(pcm):
    raw = pcm_bytes(pcm)
    for _ in range(100):
        vad = kylin_audio.Audio("vad")
        vad.process(raw, sample_rate=SAMPLE_RATE)
        del vad
        asr = kylin_audio.Audio("asr", {"language": "zh"})
        asr.process(raw, sample_rate=SAMPLE_RATE)
        del asr
        tts = kylin_audio.Audio("tts", {"engine": "tone"})
        tts.process_text("hello")
        del tts
    if impl.last_error():
        raise AssertionError("last_error pending after clean lifecycle")
    return {"iterations": 100, "capabilities": ["vad", "asr", "tts"]}


CASES_IMPL = {
    "ABI-01": case_abi_01, "ABI-02": case_abi_02, "ABI-03": case_abi_03,
    "ABI-04": case_abi_04, "ABI-05": case_abi_05,
    "FUNC-01": case_func_01, "FUNC-02": case_func_02, "FUNC-03": case_func_03,
    "FUNC-04": case_func_04, "FUNC-05": case_func_05, "FUNC-06": case_func_06,
    "FUNC-07": case_func_07, "FUNC-08": case_func_08, "FUNC-09": case_func_09,
    "FUNC-10": case_func_10, "FUNC-11": case_func_11,
    "ERR-01": case_err_01, "ERR-02": case_err_02, "ERR-03": case_err_03,
    "LIFE-01": case_life_01,
}


def main() -> int:
    pcm = fixture_pcm()
    failed = 0
    for case in CASES:
        try:
            emit(case, "pass", CASES_IMPL[case](pcm))
        except Exception as exc:  # one broken case must not abort the sample
            failed += 1
            emit(case, "fail", {"error": "%s: %s" % (type(exc).__name__, exc)})
    print(json.dumps({"ok": failed == 0, "cases": len(CASES),
                      "failed": failed, "skipped": 0}, sort_keys=True))
    return 0 if failed == 0 else 1


if __name__ == "__main__":
    raise SystemExit(main())
