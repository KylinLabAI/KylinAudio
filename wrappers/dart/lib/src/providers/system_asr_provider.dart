import 'package:flutter/services.dart';

import '../asr_config.dart';
import '../asr_provider.dart';
import '../asr_segment.dart';
import '../wav.dart';

/// System ASR provider — uses the OS built-in speech engine via MethodChannel.
///
/// This is the Dart side of the GC-P1 platform-channel seam: the host app
/// registers a `MethodCallHandler` on the shared channel and delegates to the
/// KylinAudio native backend for its platform (see `core/native/SYSTEM_BACKEND_CONTRACT.md`):
///
/// | Platform    | Channel handler delegates to                          | Backend file (core/native/)     |
/// |-------------|-------------------------------------------------------|---------------------------------|
/// | iOS/macOS   | `SpeechKitBackend` (SFSpeechURLRecognitionRequest)    | `ios_macos/SpeechKitBackend.swift` |
/// | Android     | `SpeechRecognizerBackend` (mic-based, see KDoc)       | `android/SpeechRecognizerBackend.kt` |
/// | HarmonyOS   | `CoreSpeechKitBackend` (@kit.CoreSpeechKit)           | `harmonyos/CoreSpeechKitBackend.ets` |
/// | Windows     | `WinRTBackend` (Windows.Media.SpeechRecognition)      | `windows/WinRTBackend.cs`       |
///
/// Channel contract — `MethodChannel('asr/system')`:
/// ```
/// 'isAvailable' -> bool
///   SpeechKit/etc. present && permission/consent granted on that platform
///   (RECORD_AUDIO / speech+mic authorization / canIUse / AppCapability).
/// 'recognize' { path: String, language: String, durationMs: int } ->
///   { 'text': String, 'language': String, 'durationMs': int,
///     'segments': [{ 'text', 'startSec', 'endSec', 'confidence' }] }
/// ```
/// `path` points at a 16 kHz mono 16-bit WAV. File-based backends (iOS/macOS,
/// HarmonyOS) transcribe the file/buffer itself; mic-based backends (Android,
/// Windows) cannot accept audio data — they use `durationMs` only as a
/// duration/validity hint and capture from the microphone (documented in the
/// backend KDocs). `confidence` is 1.0 when the platform exposes none.
///
/// Before a host registers the channel, `isAvailable()` is false — the engine
/// falls through to the local (whisper.cpp) backend.
class SystemAsrProvider implements AsrProvider {
  static const MethodChannel _channel = MethodChannel('asr/system');

  final String language;

  SystemAsrProvider({this.language = 'auto'});

  @override
  AsrEngineType get type => AsrEngineType.system;

  @override
  Future<bool> isAvailable() async {
    try {
      // If the host has not registered `asr/system`, this throws
      // MissingPluginException -> unavailable.
      final available = await _channel.invokeMethod<bool>('isAvailable');
      return available ?? false;
    } on MissingPluginException {
      return false;
    } catch (_) {
      return false;
    }
  }

  @override
  Future<AsrResult> recognize(String wavPath) async {
    // Best-effort duration hint for the mic-based native backends (Android /
    // Windows); file-based backends read `path` themselves.
    int durationMs = 0;
    try {
      final wav = parseWavFile(wavPath);
      durationMs = wav.pcm.length * 1000 ~/ wav.sampleRate;
    } catch (_) {
      // Not parseable here — the native side falls back to its own defaults.
    }

    final result = await _channel.invokeMethod<Map>('recognize', {
      'path': wavPath,
      'language': language,
      'durationMs': durationMs,
    });
    if (result == null) return AsrResult.empty();
    return AsrResult.fromJson(Map<String, dynamic>.from(result));
  }
}
