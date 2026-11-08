// Cross-language conformance adapter for the Dart wrapper.
//
// Contract (test/conformance/README.md):
//   dart --packages=<package_config.json> bin/adapter.dart \
//        <wav_path> <model_path> <pcm_path> <sample_rate>
// prints one AsrResult JSON line and exits 0.
//
// The wrapper's typed AsrEngine path is WAV-level, so this adapter drives the
// wrapper's unified PCM entry point (`Audio('asr').process`) and reads the
// `meta_json` contract (language / duration_ms / segments). Imports are relative
// on purpose: `lib/src/unified.dart` is pure `dart:ffi`, so the harness only
// needs `package:ffi` resolution — not the Flutter SDK.
import 'dart:convert';
import 'dart:io';

import '../../../../../wrappers/dart/lib/src/unified.dart';

void main(List<String> args) {
  if (args.length < 4) {
    stderr.writeln('usage: adapter <wav_path> <model_path> <pcm_path> <sample_rate>');
    exit(2);
  }
  final modelPath = args[1];
  final sampleRate = int.tryParse(args[3]) ?? 16000;
  final pcm = File(args[2]).readAsBytesSync();

  final config = modelPath.isEmpty ? null : jsonEncode({'model_path': modelPath});
  final audio = Audio.create('asr', configJson: config);
  try {
    final result = audio.process(pcm, sampleRate: sampleRate);
    final meta = result.meta ?? const <String, dynamic>{};
    final segments = <Map<String, dynamic>>[];
    for (final raw in (meta['segments'] as List<dynamic>? ?? const [])) {
      final segment = raw as Map<String, dynamic>;
      segments.add({
        'text': segment['text'],
        'start_ms': segment['start_ms'],
        'end_ms': segment['end_ms'],
        'confidence': segment['confidence'],
      });
    }
    stdout.write('${jsonEncode({
      'fullText': result.text ?? '',
      'language': meta['language'] ?? '',
      'durationMs': meta['duration_ms'] ?? 0,
      'segments': segments,
    })}\n');
  } finally {
    audio.close();
  }
}
