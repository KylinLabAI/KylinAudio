// Cross-language conformance adapter for the js-lite (emscripten WASM) wrapper.
//
// Contract (test/conformance/README.md):
//   node adapter.mjs <wav_path> <model_path> <pcm_path> <sample_rate>
// prints one AsrResult JSON line and exits 0. Requires KYLINAUDIO_WASM to point
// at the emscripten build (the harness only registers this runner when set).
import fs from 'fs';

import { init } from '../../../../wrappers/js-lite/index.mjs';

function die(message) {
  process.stderr.write(message + '\n');
  process.exit(1);
}

const [, , wavPath, modelPath, pcmPath, sampleRateArg] = process.argv;
if (!pcmPath) die('usage: adapter <wav_path> <model_path> <pcm_path> <sample_rate>');

const sampleRate = parseInt(sampleRateArg, 10) || 16000;
const raw = fs.readFileSync(pcmPath);
const pcm = new Int16Array(Math.floor(raw.length / 2));
for (let i = 0; i < pcm.length; i += 1) pcm[i] = raw.readInt16LE(i * 2);

let api;
let handle;
try {
  api = await init(process.env.KYLINAUDIO_WASM);
  handle = api.create(modelPath || null, null);
} catch (error) {
  die('init/create: ' + error.message);
}

try {
  const recognized = api.recognizeV2(handle, pcm, sampleRate, 256);
  process.stdout.write(JSON.stringify({
    fullText: recognized.fullText,
    language: recognized.language,
    durationMs: recognized.durationMs,
    segments: recognized.segments,
  }) + '\n');
} catch (error) {
  die('recognizeV2: ' + error.message);
} finally {
  api.destroy(handle);
}
