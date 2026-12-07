// Cross-language conformance adapter for the js-lite (emscripten WASM) wrapper.
//
// Contract (test/conformance/README.md):
//   node adapter.mjs <wav_path> <model_path> <pcm_path> <sample_rate>
// prints one AsrResult JSON line and exits 0. The fifth argument is the
// app-owned emscripten module path (the harness only registers this runner
// when the wasm32 artifact is staged).
import fs from 'fs';

import { init } from '../../../../wrappers/js-lite/index.mjs';

function die(message) {
  process.stderr.write(message + '\n');
  process.exit(1);
}

const [, , wavPath, modelPath, pcmPath, sampleRateArg, wasmPath] = process.argv;
if (!pcmPath || !wasmPath) {
  die('usage: adapter <wav_path> <model_path> <pcm_path> <sample_rate> <wasm_path>');
}

const sampleRate = parseInt(sampleRateArg, 10) || 16000;
const raw = fs.readFileSync(pcmPath);
const pcm = new Int16Array(Math.floor(raw.length / 2));
for (let i = 0; i < pcm.length; i += 1) pcm[i] = raw.readInt16LE(i * 2);

let api;
let handle;
try {
  api = await init(wasmPath);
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
