/// ASR segment — the universal output unit of all ASR providers.
///
/// Every provider (system / local-AI / cloud) must produce these via an
/// [AsrResult]. Times are in seconds from the start of the audio.
class AsrSegment {
  /// Transcript text for this segment.
  final String text;

  /// Segment start time, in seconds from audio start.
  final double startSec;

  /// Segment end time, in seconds from audio start.
  final double endSec;

  /// Recognition confidence (0.0–1.0). Some system SDKs (Android, HarmonyOS)
  /// do not expose per-segment confidence and report 1.0.
  final double confidence;

  const AsrSegment({
    required this.text,
    required this.startSec,
    required this.endSec,
    required this.confidence,
  });

  Map<String, dynamic> toJson() => {
        'text': text,
        'startSec': startSec,
        'endSec': endSec,
        'confidence': confidence,
      };

  factory AsrSegment.fromJson(Map<String, dynamic> json) => AsrSegment(
        text: json['text'] as String? ?? '',
        startSec: (json['startSec'] as num? ?? json['start'] as num? ?? 0)
            .toDouble(),
        endSec: (json['endSec'] as num? ?? json['end'] as num? ?? 0)
            .toDouble(),
        // Default 1.0 (not 0.0): some providers (cloud /inference, Android,
        // HarmonyOS) don't report per-segment confidence. Defaulting to 0
        // would silently drop all their segments under any positive
        // minConfidence filter; 1.0 treats "unknown" as "keep".
        confidence: (json['confidence'] as num? ?? 1.0).toDouble(),
      );

  @override
  String toString() =>
      'AsrSegment("$text", ${startSec.toStringAsFixed(2)}-${endSec.toStringAsFixed(2)}s, conf=${confidence.toStringAsFixed(2)})';
}

/// ASR result — the unified output of every provider and of [AsrEngine].
///
/// [fullText] is the concatenation of all (post-filter) segment texts.
/// [durationMs] is the audio duration in milliseconds (0 if unknown).
class AsrResult {
  /// Full transcript — segments joined. Empty if recognition failed.
  final String fullText;

  /// Detected/used language: `"zh"`, `"en"`, `"auto"`, etc.
  final String language;

  /// Audio duration in milliseconds (0 if the provider didn't report it).
  final int durationMs;

  /// Recognized segments (after [AsrConfig.minConfidence] filtering).
  final List<AsrSegment> segments;

  const AsrResult({
    required this.fullText,
    required this.language,
    required this.durationMs,
    required this.segments,
  });

  /// Empty result — returned when every provider in the chain fails.
  factory AsrResult.empty() =>
      const AsrResult(fullText: '', language: 'auto', durationMs: 0, segments: []);

  Map<String, dynamic> toJson() => {
        'text': fullText,
        'language': language,
        'durationMs': durationMs,
        'segments': segments.map((s) => s.toJson()).toList(),
      };

  factory AsrResult.fromJson(Map<String, dynamic> json) => AsrResult(
        fullText: json['text'] as String? ??
            json['fullText'] as String? ??
            '',
        language: json['language'] as String? ?? 'auto',
        durationMs: (json['durationMs'] as num? ??
                ((json['duration'] as num?)?.toDouble() ?? 0) * 1000)
            .toInt(),
        segments: ((json['segments'] as List?) ?? [])
            .map((s) => AsrSegment.fromJson(Map<String, dynamic>.from(s as Map)))
            .toList(),
      );

  @override
  String toString() =>
      'AsrResult("${fullText.length > 40 ? '${fullText.substring(0, 40)}…' : fullText}", ${segments.length} segs, ${durationMs}ms)';
}
