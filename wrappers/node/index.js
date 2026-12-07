// Thin Node binding for libkylin_audio (KylinAudio C ABI) via koffi.
// No recognition logic is reimplemented — every call delegates to the core
// (kylin-sdk-architecture.md §4). The binary is resolved only from the
// app-owned package/build bundle; no module-location variable is read.
'use strict';
const koffi = require('koffi');
const fs = require('fs');
const path = require('path');

function resolveLib() {
  const vendorDir = path.join(__dirname, 'vendor');
  if (fs.existsSync(vendorDir)) {
    for (const p of fs.readdirSync(vendorDir)) {
      const cand = path.join(vendorDir, p, libBase());
      if (fs.existsSync(cand)) return cand;
    }
  }
  const buildRoot = path.resolve(__dirname, '..', '..', '..', 'build');
  if (fs.existsSync(buildRoot)) {
    for (const entry of fs.readdirSync(buildRoot)) {
      for (const sub of ['bin', 'stage/lib', 'lib']) {
        const cand = path.join(buildRoot, entry, 'release', sub, libBase());
        if (fs.existsSync(cand)) return cand;
      }
    }
  }
  throw new Error(
    `Could not find app-owned native module ${libBase()}. Stage it with ` +
    'scripts/build.py or scripts/pull-kylinaudio.py; no system fallback is used.'
  );
}

function libBase() {
  switch (process.platform) {
    case 'darwin': return 'libkylin_audio.dylib';
    case 'win32': return 'kylin_audio.dll';
    default: return 'libkylin_audio.so';
  }
}

const lib = koffi.load(resolveLib());

const KylinSegment = koffi.struct('KylinSegment', {
  text: koffi.array('char', 256),
  start_ms: 'int64',
  end_ms: 'int64',
  confidence: 'float',
});

const kylin_audio_asr_create = lib.func('void* kylin_audio_asr_create(const char*, const char*)');
const kylin_audio_asr_destroy = lib.func('void kylin_audio_asr_destroy(void*)');
const kylin_audio_asr_recognize_v2 = lib.func(
  'int kylin_audio_asr_recognize_v2(void*, const int16_t*, int, int, char*, int, int64_t*, KylinSegment*, int)'
);
const kylin_audio_last_error = lib.func('int kylin_audio_last_error(char*, int)');

// --- Unified capability API (kylin_audio.h §"Unified capability API") ---

const KylinAudioBuffer = koffi.struct('KylinAudioBuffer', {
  data: koffi.pointer('uint8_t'),
  bytes: 'size_t',
  sample_rate: 'uint32_t',
  channels: 'uint16_t',
  encoding: 'uint32_t',
});

const KylinAudioResult = koffi.struct('KylinAudioResult', {
  data: koffi.pointer('uint8_t'),
  bytes: 'size_t',
  text: koffi.pointer('char'),
  meta_json: koffi.pointer('char'),
  sample_rate: 'uint32_t',
  channels: 'uint16_t',
  encoding: 'uint32_t',
});

const kylin_audio_capabilities = lib.func('const char* kylin_audio_capabilities()');
const kylin_audio_probe = lib.func('int kylin_audio_probe(const char*)');
const kylin_audio_create = lib.func('void* kylin_audio_create(const char*, const char*)');
const kylin_audio_destroy = lib.func('void kylin_audio_destroy(void*)');
const kylin_audio_process = lib.func(
  'int kylin_audio_process(void*, KylinAudioBuffer*, KylinAudioResult*)'
);
const kylin_audio_process_text = lib.func(
  'int kylin_audio_process_text(void*, const char*, KylinAudioResult*)'
);
const kylin_audio_result_free = lib.func('void kylin_audio_result_free(_Inout_ KylinAudioResult*)');
const kylin_audio_stream_create = lib.func('void* kylin_audio_stream_create(const char*, const char*)');
const kylin_audio_stream_destroy = lib.func('void kylin_audio_stream_destroy(void*)');
const kylin_audio_stream_feed = lib.func(
  'int kylin_audio_stream_feed(void*, KylinAudioBuffer*, KylinAudioResult*)'
);
const kylin_audio_stream_feed_text = lib.func(
  'int kylin_audio_stream_feed_text(void*, const char*, KylinAudioResult*)'
);
const kylin_audio_stream_finalize = lib.func(
  'int kylin_audio_stream_finalize(void*, KylinAudioResult*)'
);
const kylin_audio_tts_create = lib.func('void* kylin_audio_tts_create(const char*)');
const kylin_audio_tts_synthesize = lib.func(
  'int kylin_audio_tts_synthesize(void*, const char*, KylinAudioResult*)'
);

/**
 * Allocate a zeroed native `KylinAudioResult`. The core fills it in place, so
 * `kylin_audio_result_free` later sees the original core-owned pointers; a JS
 * object out-param would be re-encoded and free invalid addresses.
 */
function newResultMemory() {
  const memory = koffi.alloc(KylinAudioResult, 1);
  koffi.encode(memory, KylinAudioResult, {
    data: null,
    bytes: 0,
    text: null,
    meta_json: null,
    sample_rate: 0,
    channels: 0,
    encoding: 0,
  });
  return memory;
}

/** Decode a native `KylinAudioResult`, then release it back to the core. */
function takeResult(memory) {
  const struct = koffi.decode(memory, KylinAudioResult);
  const bytes = Number(struct.bytes);
  const data = bytes > 0 && struct.data
    ? Buffer.from(koffi.decode(struct.data, 'uint8_t', bytes))
    : Buffer.alloc(0);
  const result = {
    data,
    text: struct.text ?? null,
    metaJson: struct.meta_json ?? null,
    sampleRate: struct.sample_rate,
    channels: struct.channels,
    encoding: struct.encoding,
  };
  kylin_audio_result_free(memory);
  koffi.free(memory);
  return result;
}

/** Run one native call that fills a `KylinAudioResult` and decode the result. */
function runResult(operation, call) {
  const memory = newResultMemory();
  try {
    check(call(memory), operation);
    return takeResult(memory);
  } catch (err) {
    koffi.free(memory);
    throw err;
  }
}

function capabilities() {
  return JSON.parse(kylin_audio_capabilities());
}

function probe(capability) {
  return kylin_audio_probe(capability);
}

function check(rc, operation) {
  if (rc < 0) throw new Error(operation + ' error ' + rc + ': ' + lastError());
}

/** Unified capability handle: `vad` / `asr` / `tts`. */
class Audio {
  constructor(capability, configJson = null) {
    this.handle = kylin_audio_create(capability, configJson);
    if (!this.handle) throw new Error('kylin_audio_create(' + capability + ') failed: ' + lastError());
  }

  process(data, sampleRate = 16000, channels = 1, encoding = 0) {
    const input = {
      data: data && data.length ? data : null,
      bytes: data ? data.length : 0,
      sample_rate: sampleRate,
      channels,
      encoding,
    };
    return runResult('kylin_audio_process', (out) =>
      kylin_audio_process(this.handle, input, out));
  }

  processText(text) {
    return runResult('kylin_audio_process_text', (out) =>
      kylin_audio_process_text(this.handle, text, out));
  }

  close() {
    if (this.handle) { kylin_audio_destroy(this.handle); this.handle = null; }
  }
}

/** Unified streaming handle: create -> feed -> finalize. */
class AudioStream {
  constructor(capability, configJson = null) {
    this.stream = kylin_audio_stream_create(capability, configJson);
    if (!this.stream) {
      throw new Error('kylin_audio_stream_create(' + capability + ') failed: ' + lastError());
    }
  }

  feed(data, sampleRate = 16000, channels = 1, encoding = 0) {
    const input = {
      data: data && data.length ? data : null,
      bytes: data ? data.length : 0,
      sample_rate: sampleRate,
      channels,
      encoding,
    };
    return runResult('kylin_audio_stream_feed', (out) =>
      kylin_audio_stream_feed(this.stream, input, out));
  }

  feedText(text) {
    return runResult('kylin_audio_stream_feed_text', (out) =>
      kylin_audio_stream_feed_text(this.stream, text, out));
  }

  finalize() {
    return runResult('kylin_audio_stream_finalize', (out) =>
      kylin_audio_stream_finalize(this.stream, out));
  }

  close() {
    if (this.stream) { kylin_audio_stream_destroy(this.stream); this.stream = null; }
  }
}

/** TTS convenience handle (same contract as Asr, text in / WAV out). */
class Tts {
  constructor(configJson = null) {
    this.handle = kylin_audio_tts_create(configJson);
    if (!this.handle) throw new Error('kylin_audio_tts_create failed: ' + lastError());
  }

  synthesize(text) {
    return runResult('kylin_audio_tts_synthesize', (out) =>
      kylin_audio_tts_synthesize(this.handle, text, out));
  }

  close() {
    if (this.handle) { kylin_audio_destroy(this.handle); this.handle = null; }
  }
}

function lastError() {
  const buf = Buffer.alloc(4096);
  kylin_audio_last_error(buf, 4096);
  return buf.toString('utf8').replace(/\0.*$/, '');
}

class Asr {
  constructor(modelPath = null, configJson = null) {
    this.handle = kylin_audio_asr_create(modelPath, configJson);
    if (!this.handle) throw new Error('kylin_audio_asr_create failed: ' + lastError());
  }
  recognizeV2(pcm, sampleRate, maxSegments = 256) {
    const lang = Buffer.alloc(64);
    const dur = Buffer.alloc(8); // int64
    // koffi struct types are type descriptors, not constructors: allocate one
    // contiguous block and decode it as an array of KylinSegment.
    const segBuf = koffi.alloc(KylinSegment, maxSegments);
    let count = -1;
    let segs = [];
    try {
      count = kylin_audio_asr_recognize_v2(
        this.handle, Int16Array.from(pcm), pcm.length, sampleRate, lang, 64, dur, segBuf, maxSegments
      );
      if (count < 0) throw new Error('kylin_audio_asr_recognize_v2 error ' + count + ': ' + lastError());
      segs = koffi.decode(segBuf, KylinSegment, maxSegments);
    } finally {
      koffi.free(segBuf);
    }
    const segments = segs.slice(0, count).map((s) => ({
      text: String(s.text).replace(/\0.*$/, ''),
      start_ms: Number(s.start_ms),
      end_ms: Number(s.end_ms),
      confidence: s.confidence,
    }));
    return {
      fullText: segments.map((s) => s.text).join(' '),
      language: lang.toString('utf8').replace(/\0.*$/, ''),
      durationMs: Number(dur.readBigInt64LE()),
      segments,
    };
  }
  close() {
    if (this.handle) { kylin_audio_asr_destroy(this.handle); this.handle = null; }
  }
}

module.exports = {
  Asr,
  Audio,
  AudioStream,
  Tts,
  capabilities,
  probe,
  lastError,
};
