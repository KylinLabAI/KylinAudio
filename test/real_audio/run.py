#!/usr/bin/env python3
"""Real-audio functional suite for the KylinAudio C ABI.

`test/e2e` checks the published v0.1.0 bytes and contract cases; `test/conformance`
checks cross-language shape equivalence. This suite is the third layer: it runs
REAL recorded audio through the built library and checks capability behaviour
against the corpus' measured expectations (format facts, durations, levels,
endpoints) instead of hand-built synthetic fixtures.

Corpus
------
The corpus is NOT committed (100 files, ~25 MB, mixed third-party licences).
Point ``KYLINAUDIO_AUDIO_DATA`` at the directory that holds ``manifest.json``;
see ``README.md`` for provisioning and the attribution matrix.

Skip semantics
--------------
Missing prerequisites do not block merging, but they are never shown as passes:

* exit 0 — no assertion failed (cases may have been skipped);
* exit 1 — at least one assertion failed (a real defect or a stale expectation);
* exit 2 — invalid invocation only (unknown capability, empty selection).

When ``KYLINAUDIO_AUDIO_DATA`` is unset, the corpus/manifest is missing, a
corpus file fails its manifest sha256, the built library is absent, or it does
not advertise a selected capability, the affected cases are reported as SKIP
with a per-case reason and counted separately. The summary always prints
``passed / skipped / failed`` as three distinct numbers, and a run with skips
says so explicitly. Skipped cases are not passes.

CI hosts must set ``KYLINAUDIO_AUDIO_DATA`` and ``KYLINAUDIO_LIB``; locally, an
unprovisioned checkout is expected to show skips.

Usage
-----
    python test/real_audio/run.py [--capability probe] [--verbose]
    python scripts/build.py test --real-audio
"""

from __future__ import annotations

import argparse
import csv
import ctypes
import hashlib
import io
import json
import math
import os
import platform
import string
import struct
import sys
import wave
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[2]

CORPUS_ENV = "KYLINAUDIO_AUDIO_DATA"
LIB_ENV = "KYLINAUDIO_LIB"

ENCODING_PCM_S16LE = 0
ENCODING_WAV = 1
ENCODING_UTF8 = 2

# Capability groups this suite covers.
CAPABILITIES = ("probe", "resample", "convert", "level", "trim", "denoise",
                "vad", "tts", "asr")

# Corpus manifest vocabulary (see README.md). A misspelled value skips the
# affected group with an explicit reason, never a silently reclassified case.
CORPUS_CAPABILITIES = {
    "asr", "tts", "vad", "denoise", "resample", "convert", "probe", "level", "trim",
}
CORPUS_FORMATS = {"WAV", "FLAC", "OGG", "MP3", "AIFF"}
CORPUS_SUBTYPES = {"PCM_16", "PCM_24", "PCM_U8", "MPEG_LAYER_III", "VORBIS"}

EXIT_OK = 0
EXIT_FAILED = 1
EXIT_USAGE = 2


class EnvironmentFailure(Exception):
    """A prerequisite is missing; affected cases are skipped, never passed."""


class CallError(Exception):
    """A capability handle could not be created."""


# ---------------------------------------------------------------- C ABI types


class KylinAudioBuffer(ctypes.Structure):
    _fields_ = [
        ("data", ctypes.POINTER(ctypes.c_uint8)),
        ("bytes", ctypes.c_size_t),
        ("sample_rate", ctypes.c_uint32),
        ("channels", ctypes.c_uint16),
        ("encoding", ctypes.c_uint32),
    ]


class KylinAudioResult(ctypes.Structure):
    _fields_ = [
        ("data", ctypes.POINTER(ctypes.c_uint8)),
        ("bytes", ctypes.c_size_t),
        ("text", ctypes.c_char_p),
        ("meta_json", ctypes.c_char_p),
        ("sample_rate", ctypes.c_uint32),
        ("channels", ctypes.c_uint16),
        ("encoding", ctypes.c_uint32),
    ]


def _lib_name() -> str:
    if sys.platform == "darwin":
        return "libkylin_audio.dylib"
    if sys.platform.startswith("win"):
        return "kylin_audio.dll"
    return "libkylin_audio.so"


def _platform_slug() -> str:
    machine = platform.machine().lower()
    arch = "arm64" if machine in ("arm64", "aarch64") else "x64"
    system = {"darwin": "darwin", "linux": "linux"}.get(platform.system().lower(), "windows")
    return "%s-%s" % (system, arch)


def resolve_library() -> Path:
    """Resolve the built cdylib: explicit `KYLINAUDIO_LIB`, else `build/<p>/<c>/`."""
    explicit = os.environ.get(LIB_ENV, "").strip()
    if explicit:
        path = Path(explicit)
        if not path.is_file():
            raise EnvironmentFailure("%s=%s is not a file" % (LIB_ENV, explicit))
        return path
    slug = _platform_slug()
    for sub in ("lib", "bin", "stage/lib"):
        candidate = REPO_ROOT / "build" / slug / "release" / sub / _lib_name()
        if candidate.is_file():
            return candidate
    raise EnvironmentFailure(
        "no built library found under build/%s/release/; build it "
        "(`python scripts/build.py build ...`) or set %s" % (slug, LIB_ENV)
    )


class Library:
    """Thin ctypes binding for the unified capability API."""

    def __init__(self, path: Path):
        try:
            self._lib = ctypes.CDLL(str(path))
        except OSError as exc:
            raise EnvironmentFailure("cannot load %s: %s" % (path, exc))
        self.path = path
        lib = self._lib
        try:
            lib.kylin_audio_capabilities.restype = ctypes.c_char_p
            lib.kylin_audio_capabilities.argtypes = []
            lib.kylin_audio_probe.restype = ctypes.c_int
            lib.kylin_audio_probe.argtypes = [ctypes.c_char_p]
            lib.kylin_audio_create.restype = ctypes.c_void_p
            lib.kylin_audio_create.argtypes = [ctypes.c_char_p, ctypes.c_char_p]
            lib.kylin_audio_destroy.restype = None
            lib.kylin_audio_destroy.argtypes = [ctypes.c_void_p]
            lib.kylin_audio_process.restype = ctypes.c_int
            lib.kylin_audio_process.argtypes = [
                ctypes.c_void_p,
                ctypes.POINTER(KylinAudioBuffer),
                ctypes.POINTER(KylinAudioResult),
            ]
            lib.kylin_audio_process_text.restype = ctypes.c_int
            lib.kylin_audio_process_text.argtypes = [
                ctypes.c_void_p,
                ctypes.c_char_p,
                ctypes.POINTER(KylinAudioResult),
            ]
            lib.kylin_audio_result_free.restype = None
            lib.kylin_audio_result_free.argtypes = [ctypes.POINTER(KylinAudioResult)]
            lib.kylin_audio_last_error.restype = None
            lib.kylin_audio_last_error.argtypes = [ctypes.c_char_p, ctypes.c_int]
        except AttributeError as exc:
            raise EnvironmentFailure(
                "%s does not export the unified capability API (%s)" % (path, exc)
            )

    def last_error(self) -> str:
        buf = ctypes.create_string_buffer(2048)
        self._lib.kylin_audio_last_error(buf, len(buf))
        return buf.value.decode("utf-8", "replace")

    def capabilities(self) -> dict:
        raw = self._lib.kylin_audio_capabilities()
        if not raw:
            raise EnvironmentFailure("kylin_audio_capabilities() returned NULL")
        try:
            manifest = json.loads(raw.decode("utf-8"))
        except ValueError as exc:
            raise EnvironmentFailure(
                "kylin_audio_capabilities() returned invalid JSON: %s" % exc
            )
        if not isinstance(manifest, dict):
            raise EnvironmentFailure(
                "kylin_audio_capabilities() returned %s, expected a JSON object"
                % type(manifest).__name__
            )
        return manifest

    def available(self, capability: str) -> bool:
        return self._lib.kylin_audio_probe(capability.encode("utf-8")) == 0

    def create(self, capability: str, config: str):
        handle = self._lib.kylin_audio_create(
            capability.encode("utf-8"), config.encode("utf-8")
        )
        if not handle:
            raise CallError(
                "kylin_audio_create(%r, %r) failed: %s"
                % (capability, config, self.last_error())
            )
        return handle

    def destroy(self, handle) -> None:
        self._lib.kylin_audio_destroy(handle)

    def _snapshot(self, out: KylinAudioResult) -> dict:
        meta_raw = out.meta_json.decode("utf-8", "replace") if out.meta_json else None
        try:
            meta = json.loads(meta_raw) if meta_raw else None
        except ValueError:
            meta = None
        return {
            "data": ctypes.string_at(out.data, out.bytes) if out.data else b"",
            "text": out.text.decode("utf-8", "replace") if out.text else None,
            "meta": meta,
            "meta_raw": meta_raw,
            "sample_rate": int(out.sample_rate),
            "channels": int(out.channels),
            "encoding": int(out.encoding),
        }

    def process(self, capability, config, payload, sample_rate=0, encoding=ENCODING_WAV):
        try:
            handle = self.create(capability, config)
        except CallError as exc:
            return {"rc": -1, "error": str(exc), "data": b"", "text": None,
                    "meta": None, "meta_raw": None, "sample_rate": 0,
                    "channels": 0, "encoding": 0}
        try:
            if payload:
                # Keep the backing array alive for the duration of the call.
                array = (ctypes.c_uint8 * len(payload)).from_buffer_copy(payload)
                data = ctypes.cast(array, ctypes.POINTER(ctypes.c_uint8))
            else:
                data = ctypes.POINTER(ctypes.c_uint8)()
            buf = KylinAudioBuffer(data, len(payload), sample_rate, 1, encoding)
            out = KylinAudioResult()
            rc = self._lib.kylin_audio_process(
                handle, ctypes.byref(buf), ctypes.byref(out)
            )
            result = {"rc": int(rc), "error": "" if rc == 0 else self.last_error()}
            result.update(self._snapshot(out))
            self._lib.kylin_audio_result_free(ctypes.byref(out))
            return result
        finally:
            self.destroy(handle)

    def process_text(self, capability, config, text):
        try:
            handle = self.create(capability, config)
        except CallError as exc:
            return {"rc": -1, "error": str(exc), "data": b"", "text": None,
                    "meta": None, "meta_raw": None, "sample_rate": 0,
                    "channels": 0, "encoding": 0}
        try:
            out = KylinAudioResult()
            rc = self._lib.kylin_audio_process_text(
                handle, text.encode("utf-8"), ctypes.byref(out)
            )
            result = {"rc": int(rc), "error": "" if rc == 0 else self.last_error()}
            result.update(self._snapshot(out))
            self._lib.kylin_audio_result_free(ctypes.byref(out))
            return result
        finally:
            self.destroy(handle)


# -------------------------------------------------------------------- corpus


class Corpus:
    """Read-only access to the provisioned corpus with integrity checks."""

    def __init__(self, root: Path):
        self.root = root
        if not root.is_dir():
            raise EnvironmentFailure("%s does not point at a directory: %s" % (CORPUS_ENV, root))
        manifest_path = root / "manifest.json"
        if not manifest_path.is_file():
            raise EnvironmentFailure("corpus manifest missing: %s" % manifest_path)
        try:
            self.manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
        except OSError as exc:
            raise EnvironmentFailure("cannot read corpus manifest %s: %s" % (manifest_path, exc))
        except ValueError as exc:
            raise EnvironmentFailure("corpus manifest is not valid JSON: %s" % exc)
        files = self.manifest.get("files")
        if not isinstance(files, list) or not files:
            raise EnvironmentFailure("corpus manifest has no 'files' entries: %s" % manifest_path)
        self._by_capability = {}
        for entry in files:
            self._validate(entry)
            self._by_capability.setdefault(entry["capability"], []).append(entry)

    @staticmethod
    def _validate(entry):
        for key in ("path", "capability", "format", "subtype", "sha256"):
            if not entry.get(key):
                raise EnvironmentFailure(
                    "manifest entry is missing required key %r: %r" % (key, entry)
                )
        if entry["capability"] not in CORPUS_CAPABILITIES:
            raise EnvironmentFailure(
                "manifest entry has an unknown capability %r (expected one of %s): %s"
                % (entry["capability"], ", ".join(sorted(CORPUS_CAPABILITIES)), entry["path"])
            )
        if entry["format"] not in CORPUS_FORMATS:
            raise EnvironmentFailure(
                "manifest entry has an unknown format %r (expected one of %s): %s"
                % (entry["format"], ", ".join(sorted(CORPUS_FORMATS)), entry["path"])
            )
        if entry["subtype"] not in CORPUS_SUBTYPES:
            raise EnvironmentFailure(
                "manifest entry has an unknown subtype %r (expected one of %s): %s"
                % (entry["subtype"], ", ".join(sorted(CORPUS_SUBTYPES)), entry["path"])
            )
        digest = entry["sha256"]
        if (not isinstance(digest, str) or len(digest) != 64
                or any(char not in "0123456789abcdefABCDEF" for char in digest)):
            raise EnvironmentFailure(
                "manifest entry has a malformed sha256 (64 hex chars): %s" % entry["path"]
            )

    def entries(self, capability: str):
        return list(self._by_capability.get(capability, []))

    def rows(self, capability: str, filename: str) -> dict:
        """Load a per-group expectation CSV keyed by file name."""
        path = self.root / capability / filename
        if not path.is_file():
            raise EnvironmentFailure("corpus expectation file missing: %s" % path)
        try:
            with path.open(newline="", encoding="utf-8") as handle:
                return {row["file"]: row for row in csv.DictReader(handle)}
        except (OSError, KeyError, ValueError, csv.Error) as exc:
            raise EnvironmentFailure(
                "cannot read corpus expectation file %s: %s" % (path, exc)
            )

    def read(self, entry: dict) -> bytes:
        rel = entry.get("path")
        if not rel:
            raise EnvironmentFailure("manifest entry without a path: %r" % entry)
        root = self.root.resolve()
        path = (root / rel).resolve()
        try:
            path.relative_to(root)
        except ValueError:
            raise EnvironmentFailure(
                "manifest path escapes the corpus root: %r (root %s)" % (rel, root)
            )
        if not path.is_file():
            raise EnvironmentFailure(
                "corpus file missing: %s (set %s at the corpus root)" % (path, CORPUS_ENV)
            )
        try:
            data = path.read_bytes()
        except OSError as exc:
            raise EnvironmentFailure("cannot read corpus file %s: %s" % (path, exc))
        expected = (entry.get("sha256") or "").lower()
        if expected:
            actual = hashlib.sha256(data).hexdigest()
            if actual != expected:
                raise EnvironmentFailure(
                    "corpus file failed its manifest sha256: %s (%s != %s)"
                    % (rel, actual, expected)
                )
        return data

    def sources(self) -> dict:
        sources = self.manifest.get("sources")
        return sources if isinstance(sources, dict) else {}


def wav_facts(payload: bytes) -> dict:
    with wave.open(io.BytesIO(payload), "rb") as handle:
        return {
            "frames": handle.getnframes(),
            "rate": handle.getframerate(),
            "channels": handle.getnchannels(),
            "width": handle.getsampwidth(),
        }


def mono_pcm_bytes(payload: bytes) -> bytes:
    """Decode a 16-bit WAV to the mono PCM bytes the product produces."""
    with wave.open(io.BytesIO(payload), "rb") as handle:
        channels = handle.getnchannels()
        width = handle.getsampwidth()
        raw = handle.readframes(handle.getnframes())
    if width != 2:
        raise wave.Error("sample width %d is not 16-bit" % width)
    if channels == 1:
        return raw
    values = struct.unpack("<%dh" % (len(raw) // 2), raw)
    mono = [int((values[i] + values[i + 1]) / 2)
            for i in range(0, len(values), 2)]
    return struct.pack("<%dh" % len(mono), *mono)


# --------------------------------------------------------------------- cases


class Case:
    def __init__(self, capability: str, name: str, skipped=None, detail=None):
        self.capability = capability
        self.name = name
        self.skipped_reason = skipped
        self.detail = detail
        self.failures = []

    def check(self, condition, message):
        if not condition:
            self.failures.append(message)
        return bool(condition)

    @property
    def state(self) -> str:
        if self.failures:
            return "failed"
        if self.skipped_reason:
            return "skipped"
        return "passed"


def probe_cases(corpus: Corpus, lib: Library):
    """`probe` reports exact decoded facts for PCM16 WAV and rejects the rest."""
    for entry in corpus.entries("probe"):
        try:
            payload = corpus.read(entry)
        except EnvironmentFailure as exc:
            yield Case("probe", entry["path"], skipped=str(exc))
            continue
        case = Case("probe", entry["path"])
        supported = entry.get("format") == "WAV" and entry.get("subtype") == "PCM_16"
        outcome = lib.process("probe", "{}", payload, encoding=ENCODING_WAV)
        if supported:
            try:
                facts = wav_facts(payload)
            except wave.Error as exc:
                yield Case("probe", entry["path"],
                           skipped="corpus file is not a readable PCM WAV: %s" % exc)
                continue
            if case.check(outcome["rc"] == 0,
                          "expected rc=0, got rc=%d (%s)"
                          % (outcome["rc"], outcome["error"])):
                meta = outcome["meta"]
                if not case.check(meta is not None, "meta_json is not valid JSON: %r"
                                  % outcome["meta_raw"]):
                    yield case
                    continue
                case.check(meta.get("decodable") is True,
                           "decodable=%r, expected true" % meta.get("decodable"))
                case.check(meta.get("sample_rate") == facts["rate"],
                           "sample_rate=%r, expected %d" % (meta.get("sample_rate"), facts["rate"]))
                case.check(meta.get("channels") == 1,
                           "channels=%r, expected 1 (decoded mono)" % meta.get("channels"))
                case.check(meta.get("frames") == facts["frames"],
                           "frames=%r, expected %d" % (meta.get("frames"), facts["frames"]))
                case.check(meta.get("duration_ms") == facts["frames"] * 1000 // facts["rate"],
                           "duration_ms=%r, expected %d"
                           % (meta.get("duration_ms"), facts["frames"] * 1000 // facts["rate"]))
                case.check(meta.get("bytes") == len(payload),
                           "bytes=%r, expected %d" % (meta.get("bytes"), len(payload)))
                case.check(meta.get("encoding") == "wav",
                           "encoding=%r, expected 'wav'" % meta.get("encoding"))
                case.check(outcome["data"] == b"", "probe must not emit audio")
                case.check(outcome["sample_rate"] == facts["rate"],
                           "result sample_rate=%d, expected %d"
                           % (outcome["sample_rate"], facts["rate"]))
                case.check(outcome["channels"] == 1,
                           "result channels=%d, expected 1" % outcome["channels"])
        else:
            case.check(outcome["rc"] == -1,
                       "expected rc=-1 (processing failure), got rc=%d (%s)"
                       % (outcome["rc"], outcome["error"]))
            if entry.get("format") == "WAV":
                expected_error = "only 16-bit PCM WAV supported"
            else:
                expected_error = "not a WAV file"
            case.check(expected_error in outcome["error"],
                       "error %r does not mention %r"
                       % (outcome["error"], expected_error))
        yield case


def expected_resampled_frames(frames: int, source_rate: int, target_rate: int) -> int:
    """Mirror the product's length rule: round(frames * target / source)."""
    if not frames or source_rate == target_rate:
        return frames
    return int(math.floor(frames * float(target_rate) / source_rate + 0.5))


def resample_cases(corpus: Corpus, lib: Library):
    """Every resample file is PCM16 WAV at its recorded rate; retarget to 16 kHz."""
    for entry in corpus.entries("resample"):
        try:
            payload = corpus.read(entry)
        except EnvironmentFailure as exc:
            yield Case("resample", entry["path"], skipped=str(exc))
            continue
        if entry.get("format") != "WAV" or entry.get("subtype") != "PCM_16":
            yield Case("resample", entry["path"],
                       skipped="corpus entry is not 16-bit PCM WAV (%s/%s)"
                       % (entry.get("format"), entry.get("subtype")))
            continue
        case = Case("resample", entry["path"])
        try:
            source = wav_facts(payload)
        except wave.Error as exc:
            yield Case("resample", entry["path"],
                       skipped="corpus file is not a readable PCM WAV: %s" % exc)
            continue
        target = 16000
        outcome = lib.process("resample", json.dumps({"target_sample_rate": target}),
                              payload, encoding=ENCODING_WAV)
        if not case.check(outcome["rc"] == 0, "expected rc=0, got rc=%d (%s)"
                          % (outcome["rc"], outcome["error"])):
            yield case
            continue
        meta = outcome["meta"]
        if not case.check(meta is not None,
                          "meta_json is not valid JSON: %r" % outcome["meta_raw"]):
            yield case
            continue
        expected_frames = expected_resampled_frames(
            source["frames"], source["rate"], target)
        case.check(outcome["encoding"] == ENCODING_WAV,
                   "result encoding=%d, expected %d (WAV)"
                   % (outcome["encoding"], ENCODING_WAV))
        case.check(outcome["sample_rate"] == target,
                   "result sample_rate=%d, expected %d"
                   % (outcome["sample_rate"], target))
        case.check(outcome["channels"] == 1,
                   "result channels=%d, expected 1" % outcome["channels"])
        try:
            rendered = wav_facts(outcome["data"])
        except wave.Error as exc:
            case.check(False, "output bytes are not a readable WAV: %s" % exc)
            yield case
            continue
        case.check(rendered["rate"] == target,
                   "output WAV rate=%d, expected %d" % (rendered["rate"], target))
        case.check(rendered["channels"] == 1,
                   "output WAV channels=%d, expected 1" % rendered["channels"])
        case.check(rendered["width"] == 2,
                   "output WAV sample width=%d bytes, expected 2"
                   % rendered["width"])
        case.check(rendered["frames"] == expected_frames,
                   "output frames=%d, expected %d (%d Hz -> %d Hz)"
                   % (rendered["frames"], expected_frames, source["rate"], target))
        case.check(meta.get("input_sample_rate") == source["rate"],
                   "input_sample_rate=%r, expected %d"
                   % (meta.get("input_sample_rate"), source["rate"]))
        case.check(meta.get("output_sample_rate") == target,
                   "output_sample_rate=%r, expected %d"
                   % (meta.get("output_sample_rate"), target))
        case.check(meta.get("input_samples") == source["frames"],
                   "input_samples=%r, expected %d"
                   % (meta.get("input_samples"), source["frames"]))
        case.check(meta.get("output_samples") == expected_frames,
                   "output_samples=%r, expected %d"
                   % (meta.get("output_samples"), expected_frames))
        case.check(meta.get("duration_ms") == expected_frames * 1000 // target,
                   "duration_ms=%r, expected %d"
                   % (meta.get("duration_ms"), expected_frames * 1000 // target))
        yield case


def convert_cases(corpus: Corpus, lib: Library):
    """PCM16 WAV is re-containerized; every other format must be rejected."""
    supported_targets = ("pcm_s16le", "wav")
    supported_index = 0
    for entry in corpus.entries("convert"):
        try:
            payload = corpus.read(entry)
        except EnvironmentFailure as exc:
            yield Case("convert", entry["path"], skipped=str(exc))
            continue
        supported = entry.get("format") == "WAV" and entry.get("subtype") == "PCM_16"
        target = supported_targets[supported_index % len(supported_targets)]
        if supported:
            supported_index += 1
        case = Case("convert", entry["path"])
        outcome = lib.process("convert", json.dumps({"target_encoding": target}),
                              payload, encoding=ENCODING_WAV)
        if supported:
            try:
                source = wav_facts(payload)
                expected_pcm = mono_pcm_bytes(payload)
            except wave.Error as exc:
                yield Case("convert", entry["path"],
                           skipped="corpus file is not a readable PCM WAV: %s" % exc)
                continue
            if not case.check(outcome["rc"] == 0, "expected rc=0, got rc=%d (%s)"
                              % (outcome["rc"], outcome["error"])):
                yield case
                continue
            meta = outcome["meta"]
            if not case.check(meta is not None,
                              "meta_json is not valid JSON: %r" % outcome["meta_raw"]):
                yield case
                continue
            case.check(meta.get("input_encoding") == "wav",
                       "input_encoding=%r, expected 'wav'" % meta.get("input_encoding"))
            case.check(meta.get("output_encoding") == target,
                       "output_encoding=%r, expected %r"
                       % (meta.get("output_encoding"), target))
            case.check(meta.get("bytes_in") == len(payload),
                       "bytes_in=%r, expected %d" % (meta.get("bytes_in"), len(payload)))
            case.check(meta.get("bytes_out") == len(outcome["data"]),
                       "bytes_out=%r, expected %d"
                       % (meta.get("bytes_out"), len(outcome["data"])))
            case.check(meta.get("sample_rate") == source["rate"],
                       "sample_rate=%r, expected %d"
                       % (meta.get("sample_rate"), source["rate"]))
            case.check(meta.get("frames") == source["frames"],
                       "frames=%r, expected %d" % (meta.get("frames"), source["frames"]))
            if target == "wav":
                case.check(outcome["encoding"] == ENCODING_WAV,
                           "result encoding=%d, expected %d (WAV)"
                           % (outcome["encoding"], ENCODING_WAV))
                try:
                    rendered = wav_facts(outcome["data"])
                except wave.Error as exc:
                    case.check(False, "output bytes are not a readable WAV: %s" % exc)
                    yield case
                    continue
                case.check(rendered["rate"] == source["rate"],
                           "output WAV rate=%d, expected %d"
                           % (rendered["rate"], source["rate"]))
                case.check(rendered["channels"] == 1,
                           "output WAV channels=%d, expected 1" % rendered["channels"])
                case.check(rendered["frames"] == source["frames"],
                           "output WAV frames=%d, expected %d"
                           % (rendered["frames"], source["frames"]))
                with wave.open(io.BytesIO(outcome["data"]), "rb") as handle:
                    rendered_pcm = handle.readframes(handle.getnframes())
                case.check(rendered_pcm == expected_pcm,
                           "output WAV samples differ from the decoded input")
            else:
                case.check(outcome["encoding"] == ENCODING_PCM_S16LE,
                           "result encoding=%d, expected %d (pcm_s16le)"
                           % (outcome["encoding"], ENCODING_PCM_S16LE))
                case.check(outcome["data"] == expected_pcm,
                           "output PCM samples differ from the decoded input")
        else:
            case.check(outcome["rc"] == -1,
                       "expected rc=-1 (processing failure), got rc=%d (%s)"
                       % (outcome["rc"], outcome["error"]))
            if entry.get("format") == "WAV":
                expected_error = "only 16-bit PCM WAV supported"
            else:
                expected_error = "not a WAV file"
            case.check(expected_error in outcome["error"],
                       "error %r does not mention %r"
                       % (outcome["error"], expected_error))
        yield case


def level_cases(corpus: Corpus, lib: Library):
    """Compare measured levels with the corpus' generation-time values."""
    rows = corpus.rows("level", "levels.csv")
    for entry in corpus.entries("level"):
        name = Path(entry["path"]).name
        row = rows.get(name)
        if row is None:
            yield Case("level", entry["path"],
                       skipped="levels.csv has no row for %s" % name)
            continue
        try:
            payload = corpus.read(entry)
        except EnvironmentFailure as exc:
            yield Case("level", entry["path"], skipped=str(exc))
            continue
        case = Case("level", entry["path"])
        try:
            source = wav_facts(payload)
        except wave.Error as exc:
            yield Case("level", entry["path"],
                       skipped="corpus file is not a readable PCM WAV: %s" % exc)
            continue
        outcome = lib.process("level", "{}", payload, encoding=ENCODING_WAV)
        if not case.check(outcome["rc"] == 0, "expected rc=0, got rc=%d (%s)"
                          % (outcome["rc"], outcome["error"])):
            yield case
            continue
        meta = outcome["meta"]
        if not case.check(meta is not None,
                          "meta_json is not valid JSON: %r" % outcome["meta_raw"]):
            yield case
            continue
        frames = source["frames"]
        try:
            measured_rms = float(row["measured_rms_dbfs"])
            measured_peak = float(row["peak_dbfs"])
            expected_clipping = int(row["clipped_samples"])
        except (KeyError, TypeError, ValueError) as exc:
            yield Case("level", entry["path"],
                       skipped="levels.csv row is malformed: %s" % exc)
            continue
        case.check(frames > 0, "corpus file has no samples")
        case.check(abs(meta.get("rms_dbfs", 0.0) - measured_rms) <= 0.02,
                   "rms_dbfs=%r, corpus measured %s"
                   % (meta.get("rms_dbfs"), measured_rms))
        case.check(abs(meta.get("peak_dbfs", 0.0) - measured_peak) <= 0.02,
                   "peak_dbfs=%r, corpus measured %s"
                   % (meta.get("peak_dbfs"), measured_peak))
        if expected_clipping == 0:
            case.check(meta.get("clipping_samples") == 0,
                       "clipping_samples=%r, expected none"
                       % meta.get("clipping_samples"))
        else:
            case.check(meta.get("clipping_samples", 0) > 0,
                       "clipping_samples=%r, expected a clipped file"
                       % meta.get("clipping_samples"))
            # The corpus counted clipping before the final 16-bit quantization,
            # so allow a small quantization delta but pin the order of magnitude.
            case.check(abs(meta.get("clipping_samples", 0) - expected_clipping) <= 10,
                       "clipping_samples=%r, generation-time count %d (quantization tolerance ±10)"
                       % (meta.get("clipping_samples"), expected_clipping))
        case.check(frames > 0 and abs(meta.get("clipping_ratio", 0.0)
                                      - meta.get("clipping_samples", 0) / float(frames)) < 1e-6,
                   "clipping_ratio=%r does not match clipping_samples/frames"
                   % meta.get("clipping_ratio"))
        case.check(meta.get("true_peak_dbfs", -120.0) >= meta.get("peak_dbfs", 0.0) - 0.01,
                   "true_peak_dbfs=%r is below peak_dbfs=%r"
                   % (meta.get("true_peak_dbfs"), meta.get("peak_dbfs")))
        case.check(meta.get("true_peak_dbfs", 0.0) <= 6.0,
                   "true_peak_dbfs=%r is implausibly high"
                   % meta.get("true_peak_dbfs"))
        case.check(abs(meta.get("dc_offset", 1.0)) < 0.01,
                   "dc_offset=%r is unexpectedly large" % meta.get("dc_offset"))
        case.check(meta.get("silent") is False, "silent=%r, expected false"
                   % meta.get("silent"))
        case.check(outcome["data"] == b"", "level emitted %d bytes of audio"
                   % len(outcome["data"]))
        case.check(outcome["sample_rate"] == source["rate"],
                   "result sample_rate=%d, expected %d"
                   % (outcome["sample_rate"], source["rate"]))
        case.check(outcome["channels"] == 1,
                   "result channels=%d, expected 1" % outcome["channels"])
        yield case


def trim_cases(corpus: Corpus, lib: Library):
    """Trim with no padding and compare against the annotated speech span."""
    rows = corpus.rows("trim", "trim_offsets.csv")
    for entry in corpus.entries("trim"):
        name = Path(entry["path"]).name
        row = rows.get(name)
        if row is None:
            yield Case("trim", entry["path"],
                       skipped="trim_offsets.csv has no row for %s" % name)
            continue
        try:
            payload = corpus.read(entry)
        except EnvironmentFailure as exc:
            yield Case("trim", entry["path"], skipped=str(exc))
            continue
        case = Case("trim", entry["path"])
        try:
            source = wav_facts(payload)
            expected_mono = mono_pcm_bytes(payload)
        except wave.Error as exc:
            yield Case("trim", entry["path"],
                       skipped="corpus file is not a readable PCM WAV: %s" % exc)
            continue
        outcome = lib.process("trim", json.dumps({"pad_ms": 0}),
                              payload, encoding=ENCODING_WAV)
        if not case.check(outcome["rc"] == 0, "expected rc=0, got rc=%d (%s)"
                          % (outcome["rc"], outcome["error"])):
            yield case
            continue
        meta = outcome["meta"]
        if not case.check(meta is not None,
                          "meta_json is not valid JSON: %r" % outcome["meta_raw"]):
            yield case
            continue
        try:
            speech_start = int(row["speech_start_sample"])
            speech_end = int(row["speech_end_sample"])
            annotated_rate = int(row["sample_rate"])
        except (KeyError, TypeError, ValueError) as exc:
            yield Case("trim", entry["path"],
                       skipped="trim_offsets.csv row is malformed: %s" % exc)
            continue
        case.check(annotated_rate == source["rate"],
                   "trim_offsets.csv records %d Hz but the file is %d Hz"
                   % (annotated_rate, source["rate"]))
        start = meta.get("start_sample")
        end = meta.get("end_sample")
        if not case.check(isinstance(start, int) and isinstance(end, int)
                          and 0 <= start < end <= source["frames"],
                          "offsets %r..%r do not describe a kept span of %d frames"
                          % (start, end, source["frames"])):
            yield case
            continue
        # VAD detects energy on its own frame grid; 0.75 s of slack still rejects
        # a constant "drop one second at each end" implementation.
        tolerance = int(0.75 * source["rate"])
        case.check(abs(start - speech_start) <= tolerance,
                   "start_sample=%d differs from the annotated speech start %d by more than 0.75 s"
                   % (start, speech_start))
        case.check(abs(end - speech_end) <= tolerance,
                   "end_sample=%d differs from the annotated speech end %d by more than 0.75 s"
                   % (end, speech_end))
        case.check(meta.get("silent") is False, "silent=%r, expected false"
                   % meta.get("silent"))
        case.check(meta.get("original_ms") == source["frames"] * 1000 // source["rate"],
                   "original_ms=%r, expected %d"
                   % (meta.get("original_ms"),
                      source["frames"] * 1000 // source["rate"]))
        case.check(meta.get("trimmed_ms") == (end - start) * 1000 // source["rate"],
                   "trimmed_ms=%r, expected %d"
                   % (meta.get("trimmed_ms"), (end - start) * 1000 // source["rate"]))
        case.check(meta.get("removed_ms") == meta.get("original_ms", 0) - meta.get("trimmed_ms", 0),
                   "removed_ms=%r != original_ms - trimmed_ms"
                   % meta.get("removed_ms"))
        case.check(meta.get("trimmed_ms", 0) < meta.get("original_ms", 0),
                   "trimmed_ms=%r did not remove any silence"
                   % meta.get("trimmed_ms"))
        case.check(outcome["encoding"] == ENCODING_WAV,
                   "result encoding=%d, expected %d (WAV)"
                   % (outcome["encoding"], ENCODING_WAV))
        case.check(outcome["sample_rate"] == source["rate"],
                   "result sample_rate=%d, expected %d"
                   % (outcome["sample_rate"], source["rate"]))
        case.check(outcome["channels"] == 1,
                   "result channels=%d, expected 1" % outcome["channels"])
        try:
            rendered = wav_facts(outcome["data"])
        except wave.Error as exc:
            case.check(False, "output bytes are not a readable WAV: %s" % exc)
            yield case
            continue
        case.check(rendered["rate"] == source["rate"],
                   "output WAV rate=%d, expected %d"
                   % (rendered["rate"], source["rate"]))
        case.check(rendered["channels"] == 1,
                   "output WAV channels=%d, expected 1" % rendered["channels"])
        case.check(rendered["frames"] == end - start,
                   "output WAV frames=%d, expected %d"
                   % (rendered["frames"], end - start))
        with wave.open(io.BytesIO(outcome["data"]), "rb") as handle:
            rendered_pcm = handle.readframes(handle.getnframes())
        case.check(rendered_pcm == expected_mono[start * 2:end * 2],
                   "output samples are not the exact input span %d..%d"
                   % (start, end))

        # The same input with pad_ms=100 must keep exactly 100 ms more per side.
        pad_samples = int(math.floor(100.0 / 1000.0 * source["rate"] + 0.5))
        pad_start = max(0, start - pad_samples)
        pad_end = min(source["frames"], end + pad_samples)
        padded = lib.process("trim", json.dumps({"pad_ms": 100}),
                             payload, encoding=ENCODING_WAV)
        if case.check(padded["rc"] == 0, "pad_ms=100: expected rc=0, got rc=%d (%s)"
                      % (padded["rc"], padded["error"])):
            padded_meta = padded["meta"] or {}
            case.check(padded_meta.get("start_sample") == pad_start,
                       "pad_ms=100: start_sample=%r, expected %d"
                       % (padded_meta.get("start_sample"), pad_start))
            case.check(padded_meta.get("end_sample") == pad_end,
                       "pad_ms=100: end_sample=%r, expected %d"
                       % (padded_meta.get("end_sample"), pad_end))
            case.check(padded.get("encoding") == ENCODING_WAV,
                       "pad_ms=100: encoding=%d, expected %d (WAV)"
                       % (padded.get("encoding", -1), ENCODING_WAV))
            try:
                padded_facts = wav_facts(padded["data"])
            except wave.Error as exc:
                case.check(False, "pad_ms=100: output is not a readable WAV: %s" % exc)
                padded_facts = None
            if padded_facts is not None:
                case.check(padded_facts["frames"] == pad_end - pad_start,
                           "pad_ms=100: output frames=%d, expected %d"
                           % (padded_facts["frames"], pad_end - pad_start))
                with wave.open(io.BytesIO(padded["data"]), "rb") as handle:
                    padded_pcm = handle.readframes(handle.getnframes())
                case.check(padded_pcm == expected_mono[pad_start * 2:pad_end * 2],
                           "pad_ms=100: output samples are not the expected padded span")
        yield case


def vad_cases(corpus: Corpus, lib: Library):
    """Segments must be ordered, on the 10 ms hop grid and inside the input."""
    for entry in corpus.entries("vad"):
        try:
            payload = corpus.read(entry)
        except EnvironmentFailure as exc:
            yield Case("vad", entry["path"], skipped=str(exc))
            continue
        if entry.get("format") != "WAV" or entry.get("subtype") != "PCM_16":
            yield Case("vad", entry["path"],
                       skipped="corpus entry is not 16-bit PCM WAV (%s/%s)"
                       % (entry.get("format"), entry.get("subtype")))
            continue
        case = Case("vad", entry["path"])
        try:
            source = wav_facts(payload)
        except wave.Error as exc:
            yield Case("vad", entry["path"],
                       skipped="corpus file is not a readable PCM WAV: %s" % exc)
            continue
        outcome = lib.process("vad", "{}", payload, encoding=ENCODING_WAV)
        if not case.check(outcome["rc"] == 0, "expected rc=0, got rc=%d (%s)"
                          % (outcome["rc"], outcome["error"])):
            yield case
            continue
        meta = outcome["meta"]
        if not case.check(meta is not None,
                          "meta_json is not valid JSON: %r" % outcome["meta_raw"]):
            yield case
            continue
        segments = meta.get("segments")
        if not case.check(isinstance(segments, list), "segments=%r is not a list"
                          % (segments,)):
            yield case
            continue
        hop = max(1, int(math.floor(0.01 * source["rate"] + 0.5)))
        min_speech = int(0.2 * source["rate"])
        previous_end = 0
        covered = 0
        for index, segment in enumerate(segments):
            if not case.check(isinstance(segment, dict), "segment %d is not an object" % index):
                continue
            start = segment.get("start_sample")
            end = segment.get("end_sample")
            if not case.check(isinstance(start, int) and isinstance(end, int)
                              and 0 <= start < end <= source["frames"],
                              "segment %d offsets %r..%r are outside 0..%d"
                              % (index, start, end, source["frames"])):
                continue
            case.check(start >= previous_end,
                       "segment %d starts at %d before the previous end %d"
                       % (index, start, previous_end))
            case.check(start % hop == 0,
                       "segment %d starts at %d, not on the %d-sample hop grid"
                       % (index, start, hop))
            case.check(end - start >= min_speech,
                       "segment %d lasts %d samples, below the 200 ms minimum"
                       % (index, end - start))
            previous_end = end
            covered += end - start
        case.check(len(segments) >= 1, "no speech segments were detected")
        coverage = covered / float(source["frames"]) if source["frames"] else 0.0
        case.check(0.05 <= coverage <= 0.95,
                   "speech coverage %.3f is implausible for an utterance" % coverage)
        case.check(outcome["data"] == b"", "vad emitted %d bytes of audio"
                   % len(outcome["data"]))
        yield case


def expected_tone_frames(text: str, sample_rate: int) -> int:
    """Mirror the deterministic tone fixture used by the offline `tone` engine."""
    sample_rate = max(sample_rate, 8000)
    total = 0
    for char in text.strip():
        if char.isspace():
            total += max(sample_rate // 20, 1)
            continue
        seconds = 0.05 if (char.isascii() and char in string.punctuation) else 0.07
        total += int(math.floor(sample_rate * seconds + 0.5))
        total += max(sample_rate // 100, 1)
    return total


def tts_cases(corpus: Corpus, lib: Library):
    """Synthesize the corpus prompts with the deterministic offline tone engine."""
    rows = corpus.rows("tts", "prompts.csv")
    rate = 16000
    for entry in corpus.entries("tts"):
        name = Path(entry["path"]).name
        row = rows.get(name)
        if row is None:
            yield Case("tts", entry["path"],
                       skipped="prompts.csv has no row for %s" % name)
            continue
        text = row.get("prompt_text") or ""
        if not text.strip():
            yield Case("tts", entry["path"],
                       skipped="prompts.csv row for %s has no prompt_text" % name)
            continue
        try:
            # The recorded prompt is not the synthesis input, but it is still a
            # corpus artifact: a missing/corrupt file must skip, not pass.
            corpus.read(entry)
        except EnvironmentFailure as exc:
            yield Case("tts", entry["path"], skipped=str(exc))
            continue
        case = Case("tts", entry["path"])
        outcome = lib.process_text("tts", json.dumps({"engine": "tone",
                                                      "sample_rate": rate}), text)
        if not case.check(outcome["rc"] == 0, "expected rc=0, got rc=%d (%s)"
                          % (outcome["rc"], outcome["error"])):
            yield case
            continue
        case.check(outcome["encoding"] == ENCODING_WAV,
                   "result encoding=%d, expected %d (WAV)"
                   % (outcome["encoding"], ENCODING_WAV))
        case.check(outcome["sample_rate"] == rate,
                   "result sample_rate=%d, expected %d"
                   % (outcome["sample_rate"], rate))
        case.check(outcome["channels"] == 1,
                   "result channels=%d, expected 1" % outcome["channels"])
        try:
            rendered = wav_facts(outcome["data"])
        except wave.Error as exc:
            case.check(False, "output bytes are not a readable WAV: %s" % exc)
            yield case
            continue
        case.check(rendered["rate"] == rate,
                   "output WAV rate=%d, expected %d" % (rendered["rate"], rate))
        case.check(rendered["channels"] == 1,
                   "output WAV channels=%d, expected 1" % rendered["channels"])
        case.check(rendered["width"] == 2,
                   "output WAV sample width=%d bytes, expected 2" % rendered["width"])
        expected_frames = expected_tone_frames(text, rate)
        case.check(rendered["frames"] == expected_frames,
                   "output frames=%d, expected %d for this prompt"
                   % (rendered["frames"], expected_frames))
        with wave.open(io.BytesIO(outcome["data"]), "rb") as handle:
            raw = handle.readframes(handle.getnframes())
        peak = max((abs(value) for value in struct.unpack("<%dh" % (len(raw) // 2), raw)),
                   default=0)
        case.check(peak > 3000,
                   "output is effectively silent (peak sample %d)" % peak)
        yield case


def asr_cases(corpus: Corpus, lib: Library):
    """Transcribe real speech; transcript accuracy needs a real model asset."""
    for entry in corpus.entries("asr"):
        try:
            payload = corpus.read(entry)
        except EnvironmentFailure as exc:
            yield Case("asr", entry["path"], skipped=str(exc))
            continue
        if entry.get("format") != "WAV" or entry.get("subtype") != "PCM_16":
            yield Case("asr", entry["path"],
                       skipped="corpus entry is not 16-bit PCM WAV (%s/%s)"
                       % (entry.get("format"), entry.get("subtype")))
            continue
        case = Case("asr", entry["path"])
        try:
            source = wav_facts(payload)
        except wave.Error as exc:
            yield Case("asr", entry["path"],
                       skipped="corpus file is not a readable PCM WAV: %s" % exc)
            continue
        try:
            lib.destroy(lib.create("asr", "{}"))
        except CallError as exc:
            yield Case("asr", entry["path"],
                       skipped="ASR backend could not be created: %s" % exc)
            continue
        outcome = lib.process("asr", "{}", payload, encoding=ENCODING_WAV)
        if not case.check(outcome["rc"] == 0, "expected rc=0, got rc=%d (%s)"
                          % (outcome["rc"], outcome["error"])):
            yield case
            continue
        text = outcome["text"]
        case.check(bool(text and text.strip()), "recognized text is empty")
        case.check(outcome["data"] == b"", "asr emitted %d bytes of audio"
                   % len(outcome["data"]))
        meta = outcome["meta"]
        if not case.check(meta is not None,
                          "meta_json is not valid JSON: %r" % outcome["meta_raw"]):
            yield case
            continue
        source_ms = source["frames"] * 1000 // source["rate"]
        duration_ms = meta.get("duration_ms")
        case.check(isinstance(duration_ms, int) and abs(duration_ms - source_ms) <= 20,
                   "duration_ms=%r, expected about %d"
                   % (duration_ms, source_ms))
        case.check(bool(meta.get("language")), "meta language is missing")
        segments = meta.get("segments")
        if not case.check(isinstance(segments, list), "segments=%r is not a list"
                          % (segments,)):
            yield case
            continue
        case.check(len(segments) >= 1, "no utterance segments were recognized")
        previous_end = 0
        for index, segment in enumerate(segments):
            if not case.check(isinstance(segment, dict), "segment %d is not an object" % index):
                continue
            start_ms = segment.get("start_ms")
            end_ms = segment.get("end_ms")
            if not case.check(isinstance(start_ms, int) and isinstance(end_ms, int)
                              and 0 <= start_ms < end_ms <= source_ms + 20,
                              "segment %d span %r..%r is outside 0..%d ms"
                              % (index, start_ms, end_ms, source_ms)):
                continue
            case.check(start_ms >= previous_end,
                       "segment %d starts at %d ms before the previous end %d ms"
                       % (index, start_ms, previous_end))
            confidence = segment.get("confidence")
            case.check(isinstance(confidence, (int, float)) and 0.0 <= confidence <= 1.0,
                       "segment %d confidence=%r is outside [0, 1]"
                       % (index, confidence))
            segment_text = segment.get("text")
            if segment_text:
                case.check(segment_text in text,
                           "segment %d text is not part of the recognized text" % index)
            previous_end = end_ms
        yield case


def pcm16_samples(payload: bytes) -> list:
    """Decode a 16-bit WAV to the mono sample list used by the SNR metrics."""
    raw = mono_pcm_bytes(payload)
    if not raw:
        return []
    return list(struct.unpack("<%dh" % (len(raw) // 2), raw))


def snr_db(reference, test) -> float:
    signal = sum(float(value) * value for value in reference)
    error = sum((float(t) - float(c)) ** 2 for c, t in zip(reference, test))
    if signal <= 0:
        return float("-inf")
    if error <= 0:
        return float("inf")
    return 10 * math.log10(signal / error)


def segmental_snr_db(reference, test, frame=512, hop=160) -> float:
    scores = []
    for start in range(0, len(reference) - frame + 1, hop):
        clean = reference[start:start + frame]
        noisy = test[start:start + frame]
        signal = sum(float(value) * value for value in clean)
        error = sum((float(t) - float(c)) ** 2 for c, t in zip(clean, noisy))
        if signal <= 0:
            continue
        rms = math.sqrt(signal / frame)
        if 20 * math.log10(max(rms, 1e-12)) < -80:
            continue
        scores.append(max(-10.0, min(35.0, 10 * math.log10(signal / max(error, 1e-20)))))
    return sum(scores) / len(scores) if scores else 0.0


def denoise_cases(corpus: Corpus, lib: Library):
    """Process each noisy file and measure SNR gain against its clean reference."""
    pairs_path = corpus.root / "denoise" / "pairs.csv"
    if not pairs_path.is_file():
        yield Case("denoise", "denoise/pairs.csv",
                   skipped="corpus expectation file missing: %s" % pairs_path)
        return
    try:
        with pairs_path.open(newline="", encoding="utf-8") as handle:
            pairs = list(csv.DictReader(handle))
    except (OSError, csv.Error) as exc:
        yield Case("denoise", "denoise/pairs.csv",
                   skipped="cannot read denoise/pairs.csv: %s" % exc)
        return

    entries = {Path(entry["path"]).name: entry for entry in corpus.entries("denoise")}
    results = []
    for row in pairs:
        noisy_name = Path(row.get("noisy_file") or "").name
        clean_name = Path(row.get("clean_file") or "").name
        noisy_entry = entries.get(noisy_name)
        clean_entry = entries.get(clean_name)
        if noisy_entry is None or clean_entry is None:
            yield Case("denoise", "denoise/%s" % (noisy_name or "pairs.csv"),
                       skipped="pairs.csv references a file missing from the manifest: "
                               "clean=%r noisy=%r" % (clean_name, noisy_name))
            continue
        unsupported = [entry for entry in (clean_entry, noisy_entry)
                       if entry.get("format") != "WAV" or entry.get("subtype") != "PCM_16"]
        if unsupported:
            yield Case("denoise", unsupported[0]["path"],
                       skipped="corpus entry is not 16-bit PCM WAV (%s/%s)"
                               % (unsupported[0].get("format"),
                                  unsupported[0].get("subtype")))
            continue

        try:
            clean_payload = corpus.read(clean_entry)
            noisy_payload = corpus.read(noisy_entry)
            clean_samples = pcm16_samples(clean_payload)
            noisy_samples = pcm16_samples(noisy_payload)
            clean_facts = wav_facts(clean_payload)
        except EnvironmentFailure as exc:
            yield Case("denoise", noisy_entry["path"], skipped=str(exc))
            continue
        except wave.Error as exc:
            yield Case("denoise", noisy_entry["path"],
                       skipped="corpus file is not a readable PCM WAV: %s" % exc)
            continue

        if (clean_facts["frames"] != len(noisy_samples)
                or clean_facts["rate"] != wav_facts(noisy_payload)["rate"]):
            yield Case("denoise", noisy_entry["path"],
                       skipped="clean and noisy references do not share rate/length")
            continue
        try:
            target = float(row["target_snr_db"])
            measured = float(row["measured_snr_db"])
        except (KeyError, TypeError, ValueError) as exc:
            yield Case("denoise", noisy_entry["path"],
                       skipped="pairs.csv row is malformed: %s" % exc)
            continue
        before = snr_db(clean_samples, noisy_samples)
        if abs(before - measured) > 0.5:
            yield Case("denoise", noisy_entry["path"],
                       skipped="pairs.csv SNR mismatch: recomputed %.2f dB, recorded %.2f dB"
                               % (before, measured))
            continue

        case = Case("denoise", noisy_entry["path"])
        outcome = lib.process("denoise", "{}", noisy_payload, encoding=ENCODING_WAV)
        if not case.check(outcome["rc"] == 0, "expected rc=0, got rc=%d (%s)"
                          % (outcome["rc"], outcome["error"])):
            yield case
            continue
        meta = outcome["meta"]
        if not case.check(meta is not None,
                          "meta_json is not valid JSON: %r" % outcome["meta_raw"]):
            yield case
            continue
        try:
            rendered = wav_facts(outcome["data"])
            denoised = pcm16_samples(outcome["data"])
        except wave.Error as exc:
            case.check(False, "output bytes are not a readable WAV: %s" % exc)
            yield case
            continue

        case.check(rendered["frames"] == len(noisy_samples),
                   "output frames=%d, expected %d"
                   % (rendered["frames"], len(noisy_samples)))
        case.check(rendered["rate"] == clean_facts["rate"],
                   "output rate=%d, expected %d"
                   % (rendered["rate"], clean_facts["rate"]))
        case.check(rendered["channels"] == 1,
                   "output channels=%d, expected 1" % rendered["channels"])
        case.check(meta.get("input_samples") == len(noisy_samples),
                   "input_samples=%r, expected %d"
                   % (meta.get("input_samples"), len(noisy_samples)))
        case.check(meta.get("output_samples") == len(noisy_samples),
                   "output_samples=%r, expected %d"
                   % (meta.get("output_samples"), len(noisy_samples)))
        case.check(meta.get("fft_size", 0) > 0
                   and 0 < meta.get("hop_samples", 0) <= meta.get("fft_size", 0),
                   "implausible STFT shape: fft_size=%r hop_samples=%r"
                   % (meta.get("fft_size"), meta.get("hop_samples")))
        case.check(denoised != noisy_samples,
                   "output is byte-identical to the noisy input (no processing)")
        repeat = lib.process("denoise", "{}", noisy_payload, encoding=ENCODING_WAV)
        case.check(repeat["rc"] == 0 and repeat["data"] == outcome["data"],
                   "two runs over the same input produced different output")

        after = snr_db(clean_samples, denoised)
        improvement = after - before
        reference_energy = sum(float(value) * value for value in clean_samples)
        output_energy = sum(float(value) * value for value in denoised)
        energy_ratio = (10 * math.log10(max(output_energy, 1e-12) / reference_energy)
                        if reference_energy > 0 else 0.0)
        segmental = (segmental_snr_db(clean_samples, denoised)
                     - segmental_snr_db(clean_samples, noisy_samples))
        output_rms_db = (10 * math.log10(max(output_energy / max(len(denoised), 1), 1e-12)
                                         / (32768.0 * 32768.0))
                         if denoised else -120.0)
        case.check(output_rms_db > -55.0,
                   "output RMS %.1f dBFS is effectively silent" % output_rms_db)
        case.check(-6.0 <= energy_ratio <= 3.0,
                   "output/reference energy ratio %.2f dB is outside [-6,+3]"
                   % energy_ratio)
        case.check(improvement >= {0.0: 0.3, 5.0: -0.05, 10.0: -0.3}.get(target, -0.3),
                   "SNR improvement %.2f dB is below the per-pair floor for %.0f dB"
                   % (improvement, target))
        case.detail = ("snr %.2f -> %.2f dB (%+.2f), segmental %+.2f dB, energy %+.2f dB"
                       % (before, after, improvement, segmental, energy_ratio))
        results.append((target, improvement, segmental))
        yield case

    summary = Case("denoise", "denoise/summary")
    if not results:
        yield Case("denoise", "denoise/summary",
                   skipped="pairs.csv produced no usable denoise pairs")
        return
    if len(results) < len(pairs):
        yield Case("denoise", "denoise/summary",
                   skipped="only %d/%d pairs usable; the aggregate gates need all"
                           % (len(results), len(pairs)))
        return
    improvements = [item[1] for item in results]
    summary.check(sum(improvements) / len(improvements) >= 1.2,
                  "mean SNR improvement %.2f dB is below 1.2 dB"
                  % (sum(improvements) / len(improvements)))
    summary.check(min(improvements) >= -0.3,
                  "worst-pair SNR improvement %.2f dB is below -0.3 dB"
                  % min(improvements))
    summary.check(sum(1 for value in improvements if value > 0) >= 8,
                  "only %d/%d pairs improved" % (
                      sum(1 for value in improvements if value > 0), len(improvements)))
    for target, bucket_mean, bucket_min in ((0.0, 2.0, 0.3),
                                            (5.0, 0.6, -0.05),
                                            (10.0, 0.2, -0.3)):
        bucket = [item for item in results if item[0] == target]
        if len(bucket) < 3:
            yield Case("denoise", "denoise/summary@%gdb" % target,
                       skipped="only %d pair(s) at %.0f dB; a bucket needs 3"
                               % (len(bucket), target))
            continue
        values = [item[1] for item in bucket]
        summary.check(sum(values) / len(values) >= bucket_mean,
                      "%.0f dB bucket mean improvement %.2f dB is below %.2f dB"
                      % (target, sum(values) / len(values), bucket_mean))
        summary.check(min(values) >= bucket_min,
                      "%.0f dB bucket worst pair %.2f dB is below %.2f dB"
                      % (target, min(values), bucket_min))
    zero_seg = [item[2] for item in results if item[0] == 0.0]
    if zero_seg:
        summary.check(sum(zero_seg) / len(zero_seg) >= 1.5,
                      "0 dB segmental SNR gain %.2f dB is below 1.5 dB"
                      % (sum(zero_seg) / len(zero_seg)))
    summary.detail = ("mean %+.2f dB, worst %+.2f dB, %d/%d positive"
                      % (sum(improvements) / len(improvements), min(improvements),
                         sum(1 for value in improvements if value > 0), len(improvements)))
    yield summary


CASE_BUILDERS = {
    "probe": probe_cases,
    "resample": resample_cases,
    "convert": convert_cases,
    "level": level_cases,
    "trim": trim_cases,
    "denoise": denoise_cases,
    "vad": vad_cases,
    "tts": tts_cases,
    "asr": asr_cases,
}

CAPABILITY_FEATURES = {
    "probe": "probe",
    "resample": "resample",
    "convert": "convert",
    "level": "level",
    "trim": "trim",
    "denoise": "denoise",
    "vad": "vad",
    "tts": "tts",
    "asr": "asr",
}


# ---------------------------------------------------------------------- main


def selected_capabilities(requested):
    if not requested:
        return list(CAPABILITIES)
    selected = []
    for item in requested:
        for name in item.split(","):
            name = name.strip()
            if not name:
                continue
            if name not in CASE_BUILDERS:
                raise EnvironmentFailure(
                    "capability %r is not covered by this runner yet (covered: %s)"
                    % (name, ", ".join(CAPABILITIES))
                )
            if name not in selected:
                selected.append(name)
    if not selected:
        raise EnvironmentFailure("no capability selected")
    return selected


def print_attribution(corpus: Corpus):
    print("corpus sources and licences:")
    for key, source in sorted(corpus.sources().items()):
        print("  %-12s %s" % (key, source.get("corpus", key)))
        print("               licence: %s" % source.get("license", "unknown"))
        print("               terms:   %s" % source.get("license_url", ""))


def group_problem(capability, corpus_problem, lib_problem, caps_problem,
                  advertised, corpus, lib):
    """``("skip"|"fail", reason)`` for a whole group, or None when it can run."""
    if corpus_problem:
        return "skip", "corpus not available: %s" % corpus_problem
    if lib_problem:
        return "skip", "library not available: %s" % lib_problem
    if caps_problem:
        return "skip", caps_problem
    if capability not in advertised:
        return "skip", (
            "built library does not advertise %r (has: %s); rebuild with "
            "--feature %s" % (capability, ", ".join(sorted(advertised)) or "none",
                              CAPABILITY_FEATURES.get(capability, capability))
        )
    if not lib.available(capability):
        # Advertised but unavailable means the registry and probe disagree:
        # that is a product defect, not a missing prerequisite.
        return "fail", (
            "library advertises %r but kylin_audio_probe reports it unavailable"
            % capability
        )
    if not corpus.entries(capability):
        return "skip", ("corpus has no %r entries; check %s and manifest.json"
                        % (capability, CORPUS_ENV))
    return None


def run(argv=None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--capability", action="append", default=[],
                        metavar="NAME[,NAME]",
                        help="capability group(s) to run (default: %s)" % ", ".join(CAPABILITIES))
    parser.add_argument("--attribution", action="store_true",
                        help="print the corpus source/licence matrix and exit")
    parser.add_argument("--verbose", action="store_true", help="print every case")
    args = parser.parse_args(argv)

    try:
        requested = selected_capabilities(args.capability)
    except EnvironmentFailure as exc:
        print("real-audio: INVALID INVOCATION (exit %d)" % EXIT_USAGE)
        print("  - %s" % exc)
        return EXIT_USAGE

    corpus = None
    corpus_problem = None
    root = os.environ.get(CORPUS_ENV, "").strip()
    if not root:
        corpus_problem = (
            "%s is not set; point it at the corpus root (the directory holding "
            "manifest.json)" % CORPUS_ENV
        )
    else:
        try:
            corpus = Corpus(Path(root))
        except EnvironmentFailure as exc:
            corpus_problem = str(exc)

    if args.attribution:
        if corpus is None:
            print("real-audio: SKIP attribution: %s" % corpus_problem)
            return EXIT_OK
        print_attribution(corpus)
        return EXIT_OK

    lib = None
    lib_problem = None
    try:
        lib = Library(resolve_library())
    except EnvironmentFailure as exc:
        lib_problem = str(exc)

    advertised = set()
    caps_problem = None
    if lib is not None:
        try:
            advertised = set(lib.capabilities().get("capabilities", []))
        except (EnvironmentFailure, ValueError) as exc:
            caps_problem = "cannot read the capability manifest: %s" % exc
            advertised = set()

    cases = []
    for capability in requested:
        problem = group_problem(capability, corpus_problem, lib_problem,
                                caps_problem, advertised, corpus, lib)
        if problem:
            kind, message = problem
            if kind == "fail":
                case = Case(capability, "*")
                case.check(False, message)
            else:
                case = Case(capability, "*", skipped=message)
            cases.append(case)
            continue
        try:
            cases.extend(CASE_BUILDERS[capability](corpus, lib))
        except EnvironmentFailure as exc:
            cases.append(Case(capability, "*", skipped=str(exc)))

    passed = skipped = failed = 0
    counts = {}
    for case in cases:
        counts[case.capability] = counts.get(case.capability, 0) + 1
        state = case.state
        if state == "passed":
            passed += 1
            if args.verbose:
                suffix = " [%s]" % case.detail if case.detail else ""
                print("PASS %s/%s%s" % (case.capability, case.name, suffix))
        elif state == "skipped":
            skipped += 1
            print("SKIP %s/%s: %s" % (case.capability, case.name, case.skipped_reason))
        else:
            failed += 1
            print("FAIL %s/%s" % (case.capability, case.name))
            for failure in case.failures:
                print("     %s" % failure)

    breakdown = ", ".join("%s: %d" % (name, counts[name]) for name in requested)
    print("real-audio: %d case(s) (%s), %d passed, %d skipped, %d failed [%s]"
          % (len(cases), breakdown, passed, skipped, failed,
             lib.path if lib is not None else "no library"))
    if skipped:
        print("real-audio: skipped cases did NOT verify anything and are not passes; "
              "see each SKIP reason above (missing corpus, library or capability).")
    return EXIT_OK if failed == 0 else EXIT_FAILED


if __name__ == "__main__":
    sys.exit(run())
