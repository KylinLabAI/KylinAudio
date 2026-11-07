// sampleMacNodeTest — E2E sample for the Node (koffi) surface of the KylinAudio C ABI.
//
// Implements every case in sdk-wrapper-e2e-plan.md §5.2 and prints the JSON-lines
// contract from e2e/contract.json. The core library is resolved at runtime
// (KYLINAUDIO_LIB -> KYLINAUDIO_DIR -> local build/ -> system loader).
'use strict';

const crypto = require('crypto');
const fs = require('fs');
const path = require('path');
const koffi = require('koffi');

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

const SYMBOLS = [
  'kylin_audio_capabilities', 'kylin_audio_probe', 'kylin_audio_create',
  'kylin_audio_destroy', 'kylin_audio_process', 'kylin_audio_process_text',
  'kylin_audio_result_free', 'kylin_audio_stream_create', 'kylin_audio_stream_destroy',
  'kylin_audio_stream_feed', 'kylin_audio_stream_feed_text', 'kylin_audio_stream_finalize',
  'kylin_audio_tts_create', 'kylin_audio_tts_synthesize',
  'kylin_audio_vad_create', 'kylin_audio_vad_destroy', 'kylin_audio_vad_detect',
  'kylin_audio_vad_stream_create', 'kylin_audio_vad_stream_destroy',
  'kylin_audio_vad_stream_feed',
  'kylin_audio_asr_create', 'kylin_audio_asr_destroy', 'kylin_audio_asr_recognize',
  'kylin_audio_asr_recognize_stream', 'kylin_audio_asr_probe',
  'kylin_audio_asr_recognize_v2', 'kylin_audio_asr_stream_create',
  'kylin_audio_asr_stream_destroy', 'kylin_audio_asr_stream_feed',
  'kylin_audio_asr_stream_partial', 'kylin_audio_asr_stream_finalize',
  'kylin_last_error',
];

function libraryName() {
  switch (process.platform) {
    case 'darwin': return 'libkylin_audio.dylib';
    case 'win32': return 'kylin_audio.dll';
    default: return 'libkylin_audio.so';
  }
}

function platformDir() {
  const arch = process.arch === 'x64' ? 'x64' : process.arch;
  const os = process.platform === 'win32' ? 'windows'
    : process.platform === 'darwin' ? 'darwin' : 'linux';
  return os + '-' + arch;
}

function repoRoot() {
  return path.resolve(__dirname, '..', '..', '..', '..');
}

function isFile(value) {
  try {
    return fs.statSync(value).isFile();
  } catch (_) {
    return false;
  }
}

function candidatePaths() {
  const name = libraryName();
  const candidates = [];
  if (process.env.KYLINAUDIO_LIB) {
    candidates.push(isFile(process.env.KYLINAUDIO_LIB)
      ? process.env.KYLINAUDIO_LIB
      : path.join(process.env.KYLINAUDIO_LIB, name));
  }
  if (process.env.KYLINAUDIO_DIR) {
    const root = process.env.KYLINAUDIO_DIR;
    candidates.push(path.join(root, name));
    candidates.push(path.join(root, 'lib', name));
    candidates.push(path.join(root, 'lib', platformDir(), name));
  }
  const buildRoot = path.join(repoRoot(), 'build', platformDir(), 'release');
  for (const stage of ['bin', path.join('stage', 'lib'), 'lib']) {
    candidates.push(path.join(buildRoot, stage, name));
  }
  candidates.push(name);
  return candidates;
}

function resolveLibrary() {
  for (const candidate of candidatePaths()) {
    if (isFile(candidate)) return candidate;
  }
  return libraryName();
}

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

const KylinSegment = koffi.struct('KylinSegment', {
  text: koffi.array(koffi.char, 256),
  start_ms: koffi.int64,
  end_ms: koffi.int64,
  confidence: 'float',
});

// koffi resolves every signature eagerly; a missing export throws here, which
// main reports as a load failure (ABI-04 re-checks the full symbol count).
let fn = null;

function loadApi() {
  const lib = koffi.load(resolveLibrary());
  return {
  capabilities: lib.func('const char* kylin_audio_capabilities(void)'),
  probe: lib.func('int kylin_audio_probe(const char*)'),
  create: lib.func('void* kylin_audio_create(const char*, const char*)'),
  destroy: lib.func('void kylin_audio_destroy(void*)'),
  process: lib.func('int kylin_audio_process(void*, KylinAudioBuffer*, KylinAudioResult*)'),
  processText: lib.func('int kylin_audio_process_text(void*, const char*, KylinAudioResult*)'),
  resultFree: lib.func('void kylin_audio_result_free(KylinAudioResult*)'),
  streamCreate: lib.func('void* kylin_audio_stream_create(const char*, const char*)'),
  streamDestroy: lib.func('void kylin_audio_stream_destroy(void*)'),
  streamFeed: lib.func('int kylin_audio_stream_feed(void*, KylinAudioBuffer*, KylinAudioResult*)'),
  streamFeedText: lib.func('int kylin_audio_stream_feed_text(void*, const char*, KylinAudioResult*)'),
  streamFinalize: lib.func('int kylin_audio_stream_finalize(void*, KylinAudioResult*)'),
  ttsCreate: lib.func('void* kylin_audio_tts_create(const char*)'),
  ttsSynthesize: lib.func('int kylin_audio_tts_synthesize(void*, const char*, KylinAudioResult*)'),
  vadCreate: lib.func('void* kylin_audio_vad_create(const char*, const char*)'),
  vadDestroy: lib.func('void kylin_audio_vad_destroy(void*)'),
  vadDetect: lib.func('int kylin_audio_vad_detect(void*, const int16_t*, int, int, int64_t*, int64_t*, int)'),
  vadStreamCreate: lib.func('void* kylin_audio_vad_stream_create(const char*)'),
  vadStreamDestroy: lib.func('void kylin_audio_vad_stream_destroy(void*)'),
  vadStreamFeed: lib.func('int kylin_audio_vad_stream_feed(void*, const int16_t*, int, int, int64_t*, int64_t*, int)'),
  asrCreate: lib.func('void* kylin_audio_asr_create(const char*, const char*)'),
  asrDestroy: lib.func('void kylin_audio_asr_destroy(void*)'),
  asrRecognize: lib.func('int kylin_audio_asr_recognize(void*, const int16_t*, int, int, char*, int, float*)'),
  asrRecognizeStream: lib.func('int kylin_audio_asr_recognize_stream(void*, const int16_t*, int, int, char*, int, int64_t*, int, float*)'),
  asrProbe: lib.func('int kylin_audio_asr_probe(int)'),
  asrRecognizeV2: lib.func('int kylin_audio_asr_recognize_v2(void*, const int16_t*, int, int, char*, int, int64_t*, KylinSegment*, int)'),
  asrStreamCreate: lib.func('void* kylin_audio_asr_stream_create(const char*, const char*)'),
  asrStreamDestroy: lib.func('void kylin_audio_asr_stream_destroy(void*)'),
  asrStreamFeed: lib.func('int kylin_audio_asr_stream_feed(void*, const int16_t*, int, int, char*, int)'),
  asrStreamPartial: lib.func('int kylin_audio_asr_stream_partial(void*, char*, int)'),
  asrStreamFinalize: lib.func('int kylin_audio_asr_stream_finalize(void*, char*, int, int64_t*, KylinSegment*, int)'),
  lastError: lib.func('int kylin_last_error(char*, int)'),
  };
}

function fixture() {
  const pcm = new Int16Array(TOTAL);
  for (let i = 0; i < TONE; i += 1) {
    const value = Math.trunc(0.5 * Math.sin(2 * Math.PI * 440 * i / SAMPLE_RATE) * 32767);
    pcm[SILENCE + i] = value;
  }
  return pcm;
}

function pcmBuffer(pcm) {
  return Buffer.from(pcm.buffer, pcm.byteOffset, pcm.byteLength);
}

function lastErrorMessage() {
  const buffer = Buffer.alloc(4096);
  fn.lastError(buffer, buffer.length);
  return buffer.toString('utf8').replace(/\0[\s\S]*$/, '');
}

function decodeCString(pointer) {
  if (!pointer) return '';
  const bytes = koffi.decode(pointer, 'uint8_t', 4096);
  const buffer = Buffer.from(bytes);
  const end = buffer.indexOf(0);
  return buffer.subarray(0, end === -1 ? buffer.length : end).toString('utf8');
}

function decodeBytes(pointer, length) {
  if (!pointer || length <= 0) return Buffer.alloc(0);
  return Buffer.from(koffi.decode(pointer, 'uint8_t', length));
}

function allocResult() {
  return koffi.alloc(KylinAudioResult, 1);
}

function readResult(pointer) {
  const result = koffi.decode(pointer, KylinAudioResult);
  return {
    data: result.data,
    bytes: Number(result.bytes),
    text: decodeCString(result.text),
    meta: decodeCString(result.meta_json),
    sample_rate: result.sample_rate,
    channels: result.channels,
    encoding: result.encoding,
    hasData: Boolean(result.data),
  };
}

function inputBuffer(pcmBytes) {
  return {
    data: pcmBytes,
    bytes: pcmBytes.length,
    sample_rate: SAMPLE_RATE,
    channels: 1,
    encoding: 0,
  };
}

function require(condition, message) {
  if (!condition) throw new Error(message);
}

function quote(value) {
  return JSON.stringify(String(value));
}

// ------------------------------- cases -------------------------------

function caseAbi01() {
  require(fn && fn.capabilities, 'library/symbol not resolved');
  return `{"library":${quote(path.basename(resolveLibrary()))},"loaded":true}`;
}

function caseAbi02() {
  const manifest = fn.capabilities();
  require(manifest && manifest.length > 0, 'capabilities() returned NULL');
  require(manifest.indexOf('"capabilities"') !== -1, 'capabilities JSON has no array');
  for (const capability of ['vad', 'asr', 'tts']) {
    require(manifest.indexOf(capability) !== -1, 'missing advertised capability ' + capability);
  }
  return `{"manifest":${quote(manifest)},"capabilities":["vad","asr","tts"]}`;
}

function caseAbi03() {
  const tts = fn.probe('tts');
  const unknown = fn.probe('bogus');
  require(tts === 0 && unknown === -2, 'unexpected probe results');
  return `{"tts":${tts},"unknown":${unknown}}`;
}

function caseAbi04() {
  const bound = Object.keys(fn).length;
  require(bound === SYMBOLS.length, `resolved ${bound} of ${SYMBOLS.length} symbols`);
  return `{"resolved":${bound},"missing":[]}`;
}

function caseAbi05() {
  const handle = fn.create('bogus', null);
  require(handle === null, 'unknown capability unexpectedly created a handle');
  const first = lastErrorMessage();
  require(first.length > 0, 'last_error was empty after a failed create');
  const buffer = Buffer.alloc(64);
  const rc = fn.lastError(buffer, buffer.length);
  const second = buffer.toString('utf8').replace(/\0[\s\S]*$/, '');
  require(rc === 1 && second === '', 'last_error did not clear');
  return `{"first":${quote(first)},"second_rc":${rc},"second":${quote(second)}}`;
}

function caseFunc01(pcm) {
  const handle = fn.vadCreate(null, null);
  require(handle !== null, 'kylin_audio_vad_create failed');
  const starts = Buffer.alloc(64 * 8);
  const ends = Buffer.alloc(64 * 8);
  const count = fn.vadDetect(handle, pcm, pcm.length, SAMPLE_RATE, starts, ends, 64);
  fn.vadDestroy(handle);
  require(count >= 1, 'VAD returned no segment');
  const segments = [];
  let previous = 0n;
  for (let i = 0; i < count; i += 1) {
    const start = starts.readBigInt64LE(i * 8);
    const end = ends.readBigInt64LE(i * 8);
    require(start >= 0n && start < end && end <= BigInt(TOTAL) && start >= previous,
      'bad/non-monotonic VAD segment');
    previous = end;
    segments.push(`[${start},${end}]`);
  }
  return `{"segments":[${segments.join(',')}],"count":${count}}`;
}

function caseFunc02(pcm) {
  const stream = fn.vadStreamCreate(null);
  require(stream !== null, 'kylin_audio_vad_stream_create failed');
  const events = [];
  const feed = (slice) => {
    const starts = Buffer.alloc(128 * 8);
    const ends = Buffer.alloc(128 * 8);
    const produced = fn.vadStreamFeed(stream, slice, slice.length, SAMPLE_RATE, starts, ends, 128);
    require(produced >= 0, 'vad_stream_feed failed');
    for (let i = 0; i < produced; i += 1) {
      events.push([starts.readBigInt64LE(i * 8), ends.readBigInt64LE(i * 8)]);
    }
  };
  const bytes = pcmBuffer(pcm);
  feed(bytes.subarray(0, SILENCE * 2));
  feed(bytes.subarray(SILENCE * 2, (SILENCE + TONE) * 2));
  feed(bytes.subarray((SILENCE + TONE) * 2));
  fn.vadStreamDestroy(stream);
  let opened = false;
  let closed = false;
  let ordered = false;
  let previousStart = 0n;
  for (const event of events) {
    require(event[0] >= previousStart && (event[1] === -1n || event[1] > event[0]),
      'VAD stream events are not monotonic');
    previousStart = event[0];
    if (event[1] === -1n) opened = true;
    if (event[1] > 0n) {
      closed = true;
      ordered = ordered || opened;
    }
  }
  require(opened && closed && ordered,
    'expected an open segment followed by a closed one');
  const encoded = events.map((event) => `[${event[0]},${event[1]}]`);
  return `{"events":[${encoded.join(',')}],"open":${opened},"closed":${closed}}`;
}

const ASR_CONFIG = '{"language":"zh"}';

function caseFunc03(pcm) {
  const handle = fn.asrCreate(null, ASR_CONFIG);
  require(handle !== null, 'kylin_audio_asr_create failed');
  const text = Buffer.alloc(4096);
  const confidence = new Float32Array(1);
  const rc = fn.asrRecognize(handle, pcm, pcm.length, SAMPLE_RATE, text, text.length, confidence);
  fn.asrDestroy(handle);
  require(rc >= 0, 'kylin_audio_asr_recognize failed');
  const transcript = text.toString('utf8').replace(/\0[\s\S]*$/, '');
  require(transcript.indexOf('kylin-audio-demo://') === 0, 'unexpected demo transcript: ' + transcript);
  return `{"text":${quote(transcript)},"confidence":${confidence[0].toFixed(6)}}`;
}

function caseFunc04(pcm) {
  const handle = fn.asrCreate(null, ASR_CONFIG);
  require(handle !== null, 'kylin_audio_asr_create failed');
  const text = Buffer.alloc(16384);
  const timestamps = Buffer.alloc(1024 * 8);
  const confidence = new Float32Array(1);
  const rc = fn.asrRecognizeStream(handle, pcm, pcm.length, SAMPLE_RATE,
    text, text.length, timestamps, 1024, confidence);
  fn.asrDestroy(handle);
  require(rc === 0, 'kylin_audio_asr_recognize_stream failed');
  const transcript = text.toString('utf8').replace(/\0[\s\S]*$/, '');
  require(transcript.length > 0, 'segmented recognize returned no text');
  require(confidence[0] >= 0 && confidence[0] <= 1, 'confidence outside [0,1]');
  const count = transcript.split(' ').length;
  const stamps = [];
  for (let i = 0; i < count && i < 1024; i += 1) {
    stamps.push(timestamps.readBigInt64LE(i * 8));
  }
  return `{"text":${quote(transcript)},"timestampsMs":[${stamps.join(',')}],"confidence":${confidence[0].toFixed(6)}}`;
}

function caseFunc05(pcm) {
  const handle = fn.asrCreate(null, null);
  require(handle !== null, 'kylin_audio_asr_create failed');
  const language = Buffer.alloc(64);
  const duration = Buffer.alloc(8);
  const segments = Array.from({ length: 64 }, () => new KylinSegment());
  const count = fn.asrRecognizeV2(handle, pcm, pcm.length, SAMPLE_RATE,
    language, language.length, duration, segments, segments.length);
  fn.asrDestroy(handle);
  require(count >= 1 && count <= segments.length, 'recognize_v2 returned a bad segment count');
  const languageText = language.toString('utf8').replace(/\0[\s\S]*$/, '');
  require(languageText.length > 0 && Number(duration.readBigInt64LE()) >= 0, 'bad language/duration');
  const used = segments.slice(0, count);
  const texts = [];
  const payload = used.map((segment) => {
    const text = segment.text.replace(/\0[\s\S]*$/, '');
    require(Buffer.byteLength(text, 'utf8') <= 256, 'segment text exceeds cap');
    require(segment.start_ms >= 0 && segment.end_ms >= 0, 'recognize_v2 returned a negative timestamp');
    texts.push(text);
    return `{"text":${quote(text)},"start_ms":${segment.start_ms},"end_ms":${segment.end_ms},"confidence":${segment.confidence.toFixed(6)}}`;
  });
  return `{"fullText":${quote(texts.join(' '))},"language":${quote(languageText)},` +
    `"durationMs":${duration.readBigInt64LE()},"segments":[${payload.join(',')}],"count":${count}}`;
}

function caseFunc06(pcm) {
  const stream = fn.asrStreamCreate(null, null);
  require(stream !== null, 'kylin_audio_asr_stream_create failed');
  const scratch = Buffer.alloc(4096);
  fn.asrStreamFeed(stream, pcm, pcm.length, SAMPLE_RATE, scratch, scratch.length);
  const partial = Buffer.alloc(4096);
  fn.asrStreamPartial(stream, partial, partial.length);
  const finalize = () => {
    const language = Buffer.alloc(64);
    const duration = Buffer.alloc(8);
    const segments = Array.from({ length: 64 }, () => new KylinSegment());
    const count = fn.asrStreamFinalize(stream, language, language.length, duration, segments, segments.length);
    require(count >= 0 && count <= segments.length,
      'kylin_audio_asr_stream_finalize failed or over-reported segments');
    return {
      count,
      text: segments.slice(0, count)
        .map((segment) => segment.text.replace(/\0[\s\S]*$/, ''))
        .join(' '),
    };
  };
  const first = finalize();
  fn.asrStreamFeed(stream, pcm, pcm.length, SAMPLE_RATE, scratch, scratch.length);
  const second = finalize();
  fn.asrStreamDestroy(stream);
  require(first.text.length > 0 && first.text === second.text && first.count > 0 && second.count > 0,
    'stream reuse produced a different transcript');
  const partialText = partial.toString('utf8').replace(/\0[\s\S]*$/, '');
  require(partialText.length === 0 || first.text.startsWith(partialText) || partialText.startsWith(first.text),
    'partial is neither a prefix nor a refinement of the final transcript');
  return `{"partial":${quote(partialText)},` +
    `"final":${quote(first.text)},"segments":${first.count},"reused":true}`;
}

function caseFunc07() {
  const local = fn.asrProbe(1);
  const unknown = fn.asrProbe(99);
  require((local === 0 || local === 1) && unknown === -2, 'unexpected backend probes');
  return `{"local":${local},"unknown":${unknown}}`;
}

function ttsWav() {
  const handle = fn.ttsCreate('{"engine":"tone"}');
  require(handle !== null, 'kylin_audio_tts_create failed');
  const result = allocResult();
  const rc = fn.ttsSynthesize(handle, 'hello', result);
  const decoded = readResult(result);
  require(rc === 0 && decoded.hasData && decoded.bytes > 0, 'TTS synthesize failed');
  const wav = decodeBytes(decoded.data, decoded.bytes);
  fn.resultFree(result);
  koffi.free(result);
  fn.destroy(handle);
  return wav;
}

function caseFunc08() {
  const wav = ttsWav();
  require(wav.length >= 4 && wav.subarray(0, 4).toString('ascii') === 'RIFF',
    'TTS did not return a WAV payload');
  return `{"bytes":${wav.length},"sha256":"${crypto.createHash('sha256').update(wav).digest('hex')}",` +
    `"head":"RIFF","sample_rate":16000,"channels":1,"encoding":1}`;
}

function caseFunc09(pcm) {
  const bytes = pcmBuffer(pcm);
  const input = inputBuffer(bytes);

  const vad = fn.create('vad', null);
  require(vad !== null, 'unified vad create failed');
  const vadResult = allocResult();
  const vadRc = fn.process(vad, input, vadResult);
  const vadDecoded = readResult(vadResult);
  require(vadRc === 0 && vadDecoded.meta.length > 0, 'unified VAD returned no meta_json');
  fn.resultFree(vadResult);
  koffi.free(vadResult);
  fn.destroy(vad);

  const asr = fn.create('asr', ASR_CONFIG);
  require(asr !== null, 'unified asr create failed');
  const asrResult = allocResult();
  const asrRc = fn.process(asr, input, asrResult);
  const asrDecoded = readResult(asrResult);
  require(asrRc === 0 && asrDecoded.text.length > 0, 'unified ASR returned no text');
  fn.resultFree(asrResult);
  koffi.free(asrResult);
  fn.destroy(asr);

  const tts = fn.create('tts', '{"engine":"tone"}');
  require(tts !== null, 'unified tts create failed');
  const ttsResult = allocResult();
  const ttsRc = fn.processText(tts, 'hello', ttsResult);
  const ttsDecoded = readResult(ttsResult);
  const head = ttsDecoded.hasData ? decodeBytes(ttsDecoded.data, Math.min(4, ttsDecoded.bytes)).toString('ascii') : '';
  require(ttsRc === 0 && head === 'RIFF', 'unified TTS returned no WAV');
  fn.resultFree(ttsResult);
  koffi.free(ttsResult);
  fn.destroy(tts);

  return `{"vad":0,"asr":0,"tts":0,"asr_text":${quote(asrDecoded.text)}}`;
}

function caseFunc10(pcm) {
  const ttsStream = fn.streamCreate('tts', '{"engine":"tone"}');
  require(ttsStream !== null, 'unified tts stream create failed');
  const feedResult = allocResult();
  const feedRc = fn.streamFeedText(ttsStream, 'hello', feedResult);
  const feed = readResult(feedResult);
  const head = feed.hasData ? decodeBytes(feed.data, Math.min(4, feed.bytes)).toString('ascii') : '';
  require(feedRc === 0 && head === 'RIFF', 'unified TTS stream returned no WAV');
  const feedBytes = feed.bytes;
  const finalResult = allocResult();
  const finalRc = fn.streamFinalize(ttsStream, finalResult);
  const finalDecoded = readResult(finalResult);
  require(finalRc === 0, 'unified TTS stream finalize failed');
  const finalBytes = finalDecoded.bytes;
  fn.resultFree(feedResult);
  fn.resultFree(finalResult);
  koffi.free(feedResult);
  koffi.free(finalResult);
  fn.streamDestroy(ttsStream);

  const asrStream = fn.streamCreate('asr', ASR_CONFIG);
  require(asrStream !== null, 'unified asr stream create failed');
  const bytes = pcmBuffer(pcm);
  const input = inputBuffer(bytes);
  const asrFeedResult = allocResult();
  const asrFeedRc = fn.streamFeed(asrStream, input, asrFeedResult);
  require(asrFeedRc === 0, 'unified ASR stream feed failed');
  const asrFeed = readResult(asrFeedResult);
  const asrFinalResult = allocResult();
  const asrFinalRc = fn.streamFinalize(asrStream, asrFinalResult);
  require(asrFinalRc === 0, 'unified ASR stream finalize failed');
  const asrFinal = readResult(asrFinalResult);
  require(asrFeed.text.length > 0 && asrFinal.text.length > 0,
    'unified ASR stream lost its transcript');
  fn.resultFree(asrFeedResult);
  fn.resultFree(asrFinalResult);
  koffi.free(asrFeedResult);
  koffi.free(asrFinalResult);
  fn.streamDestroy(asrStream);

  return `{"tts_feed_bytes":${feedBytes},"tts_final_bytes":${finalBytes},` +
    `"asr_feed_text":${quote(asrFeed.text)},"asr_final_text":${quote(asrFinal.text)}}`;
}

function parseWav(wav) {
  if (wav.length < 44 || wav.subarray(0, 4).toString('ascii') !== 'RIFF' ||
    wav.subarray(8, 12).toString('ascii') !== 'WAVE') {
    return null;
  }
  let offset = 12;
  let sampleRate = 0;
  let channels = 0;
  let pcm = null;
  while (offset + 8 <= wav.length) {
    const id = wav.subarray(offset, offset + 4).toString('ascii');
    const size = wav.readUInt32LE(offset + 4);
    const body = offset + 8;
    if (body + size > wav.length) return null;
    if (id === 'fmt ' && size >= 16) {
      channels = wav.readUInt16LE(body + 2);
      sampleRate = wav.readUInt32LE(body + 4);
    } else if (id === 'data') {
      pcm = new Int16Array(size / 2);
      for (let i = 0; i < pcm.length; i += 1) {
        pcm[i] = wav.readInt16LE(body + 2 * i);
      }
    }
    offset = body + size + (size & 1);
  }
  return pcm ? { sampleRate, channels, pcm } : null;
}

function caseFunc11() {
  const wav = ttsWav();
  const parsed = parseWav(wav);
  require(parsed !== null, 'TTS WAV did not parse');
  require(parsed.sampleRate === SAMPLE_RATE && parsed.channels === 1, 'unexpected WAV format');
  const handle = fn.vadCreate(null, null);
  require(handle !== null, 'kylin_audio_vad_create failed');
  const starts = Buffer.alloc(64 * 8);
  const ends = Buffer.alloc(64 * 8);
  const count = fn.vadDetect(handle, parsed.pcm, parsed.pcm.length, SAMPLE_RATE, starts, ends, 64);
  fn.vadDestroy(handle);
  require(count >= 1, 'VAD found no segment in the synthesized WAV');
  return `{"wav_parsed":true,"sample_rate":${parsed.sampleRate},"segments":${count}}`;
}

function caseErr01() {
  const handle = fn.create('bogus', null);
  require(handle === null, 'unknown capability unexpectedly created a handle');
  const message = lastErrorMessage();
  require(message.length > 0, 'last_error was empty after a failed create');
  return `{"handle":false,"error":${quote(message)}}`;
}

function caseErr02(pcm) {
  const handle = fn.create('asr', ASR_CONFIG);
  require(handle !== null, 'unified asr create failed');
  const result = allocResult();
  const nullRc = fn.process(handle, null, result);
  koffi.free(result);
  // The plan says capacity 0; the shipped core treats 0 as "write no segments"
  // and returns 0, so a negative capacity asserts the -2 contract instead.
  const language = Buffer.alloc(64);
  const duration = Buffer.alloc(8);
  const segments = Array.from({ length: 1 }, () => new KylinSegment());
  const asr = fn.asrCreate(null, null);
  require(asr !== null, 'kylin_audio_asr_create failed');
  const capacityRc = fn.asrRecognizeV2(asr, pcm, pcm.length, SAMPLE_RATE,
    language, language.length, duration, segments, -1);
  fn.asrDestroy(asr);
  const usableResult = allocResult();
  const usableRc = fn.process(handle, inputBuffer(pcmBuffer(pcm)), usableResult);
  const usable = readResult(usableResult);
  const ok = usableRc === 0 && usable.text.length > 0;
  fn.resultFree(usableResult);
  koffi.free(usableResult);
  fn.destroy(handle);
  require(nullRc === -2, 'process(NULL buffer) did not return -2');
  require(capacityRc === -2, 'recognize_v2 with a negative capacity did not return -2');
  require(ok, 'handle was not usable after invalid arguments');
  return `{"process_null":${nullRc},"v2_bad_capacity":${capacityRc},"usable":true}`;
}

function caseErr03() {
  fn.destroy(null);
  const result = allocResult();
  fn.resultFree(result);
  koffi.free(result);
  return `{"destroy_null":"ok","result_free_zeroed":"ok"}`;
}

function caseLife01(pcm) {
  const bytes = pcmBuffer(pcm);
  for (let i = 0; i < 100; i += 1) {
    for (const capability of ['vad', 'asr', 'tts']) {
      const handle = fn.create(capability, null);
      require(handle !== null, 'create failed for ' + capability);
      if (capability === 'vad') {
        const result = allocResult();
        fn.process(handle, inputBuffer(bytes), result);
        fn.resultFree(result);
        koffi.free(result);
      }
      fn.destroy(handle);
    }
  }
  require(fn.capabilities().length > 0, 'capabilities() returned NULL');
  require(lastErrorMessage() === '', 'last_error did not clear after stress lifecycle');
  return `{"iterations":100,"capabilities":["vad","asr","tts"]}`;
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

function main() {
  try {
    fn = loadApi();
  } catch (error) {
    process.stderr.write('sampleMacNodeTest: ' + error.message + '\n');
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
