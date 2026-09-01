/// ASR engine type — identifies which strategy the engine uses internally.
///
/// The caller should NOT need to know which type is active — [AsrEngine] is
/// a black box. This enum exists only for configuration and diagnostics.
enum AsrEngineType {
  /// OS built-in ASR (iOS/macOS SpeechKit / Android SpeechRecognizer /
  /// HarmonyOS CoreSpeechKit / Windows WinRT). Zero added app size,
  /// system-optimized, works fully offline when on-device mode is available.
  ///
  /// KylinASR: interface spot only — wired to native system backends in P6.
  /// Before P6 the provider reports unavailable.
  system,

  /// Local AI model ASR (whisper.cpp via `dart:ffi`). Bundled model, works
  /// offline, cross-platform identical transcripts. Increases app size by the
  /// model (~142 MB for ggml-base).
  localAi,

  /// Cloud ASR service (HTTP API). Highest accuracy but sends the audio to a
  /// remote server — privacy-sensitive. Only used when the user explicitly
  /// opts in and configures an endpoint.
  cloud,
}

/// ASR configuration — user preference for engine selection.
///
/// The app persists this (e.g. via SharedPreferences) and passes it to
/// [AsrEngine]. The engine package itself has no storage dependency.
class AsrConfig {
  /// Preferred engine. If it fails or is unavailable, [fallback] is tried
  /// in order.
  final AsrEngineType preferred;

  /// Fallback chain — tried in order if [preferred] fails or is unavailable.
  final List<AsrEngineType> fallback;

  /// Cloud ASR endpoint (only used when [preferred] or [fallback] includes
  /// [AsrEngineType.cloud]). Example: `https://asr.example.com`.
  final String? cloudEndpoint;

  /// Cloud ASR API key (sent as `Authorization: Bearer <key>`).
  final String? cloudApiKey;

  /// Hard minimum per-segment confidence. Segments below this are dropped as
  /// noise. Default 0.0 — keeps all segments (system SDKs without confidence
  /// report 1.0; whisper per-segment confidence is already conservative).
  final double minConfidence;

  /// Recognition language: `"zh"`, `"en"`, `"auto"`. Passed to the active
  /// provider. Defaults to `"auto"` (provider selects).
  final String language;

  /// Offline-first default (KylinASR identity): local AI preferred, **no**
  /// cloud fallback. Audio never leaves the device unless the app opts in.
  const AsrConfig({
    this.preferred = AsrEngineType.localAi,
    this.fallback = const [],
    this.cloudEndpoint,
    this.cloudApiKey,
    this.minConfidence = 0.0,
    this.language = 'auto',
  });

  /// RecXia-compatible privacy-first default: system ASR first, no cloud/local
  /// fallback. Kept for drop-in parity with `sancask_asr_engine.AsrConfig`.
  const AsrConfig.privacyFirst()
      : preferred = AsrEngineType.system,
        fallback = const [],
        cloudEndpoint = null,
        cloudApiKey = null,
        minConfidence = 0.0,
        language = 'auto';

  AsrConfig copyWith({
    AsrEngineType? preferred,
    List<AsrEngineType>? fallback,
    String? cloudEndpoint,
    String? cloudApiKey,
    double? minConfidence,
    String? language,
  }) {
    return AsrConfig(
      preferred: preferred ?? this.preferred,
      fallback: fallback ?? this.fallback,
      cloudEndpoint: cloudEndpoint ?? this.cloudEndpoint,
      cloudApiKey: cloudApiKey ?? this.cloudApiKey,
      minConfidence: minConfidence ?? this.minConfidence,
      language: language ?? this.language,
    );
  }
}
