// Cross-language conformance adapter for the Node wrapper (koffi).
//
// Contract (test/conformance/README.md):
//   node adapter.js <wav_path> <model_path> <pcm_path> <sample_rate>
// prints one AsrResult JSON line and exits 0. The harness owns WAV decoding and
// shape validation; this file only drives Asr.recognizeV2.
'use strict';
const fs = require('fs');
const path = require('path');

const { Asr } = require(path.join(__dirname, '..', '..', '..', '..', 'wrappers', 'node', 'index.js'));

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

let asr;
try {
  asr = new Asr(modelPath || null, null);
} catch (error) {
  die('Asr: ' + error.message);
}

let recognized;
try {
  recognized = asr.recognizeV2(pcm, sampleRate, 256);
} catch (error) {
  die('recognizeV2: ' + error.message);
} finally {
  asr.close();
}

const payload = {
  fullText: recognized.fullText,
  language: recognized.language,
  durationMs: Number(recognized.durationMs),
  segments: (recognized.segments || []).map((segment) => ({
    text: segment.text,
    start_ms: Number(segment.start_ms),
    end_ms: Number(segment.end_ms),
    confidence: Number(segment.confidence),
  })),
};
process.stdout.write(JSON.stringify(payload) + '\n');
