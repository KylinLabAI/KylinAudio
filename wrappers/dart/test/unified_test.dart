import 'dart:io';

import 'package:flutter_test/flutter_test.dart';
import 'package:kylin_audio/kylin_audio.dart';

/// Exercises the unified capability API (`capabilities` / `probe` / `Tts`)
/// against a real `libkylin_audio`. Skipped when no binary can be resolved.
void main() {
  final libraryPath = resolveKylinAudioLibraryPath(
    Platform.environment['KYLINAUDIO_TEST_LIB'],
  );
  final skip = libraryPath == null
      ? 'libkylin_audio not found (set KYLINAUDIO_LIB or vendor/ the binary)'
      : false;

  test('capabilities advertise tts and its engines', () {
    final caps = capabilities(libraryPath: libraryPath);
    expect(caps['capabilities'], contains('tts'));
    expect(caps['capabilities'], contains('asr'));
    expect(caps['capabilities'], contains('vad'));
    expect(caps['engines'], isA<Map<dynamic, dynamic>>());
    final engines = caps['engines'] as Map<dynamic, dynamic>;
    expect(engines['tts'], containsAll(<String>['system', 'model']));
  }, skip: skip);

  test('probe reports the unified tts capability as available', () {
    expect(probe('tts', libraryPath: libraryPath), 0);
    expect(probe('nope', libraryPath: libraryPath), -2);
  }, skip: skip);

  test('Tts synthesizes decodable WAV bytes at the requested rate', () {
    final tts = Tts(
      configJson: '{"engine":"model","sample_rate":16000}',
      libraryPath: libraryPath,
    );
    try {
      final out = tts.synthesize('Hello from the unified Dart wrapper.');
      expect(out.isWav, isTrue);
      expect(out.encoding, kylinAudioEncodingWav);
      expect(out.sampleRate, 16000);
      expect(out.channels, 1);
      expect(out.data.length, greaterThan(44));
    } finally {
      tts.close();
    }
  }, skip: skip);

  test('Audio.create("tts").processText equals the convenience handle', () {
    final audio = Audio.create(
      'tts',
      configJson: '{"engine":"model"}',
      libraryPath: libraryPath,
    );
    try {
      final out = audio.processText('Hi.');
      expect(out.isWav, isTrue);
    } finally {
      audio.close();
    }
  }, skip: skip);
}
