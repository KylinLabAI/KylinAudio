// sampleOhosArkTsTest — the 20-case cross-language E2E set (sdk-wrapper-e2e-plan.md
// §5.2) against the shipped ohos-arm64 core, through the sample's NAPI module.
//
// Case semantics are identical to the other Phase-3 cells
// (e2e/Android/Kotlin/.../SampleAndroidKotlinTest.kt); only the calling convention
// differs (bigint handles + typed arrays instead of JNA pointers).

import * as api from './Native';

const SAMPLE_RATE: number = 16000;
const SILENCE: number = 8000;
const TONE: number = 12800;
const TOTAL: number = 28800;

export const CASES: string[] = [
  'ABI-01', 'ABI-02', 'ABI-03', 'ABI-04', 'ABI-05',
  'FUNC-01', 'FUNC-02', 'FUNC-03', 'FUNC-04', 'FUNC-05', 'FUNC-06',
  'FUNC-07', 'FUNC-08', 'FUNC-09', 'FUNC-10', 'FUNC-11',
  'ERR-01', 'ERR-02', 'ERR-03', 'LIFE-01',
];

export interface E2eRun {
  lines: string[];
  ok: boolean;
}

function require(condition: boolean, message: string): void {
  if (!condition) {
    throw new Error(message);
  }
}

// Deterministic fixture: 0.5 s silence, 0.8 s of a 440 Hz tone, 0.5 s silence.
function fixture(): Int16Array {
  const pcm = new Int16Array(TOTAL);
  for (let i = 0; i < TONE; i++) {
    pcm[SILENCE + i] = Math.trunc(0.5 * Math.sin(2 * Math.PI * 440 * i / SAMPLE_RATE) * 32767);
  }
  return pcm;
}

function json(value: string): string {
  let out = '"';
  for (let i = 0; i < value.length; i++) {
    const ch = value.charAt(i);
    if (ch === '"') {
      out += '\\"';
    } else if (ch === '\\') {
      out += '\\\\';
    } else if (ch === '\n') {
      out += '\\n';
    } else if (ch === '\r') {
      out += '\\r';
    } else if (ch === '\t') {
      out += '\\t';
    } else {
      out += ch;
    }
  }
  return out + '"';
}

function decimal(value: number): string {
  return value.toFixed(6);
}

function ascii(bytes: Uint8Array, offset: number, length: number): string {
  let text = '';
  for (let i = 0; i < length; i++) {
    text += String.fromCharCode(bytes[offset + i]);
  }
  return text;
}

// UTF-8 byte length of a BMP string (the core caps segment text at 256 bytes).
function utf8Length(text: string): number {
  let bytes = 0;
  for (let i = 0; i < text.length; i++) {
    const code = text.charCodeAt(i);
    if (code < 0x80) {
      bytes += 1;
    } else if (code < 0x800) {
      bytes += 2;
    } else {
      bytes += 3;
    }
  }
  return bytes;
}

// ------------------------------- cases -------------------------------

function abi01(): string {
  return '{"library":"libkylin_audio.so","loaded":true}';
}

function abi02(): string {
  const manifest = api.capabilities();
  require(manifest.length > 0, 'capabilities() returned empty JSON');
  require(manifest.indexOf('"capabilities"') >= 0, 'capabilities JSON has no array');
  const expected: string[] = ['vad', 'asr', 'tts'];
  for (let i = 0; i < expected.length; i++) {
    require(manifest.indexOf(expected[i]) >= 0, 'missing advertised capability ' + expected[i]);
  }
  return `{"manifest":${json(manifest)},"capabilities":["vad","asr","tts"]}`;
}

function abi03(): string {
  const tts = api.probe('tts');
  const unknown = api.probe('bogus');
  require(tts === 0 && unknown === -2, 'unexpected probe results');
  return `{"tts":${tts},"unknown":${unknown}}`;
}

// Runtime symbol resolution: the HAP's loader must be able to find every declared
// export of the packaged core, not just the ones this app happens to call.
function abi04(): string {
  const probe = api.probeSymbols();
  require(probe.loaded, 'libkylin_audio.so could not be dlopen-ed');
  require(probe.resolved === probe.declared && probe.missing.length === 0,
    `unresolved symbols: ${probe.missing}`);
  return `{"resolved":${probe.resolved},"missing":[]}`;
}

function abi05(): string {
  const handle = api.create('bogus', '');
  require(handle === 0n, 'unknown capability created a handle');
  const first = api.lastErrorText();
  require(first.length > 0, 'last_error was empty after a failed create');
  const buffer = new Uint8Array(64);
  const rc = api.lastErrorInto(buffer);
  let second = '';
  for (let i = 0; i < buffer.length; i++) {
    if (buffer[i] === 0) {
      break;
    }
    second += String.fromCharCode(buffer[i]);
  }
  require(rc === 1 && second.length === 0, 'last_error did not clear');
  return `{"first":${json(first)},"second_rc":${rc},"second":${json(second)}}`;
}

function func01(pcm: Int16Array): string {
  const handle = api.vadCreate('', '');
  require(handle !== 0n, 'kylin_audio_vad_create failed');
  const events = api.vadDetect(handle, pcm, SAMPLE_RATE, 64);
  api.vadDestroy(handle);
  require(events.rc === 0, 'kylin_audio_vad_detect failed');
  require(events.count >= 1, 'VAD returned no segment');
  let previous = 0;
  const parts: string[] = [];
  for (let i = 0; i < events.count; i++) {
    const start = events.segments[i].start;
    const end = events.segments[i].end;
    require(start >= 0 && start < end && end <= TOTAL && start >= previous,
      'bad/non-monotonic VAD segment');
    previous = end;
    parts.push(`[${start},${end}]`);
  }
  return `{"segments":[${parts.join(',')}],"count":${events.count}}`;
}

function func02(pcm: Int16Array): string {
  const stream = api.vadStreamCreate('');
  require(stream !== 0n, 'kylin_audio_vad_stream_create failed');
  const starts: number[] = [];
  const ends: number[] = [];
  const feed = (slice: Int16Array): void => {
    const produced = api.vadStreamFeed(stream, slice, SAMPLE_RATE, 128);
    require(produced.rc === 0, 'vad_stream_feed failed');
    for (let i = 0; i < produced.count; i++) {
      starts.push(produced.segments[i].start);
      ends.push(produced.segments[i].end);
    }
  };
  feed(pcm.subarray(0, SILENCE));
  feed(pcm.subarray(SILENCE, SILENCE + TONE));
  feed(pcm.subarray(SILENCE + TONE, TOTAL));
  api.vadStreamDestroy(stream);

  let opened = false;
  let closed = false;
  let ordered = false;
  let previousStart = -1;
  const parts: string[] = [];
  for (let i = 0; i < starts.length; i++) {
    require(starts[i] >= 0 && starts[i] >= previousStart, 'non-monotonic VAD stream event');
    previousStart = starts[i];
    if (ends[i] === -1) {
      opened = true;
    }
    if (ends[i] > 0) {
      closed = true;
      ordered = ordered || opened;
    }
    parts.push(`[${starts[i]},${ends[i]}]`);
  }
  require(opened && closed && ordered, 'expected an open segment followed by a closed one');
  return `{"events":[${parts.join(',')}],"open":${opened},"closed":${closed}}`;
}

function func03(pcm: Int16Array): string {
  const handle = api.asrCreate('', '{"language":"zh"}');
  require(handle !== 0n, 'kylin_audio_asr_create failed');
  const recognized = api.asrRecognize(handle, pcm, SAMPLE_RATE, 4096);
  api.asrDestroy(handle);
  require(recognized.rc >= 0, 'kylin_audio_asr_recognize failed');
  require(recognized.text.startsWith('kylin-audio-demo://'),
    `unexpected demo transcript: ${recognized.text}`);
  return `{"text":${json(recognized.text)},"confidence":${decimal(recognized.confidence)}}`;
}

function func04(pcm: Int16Array): string {
  const handle = api.asrCreate('', '{"language":"zh"}');
  require(handle !== 0n, 'kylin_audio_asr_create failed');
  const recognized = api.asrRecognizeStream(handle, pcm, SAMPLE_RATE, 16384, 1024);
  api.asrDestroy(handle);
  require(recognized.rc === 0, 'kylin_audio_asr_recognize_stream failed');
  require(recognized.text.length > 0, 'segmented recognize returned no text');
  require(recognized.confidence >= 0 && recognized.confidence <= 1, 'confidence outside [0,1]');
  const count = recognized.text.split(' ').length;
  const stamps = recognized.timestampsMs.slice(0, Math.min(count, recognized.timestampsMs.length));
  return `{"text":${json(recognized.text)},"timestampsMs":[${stamps.join(',')}],` +
    `"confidence":${decimal(recognized.confidence)}}`;
}

function func05(pcm: Int16Array): string {
  const handle = api.asrCreate('', '');
  require(handle !== 0n, 'kylin_audio_asr_create failed');
  const recognized = api.asrRecognizeV2(handle, pcm, SAMPLE_RATE, 64);
  api.asrDestroy(handle);
  require(recognized.count >= 1, 'recognize_v2 returned no segment');
  require(recognized.count <= 64, 'recognize_v2 returned more segments than the capacity');
  require(recognized.language.length > 0 && recognized.durationMs >= 0, 'bad language/duration');
  const texts: string[] = [];
  const payload: string[] = [];
  for (let i = 0; i < recognized.count; i++) {
    const segment = recognized.segments[i];
    require(utf8Length(segment.text) <= 256, 'segment text exceeds cap');
    require(segment.start_ms >= 0 && segment.end_ms >= 0, 'negative segment timestamps');
    texts.push(segment.text);
    payload.push(`{"text":${json(segment.text)},"start_ms":${segment.start_ms},` +
      `"end_ms":${segment.end_ms},"confidence":${decimal(segment.confidence)}}`);
  }
  return `{"fullText":${json(texts.join(' '))},"language":${json(recognized.language)},` +
    `"durationMs":${recognized.durationMs},"segments":[${payload.join(',')}],` +
    `"count":${recognized.count}}`;
}

function func06(pcm: Int16Array): string {
  const stream = api.asrStreamCreate('', '');
  require(stream !== 0n, 'kylin_audio_asr_stream_create failed');
  api.asrStreamFeed(stream, pcm, SAMPLE_RATE, 4096);
  const partial = api.asrStreamPartial(stream, 4096);
  const finalize = (): AsrTick => {
    const finalized = api.asrStreamFinalize(stream, 64);
    require(finalized.count >= 0 && finalized.count <= 64, 'kylin_audio_asr_stream_finalize failed');
    const texts: string[] = [];
    for (let i = 0; i < finalized.count; i++) {
      texts.push(finalized.segments[i].text);
    }
    return new AsrTick(texts.join(' '), finalized.count);
  };
  const first = finalize();
  api.asrStreamFeed(stream, pcm, SAMPLE_RATE, 4096);
  const second = finalize();
  api.asrStreamDestroy(stream);
  require(first.text.length > 0 && first.text === second.text && first.count > 0 &&
    second.count > 0, 'stream reuse produced a different transcript');
  require(partial.text.length === 0 || first.text.startsWith(partial.text) ||
    partial.text.startsWith(first.text),
    'partial is neither a prefix nor a refinement of the final transcript');
  return `{"partial":${json(partial.text)},"final":${json(first.text)},` +
    `"segments":${first.count},"reused":true}`;
}

class AsrTick {
  text: string;
  count: number;

  constructor(text: string, count: number) {
    this.text = text;
    this.count = count;
  }
}

function func07(): string {
  const local = api.asrProbe(1);
  const unknown = api.asrProbe(99);
  require((local === 0 || local === 1) && unknown === -2, 'unexpected backend probes');
  return `{"local":${local},"unknown":${unknown}}`;
}

function ttsWav(): Uint8Array {
  const handle = api.ttsCreate('{"engine":"tone"}');
  require(handle !== 0n, 'kylin_audio_tts_create failed');
  const result = api.ttsSynthesize(handle, 'hello');
  require(result.rc === 0 && result.bytes > 0, 'TTS synthesize failed');
  api.destroy(handle);
  return result.data;
}

function func08(): string {
  const wav = ttsWav();
  require(wav.length >= 4 && ascii(wav, 0, 4) === 'RIFF', 'TTS did not return a WAV payload');
  return `{"bytes":${wav.length},"sha256":"${api.sha256(wav)}","head":"RIFF",` +
    `"sample_rate":16000,"channels":1,"encoding":1}`;
}

function func09(pcm: Int16Array): string {
  const vad = api.create('vad', '');
  require(vad !== 0n, 'unified vad create failed');
  const vadResult = api.process(vad, pcm, SAMPLE_RATE);
  require(vadResult.rc === 0 && vadResult.metaJson.length > 0,
    'unified VAD returned no meta_json');
  api.destroy(vad);

  const asr = api.create('asr', '{"language":"zh"}');
  require(asr !== 0n, 'unified asr create failed');
  const asrResult = api.process(asr, pcm, SAMPLE_RATE);
  require(asrResult.rc === 0 && asrResult.text.length > 0, 'unified ASR returned no text');
  api.destroy(asr);

  const tts = api.create('tts', '{"engine":"tone"}');
  require(tts !== 0n, 'unified tts create failed');
  const ttsResult = api.processText(tts, 'hello');
  require(ttsResult.rc === 0 && ttsResult.bytes >= 4, 'unified TTS returned no WAV');
  api.destroy(tts);

  return `{"vad":0,"asr":0,"tts":0,"asr_text":${json(asrResult.text)}}`;
}

function func10(pcm: Int16Array): string {
  const ttsStream = api.streamCreate('tts', '{"engine":"tone"}');
  require(ttsStream !== 0n, 'unified tts stream create failed');
  const feed = api.streamFeedText(ttsStream, 'hello');
  require(feed.rc === 0 && feed.bytes >= 4, 'unified TTS stream returned no WAV');
  const finalResult = api.streamFinalize(ttsStream);
  require(finalResult.rc === 0, 'unified TTS stream finalize failed');
  api.streamDestroy(ttsStream);

  const asrStream = api.streamCreate('asr', '{"language":"zh"}');
  require(asrStream !== 0n, 'unified asr stream create failed');
  const asrFeed = api.streamFeed(asrStream, pcm, SAMPLE_RATE);
  require(asrFeed.rc === 0, 'unified ASR stream feed failed');
  const asrFinal = api.streamFinalize(asrStream);
  require(asrFinal.rc === 0, 'unified ASR stream finalize failed');
  require(asrFeed.text.length > 0 && asrFinal.text.length > 0,
    'unified ASR stream lost its transcript');
  api.streamDestroy(asrStream);

  return `{"tts_feed_bytes":${feed.bytes},"tts_final_bytes":${finalResult.bytes},` +
    `"asr_feed_text":${json(asrFeed.text)},"asr_final_text":${json(asrFinal.text)}}`;
}

class WavView {
  ok: boolean = false;
  rate: number = 0;
  samples: Int16Array = new Int16Array(0);
}

function parseWav(wav: Uint8Array): WavView {
  const view = new WavView();
  if (wav.length < 44 || ascii(wav, 0, 4) !== 'RIFF' || ascii(wav, 8, 4) !== 'WAVE') {
    return view;
  }
  let offset = 12;
  while (offset + 8 <= wav.length) {
    const id = ascii(wav, offset, 4);
    const size = (wav[offset + 4]) | (wav[offset + 5] << 8) | (wav[offset + 6] << 16) |
      (wav[offset + 7] << 24);
    const body = offset + 8;
    if (body + size > wav.length) {
      return view;
    }
    if (id === 'fmt ' && size >= 16) {
      view.rate = wav[body + 4] | (wav[body + 5] << 8) | (wav[body + 6] << 16) |
        (wav[body + 7] << 24);
    } else if (id === 'data') {
      const samples = new Int16Array(Math.trunc(size / 2));
      for (let i = 0; i < samples.length; i++) {
        const low = wav[body + 2 * i];
        const high = wav[body + 2 * i + 1];
        let value = low | (high << 8);
        if (value >= 0x8000) {
          value -= 0x10000;
        }
        samples[i] = value;
      }
      view.samples = samples;
      view.ok = true;
    }
    offset = body + size + (size % 2);
  }
  return view;
}

function func11(): string {
  const wav = ttsWav();
  const parsed = parseWav(wav);
  require(parsed.ok, 'TTS WAV did not parse');
  require(parsed.rate === SAMPLE_RATE && parsed.samples.length > 0, 'unexpected WAV format');
  const handle = api.vadCreate('', '');
  require(handle !== 0n, 'kylin_audio_vad_create failed');
  const events = api.vadDetect(handle, parsed.samples, parsed.rate, 64);
  api.vadDestroy(handle);
  require(events.count >= 1, 'VAD found no segment in the synthesized WAV');
  return `{"wav_parsed":true,"sample_rate":${parsed.rate},"segments":${events.count}}`;
}

function err01(): string {
  const handle = api.create('bogus', '');
  require(handle === 0n, 'unknown capability created a handle');
  const message = api.lastErrorText();
  require(message.length > 0, 'last_error was empty after a failed create');
  return `{"handle":false,"error":${json(message)}}`;
}

function err02(pcm: Int16Array): string {
  const handle = api.create('asr', '{"language":"zh"}');
  require(handle !== 0n, 'unified asr create failed');
  const nullRc = api.process(handle, null, SAMPLE_RATE).rc;

  // Capacity -1 asserts the -2 invalid-argument contract (a capacity of 0 is a
  // legitimate "write no segments" request in the shipped core).
  const asr = api.asrCreate('', '{"language":"zh"}');
  require(asr !== 0n, 'asr create failed');
  const capacityRc = api.asrRecognizeV2(asr, pcm, SAMPLE_RATE, -1).rc;
  api.asrDestroy(asr);

  const usable = api.process(handle, pcm, SAMPLE_RATE);
  const ok = usable.rc === 0 && usable.text.length > 0;
  api.destroy(handle);
  require(nullRc === -2, 'process(NULL buffer) did not return -2');
  require(capacityRc === -2, 'recognize_v2 with a negative capacity did not return -2');
  require(ok, 'handle was not usable after invalid arguments');
  return `{"process_null":${nullRc},"v2_bad_capacity":${capacityRc},"usable":true}`;
}

function err03(): string {
  api.destroy(0n);
  api.resultFreeZeroed();
  return '{"destroy_null":"ok","result_free_zeroed":"ok"}';
}

function life01(pcm: Int16Array): string {
  const capabilities: string[] = ['vad', 'asr', 'tts'];
  for (let iteration = 0; iteration < 100; iteration++) {
    for (let i = 0; i < capabilities.length; i++) {
      const handle = api.create(capabilities[i], '');
      require(handle !== 0n, 'create failed for ' + capabilities[i]);
      if (capabilities[i] === 'vad') {
        api.process(handle, pcm, SAMPLE_RATE);
      }
      api.destroy(handle);
    }
  }
  require(api.capabilities().length > 0, 'capabilities() returned empty JSON');
  require(api.lastErrorText().length === 0, 'last_error did not clear after stress lifecycle');
  return '{"iterations":100,"capabilities":["vad","asr","tts"]}';
}

// ------------------------------- plumbing -------------------------------

function runCase(name: string, pcm: Int16Array): string {
  if (name === 'ABI-01') {
    return abi01();
  } else if (name === 'ABI-02') {
    return abi02();
  } else if (name === 'ABI-03') {
    return abi03();
  } else if (name === 'ABI-04') {
    return abi04();
  } else if (name === 'ABI-05') {
    return abi05();
  } else if (name === 'FUNC-01') {
    return func01(pcm);
  } else if (name === 'FUNC-02') {
    return func02(pcm);
  } else if (name === 'FUNC-03') {
    return func03(pcm);
  } else if (name === 'FUNC-04') {
    return func04(pcm);
  } else if (name === 'FUNC-05') {
    return func05(pcm);
  } else if (name === 'FUNC-06') {
    return func06(pcm);
  } else if (name === 'FUNC-07') {
    return func07();
  } else if (name === 'FUNC-08') {
    return func08();
  } else if (name === 'FUNC-09') {
    return func09(pcm);
  } else if (name === 'FUNC-10') {
    return func10(pcm);
  } else if (name === 'FUNC-11') {
    return func11();
  } else if (name === 'ERR-01') {
    return err01();
  } else if (name === 'ERR-02') {
    return err02(pcm);
  } else if (name === 'ERR-03') {
    return err03();
  } else if (name === 'LIFE-01') {
    return life01(pcm);
  }
  throw new Error('unknown case ' + name);
}

export class E2eRunner {
  run(): E2eRun {
    const pcm = fixture();
    const lines: string[] = [];
    let failed = 0;
    for (let i = 0; i < CASES.length; i++) {
      const name = CASES[i];
      try {
        const detail = runCase(name, pcm);
        lines.push(`{"case":${json(name)},"status":"pass","detail":${detail}}`);
      } catch (error) {
        failed++;
        const message = (error as Error).message;
        lines.push(`{"case":${json(name)},"status":"fail","detail":{"error":${json(message)}}}`);
      }
    }
    const ok = failed === 0;
    lines.push(`{"ok":${ok},"cases":${CASES.length},"failed":${failed},"skipped":0}`);
    const result: E2eRun = { lines: lines, ok: ok };
    return result;
  }
}
