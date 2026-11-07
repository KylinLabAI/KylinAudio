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
  return {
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

function lastError() {
  const buf = new Uint8Array(4096);
  mod.kylin_audio_last_error(buf, 4096);
  let n = 0; while (n < buf.length && buf[n]) n++;
  return new TextDecoder().decode(buf.subarray(0, n));
}

export { lastError };
