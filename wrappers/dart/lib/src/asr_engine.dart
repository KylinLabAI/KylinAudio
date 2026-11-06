import 'asr_config.dart';
import 'asr_provider.dart';
import 'asr_segment.dart';
import 'kylin_log.dart';
import 'providers/system_asr_provider.dart';
import 'providers/local_ai_asr_provider.dart';
import 'providers/cloud_asr_provider.dart';

/// ASR Engine — the public facade. A black box.
///
/// This is the **Dart/Flutter adapter** for the KylinAudio SDK.
/// It is intentionally thin: it only orchestrates provider selection and
/// fallback — no ASR computation runs in Dart. Heavy lifting lives in the
/// native layer:
/// - System ASR → OS API via Platform Channel (interface spot, wired in P6)
/// - Local AI → C/C++ core via `dart:ffi` (libkylin_audio / whisper.cpp)
/// - Cloud ASR → HTTP (network I/O only, no CPU concern)
///
/// The public API follows the KylinAudio `kylin_audio` contract, so a consumer gets
/// identical behavior across every language wrapper.
///
/// Callers interact only with this class:
/// ```dart
/// final engine = AsrEngine();          // uses default config (offline-first)
/// final result = await engine.recognize('/path/to/audio.wav');
/// print(result.fullText);
/// for (final s in result.segments) {
///   print('${s.startSec}-${s.endSec}: ${s.text} (conf=${s.confidence})');
/// }
/// ```
///
/// Internally, the engine selects a provider based on [AsrConfig]:
/// - [SystemAsrProvider] — OS built-in (interface spot, P6)
/// - [LocalAiAsrProvider] — local AI model (whisper.cpp via FFI)
/// - [CloudAsrProvider] — cloud ASR service (opt-in, HTTP)
///
/// If the preferred provider fails or returns no segments, the engine walks
/// the [AsrConfig.fallback] chain. All provider exceptions are caught
/// internally — the caller only sees the final [AsrResult] (empty if every
/// provider failed). Segments below [AsrConfig.minConfidence] are filtered.
class AsrEngine {
  AsrConfig _config;
  final Map<AsrEngineType, AsrProvider> _providers;
  final KylinLog _log;

  /// Creates an ASR engine with the given [config].
  ///
  /// By default, all three providers are registered. The app can inject custom
  /// providers (e.g. a mock for testing) via [providers].
  factory AsrEngine({
    AsrConfig config = const AsrConfig(),
    Map<AsrEngineType, AsrProvider>? providers,
  }) {
    final p = providers ??
        {
          AsrEngineType.system: SystemAsrProvider(),
          AsrEngineType.localAi: LocalAiAsrProvider(),
          AsrEngineType.cloud: CloudAsrProvider(
            endpoint: config.cloudEndpoint,
            apiKey: config.cloudApiKey,
          ),
        };
    return AsrEngine._(config, p, logger('asr-engine'));
  }

  AsrEngine._(this._config, this._providers, this._log);

  /// Current configuration. Read-only for callers; use [updateConfig] to change.
  AsrConfig get config => _config;

  /// Update the configuration at runtime (e.g. when the user changes their
  /// ASR engine preference or language in Settings).
  ///
  /// This only changes the preferred/fallback chain, minConfidence, and
  /// language. To change the cloud endpoint, create a new [AsrEngine] with a
  /// new [AsrConfig.cloudEndpoint] (or inject a new [CloudAsrProvider]).
  void updateConfig(AsrConfig config) {
    _config = config;
  }

  /// Check which providers are available on this device.
  ///
  /// Useful for the Settings UI to show enabled/disabled states.
  Future<Map<AsrEngineType, bool>> availability() async {
    final result = <AsrEngineType, bool>{};
    for (final entry in _providers.entries) {
      try {
        result[entry.key] = await entry.value.isAvailable();
      } catch (_) {
        result[entry.key] = false;
      }
    }
    return result;
  }

  /// Recognize speech from an audio file. **The black box entry point.**
  ///
  /// Returns an [AsrResult] with the full transcript + timed segments.
  /// Segments below [AsrConfig.minConfidence] are filtered out as noise, and
  /// [AsrResult.fullText] is recomputed from the kept segments.
  ///
  /// If the preferred provider fails or returns no segments, the engine tries
  /// [AsrConfig.fallback] in order. If all providers fail, returns an empty
  /// [AsrResult].
  Future<AsrResult> recognize(String wavPath) async {
    final chain = [_config.preferred, ..._config.fallback];
    AsrResult? result;

    for (final type in chain) {
      final provider = _providers[type];
      if (provider == null) continue;

      try {
        final candidate = await provider.recognize(wavPath);
        if (candidate.segments.isNotEmpty || candidate.fullText.isNotEmpty) {
          result = candidate;
          break;
        }
      } catch (e) {
        // Provider failed — try next in fallback chain.
        _log.warn('provider failed, trying next in chain', {
          'type': type.name,
          'error': e.toString(),
        });
        continue;
      }
    }

    // Build the final result, applying the confidence filter.
    if (result == null) return AsrResult.empty();

    final filtered = result.segments
        .where((s) => s.confidence >= _config.minConfidence)
        .toList();

    // If filtering removed everything but we had text, keep the text-only
    // result (some providers report text without segment confidence).
    if (filtered.isEmpty && result.segments.isEmpty) {
      return result;
    }

    return AsrResult(
      fullText: _joinSegmentText(filtered),
      language: result.language,
      durationMs: result.durationMs,
      segments: filtered,
    );
  }

  /// Join segment texts into a single transcript. Uses a space for segments
  /// that already end in punctuation/space, otherwise a space separator.
  String _joinSegmentText(List<AsrSegment> segments) {
    if (segments.isEmpty) return '';
    final buf = StringBuffer();
    for (final s in segments) {
      if (buf.isNotEmpty) buf.write(' ');
      buf.write(s.text);
    }
    return buf.toString();
  }
}
