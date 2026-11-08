// sampleAnyJsLiteTest — E2E sample for the js-lite (emscripten WASM) surface.
//
// Host-independent cell: the artifact is the modularized `kylin_audio.js` +
// `kylin_audio.wasm` pair produced by `scripts/build.py build --platform
// wasm32`, and it runs on any host with Node.js — that is why the cell lives
// under `e2e/Any/JsLite` instead of a desktop platform directory.
//
// Implements every case in sdk-plan §5.2 and prints the JSON-lines contract from
// `e2e/contract.json`. The module is resolved at runtime:
//   --library <kylin_audio.wasm>  -> sibling `kylin_audio.js`
//   KYLINAUDIO_WASM               -> the `.js` glue (or the `.wasm`)
//   KYLINAUDIO_LIB                -> the `.wasm` the harness resolved
//
// Nothing above the C ABI is reimplemented here: every call goes through
// `wrappers/js-lite/index.mjs`, which marshals raw linear memory.

import crypto from 'node:crypto';
import fs from 'node:fs';
import path from 'node:path';
import { pathToFileURL } from 'node:url';

import { C_SYMBOLS, SIZES, exportedFunction, init, memory } from '../../../../wrappers/js-lite/index.mjs';

const SAMPLE_RATE = 16000;
const SILENCE = 8000;
const TONE = 12800;
const TOTAL = 28800;

const CASES = [
  'ABI-01', 'ABI-02', 'ABI-03', 'ABI-04', 'ABI-05',
  'FUNC-01', 'FUNC-02', 'FUNC-03', 'FUNC-04', 'FUNC-05', 'FUNC-06',
  'FUNC-07', 'FUNC-08', 'FUNC-09', 'FUNC-10', 'FUNC-11',
  'ERR-01', 'ERR-02', 'ERR-03', 'LIFE-01',
];

const ASR_CONFIG = '{"language":"zh"}';

let api;
let libraryPath = '';

function argument(name) {
  const index = process.argv.indexOf(name);
  if (index !== -1 && process.argv[index + 1]) return process.argv[index + 1];
  const prefixed = process.argv.find((value) => value.startsWith(name + '='));
  return prefixed ? prefixed.slice(name.length + 1) : '';
}

function resolveModule() {
  const explicit = argument('--library');
  const fromEnv = process.env.KYLINAUDIO_WASM || process.env.KYLINAUDIO_LIB || '';
  const target = explicit || fromEnv;
  if (!target) throw new Error('no wasm module: pass --library <kylin_audio.wasm> or set KYLINAUDIO_WASM');
  if (!fs.existsSync(target)) throw new Error('wasm module not found: ' + target);
  libraryPath = target;
  const glue = target.endsWith('.js') ? target : target.replace(/\.wasm$/, '.js');
  if (!fs.existsSync(glue)) throw new Error('the wasm module has no JS glue: ' + glue);
  return glue;
}

function fixture() {
  const pcm = new Int16Array(TOTAL);
  for (let i = 0; i < TONE; i += 1) {
    const value = Math.trunc(0.5 * Math.sin(2 * Math.PI * 440 * i / SAMPLE_RATE) * 32767);
    pcm[SILENCE + i] = value;
  }
  return pcm;
}

function pcmBytes(pcm) {
  return new Uint8Array(pcm.buffer, pcm.byteOffset, pcm.byteLength);
}

function ensure(condition, message) {
  if (!condition) throw new Error(message);
}

function quote(value) {
  return JSON.stringify(String(value));
}

function hex(buffer) {
  return crypto.createHash('sha256').update(Buffer.from(buffer)).digest('hex');
}

/** Raw call used where a case asserts the C contract itself (ERR-01/02/03). */
function raw(name, ...args) {
  return exportedFunction(name)(...args);
}

// ------------------------------- cases -------------------------------

function caseAbi01() {
  ensure(typeof api.capabilities === 'function', 'module not initialised');
  return `{"library":${quote(path.basename(libraryPath))},"loaded":true}`;
}

function caseAbi02() {
  const manifest = api.capabilities();
  ensure(Array.isArray(manifest.capabilities) && manifest.capabilities.length > 0,
    'capabilities() returned no capability array');
  return `{"manifest":${quote(JSON.stringify(manifest))},` +
    `"capabilities":${JSON.stringify(manifest.capabilities)},` +
    `"available":${JSON.stringify(manifest.available || [])}}`;
}

function caseAbi03() {
  const tts = api.probe('tts');
  const unknown = api.probe('bogus');
  ensure(tts === 0 && unknown === -2, 'unexpected probe results');
  return `{"tts":${tts},"unknown":${unknown}}`;
}

function caseAbi04() {
  const resolved = api.resolvedSymbols();
  const missing = C_SYMBOLS.filter((name) => !resolved.includes(name));
  ensure(missing.length === 0 && resolved.length === C_SYMBOLS.length,
    `resolved ${resolved.length} of ${C_SYMBOLS.length} symbols`);
  return `{"resolved":${resolved.length},"missing":[]}`;
}

function caseAbi05() {
  const value = memory.writeString('bogus');
  const handle = raw('kylin_audio_create', value, 0);
  memory.free(value);
  ensure(handle === 0, 'unknown capability unexpectedly created a handle');
  const first = api.lastError();
  ensure(first.length > 0, 'last_error was empty after a failed create');
  const buffer = memory.alloc(64);
  const rc = raw('kylin_audio_last_error', buffer, 64);
  const second = memory.readString(buffer);
  memory.free(buffer);
  ensure(rc === 1 && second === '', 'last_error did not clear');
  return `{"first":${quote(first)},"second_rc":${rc},"second":${quote(second)}}`;
}

function caseFunc01(pcm) {
  const handle = api.vadCreate();
  ensure(handle !== 0, 'kylin_audio_vad_create failed');
  let segments;
  try {
    segments = api.vadDetect(handle, pcm, SAMPLE_RATE, 64);
  } finally {
    api.vadDestroy(handle);
  }
  ensure(segments.length >= 1, 'VAD returned no segment');
  let previous = 0;
  for (const segment of segments) {
    ensure(segment.start_ms >= 0 && segment.start_ms < segment.end_ms &&
      segment.end_ms <= TOTAL && segment.start_ms >= previous, 'bad/non-monotonic VAD segment');
    previous = segment.end_ms;
  }
  return `{"segments":${JSON.stringify(segments.map((s) => [s.start_ms, s.end_ms]))},` +
    `"count":${segments.length}}`;
}

function caseFunc02(pcm) {
  const stream = api.vadStreamCreate();
  ensure(stream !== 0, 'kylin_audio_vad_stream_create failed');
  const bytes = pcmBytes(pcm);
  const events = [];
  try {
    events.push(...api.vadStreamFeed(stream, bytes.subarray(0, SILENCE * 2), SAMPLE_RATE, 128));
    events.push(...api.vadStreamFeed(stream,
      bytes.subarray(SILENCE * 2, (SILENCE + TONE) * 2), SAMPLE_RATE, 128));
    events.push(...api.vadStreamFeed(stream, bytes.subarray((SILENCE + TONE) * 2),
      SAMPLE_RATE, 128));
  } finally {
    api.vadStreamDestroy(stream);
  }
  let opened = false;
  let closed = false;
  let ordered = false;
  let previousStart = 0;
  for (const event of events) {
    ensure(event[0] >= previousStart && (event[1] === -1 || event[1] > event[0]),
      'VAD stream events are not monotonic');
    previousStart = event[0];
    if (event[1] === -1) opened = true;
    if (event[1] > 0) {
      closed = true;
      ordered = ordered || opened;
    }
  }
  ensure(opened && closed && ordered, 'expected an open segment followed by a closed one');
  return `{"events":${JSON.stringify(events)},"open":${opened},"closed":${closed}}`;
}

function caseFunc03(pcm) {
  const handle = api.create(null, ASR_CONFIG);
  ensure(handle !== 0, 'kylin_audio_asr_create failed');
  let recognized;
  try {
    recognized = api.recognize(handle, pcm, SAMPLE_RATE, 4096);
  } finally {
    api.destroy(handle);
  }
  ensure(recognized.text.indexOf('kylin-audio-demo://') === 0,
    'unexpected demo transcript: ' + recognized.text);
  ensure(recognized.confidence >= 0 && recognized.confidence <= 1, 'confidence outside [0,1]');
  return `{"text":${quote(recognized.text)},"confidence":${recognized.confidence.toFixed(6)}}`;
}

function caseFunc04(pcm) {
  const handle = api.create(null, ASR_CONFIG);
  ensure(handle !== 0, 'kylin_audio_asr_create failed');
  let recognized;
  try {
    recognized = api.recognizeStream(handle, pcm, SAMPLE_RATE, 16384, 1024);
  } finally {
    api.destroy(handle);
  }
  ensure(recognized.text.length > 0, 'segmented recognize returned no text');
  ensure(recognized.confidence >= 0 && recognized.confidence <= 1, 'confidence outside [0,1]');
  ensure(recognized.timestampsMs.length >= 1, 'segmented recognize returned no timestamps');
  return `{"text":${quote(recognized.text)},` +
    `"timestampsMs":${JSON.stringify(recognized.timestampsMs)},` +
    `"confidence":${recognized.confidence.toFixed(6)}}`;
}

function caseFunc05(pcm) {
  const handle = api.create(null, null);
  ensure(handle !== 0, 'kylin_audio_asr_create failed');
  let recognized;
  try {
    recognized = api.recognizeV2(handle, pcm, SAMPLE_RATE, 64);
  } finally {
    api.destroy(handle);
  }
  ensure(recognized.count >= 1 && recognized.count <= recognized.segments.length,
    'recognize_v2 returned a bad segment count');
  ensure(recognized.language.length > 0 && recognized.durationMs >= 0, 'bad language/duration');
  const payload = recognized.segments.map((segment) => {
    ensure(Buffer.byteLength(segment.text, 'utf8') <= 256, 'segment text exceeds cap');
    ensure(segment.start_ms >= 0 && segment.end_ms >= 0,
      'recognize_v2 returned a negative timestamp');
    return `{"text":${quote(segment.text)},"start_ms":${segment.start_ms},` +
      `"end_ms":${segment.end_ms},"confidence":${segment.confidence.toFixed(6)}}`;
  });
  return `{"fullText":${quote(recognized.fullText)},"language":${quote(recognized.language)},` +
    `"durationMs":${recognized.durationMs},"segments":[${payload.join(',')}],` +
    `"count":${recognized.count}}`;
}

function caseFunc06(pcm) {
  const stream = api.asrStreamCreate(null, null);
  ensure(stream !== 0, 'kylin_audio_asr_stream_create failed');
  let partial;
  let first;
  let second;
  try {
    api.asrStreamFeed(stream, pcm, SAMPLE_RATE, 4096);
    partial = api.asrStreamPartial(stream, 4096);
    first = api.asrStreamFinalize(stream, 64);
    api.asrStreamFeed(stream, pcm, SAMPLE_RATE, 4096);
    second = api.asrStreamFinalize(stream, 64);
  } finally {
    api.asrStreamDestroy(stream);
  }
  ensure(first.text.length > 0 && first.text === second.text && first.count > 0 && second.count > 0,
    'stream reuse produced a different transcript');
  ensure(partial.length === 0 || first.text.startsWith(partial) || partial.startsWith(first.text),
    'partial is neither a prefix nor a refinement of the final transcript');
  return `{"partial":${quote(partial)},"final":${quote(first.text)},` +
    `"segments":${first.count},"reused":true}`;
}

function caseFunc07() {
  const local = api.asrProbe(1);
  const unknown = api.asrProbe(99);
  ensure((local === 0 || local === 1) && unknown === -2, 'unexpected backend probes');
  return `{"local":${local},"unknown":${unknown}}`;
}

function ttsWav() {
  const handle = api.ttsCreate('{"engine":"tone"}');
  ensure(handle !== 0, 'kylin_audio_tts_create failed');
  let result;
  try {
    result = api.ttsSynthesize(handle, 'hello');
  } finally {
    api.close(handle);
  }
  ensure(result.data.length > 0, 'TTS synthesize returned no audio');
  return result;
}

function caseFunc08() {
  const result = ttsWav();
  const wav = result.data;
  ensure(wav.length >= 4 && Buffer.from(wav.subarray(0, 4)).toString('ascii') === 'RIFF',
    'TTS did not return a WAV payload');
  return `{"bytes":${wav.length},"sha256":"${hex(wav)}","head":"RIFF",` +
    `"sample_rate":${result.sampleRate},"channels":${result.channels},` +
    `"encoding":${result.encoding}}`;
}

function caseFunc09(pcm) {
  const vad = api.open('vad');
  ensure(vad !== 0, 'unified vad create failed');
  let vadResult;
  try {
    vadResult = api.process(vad, pcm, SAMPLE_RATE, 1, 0);
  } finally {
    api.close(vad);
  }
  ensure(vadResult.metaJson.length > 0, 'unified VAD returned no meta_json');

  const asr = api.open('asr', ASR_CONFIG);
  ensure(asr !== 0, 'unified asr create failed');
  let asrResult;
  try {
    asrResult = api.process(asr, pcm, SAMPLE_RATE, 1, 0);
  } finally {
    api.close(asr);
  }
  ensure(asrResult.text.length > 0, 'unified ASR returned no text');

  const tts = api.open('tts', '{"engine":"tone"}');
  ensure(tts !== 0, 'unified tts create failed');
  let ttsResult;
  try {
    ttsResult = api.processText(tts, 'hello');
  } finally {
    api.close(tts);
  }
  const head = Buffer.from(ttsResult.data.subarray(0, 4)).toString('ascii');
  ensure(head === 'RIFF', 'unified TTS returned no WAV');

  return `{"vad":0,"asr":0,"tts":0,"asr_text":${quote(asrResult.text)}}`;
}

function caseFunc10(pcm) {
  const ttsStream = api.openStream('tts', '{"engine":"tone"}');
  ensure(ttsStream !== 0, 'unified tts stream create failed');
  let feed;
  let final;
  try {
    feed = api.streamFeedText(ttsStream, 'hello');
    final = api.streamFinalize(ttsStream);
  } finally {
    api.closeStream(ttsStream);
  }
  const head = Buffer.from(feed.data.subarray(0, 4)).toString('ascii');
  ensure(head === 'RIFF', 'unified TTS stream returned no WAV');

  const asrStream = api.openStream('asr', ASR_CONFIG);
  ensure(asrStream !== 0, 'unified asr stream create failed');
  let asrFeed;
  let asrFinal;
  try {
    asrFeed = api.streamFeed(asrStream, pcm, SAMPLE_RATE, 0);
    asrFinal = api.streamFinalize(asrStream);
  } finally {
    api.closeStream(asrStream);
  }
  ensure(asrFeed.text.length > 0 && asrFinal.text.length > 0,
    'unified ASR stream lost its transcript');

  return `{"tts_feed_bytes":${feed.data.length},"tts_final_bytes":${final.data.length},` +
    `"asr_feed_text":${quote(asrFeed.text)},"asr_final_text":${quote(asrFinal.text)}}`;
}

function parseWav(wav) {
  if (wav.length < 44 || Buffer.from(wav.subarray(0, 4)).toString('ascii') !== 'RIFF' ||
    Buffer.from(wav.subarray(8, 12)).toString('ascii') !== 'WAVE') {
    return null;
  }
  const buffer = Buffer.from(wav);
  let offset = 12;
  let sampleRate = 0;
  let channels = 0;
  let pcm = null;
  while (offset + 8 <= buffer.length) {
    const id = buffer.subarray(offset, offset + 4).toString('ascii');
    const size = buffer.readUInt32LE(offset + 4);
    const body = offset + 8;
    if (body + size > buffer.length) return null;
    if (id === 'fmt ' && size >= 16) {
      channels = buffer.readUInt16LE(body + 2);
      sampleRate = buffer.readUInt32LE(body + 4);
    } else if (id === 'data') {
      pcm = new Int16Array(size / 2);
      for (let i = 0; i < pcm.length; i += 1) pcm[i] = buffer.readInt16LE(body + 2 * i);
    }
    offset = body + size + (size & 1);
  }
  return pcm ? { sampleRate, channels, pcm } : null;
}

function caseFunc11() {
  const parsed = parseWav(ttsWav().data);
  ensure(parsed !== null, 'TTS WAV did not parse');
  ensure(parsed.sampleRate === SAMPLE_RATE && parsed.channels === 1, 'unexpected WAV format');
  const handle = api.vadCreate();
  ensure(handle !== 0, 'kylin_audio_vad_create failed');
  let segments;
  try {
    segments = api.vadDetect(handle, parsed.pcm, SAMPLE_RATE, 64);
  } finally {
    api.vadDestroy(handle);
  }
  ensure(segments.length >= 1, 'VAD found no segment in the synthesized WAV');
  return `{"wav_parsed":true,"sample_rate":${parsed.sampleRate},"segments":${segments.length}}`;
}

function caseErr01() {
  const value = memory.writeString('bogus');
  const handle = raw('kylin_audio_create', value, 0);
  memory.free(value);
  ensure(handle === 0, 'unknown capability unexpectedly created a handle');
  const message = api.lastError();
  ensure(message.length > 0, 'last_error was empty after a failed create');
  return `{"handle":false,"error":${quote(message)}}`;
}

function caseErr02(pcm) {
  const handle = api.open('asr', ASR_CONFIG);
  ensure(handle !== 0, 'unified asr create failed');
  const result = memory.alloc(SIZES.result);
  const nullRc = raw('kylin_audio_process', handle, 0, result);
  memory.free(result);

  const asr = api.create(null, null);
  ensure(asr !== 0, 'kylin_audio_asr_create failed');
  const samples = memory.writeBytes(pcm);
  const language = memory.alloc(64);
  const duration = memory.alloc(8);
  const segments = memory.alloc(SIZES.segment);
  const capacityRc = raw('kylin_audio_asr_recognize_v2', asr, samples, pcm.length,
    SAMPLE_RATE, language, 64, duration, segments, -1);
  memory.free(samples);
  memory.free(language);
  memory.free(duration);
  memory.free(segments);
  api.destroy(asr);

  const usable = api.process(handle, pcm, SAMPLE_RATE, 1, 0);
  const ok = usable.text.length > 0;
  api.close(handle);

  ensure(nullRc === -2, 'process(NULL buffer) did not return -2');
  ensure(capacityRc === -2, 'recognize_v2 with a negative capacity did not return -2');
  ensure(ok, 'handle was not usable after invalid arguments');
  return `{"process_null":${nullRc},"v2_bad_capacity":${capacityRc},"usable":true}`;
}

function caseErr03() {
  api.close(0);
  const result = memory.alloc(SIZES.result);
  raw('kylin_audio_result_free', result);
  memory.free(result);
  return `{"destroy_null":"ok","result_free_zeroed":"ok"}`;
}

function caseLife01(pcm) {
  for (let i = 0; i < 100; i += 1) {
    for (const capability of ['vad', 'asr', 'tts']) {
      const handle = api.open(capability);
      ensure(handle !== 0, 'create failed for ' + capability);
      if (capability === 'vad') {
        api.process(handle, pcm, SAMPLE_RATE, 1, 0);
      }
      api.close(handle);
    }
  }
  ensure(api.capabilities().capabilities.length > 0, 'capabilities() returned nothing');
  ensure(api.lastError() === '', 'last_error did not clear after stress lifecycle');
  return `{"iterations":100,"capabilities":${JSON.stringify(api.capabilities().capabilities)}}`;
}

const handlers = {
  'ABI-01': caseAbi01,
  'ABI-02': caseAbi02,
  'ABI-03': caseAbi03,
  'ABI-04': caseAbi04,
  'ABI-05': caseAbi05,
  'FUNC-01': caseFunc01,
  'FUNC-02': caseFunc02,
  'FUNC-03': caseFunc03,
  'FUNC-04': caseFunc04,
  'FUNC-05': caseFunc05,
  'FUNC-06': caseFunc06,
  'FUNC-07': caseFunc07,
  'FUNC-08': caseFunc08,
  'FUNC-09': caseFunc09,
  'FUNC-10': caseFunc10,
  'FUNC-11': caseFunc11,
  'ERR-01': caseErr01,
  'ERR-02': caseErr02,
  'ERR-03': caseErr03,
  'LIFE-01': caseLife01,
};

async function main() {
  try {
    const glue = resolveModule();
    const factory = (await import(pathToFileURL(glue).href)).default;
    api = await init(factory);
  } catch (error) {
    process.stderr.write('sampleAnyJsLiteTest: ' + error.message + '\n');
    process.exit(1);
  }
  const pcm = fixture();
  let failed = 0;
  for (const id of CASES) {
    try {
      const detail = handlers[id](pcm);
      process.stdout.write(`{"case":${quote(id)},"status":"pass","detail":${detail}}\n`);
    } catch (error) {
      failed += 1;
      process.stdout.write(`{"case":${quote(id)},"status":"fail","detail":{"error":${quote(error.message)}}}\n`);
    }
  }
  const ok = failed === 0;
  process.stdout.write(`{"ok":${ok},"cases":${CASES.length},"failed":${failed},"skipped":0}\n`);
  if (!ok) process.exitCode = 1;
}

main();
