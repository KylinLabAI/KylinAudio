import 'package:flutter/services.dart';

import '../asr_config.dart';
import '../asr_provider.dart';
import '../asr_segment.dart';

/// System ASR provider — uses the OS built-in speech engine via MethodChannel.
///
/// Native side (registered by the host app) implements channel `asr/system`:
/// ```
/// MethodChannel('asr/system').invokeMethod('recognize',
///   {'path': wavPath, 'language': 'zh'})
///   → { 'text': String, 'language': String, 'durationMs': int,
///       'segments': [{ 'text', 'startSec', 'endSec', 'confidence' }] }
/// ```
///
/// KylinASR ships the **interface spot** here (same contract as RecXia's
/// `sancask_asr_engine`). Platform implementations land in `core/native/`
/// during P6:
/// - iOS/macOS: SpeechKit `SFSpeechURLRecognitionRequest` (on-device mode)
/// - Android: `android.speech.SpeechRecognizer`
/// - HarmonyOS: `@kit.CoreSpeechKit` `speechRecognizer`
/// - Windows: `Windows.Media.SpeechRecognition.SpeechRecognizer`
///
/// Before P6, no host registers the channel, so `isAvailable()` is false —
/// the engine falls through to the local (whisper.cpp) backend.
class SystemAsrProvider implements AsrProvider {
  static const MethodChannel _channel = MethodChannel('asr/system');

  final String language;

  SystemAsrProvider({this.language = 'auto'});

  @override
  AsrEngineType get type => AsrEngineType.system;

  @override
  Future<bool> isAvailable() async {
    try {
      // Ping the channel with a lightweight method. If the host has not
      // registered `asr/system`, this throws MissingPluginException.
      await _channel.invokeMethod<bool>('isAvailable');
      return true;
    } on MissingPluginException {
      return false;
    } catch (_) {
      return false;
    }
  }

  @override
  Future<AsrResult> recognize(String wavPath) async {
    final result = await _channel.invokeMethod<Map>('recognize', {
      'path': wavPath,
      'language': language,
    });
    if (result == null) return AsrResult.empty();
    return AsrResult.fromJson(Map<String, dynamic>.from(result));
  }
}
