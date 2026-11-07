// Thin WASM binding for libkylin_audio (KylinAudio C ABI) for browser / edge runtimes.
//
// kylin-sdk-architecture.md §4: no recognition logic here — the core is compiled
// to wasm32 (emscripten) and loaded at runtime. This module is the JS glue that
// wires the exported C symbols to a JS-friendly API. The native (host-CPU)
// binding lives in ../node.
//
// The WASM binary + its .js glue are produced by `emcc` from the core and pulled
// into `vendor/` via KylinArtifacts (§8). Resolution order: $KYLINAUDIO_WASM ->
// vendor/ -> CDN.

let mod; // the emscripten module

export async function init(wasmUrl) {
  const url = wasmUrl || globalThis.KYLINAUDIO_WASM ||
    (await import('./vendor/kylin_audio.js')).default;
  mod = typeof url === 'function' ? await url() : await url;
  return api();
}

function api() {
  const Segment = mod.KylinSegment; // emscripten-exported struct layout
  // Unified API structs (same emscripten struct-export convention as Segment).
  const InputBuffer = mod.KylinAudioBuffer;
  const ResultBuffer = mod.KylinAudioResult;
  return {
    /** Capabilities JSON -> object ({"capabilities":[...],"engines":{...}}). */
    capabilities() { return JSON.parse(mod.kylin_audio_capabilities()); },
    probe(capability) { return mod.kylin_audio_probe(capability); },
    /** Unified handle ("vad" | "asr" | "tts"). */
    open(capability, configJson = null) {
      const h = mod.kylin_audio_create(capability, configJson);
      if (!h) throw new Error('kylin_audio_create(' + capability + ') failed: ' + lastError());
      return h;
    },
    close(h) { mod.kylin_audio_destroy(h); },
    /** Run one buffer; TTS input is UTF-8 text with encoding = 2. */
    process(h, data, sampleRate = 16000, channels = 1, encoding = 0) {
      const input = new InputBuffer();
      const heap = copyToHeap(data);
      input.data = heap.ptr;
      input.bytes = heap.bytes;
      input.sample_rate = sampleRate;
      input.channels = channels;
      input.encoding = encoding;
      const out = new ResultBuffer();
      try {
        check(mod.kylin_audio_process(h, input, out), 'kylin_audio_process');
        return takeResult(out);
      } finally {
        heap.free();
      }
    },
    processText(h, text) {
      const out = new ResultBuffer();
      check(mod.kylin_audio_process_text(h, text, out), 'kylin_audio_process_text');
      return takeResult(out);
    },
    /** Create a recognizer; modelPath '' => deterministic Demo backend. */
    create(modelPath = null, configJson = null) {
      const h = mod.kylin_audio_asr_create(modelPath, configJson);
      if (!h) throw new Error('kylin_audio_asr_create failed: ' + lastError());
      return h;
    },
    destroy(h) { mod.kylin_audio_asr_destroy(h); },
    recognizeV2(h, pcm, sampleRate, maxSegments = 256) {
      const lang = new Uint8Array(64);
      const dur = new BigInt64Array(1);
      const segs = new Array(maxSegments).fill(0).map(() => new Segment());
      const rc = mod.kylin_audio_asr_recognize_v2(
        h, Int16Array.from(pcm), pcm.length, sampleRate, lang, 64, dur, segs, maxSegments
      );
      if (rc < 0) throw new Error('kylin_audio_asr_recognize_v2 error ' + rc + ': ' + lastError());
      const segments = segs.slice(0, rc).map((s) => ({
        text: s.text, start_ms: Number(s.start_ms), end_ms: Number(s.end_ms), confidence: s.confidence,
      }));
      return { fullText: segments.map((s) => s.text).join(' '), language: '', durationMs: Number(dur[0]), segments };
    },
  };
}

/**
 * Copy bytes into the wasm heap: `KylinAudioBuffer.data` is a heap address,
 * not a JS typed array. Returns a no-op handle for empty input.
 */
function copyToHeap(data) {
  if (!data || !data.length) return { ptr: 0, bytes: 0, free() {} };
  // Copy the raw bytes: Uint8Array.from(Int16Array) would truncate samples.
  const bytes = ArrayBuffer.isView(data)
    ? new Uint8Array(data.buffer, data.byteOffset, data.byteLength)
    : Uint8Array.from(data);
  const ptr = mod._malloc(bytes.length);
  if (!ptr) throw new Error('kylin_audio: wasm heap allocation failed');
  mod.HEAPU8.set(bytes, ptr);
  return { ptr, bytes: bytes.length, free: () => mod._free(ptr) };
}

function check(rc, operation) {
  if (rc < 0) throw new Error(operation + ' error ' + rc + ': ' + lastError());
}

/** Read a pointer + length out of the wasm heap. */
function readMemory(ptr, length) {
  if (!ptr || !length) return new Uint8Array(0);
  return new Uint8Array(mod.HEAPU8.buffer, ptr, length).slice();
}

function readCString(ptr) {
  if (!ptr) return null;
  if (typeof mod.UTF8ToString === 'function') return mod.UTF8ToString(ptr);
  let n = 0;
  while (mod.HEAPU8[ptr + n]) n++;
  return new TextDecoder().decode(mod.HEAPU8.subarray(ptr, ptr + n));
}

/** Decode a `KylinAudioResult`, then release its core-owned buffers. */
function takeResult(out) {
  const result = {
    data: readMemory(out.data, out.bytes),
    text: readCString(out.text),
    metaJson: readCString(out.meta_json),
    sampleRate: out.sample_rate,
    channels: out.channels,
    encoding: out.encoding,
  };
  mod.kylin_audio_result_free(out);
  return result;
}

function lastError() {
  const buf = new Uint8Array(4096);
  mod.kylin_audio_last_error(buf, 4096);
  let n = 0; while (n < buf.length && buf[n]) n++;
  return new TextDecoder().decode(buf.subarray(0, n));
}

export { lastError };
