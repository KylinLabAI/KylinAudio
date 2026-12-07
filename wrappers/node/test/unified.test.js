'use strict';

const test = require('node:test');
const assert = require('node:assert');
const fs = require('node:fs');

// Skip only when no app-owned staged binary exists; no env locator is read.
const path = require('node:path');
const repo = path.resolve(__dirname, '..', '..', '..');
const candidates = [];
const buildDir = path.join(repo, 'build');
if (fs.existsSync(buildDir)) {
  for (const entry of fs.readdirSync(buildDir, { withFileTypes: true })) {
    if (!entry.isDirectory()) continue;
    for (const stage of ['bin', path.join('stage', 'lib'), 'lib']) {
      candidates.push(path.join(buildDir, entry.name, 'release', stage,
        process.platform === 'win32' ? 'kylin_audio.dll'
          : process.platform === 'darwin' ? 'libkylin_audio.dylib' : 'libkylin_audio.so'));
    }
  }
}
const staged = candidates.some((candidate) => fs.existsSync(candidate));
const skip = staged ? false : 'libkylin_audio not staged in the app-owned build bundle';

test('capabilities advertise tts with its engines', { skip }, () => {
  const { capabilities, probe } = require('../index.js');
  const caps = capabilities();
  assert.ok(caps.capabilities.includes('tts'), JSON.stringify(caps));
  assert.ok(caps.capabilities.includes('asr'));
  assert.ok(caps.engines.tts.includes('model'));
  assert.strictEqual(probe('tts'), 0);
  assert.strictEqual(probe('nope'), -2);
});

test('Tts synthesizes decodable WAV bytes', { skip }, () => {
  const { Tts } = require('../index.js');
  const tts = new Tts('{"engine":"model","sample_rate":16000}');
  try {
    const out = tts.synthesize('Hello from the unified Node wrapper.');
    assert.strictEqual(out.data.subarray(0, 4).toString('latin1'), 'RIFF');
    assert.strictEqual(out.data.subarray(8, 12).toString('latin1'), 'WAVE');
    assert.strictEqual(out.encoding, 1);
    assert.strictEqual(out.sampleRate, 16000);
    assert.strictEqual(out.channels, 1);
    assert.ok(out.data.length > 44);
  } finally {
    tts.close();
  }
});

test('unified handle and stream share the tts contract', { skip }, () => {
  const { Audio, AudioStream } = require('../index.js');
  const audio = new Audio('tts', '{"engine":"model"}');
  try {
    assert.strictEqual(audio.processText('Hi.').data.subarray(0, 4).toString('latin1'), 'RIFF');
  } finally {
    audio.close();
  }

  const stream = new AudioStream('tts', '{"engine":"model"}');
  try {
    // Streaming TTS is synchronous: each feed returns that chunk's WAV and
    // finalize only flushes whatever is still pending (normally nothing).
    const chunk = stream.feedText('Streaming.');
    assert.strictEqual(chunk.data.subarray(0, 4).toString('latin1'), 'RIFF');
    stream.finalize();
  } finally {
    stream.close();
  }
});
