"""Tests for the P4 streaming API (Python wrapper).

Covers:
  * `AsrStream` — incremental recognizer: feed -> partial -> finalize
  * `VadStream` — online VAD: feed chunks -> speech start/end events

Both run against the deterministic Demo stream (no model path), so the tests
are hermetic and need no downloaded ggml model.
"""
import math
import os
import sys

import pytest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
from kylin_audio import (  # noqa: E402
    AsrResult,
    AsrStream,
    VadStream,
)


def sine_pcm(sr, seconds, freq, amp):
    n = int(sr * seconds)
    return [int(amp * math.sin(2 * math.pi * freq * i / sr) * 32767) for i in range(n)]


# ------------------------------ AsrStream -------------------------------

def test_asr_stream_demo_feed_partial_and_finalize():
    sr = 16000
    pcm = [0] * (sr // 2) + sine_pcm(sr, 1.0, 440.0, 0.5) + [0] * (sr // 2)
    stream = AsrStream()  # empty model_path -> deterministic Demo stream
    try:
        saw_partial = False
        for chunk in [pcm[i:i + 1024] for i in range(0, len(pcm), 1024)]:
            partial = stream.feed(chunk, sr)
            if partial:
                saw_partial = True
                assert partial.startswith("kylin-audio-demo-stream://tokens/")
        assert saw_partial, "expected at least one partial before finalize"

        result = stream.finalize()
        assert isinstance(result, AsrResult)
        assert result.fullText.startswith("kylin-audio-demo-stream://tokens/")
        assert result.durationMs > 0
        assert result.language
        assert result.segments, "finalize must return at least one segment"
        seg = result.segments[0]
        assert seg.text and seg.end_ms >= seg.start_ms
        assert 0.0 <= seg.confidence <= 1.0
    finally:
        del stream


def test_asr_stream_partial_force_refresh():
    sr = 16000
    pcm = sine_pcm(sr, 1.0, 440.0, 0.5)
    stream = AsrStream()
    try:
        stream.feed(pcm, sr)
        text = stream.partial()
        assert text.startswith("kylin-audio-demo-stream://tokens/")
    finally:
        del stream


def test_asr_stream_finalize_resets_for_reuse():
    sr = 16000
    stream = AsrStream()
    try:
        first = sine_pcm(sr, 0.8, 440.0, 0.5)
        stream.feed(first, sr)
        r1 = stream.finalize()
        assert r1.fullText

        second = sine_pcm(sr, 0.6, 440.0, 0.5)
        stream.feed(second, sr)
        r2 = stream.finalize()
        assert r2.fullText
        assert r2.durationMs == int(round(len(second) * 1000 / sr))
    finally:
        del stream


# ------------------------------ VadStream -------------------------------

def test_vad_stream_emits_speech_events():
    sr = 16000
    pcm = [0] * (sr // 2) + sine_pcm(sr, 1.0, 440.0, 0.5) + [0] * (sr // 2)
    vad = VadStream()
    try:
        events = []
        for chunk in [pcm[i:i + 1024] for i in range(0, len(pcm), 1024)]:
            events.extend(vad.feed(chunk, sr))
        closed = [(s, e) for s, e in events if e >= 0]
        assert closed, "expected a closed speech event, got %r" % (events,)
        start, end = closed[0]
        assert end > start
    finally:
        del vad


def test_vad_stream_open_event_uses_minus_one():
    sr = 16000
    pcm = sine_pcm(sr, 0.6, 440.0, 0.5)  # still speaking when feed ends
    vad = VadStream()
    try:
        events = vad.feed(pcm, sr)
        opens = [(s, e) for s, e in events if e == -1]
        assert opens, "expected an open (end=-1) event"
    finally:
        del vad
