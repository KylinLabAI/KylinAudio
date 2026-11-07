// Thin Node binding for libkylin_audio (KylinAudio C ABI) via koffi.
// No recognition logic is reimplemented — every call delegates to the core
// (kylin-sdk-architecture.md §4). The binary is resolved at runtime from
// $KYLINAUDIO_LIB -> wrappers/node/vendor/<platform>/ -> system (§8).
'use strict';
const koffi = require('koffi');
const fs = require('fs');
const path = require('path');

function resolveLib() {
  if (process.env.KYLINAUDIO_LIB) return process.env.KYLINAUDIO_LIB;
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
  return libBase(); // system linker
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
const kylin_last_error = lib.func('int kylin_last_error(char*, int)');

function lastError() {
  const buf = Buffer.alloc(4096);
  kylin_last_error(buf, 4096);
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

module.exports = { Asr, lastError };
