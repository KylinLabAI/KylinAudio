// Thin WASM binding for libkylin_audio (KylinAudio C ABI) for browser / edge runtimes.
//
// kylin-sdk-architecture.md §4: no recognition logic here — the core is compiled
// to wasm32 (emscripten) and loaded at runtime. This module is the JS glue that
// wires the exported C symbols to a JS-friendly API. The native (host-CPU)
// binding lives in ../node.
//
// The artifact is the modularized Emscripten pair `kylin_audio.js` +
// `kylin_audio.wasm` produced by `scripts/build.py build --platform wasm32`
// (emcc links it; see `_wasm_link_args`). There is NO embind here: every call
// crosses the C ABI through raw linear memory, so the struct layouts below are
// the wasm32 layouts of the C structs in `core/local/include/kylin_audio.h`
// (4-byte pointers, `long long` aligned to 8).
//
// Resolution: `init(factory | module | url)` — the harness and the sample pass
// the already-imported ES module factory; `KYLINAUDIO_WASM` is honored when no
// target is given.

let mod;

/** wasm32 C-ABI struct layouts: [pointer size 4, `long long` align 8]. */
export const SIZES = {
  buffer: 20, // KylinAudioBuffer
  result: 28, // KylinAudioResult
  segment: 280, // KylinSegment (char[256] + 2×int64 + float, stride 8)
  segmentFields: { start_ms: 256, end_ms: 264, confidence: 272 },
  resultFields: {
    data: 0, bytes: 4, text: 8, meta_json: 12,
    sample_rate: 16, channels: 20, encoding: 24,
  },
};

const C_SYMBOLS = [
  'kylin_audio_capabilities', 'kylin_audio_probe', 'kylin_audio_create',
  'kylin_audio_destroy', 'kylin_audio_process', 'kylin_audio_process_text',
  'kylin_audio_result_free', 'kylin_audio_stream_create',
  'kylin_audio_stream_destroy', 'kylin_audio_stream_feed',
  'kylin_audio_stream_feed_text', 'kylin_audio_stream_finalize',
  'kylin_audio_tts_create', 'kylin_audio_tts_synthesize',
  'kylin_audio_vad_create', 'kylin_audio_vad_destroy', 'kylin_audio_vad_detect',
  'kylin_audio_vad_stream_create', 'kylin_audio_vad_stream_destroy',
  'kylin_audio_vad_stream_feed', 'kylin_audio_asr_create',
  'kylin_audio_asr_destroy', 'kylin_audio_asr_recognize',
  'kylin_audio_asr_recognize_stream', 'kylin_audio_asr_probe',
  'kylin_audio_asr_recognize_v2', 'kylin_audio_asr_stream_create',
  'kylin_audio_asr_stream_destroy', 'kylin_audio_asr_stream_feed',
  'kylin_audio_asr_stream_partial', 'kylin_audio_asr_stream_finalize',
  'kylin_audio_last_error', 'kylin_last_error',
];

export async function init(target) {
  const resolved = target || globalThis.KYLINAUDIO_WASM;
  if (typeof resolved === 'function') {
    mod = await resolved();
  } else if (resolved && typeof resolved.default === 'function') {
    mod = await resolved.default();
  } else if (typeof resolved === 'string') {
    mod = await (await import(importSpecifier(resolved))).default();
  } else {
    throw new Error('js-lite: pass the kylin_audio.js factory, module or URL');
  }
  return api();
}

function importSpecifier(target) {
  if (/^[a-zA-Z][a-zA-Z0-9+.-]*:/.test(target)) return target; // http(s)/file/data
  const path = target.replace(/\\/g, '/');
  return 'file:///' + path.replace(/^\/+/, '').split('/').map(encodeURIComponent).join('/');
}

// ------------------------------- memory -------------------------------

/** The module's heap views must be re-read after every call: growth detaches. */
function heap() { return mod.HEAPU8; }
function view() { return new DataView(mod.HEAPU8.buffer); }
function u32(ptr) { return view().getUint32(ptr, true); }
function u16(ptr) { return view().getUint16(ptr, true); }
function i64(ptr) { return Number(view().getBigInt64(ptr, true)); }

export const memory = {
  alloc(size) {
    const ptr = mod._malloc(size);
    if (!ptr) throw new Error('kylin_audio: wasm heap allocation failed');
    heap().fill(0, ptr, ptr + size);
    return ptr;
  },
  free(ptr) { if (ptr) mod._free(ptr); },
  heapU8: heap,
  u32, u16, i64,
  readString(ptr, max = 4096) {
    if (!ptr) return '';
    return mod.UTF8ToString(ptr, max);
  },
  readBytes(ptr, length) {
    if (!ptr || !length) return new Uint8Array(0);
    return heap().slice(ptr, ptr + length);
  },
  /** Copy bytes into the heap; returns 0 for empty input. */
  writeBytes(data) {
    if (!data || !data.length) return 0;
    const bytes = ArrayBuffer.isView(data)
      ? new Uint8Array(data.buffer, data.byteOffset, data.byteLength)
      : Uint8Array.from(data);
    const ptr = memory.alloc(bytes.length);
    heap().set(bytes, ptr);
    return ptr;
  },
  writeString(value) {
    const text = String(value);
    const size = lengthBytesUTF8(text) + 1;
    const ptr = memory.alloc(size);
    mod.stringToUTF8(text, ptr, size);
    return ptr;
  },
};

function lengthBytesUTF8(text) {
  let size = 0;
  for (const char of text) {
    const code = char.codePointAt(0);
    size += code < 0x80 ? 1 : code < 0x800 ? 2 : code < 0x10000 ? 3 : 4;
  }
  return size;
}

/** A temporary NUL-terminated C string; call `.free()`. */
function cstr(value) {
  const ptr = memory.writeString(value);
  return { ptr, free: () => memory.free(ptr) };
}

function fn(name) {
  const callable = mod['_' + name];
  if (typeof callable !== 'function') {
    throw new Error('js-lite: the artifact does not export _' + name);
  }
  return callable;
}

/** Every C symbol the artifact actually resolved (ABI-04 reads this). */
export function resolvedSymbols() {
  return C_SYMBOLS.filter((name) => typeof mod['_' + name] === 'function');
}

export function lastError() {
  const cap = 4096;
  const ptr = memory.alloc(cap);
  try {
    fn('kylin_audio_last_error')(ptr, cap);
    return memory.readString(ptr);
  } finally {
    memory.free(ptr);
  }
}

function check(rc, operation) {
  if (rc < 0) throw new Error(operation + ' error ' + rc + ': ' + lastError());
  return rc;
}

function takeResult(ptr) {
  const fields = SIZES.resultFields;
  const result = {
    data: memory.readBytes(u32(ptr + fields.data), u32(ptr + fields.bytes)),
    text: memory.readString(u32(ptr + fields.text)),
    metaJson: memory.readString(u32(ptr + fields.meta_json)),
    sampleRate: u32(ptr + fields.sample_rate),
    channels: u16(ptr + fields.channels),
    encoding: u32(ptr + fields.encoding),
  };
  fn('kylin_audio_result_free')(ptr);
  return result;
}

/** A zero-initialized KylinAudioResult, freed by the caller. */
function resultBlock() {
  return memory.alloc(SIZES.result);
}

function inputBuffer(ptr, pcmOrBytes, sampleRate, channels, encoding) {
  const bytes = memory.writeBytes(pcmOrBytes);
  const view32 = view();
  view32.setUint32(ptr + 0, bytes, true);
  view32.setUint32(ptr + 4, pcmOrBytes ? pcmOrBytes.length * entrySize(pcmOrBytes) : 0, true);
  view32.setUint32(ptr + 8, sampleRate, true);
  view32.setUint16(ptr + 12, channels, true);
  view32.setUint32(ptr + 16, encoding, true);
  return bytes;
}

function entrySize(data) {
  if (data instanceof Int16Array || data instanceof Uint16Array) return 2;
  return 1;
}

function readSegments(base, count) {
  const out = [];
  for (let i = 0; i < count; i += 1) {
    const off = base + i * SIZES.segment;
    out.push({
      text: memory.readString(off),
      start_ms: i64(off + SIZES.segmentFields.start_ms),
      end_ms: i64(off + SIZES.segmentFields.end_ms),
      confidence: view().getFloat32(off + SIZES.segmentFields.confidence, true),
    });
  }
  return out;
}

// -------------------------------- api --------------------------------

function api() {
  fn('kylin_audio_capabilities'); // fail fast when the artifact is the wrong shape

  const withHandle = (operation, handle) => {
    if (!handle) throw new Error(operation + ' failed: ' + lastError());
    return handle;
  };

  return {
    capabilities() { return JSON.parse(memory.readString(fn('kylin_audio_capabilities')())); },
    resolvedSymbols, lastError,
    probe(capability) {
      const value = cstr(capability);
      try { return fn('kylin_audio_probe')(value.ptr); } finally { value.free(); }
    },

    // -------------------------- unified API --------------------------
    open(capability, configJson = null) {
      const capabilityArg = cstr(capability);
      const config = configJson == null ? { ptr: 0, free() {} } : cstr(configJson);
      try {
        return withHandle('kylin_audio_create(' + capability + ')',
          fn('kylin_audio_create')(capabilityArg.ptr, config.ptr));
      } finally {
        capabilityArg.free();
        config.free();
      }
    },
    close(handle) { fn('kylin_audio_destroy')(handle); },
    process(handle, pcm, sampleRate = 16000, channels = 1, encoding = 0) {
      const input = memory.alloc(SIZES.buffer);
      const out = resultBlock();
      const bytes = inputBuffer(input, pcm, sampleRate, channels, encoding);
      try {
        check(fn('kylin_audio_process')(handle, input, out), 'kylin_audio_process');
        return takeResult(out);
      } finally {
        memory.free(bytes);
        memory.free(input);
        memory.free(out);
      }
    },
    processText(handle, text) {
      const value = cstr(text);
      const out = resultBlock();
      try {
        check(fn('kylin_audio_process_text')(handle, value.ptr, out),
          'kylin_audio_process_text');
        return takeResult(out);
      } finally {
        value.free();
        memory.free(out);
      }
    },
    openStream(capability, configJson = null) {
      const capabilityArg = cstr(capability);
      const config = configJson == null ? { ptr: 0, free() {} } : cstr(configJson);
      try {
        return withHandle('kylin_audio_stream_create(' + capability + ')',
          fn('kylin_audio_stream_create')(capabilityArg.ptr, config.ptr));
      } finally {
        capabilityArg.free();
        config.free();
      }
    },
    closeStream(handle) { fn('kylin_audio_stream_destroy')(handle); },
    streamFeed(handle, pcm, sampleRate = 16000, encoding = 0) {
      const input = memory.alloc(SIZES.buffer);
      const out = resultBlock();
      const bytes = inputBuffer(input, pcm, sampleRate, 1, encoding);
      try {
        check(fn('kylin_audio_stream_feed')(handle, input, out), 'kylin_audio_stream_feed');
        return takeResult(out);
      } finally {
        memory.free(bytes);
        memory.free(input);
        memory.free(out);
      }
    },
    streamFeedText(handle, text) {
      const value = cstr(text);
      const out = resultBlock();
      try {
        check(fn('kylin_audio_stream_feed_text')(handle, value.ptr, out),
          'kylin_audio_stream_feed_text');
        return takeResult(out);
      } finally {
        value.free();
        memory.free(out);
      }
    },
    streamFinalize(handle) {
      const out = resultBlock();
      try {
        check(fn('kylin_audio_stream_finalize')(handle, out), 'kylin_audio_stream_finalize');
        return takeResult(out);
      } finally {
        memory.free(out);
      }
    },

    // ----------------------------- TTS -----------------------------
    ttsCreate(configJson = null) {
      const config = configJson == null ? { ptr: 0, free() {} } : cstr(configJson);
      try { return withHandle('kylin_audio_tts_create', fn('kylin_audio_tts_create')(config.ptr)); }
      finally { config.free(); }
    },
    ttsSynthesize(handle, text) {
      const value = cstr(text);
      const out = resultBlock();
      try {
        check(fn('kylin_audio_tts_synthesize')(handle, value.ptr, out),
          'kylin_audio_tts_synthesize');
        return takeResult(out);
      } finally {
        value.free();
        memory.free(out);
      }
    },

    // ----------------------------- VAD -----------------------------
    vadCreate(configJson = null) {
      const config = configJson == null ? { ptr: 0, free() {} } : cstr(configJson);
      try { return withHandle('kylin_audio_vad_create', fn('kylin_audio_vad_create')(0, config.ptr)); }
      finally { config.free(); }
    },
    vadDestroy(handle) { fn('kylin_audio_vad_destroy')(handle); },
    /** Detect speech; returns [{start_ms, end_ms}] sample-index pairs. */
    vadDetect(handle, pcm, sampleRate = 16000, maxSegments = 64) {
      const samples = memory.writeBytes(pcm);
      const starts = memory.alloc(maxSegments * 8);
      const ends = memory.alloc(maxSegments * 8);
      try {
        const count = check(
          fn('kylin_audio_vad_detect')(handle, samples, pcm.length, sampleRate,
            starts, ends, maxSegments), 'kylin_audio_vad_detect');
        const segments = [];
        for (let i = 0; i < count; i += 1) {
          segments.push({ start_ms: i64(starts + i * 8), end_ms: i64(ends + i * 8) });
        }
        return segments;
      } finally {
        memory.free(samples);
        memory.free(starts);
        memory.free(ends);
      }
    },
    vadStreamCreate(configJson = null) {
      const config = configJson == null ? { ptr: 0, free() {} } : cstr(configJson);
      try {
        return withHandle('kylin_audio_vad_stream_create',
          fn('kylin_audio_vad_stream_create')(config.ptr));
      } finally { config.free(); }
    },
    vadStreamDestroy(handle) { fn('kylin_audio_vad_stream_destroy')(handle); },
    /** Feed PCM; returns (start,end) pairs with end = -1 for an open segment. */
    vadStreamFeed(handle, pcm, sampleRate = 16000, maxEvents = 128) {
      const samples = memory.writeBytes(pcm);
      const starts = memory.alloc(maxEvents * 8);
      const ends = memory.alloc(maxEvents * 8);
      try {
        const count = check(
          fn('kylin_audio_vad_stream_feed')(handle, samples,
            Math.floor(pcm.byteLength / 2), sampleRate, starts, ends, maxEvents),
          'kylin_audio_vad_stream_feed');
        const events = [];
        for (let i = 0; i < count; i += 1) {
          events.push([i64(starts + i * 8), i64(ends + i * 8)]);
        }
        return events;
      } finally {
        memory.free(samples);
        memory.free(starts);
        memory.free(ends);
      }
    },

    // ----------------------------- ASR -----------------------------
    create(modelPath = null, configJson = null) {
      const model = modelPath == null || modelPath === '' ? { ptr: 0, free() {} } : cstr(modelPath);
      const config = configJson == null ? { ptr: 0, free() {} } : cstr(configJson);
      try {
        return withHandle('kylin_audio_asr_create',
          fn('kylin_audio_asr_create')(model.ptr, config.ptr));
      } finally {
        model.free();
        config.free();
      }
    },
    destroy(handle) { fn('kylin_audio_asr_destroy')(handle); },
    asrProbe(backend) { return fn('kylin_audio_asr_probe')(backend); },
    /** Single-buffer recognition -> {text, confidence}. */
    recognize(handle, pcm, sampleRate = 16000, capacity = 4096) {
      const samples = memory.writeBytes(pcm);
      const text = memory.alloc(capacity);
      const confidence = memory.alloc(4);
      try {
        check(fn('kylin_audio_asr_recognize')(handle, samples, pcm.length, sampleRate,
          text, capacity, confidence), 'kylin_audio_asr_recognize');
        return { text: memory.readString(text), confidence: view().getFloat32(confidence, true) };
      } finally {
        memory.free(samples);
        memory.free(text);
        memory.free(confidence);
      }
    },
    /** VAD -> recognize each segment; merged text + timestamps. */
    recognizeStream(handle, pcm, sampleRate = 16000, capacity = 16384, maxSegments = 1024) {
      const samples = memory.writeBytes(pcm);
      const text = memory.alloc(capacity);
      const timestamps = memory.alloc(maxSegments * 8);
      const confidence = memory.alloc(4);
      try {
        check(fn('kylin_audio_asr_recognize_stream')(handle, samples, pcm.length, sampleRate,
          text, capacity, timestamps, maxSegments, confidence),
          'kylin_audio_asr_recognize_stream');
        const transcript = memory.readString(text);
        const count = transcript.length ? transcript.split(' ').length : 0;
        const stamps = [];
        for (let i = 0; i < count && i < maxSegments; i += 1) stamps.push(i64(timestamps + i * 8));
        return {
          text: transcript,
          timestampsMs: stamps,
          confidence: view().getFloat32(confidence, true),
        };
      } finally {
        memory.free(samples);
        memory.free(text);
        memory.free(timestamps);
        memory.free(confidence);
      }
    },
    /** V2 contract: segments + language + duration. */
    recognizeV2(handle, pcm, sampleRate = 16000, maxSegments = 256) {
      const samples = memory.writeBytes(pcm);
      const language = memory.alloc(64);
      const duration = memory.alloc(8);
      const segments = memory.alloc(maxSegments * SIZES.segment);
      try {
        const count = fn('kylin_audio_asr_recognize_v2')(handle, samples,
          pcm.length, sampleRate, language, 64, duration, segments, maxSegments);
        if (count < 0) throw new Error('kylin_audio_asr_recognize_v2 error ' + count + ': ' + lastError());
        const parts = readSegments(segments, count);
        return {
          fullText: parts.map((part) => part.text).join(' '),
          language: memory.readString(language),
          durationMs: i64(duration),
          segments: parts,
          count,
        };
      } finally {
        memory.free(samples);
        memory.free(language);
        memory.free(duration);
        memory.free(segments);
      }
    },
    asrStreamCreate(modelPath = null, configJson = null) {
      const model = modelPath == null || modelPath === '' ? { ptr: 0, free() {} } : cstr(modelPath);
      const config = configJson == null ? { ptr: 0, free() {} } : cstr(configJson);
      try {
        return withHandle('kylin_audio_asr_stream_create',
          fn('kylin_audio_asr_stream_create')(model.ptr, config.ptr));
      } finally {
        model.free();
        config.free();
      }
    },
    asrStreamDestroy(handle) { fn('kylin_audio_asr_stream_destroy')(handle); },
    asrStreamFeed(handle, pcm, sampleRate = 16000, capacity = 4096) {
      const samples = memory.writeBytes(pcm);
      const text = memory.alloc(capacity);
      try {
        check(fn('kylin_audio_asr_stream_feed')(handle, samples, pcm.length, sampleRate,
          text, capacity), 'kylin_audio_asr_stream_feed');
        return memory.readString(text);
      } finally {
        memory.free(samples);
        memory.free(text);
      }
    },
    asrStreamPartial(handle, capacity = 4096) {
      const text = memory.alloc(capacity);
      try {
        check(fn('kylin_audio_asr_stream_partial')(handle, text, capacity),
          'kylin_audio_asr_stream_partial');
        return memory.readString(text);
      } finally {
        memory.free(text);
      }
    },
    asrStreamFinalize(handle, maxSegments = 256) {
      const language = memory.alloc(64);
      const duration = memory.alloc(8);
      const segments = memory.alloc(maxSegments * SIZES.segment);
      try {
        const count = check(fn('kylin_audio_asr_stream_finalize')(handle, language, 64,
          duration, segments, maxSegments), 'kylin_audio_asr_stream_finalize');
        const parts = readSegments(segments, count);
        return {
          count,
          text: parts.map((part) => part.text).join(' '),
          segments: parts,
          language: memory.readString(language),
          durationMs: i64(duration),
        };
      } finally {
        memory.free(language);
        memory.free(duration);
        memory.free(segments);
      }
    },
  };
}

export { C_SYMBOLS, fn as exportedFunction };
