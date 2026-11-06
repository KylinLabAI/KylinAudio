import 'asr_config.dart';
import 'asr_segment.dart';

/// Abstract ASR provider — the strategy interface.
///
/// Each concrete provider implements one ASR strategy:
/// - [SystemAsrProvider] — OS built-in via MethodChannel (P6 interface spot)
/// - [LocalAiAsrProvider] — local AI model (whisper.cpp via FFI)
/// - [CloudAsrProvider] — cloud ASR service via HTTP
///
/// The [AsrEngine] facade selects and invokes providers based on [AsrConfig].
/// Callers never interact with providers directly.
abstract class AsrProvider {
  /// Which engine type this provider implements.
  AsrEngineType get type;

  /// Whether this provider is available on the current device/platform.
  ///
  /// - System: true if the native `asr/system` channel is registered
  /// - LocalAi: true if the bundled model is loaded (libkylin_audio present)
  /// - Cloud: true if a network connection is available and endpoint is set
  Future<bool> isAvailable();

  /// Recognize speech in an audio file.
  ///
  /// [wavPath] — absolute path to the audio file on device (16kHz mono WAV
  /// for local-AI/cloud; system SDKs accept their native formats).
  /// Returns an [AsrResult] with segments (and a best-effort [language] /
  /// [durationMs]). Returns an empty result (no segments) if nothing was
  /// recognized — the facade treats this as "try next fallback".
  ///
  /// Throws on unrecoverable failure. The [AsrEngine] facade catches
  /// exceptions and tries the next fallback provider.
  Future<AsrResult> recognize(String wavPath);
}
