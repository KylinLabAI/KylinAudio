/// KylinAudio unified local-file logger (Dart / Flutter, ASR engine bridge).
///
/// Contract: structured JSON envelope, 32-hex `trace_id`, sink-level
/// redaction of secret-ish field names. Add-only module — existing
/// print/debugPrint calls are untouched; import this when you want the
/// aligned structured path.
library;

import 'dart:convert';
import 'dart:io';
import 'dart:math';

import 'package:flutter/foundation.dart';

const String _service = 'kylin-audio';

const Set<String> _redactKeys = {
  'password',
  'token',
  'authorization',
  'secret',
  'cookie',
  'ssn',
  'id_card',
  'phone',
  'email',
  'api_key',
};

/// 32-char lowercase hex trace id (W3C traceparent format).
String newTraceId() {
  final rnd = Random.secure();
  const hex = '0123456789abcdef';
  return String.fromCharCodes(
    Iterable.generate(32, (_) => hex.codeUnitAt(rnd.nextInt(16))),
  );
}

/// A bound logger instance carrying a component name and optional trace_id.
class KylinLog {
  KylinLog(this.component, [this.traceId = 'no-trace']);

  final String component;
  String traceId;

  KylinLog bindTrace(String tid) => KylinLog(component, tid);

  void _emit(String level, String message, Map<String, dynamic>? fields) {
    final upper = level.toUpperCase();
    final envelope = <String, dynamic>{
      'timestamp': DateTime.now().toUtc().toIso8601String(),
      'level': upper,
      'service': _service,
      'trace_id': traceId,
      'logger': component,
      'message': message,
      'fields': _redact(fields),
    };
    final line = jsonEncode(envelope);
    // dev pretty to stderr; prod write local JSON file.
    if (kReleaseMode) {
      _appendToFile(line);
    } else {
      stderr.writeln('[$level] $component: $message ${jsonEncode(_redact(fields))}');
    }
  }

  void info(String message, [Map<String, dynamic>? fields]) => _emit('INFO', message, fields);
  void warn(String message, [Map<String, dynamic>? fields]) => _emit('WARN', message, fields);
  void error(String message, [Map<String, dynamic>? fields]) => _emit('ERROR', message, fields);
  void debug(String message, [Map<String, dynamic>? fields]) => _emit('DEBUG', message, fields);

  void _appendToFile(String line) {
    try {
      final home = Platform.environment['HOME'] ?? Directory.current.path;
      final dir = Directory('$home/.kylin/asr/logs');
      if (!dir.existsSync()) dir.createSync(recursive: true);
      final file = File(
        '${dir.path}/$_service-${DateTime.now().toIso8601String().substring(0, 10)}.log',
      );
      file.writeAsStringSync('$line\n', mode: FileMode.append, flush: true);
    } catch (_) {
      // best-effort
    }
  }

  Map<String, dynamic> _redact(Map<String, dynamic>? fields) {
    final out = <String, dynamic>{};
    fields?.forEach((k, v) {
      out[k] = _redactKeys.contains(k.toLowerCase()) ? '***' : v;
    });
    return out;
  }
}

/// Create a logger bound to a component (and optional trace_id).
KylinLog logger(String component, [String traceId = 'no-trace']) =>
    KylinLog(component, traceId);

KylinLog withTrace(KylinLog log, String traceId) => log.bindTrace(traceId);
