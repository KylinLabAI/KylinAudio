import 'dart:convert';
import 'dart:io';

import 'package:http/http.dart' as http;

import '../asr_config.dart';
import '../asr_provider.dart';
import '../asr_segment.dart';
import '../kylin_log.dart';

/// Cloud ASR provider — sends the audio to a remote ASR service via HTTP.
///
/// **PRIVACY WARNING**: This provider uploads the original audio to a cloud
/// server. Only use when the user explicitly opts in. Audio may contain speech
/// about people, meetings, or medical content — prefer [SystemAsrProvider] or
/// [LocalAiAsrProvider] for confidential material.
///
/// HTTP contract (matches the engine's self-built server + the unified cloud
/// contract in core/cloud/README.md):
/// ```
/// POST {endpoint}/inference
/// Headers: Authorization: Bearer {apiKey}
/// Body (multipart): file=<audio>, language=zh, response_format=verbose_json
/// Response JSON: { "text", "language", "duration"(sec float),
///                  "segments": [{"start","end","text"}] }
/// ```
///
/// The response uses the whisper.cpp/OpenAI `/inference` shape so the same
/// cloud endpoint can be the engine's own `tools/server/` OR a third-party
/// whisper-compatible service. `duration` (seconds float) is converted to ms.
class CloudAsrProvider implements AsrProvider {
  final String? endpoint;
  final String? apiKey;
  final String language;

  CloudAsrProvider({
    this.endpoint,
    this.apiKey,
    this.language = 'auto',
  });

  @override
  AsrEngineType get type => AsrEngineType.cloud;

  @override
  Future<bool> isAvailable() async {
    if (endpoint == null || endpoint!.isEmpty) return false;
    final log = logger('cloud');
    try {
      final sw = Stopwatch()..start();
      final response = await http
          .get(Uri.parse('$endpoint/health'))
          .timeout(const Duration(seconds: 3));
      log.info('health', {
        'url': '$endpoint/health',
        'status': response.statusCode,
        'duration_ms': sw.elapsedMilliseconds,
      });
      return response.statusCode == 200;
    } catch (_) {
      return false;
    }
  }

  @override
  Future<AsrResult> recognize(String wavPath) async {
    if (endpoint == null || endpoint!.isEmpty) {
      throw StateError('CloudAsrProvider: endpoint is not configured');
    }
    final log = logger('cloud');
    log.info('recognize start', {'url': '$endpoint/inference', 'wav': wavPath});

    final file = File(wavPath);
    if (!await file.exists()) {
      throw FileSystemException('Audio not found', wavPath);
    }

    final request = http.MultipartRequest(
      'POST',
      Uri.parse('$endpoint/inference'),
    );

    if (apiKey != null && apiKey!.isNotEmpty) {
      request.headers['Authorization'] = 'Bearer $apiKey';
    }

    request.fields['language'] = language;
    request.fields['response_format'] = 'verbose_json';
    request.files.add(await http.MultipartFile.fromPath('file', wavPath));

    final sw = Stopwatch()..start();
    final streamedResponse = await request.send().timeout(
          const Duration(seconds: 60),
        );
    final response = await http.Response.fromStream(streamedResponse);
    log.info('inference', {
      'status': response.statusCode,
      'duration_ms': sw.elapsedMilliseconds,
    });

    if (response.statusCode != 200) {
      throw Exception(
        'Cloud ASR failed: ${response.statusCode} ${response.body}',
      );
    }

    final json = jsonDecode(response.body) as Map<String, dynamic>;
    // The /inference contract uses "start"/"end" (not "startSec"/"endSec").
    // AsrResult.fromJson / AsrSegment.fromJson accept both shapes.
    final result = AsrResult.fromJson(json);
    log.info('recognize done', {'segments': result.segments.length});
    return result;
  }
}
