// Cross-language conformance adapter for the ArkTS (OHOS) wrapper.
//
// Contract (test/conformance/README.md):
//   adapter <wav_path> <model_path> <pcm_path> <sample_rate>
// prints one AsrResult JSON line. This adapter is built into an OHOS test module
// by `hvigorw`; it is registered by test/conformance/run.py only on an OHOS build
// host (there is no host toolchain for ArkTS), so it never pretends to run
// elsewhere. The harness owns WAV decoding and shape validation; this file only
// drives Asr.recognizeV2.
import fs from '@ohos.file.fs';
import { Asr, AsrResult } from '../../../../wrappers/arkts/src/main/ets/kylinaudio/KylinAudio';

function escape(input: string): string {
  let out = '';
  for (let i = 0; i < input.length; i++) {
    const ch = input.charAt(i);
    if (ch === '"') out += '\\"';
    else if (ch === '\\') out += '\\\\';
    else if (ch === '\n') out += '\\n';
    else if (ch === '\r') out += '\\r';
    else if (ch === '\t') out += '\\t';
    else out += ch;
  }
  return out;
}

function readPcm(path: string): Int16Array {
  const stat = fs.statSync(path);
  const buffer = new ArrayBuffer(stat.size);
  const file = fs.openSync(path, fs.OpenMode.READ_ONLY);
  try {
    fs.readSync(file.fd, buffer);
  } finally {
    fs.closeSync(file);
  }
  const view = new DataView(buffer);
  const pcm = new Int16Array(Math.floor(stat.size / 2));
  for (let i = 0; i < pcm.length; i++) {
    pcm[i] = view.getInt16(i * 2, true);
  }
  return pcm;
}

export function runAdapter(argv: string[]): string {
  if (argv.length < 5) {
    throw new Error('usage: adapter <wav_path> <model_path> <pcm_path> <sample_rate>');
  }
  const modelPath = argv[2];
  const sampleRate = Number.parseInt(argv[4], 10) || 16000;
  const pcm = readPcm(argv[3]);

  const asr = new Asr(modelPath, '');
  try {
    const result: AsrResult = asr.recognizeV2(pcm, sampleRate);
    const segments = result.segments
      .map((s) =>
        `{"text":"${escape(s.text)}","start_ms":${s.startMs},"end_ms":${s.endMs},"confidence":${s.confidence}}`)
      .join(',');
    return `{"fullText":"${escape(result.fullText)}","language":"${escape(result.language)}",` +
      `"durationMs":${result.durationMs},"segments":[${segments}]}`;
  } finally {
    asr.close();
  }
}
