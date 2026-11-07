import 'dart:io';
import 'dart:math' as math;
import 'dart:typed_data';

import 'package:flutter/services.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:kylin_audio/kylin_audio.dart';

/// A fake provider for testing — returns a canned [AsrResult] or throws.
class _FakeProvider implements AsrProvider {
  @override
  final AsrEngineType type;
  final AsrResult Function() _body;

  _FakeProvider(this.type, this._body);

  @override
  Future<bool> isAvailable() async => true;

  @override
  Future<AsrResult> recognize(String wavPath) async => _body();
}

AsrResult _result(List<AsrSegment> segs, {String language = 'zh', int durationMs = 1000}) {
  final text = segs.map((s) => s.text).join(' ');
  return AsrResult(
    fullText: text,
    language: language,
    durationMs: durationMs,
    segments: segs,
  );
}

/// Build an in-memory 16-bit PCM mono WAV byte buffer.
Uint8List _makeWav(int sampleRate, List<int> samples) {
  final dataLen = samples.length * 2;
  final bytes = Uint8List(44 + dataLen);
  final bd = ByteData.sublistView(bytes);
  void ascii(int off, String s) {
    for (var i = 0; i < s.length; i++) {
      bytes[off + i] = s.codeUnitAt(i);
    }
  }

  ascii(0, 'RIFF');
  bd.setUint32(4, 36 + dataLen, Endian.little);
  ascii(8, 'WAVE');
  ascii(12, 'fmt ');
  bd.setUint32(16, 16, Endian.little); // fmt chunk size
  bd.setUint16(20, 1, Endian.little); // PCM
  bd.setUint16(22, 1, Endian.little); // mono
  bd.setUint32(24, sampleRate, Endian.little);
  bd.setUint32(28, sampleRate * 2, Endian.little); // byte rate
  bd.setUint16(32, 2, Endian.little); // block align
  bd.setUint16(34, 16, Endian.little); // bits
  ascii(36, 'data');
  bd.setUint32(40, dataLen, Endian.little);
  for (var i = 0; i < samples.length; i++) {
    bd.setInt16(44 + i * 2, samples[i], Endian.little);
  }
  return bytes;
}

List<int> _sine(int sampleRate, double seconds, double freq, double amp) {
  final n = (sampleRate * seconds).round();
  return List.generate(
    n,
    (i) => (amp * math.sin(2 * math.pi * freq * i / sampleRate) * 32767).round(),
  );
}

void main() {
  group('AsrSegment', () {
    test('toJson / fromJson round-trip', () {
      final original = AsrSegment(
        text: '你好世界',
        startSec: 0.0,
        endSec: 2.5,
        confidence: 0.92,
      );
      final json = original.toJson();
      final restored = AsrSegment.fromJson(json);
      expect(restored.text, original.text);
      expect(restored.startSec, original.startSec);
      expect(restored.endSec, original.endSec);
      expect(restored.confidence, original.confidence);
    });

    test('fromJson accepts /inference "start"/"end" shape', () {
      final seg = AsrSegment.fromJson({
        'text': 'hi',
        'start': 1.0,
        'end': 2.0,
      });
      expect(seg.startSec, 1.0);
      expect(seg.endSec, 2.0);
      // Missing confidence defaults to 1.0 (keep), not 0.0.
      expect(seg.confidence, 1.0);
    });
  });

  group('AsrResult', () {
    test('fromJson converts duration (sec float) to ms', () {
      final result = AsrResult.fromJson({
        'text': 'hello',
        'language': 'en',
        'duration': 12.5,
        'segments': [
          {'text': 'hello', 'start': 0.0, 'end': 1.0}
        ],
      });
      expect(result.fullText, 'hello');
      expect(result.language, 'en');
      expect(result.durationMs, 12500);
      expect(result.segments, hasLength(1));
    });

    test('empty factory produces an empty result', () {
      final empty = AsrResult.empty();
      expect(empty.fullText, isEmpty);
      expect(empty.segments, isEmpty);
      expect(empty.durationMs, 0);
    });
  });

  group('AsrConfig', () {
    test('privacyFirst default has no cloud/local-AI fallback', () {
      const config = AsrConfig.privacyFirst();
      expect(config.preferred, AsrEngineType.system);
      expect(config.fallback, isEmpty);
      expect(config.cloudEndpoint, isNull);
      expect(config.language, 'auto');
    });

    test('offline-first default prefers local AI, no cloud fallback', () {
      const config = AsrConfig();
      expect(config.preferred, AsrEngineType.localAi);
      expect(config.fallback, isEmpty);
    });

    test('copyWith preserves unmodified fields', () {
      const base = AsrConfig(cloudEndpoint: 'https://asr.example.com');
      final updated = base.copyWith(preferred: AsrEngineType.cloud);
      expect(updated.preferred, AsrEngineType.cloud);
      expect(updated.cloudEndpoint, 'https://asr.example.com');
    });
  });

  group('WAV parsing', () {
    test('mono 16-bit PCM round-trips to int16 samples', () {
      final sr = 16000;
      final samples = _sine(sr, 0.1, 440, 0.5);
      final bytes = _makeWav(sr, samples);
      final parsed = parseWavBytes(bytes);
      expect(parsed.sampleRate, sr);
      expect(parsed.pcm.length, samples.length);
      // First/last samples match within int16 rounding.
      expect((parsed.pcm[0] - samples[0]).abs(), lessThanOrEqualTo(1));
      expect((parsed.pcm[samples.length - 1] - samples[samples.length - 1]).abs(),
          lessThanOrEqualTo(1));
    });

    test('rejects non-WAV bytes', () {
      expect(() => parseWavBytes(Uint8List.fromList(List.filled(64, 0))),
          throwsFormatException);
    });
  });

  group('AsrEngine — black box facade', () {
    test('uses preferred provider when available', () async {
      final engine = AsrEngine(
        config: const AsrConfig(preferred: AsrEngineType.system),
        providers: {
          AsrEngineType.system: _FakeProvider(AsrEngineType.system, () => _result([
            AsrSegment(text: 'hello', startSec: 0, endSec: 1, confidence: 0.9),
          ])),
        },
      );

      final result = await engine.recognize('/fake/path.wav');
      expect(result.fullText, 'hello');
      expect(result.segments, hasLength(1));
      expect(result.segments.first.text, 'hello');
    });

    test('falls back to next provider when preferred throws', () async {
      final engine = AsrEngine(
        config: const AsrConfig(
          preferred: AsrEngineType.system,
          fallback: [AsrEngineType.cloud],
        ),
        providers: {
          AsrEngineType.system: _FakeProvider(AsrEngineType.system, () {
            throw Exception('system ASR failed');
          }),
          AsrEngineType.cloud: _FakeProvider(AsrEngineType.cloud, () => _result([
            AsrSegment(text: 'cloud result', startSec: 0, endSec: 1, confidence: 0.85),
          ])),
        },
      );

      final result = await engine.recognize('/fake/path.wav');
      expect(result.fullText, 'cloud result');
      expect(result.segments.first.text, 'cloud result');
    });

    test('falls back when preferred returns empty result', () async {
      final engine = AsrEngine(
        config: const AsrConfig(
          preferred: AsrEngineType.system,
          fallback: [AsrEngineType.localAi],
        ),
        providers: {
          AsrEngineType.system: _FakeProvider(AsrEngineType.system, () => AsrResult.empty()),
          AsrEngineType.localAi: _FakeProvider(AsrEngineType.localAi, () => _result([
            AsrSegment(text: 'local-ai result', startSec: 0, endSec: 1, confidence: 0.8),
          ])),
        },
      );

      final result = await engine.recognize('/fake/path.wav');
      expect(result.fullText, 'local-ai result');
    });

    test('returns empty result when all providers fail', () async {
      final engine = AsrEngine(
        config: const AsrConfig(
          preferred: AsrEngineType.system,
          fallback: [AsrEngineType.cloud],
        ),
        providers: {
          AsrEngineType.system: _FakeProvider(AsrEngineType.system, () {
            throw Exception('failed');
          }),
          AsrEngineType.cloud: _FakeProvider(AsrEngineType.cloud, () {
            throw Exception('also failed');
          }),
        },
      );

      final result = await engine.recognize('/fake/path.wav');
      expect(result.fullText, isEmpty);
      expect(result.segments, isEmpty);
    });

    test('filters out segments below minConfidence', () async {
      final engine = AsrEngine(
        config: const AsrConfig(
          preferred: AsrEngineType.system,
          minConfidence: 0.5,
        ),
        providers: {
          AsrEngineType.system: _FakeProvider(AsrEngineType.system, () => _result([
            AsrSegment(text: 'high', startSec: 0, endSec: 1, confidence: 0.9),
            AsrSegment(text: 'low', startSec: 1, endSec: 2, confidence: 0.3),
            AsrSegment(text: 'border', startSec: 2, endSec: 3, confidence: 0.5),
          ])),
        },
      );

      final result = await engine.recognize('/fake/path.wav');
      expect(result.segments, hasLength(2)); // 0.9 and 0.5 kept; 0.3 dropped
      expect(result.segments.map((s) => s.text).toList(), ['high', 'border']);
      // fullText recomputed from kept segments only.
      expect(result.fullText, 'high border');
    });

    test('updateConfig changes preferred provider at runtime', () async {
      final engine = AsrEngine(
        config: const AsrConfig(preferred: AsrEngineType.system),
        providers: {
          AsrEngineType.system: _FakeProvider(AsrEngineType.system, () => _result([
            AsrSegment(text: 'system', startSec: 0, endSec: 1, confidence: 0.9),
          ])),
          AsrEngineType.cloud: _FakeProvider(AsrEngineType.cloud, () => _result([
            AsrSegment(text: 'cloud', startSec: 0, endSec: 1, confidence: 0.9),
          ])),
        },
      );

      expect((await engine.recognize('/x.wav')).fullText, 'system');

      engine.updateConfig(const AsrConfig(preferred: AsrEngineType.cloud));
      expect((await engine.recognize('/x.wav')).fullText, 'cloud');
    });

    test('availability reports registered providers', () async {
      final engine = AsrEngine(
        config: const AsrConfig(preferred: AsrEngineType.system),
        providers: {
          AsrEngineType.system: _FakeProvider(AsrEngineType.system, () => AsrResult.empty()),
          AsrEngineType.cloud: _FakeProvider(AsrEngineType.cloud, () => AsrResult.empty()),
        },
      );

      final avail = await engine.availability();
      expect(avail[AsrEngineType.system], true);
      expect(avail[AsrEngineType.cloud], true);
      expect(avail.containsKey(AsrEngineType.localAi), isFalse);
    });

    test('preserves language and durationMs from provider', () async {
      final engine = AsrEngine(
        config: const AsrConfig(preferred: AsrEngineType.system),
        providers: {
          AsrEngineType.system: _FakeProvider(AsrEngineType.system, () => AsrResult(
            fullText: '测试',
            language: 'zh',
            durationMs: 5500,
            segments: [AsrSegment(text: '测试', startSec: 0, endSec: 5.5, confidence: 1.0)],
          )),
        },
      );

      final result = await engine.recognize('/x.wav');
      expect(result.language, 'zh');
      expect(result.durationMs, 5500);
    });
  });

  group('Providers — contract', () {
    test('LocalAiAsrProvider.isAvailable returns false when unconfigured', () async {
      final provider = LocalAiAsrProvider();
      expect(await provider.isAvailable(), false);
    });

    test('LocalAiAsrProvider.recognize throws StateError when unconfigured', () async {
      final provider = LocalAiAsrProvider();
      expect(
        () => provider.recognize('/x.wav'),
        throwsA(isA<StateError>()),
      );
    });

    test('LocalAiAsrProvider.isAvailable false for missing library', () async {
      final provider = LocalAiAsrProvider(
        libraryPath: '/nonexistent/libkylin_audio.dylib',
        modelPath: '/nonexistent/ggml-base.bin',
      );
      expect(await provider.isAvailable(), false);
    });

    test('CloudAsrProvider.isAvailable returns false when endpoint is null', () async {
      final provider = CloudAsrProvider();
      expect(await provider.isAvailable(), false);
    });

    test('CloudAsrProvider.recognize throws when endpoint not configured', () async {
      final provider = CloudAsrProvider();
      expect(
        () => provider.recognize('/x.wav'),
        throwsA(isA<StateError>()),
      );
    });

    test('SystemAsrProvider.isAvailable returns false when channel not registered', () async {
      // Under flutter_test, no native channel is registered.
      final provider = SystemAsrProvider();
      expect(await provider.isAvailable(), false);
    });

    test('SystemAsrProvider.isAvailable honors the native answer', () async {
      TestWidgetsFlutterBinding.ensureInitialized();
      const channel = MethodChannel('asr/system');
      final messenger = TestDefaultBinaryMessengerBinding.instance.defaultBinaryMessenger;
      messenger.setMockMethodCallHandler(channel, (call) async {
        return call.method == 'isAvailable';
      });
      addTearDown(() => messenger.setMockMethodCallHandler(channel, null));

      expect(await SystemAsrProvider().isAvailable(), isTrue);
    });

    test('SystemAsrProvider.isAvailable false when native reports unavailable', () async {
      TestWidgetsFlutterBinding.ensureInitialized();
      const channel = MethodChannel('asr/system');
      final messenger = TestDefaultBinaryMessengerBinding.instance.defaultBinaryMessenger;
      messenger.setMockMethodCallHandler(channel, (call) async {
        if (call.method == 'isAvailable') return false;
        return null;
      });
      addTearDown(() => messenger.setMockMethodCallHandler(channel, null));

      expect(await SystemAsrProvider().isAvailable(), false);
    });

    test('SystemAsrProvider.recognize maps the native segment payload', () async {
      TestWidgetsFlutterBinding.ensureInitialized();
      const channel = MethodChannel('asr/system');
      final messenger = TestDefaultBinaryMessengerBinding.instance.defaultBinaryMessenger;

      // Real temp WAV (never in the repo tree) for the duration hint.
      final wavPath =
          '${Directory.systemTemp.path}/kylin_audio_system_channel_test.wav';
      File(wavPath).writeAsBytesSync(_makeWav(16000, _sine(16000, 1.0, 440, 0.5)));
      addTearDown(() {
        if (File(wavPath).existsSync()) File(wavPath).deleteSync();
      });

      Object? args;
      messenger.setMockMethodCallHandler(channel, (call) async {
        if (call.method == 'recognize') {
          args = call.arguments;
          return {
            'text': '你好 世界',
            'language': 'zh',
            'durationMs': 1500,
            'segments': [
              {'text': '你好', 'startSec': 0.0, 'endSec': 0.7, 'confidence': 1.0},
              {'text': '世界', 'startSec': 0.7, 'endSec': 1.5, 'confidence': 1.0},
            ],
          };
        }
        return null;
      });
      addTearDown(() => messenger.setMockMethodCallHandler(channel, null));

      final result = await SystemAsrProvider(language: 'zh').recognize(wavPath);

      // Payload mapped through AsrResult.fromJson (contract shape).
      expect(result.fullText, '你好 世界');
      expect(result.language, 'zh');
      expect(result.durationMs, 1500);
      expect(result.segments, hasLength(2));
      expect(result.segments.first.startSec, 0.0);
      expect(result.segments.last.endSec, 1.5);

      // Channel arguments carry path + language + WAV-derived duration hint
      // for the mic-based native backends (Android / Windows).
      final callArgs = args! as Map;
      expect(callArgs['path'], wavPath);
      expect(callArgs['language'], 'zh');
      expect(callArgs['durationMs'], 1000);
    });
  });

  group('FFI integration (local backend)', () {
    test('recognize via real libkylin_audio + ggml model', () async {
      final lib = Platform.environment['KYLINAUDIO_LIB'];
      final model = Platform.environment['KYLINAUDIO_WHISPER_MODEL'];
      final wavPath = Platform.environment['KYLINAUDIO_WAV'];
      if (lib == null || model == null) {
        // Not an environment failure — the heavy smoke test needs a built
        // library + model; run it explicitly:
        //   KYLINAUDIO_LIB=.../libkylin_audio.dylib \
        //   KYLINAUDIO_WHISPER_MODEL=.../ggml-base.bin \
        //   flutter test test/asr_engine_test.dart --plain-name "FFI integration"
        return;
      }

      // Synthesize a tone WAV to a temp file (never in the repo tree).
      final tmp = File('${Directory.systemTemp.path}/kylin_audio_ffi_test.wav')
        ..writeAsBytesSync(
          _makeWav(
            16000,
            List<int>.filled(8000, 0) +
                _sine(16000, 0.6, 440, 0.5) +
                List<int>.filled(8000, 0),
          ),
        );
      final provider = LocalAiAsrProvider(libraryPath: lib, modelPath: model);
      expect(await provider.isAvailable(), isTrue);

      final result = await provider.recognize(wavPath ?? tmp.path);
      expect(result, isA<AsrResult>());
      // The full FFI pipeline ran: duration computed, language returned.
      expect(result.durationMs, greaterThan(0));
      expect(result.language, isNotEmpty);
      if (wavPath != null) {
        // A real speech WAV must yield transcript text.
        expect(result.fullText, isNotEmpty);
      }
      tmp.deleteSync();
    });
  });
}
