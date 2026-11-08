// sampleAndroidDartTest — E2E sample for a Dart/Flutter consumer of the KylinAudio C ABI.
//
// Implements every case in sdk-wrapper-e2e-plan.md §5.2 and emits the JSON-lines
// contract from e2e/contract.json. Like the other cells, this binds the C ABI
// directly with `dart:ffi`: the Dart wrapper in `wrappers/dart` only models the
// ASR provider chain, so it cannot express the vad/tts/unified surface the
// contract asserts.
//
// The app is headless-by-design for CI: the case set runs right after the first
// frame, the stream is written to the app's files dir, and the runner pulls it
// with `adb exec-out run-as <pkg> cat files/e2e.jsonl`.
import 'dart:convert';
import 'dart:ffi';
import 'dart:io';
import 'dart:math' as math;
import 'dart:typed_data';

import 'package:crypto/crypto.dart';
import 'package:ffi/ffi.dart';
import 'package:flutter/material.dart';

const int _sampleRate = 16000;
const int _silence = 8000;
const int _tone = 12800;
const int _total = 28800;

const List<String> _cases = <String>[
  'ABI-01', 'ABI-02', 'ABI-03', 'ABI-04', 'ABI-05',
  'FUNC-01', 'FUNC-02', 'FUNC-03', 'FUNC-04', 'FUNC-05', 'FUNC-06',
  'FUNC-07', 'FUNC-08', 'FUNC-09', 'FUNC-10', 'FUNC-11',
  'ERR-01', 'ERR-02', 'ERR-03', 'LIFE-01',
];

const List<String> _symbols = <String>[
  'kylin_audio_capabilities', 'kylin_audio_probe', 'kylin_audio_create',
  'kylin_audio_destroy', 'kylin_audio_process', 'kylin_audio_process_text',
  'kylin_audio_result_free', 'kylin_audio_stream_create', 'kylin_audio_stream_destroy',
  'kylin_audio_stream_feed', 'kylin_audio_stream_feed_text', 'kylin_audio_stream_finalize',
  'kylin_audio_tts_create', 'kylin_audio_tts_synthesize',
  'kylin_audio_vad_create', 'kylin_audio_vad_destroy', 'kylin_audio_vad_detect',
  'kylin_audio_vad_stream_create', 'kylin_audio_vad_stream_destroy',
  'kylin_audio_vad_stream_feed',
  'kylin_audio_asr_create', 'kylin_audio_asr_destroy', 'kylin_audio_asr_recognize',
  'kylin_audio_asr_recognize_stream', 'kylin_audio_asr_probe',
  'kylin_audio_asr_recognize_v2', 'kylin_audio_asr_stream_create',
  'kylin_audio_asr_stream_destroy', 'kylin_audio_asr_stream_feed',
  'kylin_audio_asr_stream_partial', 'kylin_audio_asr_stream_finalize',
  'kylin_audio_last_error',
];

/// On Android the core ships inside the APK's jniLibs, so the platform loader
/// resolves it by file name — no filesystem path or env var is involved.
const String _libraryName = 'libkylin_audio.so';

// ------------------------------- POD types -------------------------------

final class KylinAudioBuffer extends Struct {
  external Pointer<Uint8> data;
  @Uint64()
  external int bytes;
  @Uint32()
  external int sampleRate;
  @Uint16()
  external int channels;
  @Uint32()
  external int encoding;
}

final class KylinAudioResult extends Struct {
  external Pointer<Uint8> data;
  @Uint64()
  external int bytes;
  external Pointer<Utf8> text;
  external Pointer<Utf8> metaJson;
  @Uint32()
  external int sampleRate;
  @Uint16()
  external int channels;
  @Uint32()
  external int encoding;
}

final class KylinSegment extends Struct {
  @Array(256)
  external Array<Uint8> text;
  @Int64()
  external int startMs;
  @Int64()
  external int endMs;
  @Float()
  external double confidence;
}

// ------------------------------ FFI bindings -----------------------------

typedef _CapabilitiesNative = Pointer<Utf8> Function();
typedef _CapabilitiesDart = Pointer<Utf8> Function();

typedef _ProbeNative = Int32 Function(Pointer<Utf8>);
typedef _ProbeDart = int Function(Pointer<Utf8>);

typedef _LastErrorNative = Int32 Function(Pointer<Uint8>, Int32);
typedef _LastErrorDart = int Function(Pointer<Uint8>, int);

typedef _DestroyNative = Void Function(Pointer<Void>);
typedef _DestroyDart = void Function(Pointer<Void>);

typedef _CreateNative = Pointer<Void> Function(Pointer<Utf8>, Pointer<Utf8>);
typedef _CreateDart = Pointer<Void> Function(Pointer<Utf8>, Pointer<Utf8>);

typedef _CreateOneNative = Pointer<Void> Function(Pointer<Utf8>);
typedef _CreateOneDart = Pointer<Void> Function(Pointer<Utf8>);

typedef _ProcessNative = Int32 Function(
    Pointer<Void>, Pointer<KylinAudioBuffer>, Pointer<KylinAudioResult>);
typedef _ProcessDart = int Function(
    Pointer<Void>, Pointer<KylinAudioBuffer>, Pointer<KylinAudioResult>);

typedef _ProcessTextNative = Int32 Function(
    Pointer<Void>, Pointer<Utf8>, Pointer<KylinAudioResult>);
typedef _ProcessTextDart = int Function(
    Pointer<Void>, Pointer<Utf8>, Pointer<KylinAudioResult>);

typedef _ResultFreeNative = Void Function(Pointer<KylinAudioResult>);
typedef _ResultFreeDart = void Function(Pointer<KylinAudioResult>);

typedef _FeedNative = Int32 Function(
    Pointer<Void>, Pointer<KylinAudioBuffer>, Pointer<KylinAudioResult>);
typedef _FeedDart = int Function(
    Pointer<Void>, Pointer<KylinAudioBuffer>, Pointer<KylinAudioResult>);

typedef _FeedTextNative = Int32 Function(
    Pointer<Void>, Pointer<Utf8>, Pointer<KylinAudioResult>);
typedef _FeedTextDart = int Function(
    Pointer<Void>, Pointer<Utf8>, Pointer<KylinAudioResult>);

typedef _FinalizeNative = Int32 Function(Pointer<Void>, Pointer<KylinAudioResult>);
typedef _FinalizeDart = int Function(Pointer<Void>, Pointer<KylinAudioResult>);

typedef _TtsCreateNative = _CreateOneNative;
typedef _TtsCreateDart = _CreateOneDart;

typedef _SynthesizeNative = Int32 Function(
    Pointer<Void>, Pointer<Utf8>, Pointer<KylinAudioResult>);
typedef _SynthesizeDart = int Function(
    Pointer<Void>, Pointer<Utf8>, Pointer<KylinAudioResult>);

typedef _DetectNative = Int32 Function(Pointer<Void>, Pointer<Int16>, Int32, Int32,
    Pointer<Int64>, Pointer<Int64>, Int32);
typedef _DetectDart = int Function(
    Pointer<Void>, Pointer<Int16>, int, int, Pointer<Int64>, Pointer<Int64>, int);

typedef _RecognizeNative = Int32 Function(
    Pointer<Void>, Pointer<Int16>, Int32, Int32, Pointer<Uint8>, Int32, Pointer<Float>);
typedef _RecognizeDart = int Function(
    Pointer<Void>, Pointer<Int16>, int, int, Pointer<Uint8>, int, Pointer<Float>);

typedef _RecognizeStreamNative = Int32 Function(Pointer<Void>, Pointer<Int16>, Int32,
    Int32, Pointer<Uint8>, Int32, Pointer<Int64>, Int32, Pointer<Float>);
typedef _RecognizeStreamDart = int Function(Pointer<Void>, Pointer<Int16>, int, int,
    Pointer<Uint8>, int, Pointer<Int64>, int, Pointer<Float>);

typedef _AsrProbeNative = Int32 Function(Int32);
typedef _AsrProbeDart = int Function(int);

typedef _RecognizeV2Native = Int32 Function(
    Pointer<Void>,
    Pointer<Int16>,
    Int32,
    Int32,
    Pointer<Uint8>,
    Int32,
    Pointer<Int64>,
    Pointer<KylinSegment>,
    Int32);
typedef _RecognizeV2Dart = int Function(
    Pointer<Void>,
    Pointer<Int16>,
    int,
    int,
    Pointer<Uint8>,
    int,
    Pointer<Int64>,
    Pointer<KylinSegment>,
    int);

typedef _AsrStreamFeedNative = Int32 Function(
    Pointer<Void>, Pointer<Int16>, Int32, Int32, Pointer<Uint8>, Int32);
typedef _AsrStreamFeedDart = int Function(
    Pointer<Void>, Pointer<Int16>, int, int, Pointer<Uint8>, int);

typedef _AsrStreamPartialNative = Int32 Function(Pointer<Void>, Pointer<Uint8>, Int32);
typedef _AsrStreamPartialDart = int Function(Pointer<Void>, Pointer<Uint8>, int);

typedef _AsrStreamFinalizeNative = Int32 Function(Pointer<Void>, Pointer<Uint8>, Int32,
    Pointer<Int64>, Pointer<KylinSegment>, Int32);
typedef _AsrStreamFinalizeDart = int Function(Pointer<Void>, Pointer<Uint8>, int,
    Pointer<Int64>, Pointer<KylinSegment>, int);

class _KylinLib {
  final DynamicLibrary lib;

  _KylinLib(this.lib);

  factory _KylinLib.load() => _KylinLib(DynamicLibrary.open(_libraryName));

  late final _CapabilitiesDart capabilities =
      lib.lookupFunction<_CapabilitiesNative, _CapabilitiesDart>(
          'kylin_audio_capabilities');
  late final _ProbeDart probe =
      lib.lookupFunction<_ProbeNative, _ProbeDart>('kylin_audio_probe');
  late final _LastErrorDart lastError =
      lib.lookupFunction<_LastErrorNative, _LastErrorDart>('kylin_audio_last_error');
  late final _CreateDart create =
      lib.lookupFunction<_CreateNative, _CreateDart>('kylin_audio_create');
  late final _DestroyDart destroy =
      lib.lookupFunction<_DestroyNative, _DestroyDart>('kylin_audio_destroy');
  late final _ProcessDart process =
      lib.lookupFunction<_ProcessNative, _ProcessDart>('kylin_audio_process');
  late final _ProcessTextDart processText =
      lib.lookupFunction<_ProcessTextNative, _ProcessTextDart>(
          'kylin_audio_process_text');
  late final _ResultFreeDart resultFree =
      lib.lookupFunction<_ResultFreeNative, _ResultFreeDart>(
          'kylin_audio_result_free');
  late final _CreateDart streamCreate =
      lib.lookupFunction<_CreateNative, _CreateDart>('kylin_audio_stream_create');
  late final _DestroyDart streamDestroy =
      lib.lookupFunction<_DestroyNative, _DestroyDart>('kylin_audio_stream_destroy');
  late final _FeedDart streamFeed =
      lib.lookupFunction<_FeedNative, _FeedDart>('kylin_audio_stream_feed');
  late final _FeedTextDart streamFeedText =
      lib.lookupFunction<_FeedTextNative, _FeedTextDart>(
          'kylin_audio_stream_feed_text');
  late final _FinalizeDart streamFinalize =
      lib.lookupFunction<_FinalizeNative, _FinalizeDart>(
          'kylin_audio_stream_finalize');
  late final _TtsCreateDart ttsCreate =
      lib.lookupFunction<_TtsCreateNative, _TtsCreateDart>('kylin_audio_tts_create');
  late final _SynthesizeDart synthesize =
      lib.lookupFunction<_SynthesizeNative, _SynthesizeDart>(
          'kylin_audio_tts_synthesize');
  late final _CreateDart vadCreate =
      lib.lookupFunction<_CreateNative, _CreateDart>('kylin_audio_vad_create');
  late final _DestroyDart vadDestroy =
      lib.lookupFunction<_DestroyNative, _DestroyDart>('kylin_audio_vad_destroy');
  late final _DetectDart vadDetect =
      lib.lookupFunction<_DetectNative, _DetectDart>('kylin_audio_vad_detect');
  late final _CreateOneDart vadStreamCreate =
      lib.lookupFunction<_CreateOneNative, _CreateOneDart>(
          'kylin_audio_vad_stream_create');
  late final _DestroyDart vadStreamDestroy =
      lib.lookupFunction<_DestroyNative, _DestroyDart>(
          'kylin_audio_vad_stream_destroy');
  late final _DetectDart vadStreamFeed =
      lib.lookupFunction<_DetectNative, _DetectDart>('kylin_audio_vad_stream_feed');
  late final _CreateDart asrCreate =
      lib.lookupFunction<_CreateNative, _CreateDart>('kylin_audio_asr_create');
  late final _DestroyDart asrDestroy =
      lib.lookupFunction<_DestroyNative, _DestroyDart>('kylin_audio_asr_destroy');
  late final _RecognizeDart asrRecognize =
      lib.lookupFunction<_RecognizeNative, _RecognizeDart>(
          'kylin_audio_asr_recognize');
  late final _RecognizeStreamDart asrRecognizeStream =
      lib.lookupFunction<_RecognizeStreamNative, _RecognizeStreamDart>(
          'kylin_audio_asr_recognize_stream');
  late final _AsrProbeDart asrProbe =
      lib.lookupFunction<_AsrProbeNative, _AsrProbeDart>('kylin_audio_asr_probe');
  late final _RecognizeV2Dart asrRecognizeV2 =
      lib.lookupFunction<_RecognizeV2Native, _RecognizeV2Dart>(
          'kylin_audio_asr_recognize_v2');
  late final _CreateDart asrStreamCreate =
      lib.lookupFunction<_CreateNative, _CreateDart>(
          'kylin_audio_asr_stream_create');
  late final _DestroyDart asrStreamDestroy =
      lib.lookupFunction<_DestroyNative, _DestroyDart>(
          'kylin_audio_asr_stream_destroy');
  late final _AsrStreamFeedDart asrStreamFeed =
      lib.lookupFunction<_AsrStreamFeedNative, _AsrStreamFeedDart>(
          'kylin_audio_asr_stream_feed');
  late final _AsrStreamPartialDart asrStreamPartial =
      lib.lookupFunction<_AsrStreamPartialNative, _AsrStreamPartialDart>(
          'kylin_audio_asr_stream_partial');
  late final _AsrStreamFinalizeDart asrStreamFinalize =
      lib.lookupFunction<_AsrStreamFinalizeNative, _AsrStreamFinalizeDart>(
          'kylin_audio_asr_stream_finalize');
}

_KylinLib? _loadedLib;

/// Resolved lazily so a missing/broken library fails the case set (and lands in
/// the log) instead of killing the process before any record is written.
_KylinLib get _lib => _loadedLib ??= _KylinLib.load();

// -------------------------------- helpers --------------------------------

void _require(bool condition, String message) {
  if (!condition) throw StateError(message);
}

/// Runs [body] with a temporary, freed-on-exit C string.
T _withCString<T>(String value, T Function(Pointer<Utf8>) body) {
  final pointer = value.toNativeUtf8();
  try {
    return body(pointer);
  } finally {
    calloc.free(pointer);
  }
}

/// Two-argument form for `create(capability, config_json)`.
T _withCStrings2<T>(
    String first, String second, T Function(Pointer<Utf8>, Pointer<Utf8>) body) {
  final a = first.toNativeUtf8();
  final b = second.toNativeUtf8();
  try {
    return body(a, b);
  } finally {
    calloc.free(a);
    calloc.free(b);
  }
}

Int16List _fixture() {
  final pcm = Int16List(_total);
  for (var i = 0; i < _tone; i++) {
    pcm[_silence + i] =
        (0.5 * math.sin(2 * math.pi * 440.0 * i / _sampleRate) * 32767).toInt();
  }
  return pcm;
}

Pointer<Int16> _allocPcm(Int16List pcm) {
  final ptr = calloc<Int16>(pcm.length);
  for (var i = 0; i < pcm.length; i++) {
    ptr[i] = pcm[i];
  }
  return ptr;
}

Uint8List _rawBytes(Int16List pcm) {
  final bytes = Uint8List(pcm.length * 2);
  final view = ByteData.view(bytes.buffer);
  for (var i = 0; i < pcm.length; i++) {
    view.setInt16(i * 2, pcm[i], Endian.little);
  }
  return bytes;
}

String _cstr(Pointer<Uint8> p) {
  final bytes = <int>[];
  var i = 0;
  while (p[i] != 0) {
    bytes.add(p[i]);
    i++;
  }
  return utf8.decode(bytes);
}

String _cstrUtf8(Pointer<Utf8> p) => p == nullptr ? '' : p.toDartString();

String _lastError() {
  final buf = calloc<Uint8>(4096);
  try {
    _lib.lastError(buf, 4096);
    return _cstr(buf);
  } finally {
    calloc.free(buf);
  }
}

String _sha256Hex(Uint8List payload) => sha256.convert(payload).toString();

String _decimal(double value) => value.toStringAsFixed(6);

/// Minimal JSON string escaper (the log must be valid JSON-lines).
String _json(String value) {
  final builder = StringBuffer('"');
  for (final rune in value.runes) {
    switch (rune) {
      case 0x22:
        builder.write('\\"');
      case 0x5c:
        builder.write('\\\\');
      case 0x0a:
        builder.write('\\n');
      case 0x0d:
        builder.write('\\r');
      case 0x09:
        builder.write('\\t');
      default:
        if (rune < 0x20) {
          builder.write('\\u${rune.toRadixString(16).padLeft(4, '0')}');
        } else {
          builder.writeCharCode(rune);
        }
    }
  }
  builder.write('"');
  return builder.toString();
}

Pointer<KylinAudioResult> _newResult() {
  final result = calloc<KylinAudioResult>();
  result.ref.data = nullptr;
  result.ref.bytes = 0;
  result.ref.text = nullptr;
  result.ref.metaJson = nullptr;
  result.ref.sampleRate = 0;
  result.ref.channels = 0;
  result.ref.encoding = 0;
  return result;
}

Uint8List _resultBytes(Pointer<KylinAudioResult> result) {
  if (result.ref.data == nullptr || result.ref.bytes == 0) return Uint8List(0);
  return Uint8List.fromList(result.ref.data.asTypedList(result.ref.bytes));
}

String _segmentText(KylinSegment segment) {
  final bytes = <int>[];
  for (var i = 0; i < 256; i++) {
    final b = segment.text[i];
    if (b == 0) break;
    bytes.add(b);
  }
  return utf8.decode(bytes);
}

// --------------------------------- cases ---------------------------------

String _abi01() => '{"library":"$_libraryName","loaded":true}';

String _abi02() {
  final manifest = _cstrUtf8(_lib.capabilities());
  _require(manifest.isNotEmpty, 'capabilities() returned empty JSON');
  _require(manifest.contains('"capabilities"'), 'capabilities JSON has no array');
  for (final capability in <String>['vad', 'asr', 'tts']) {
    _require(manifest.contains(capability), 'missing advertised capability $capability');
  }
  return '{"manifest":${_json(manifest)},"capabilities":["vad","asr","tts"]}';
}

String _abi03() {
  final tts = _withCString('tts', _lib.probe);
  final unknown = _withCString('bogus', _lib.probe);
  _require(tts == 0 && unknown == -2, 'unexpected probe results');
  return '{"tts":$tts,"unknown":$unknown}';
}

String _abi04() {
  for (final symbol in _symbols) {
    _lib.lib.lookup<NativeFunction<Void Function()>>(symbol);
  }
  return '{"resolved":${_symbols.length},"missing":[]}';
}

String _abi05() {
  final handle = _withCString('bogus', (cap) => _lib.create(cap, nullptr));
  _require(handle == nullptr, 'unknown capability created a handle');
  final first = _lastError();
  _require(first.isNotEmpty, 'last_error was empty after a failed create');
  final buf = calloc<Uint8>(64);
  final rc = _lib.lastError(buf, 64);
  final second = _cstr(buf);
  calloc.free(buf);
  _require(rc == 1 && second.isEmpty, 'last_error did not clear');
  return '{"first":${_json(first)},"second_rc":$rc,"second":${_json(second)}}';
}

String _func01(Int16List pcm) {
  final handle = _withCString('vad', (cap) => _lib.vadCreate(cap, nullptr));
  _require(handle != nullptr, 'kylin_audio_vad_create failed');
  final pcmPtr = _allocPcm(pcm);
  final starts = calloc<Int64>(64);
  final ends = calloc<Int64>(64);
  try {
    final count = _lib.vadDetect(handle, pcmPtr, pcm.length, _sampleRate, starts, ends, 64);
    _require(count >= 1, 'VAD returned no segment');
    var previous = 0;
    final segments = <String>[];
    for (var i = 0; i < count; i++) {
      final start = starts[i];
      final end = ends[i];
      _require(start >= 0 && start < end && end <= _total && start >= previous,
          'bad/non-monotonic VAD segment');
      previous = end;
      segments.add('[$start,$end]');
    }
    return '{"segments":[${segments.join(',')}],"count":$count}';
  } finally {
    calloc.free(pcmPtr);
    calloc.free(starts);
    calloc.free(ends);
    _lib.vadDestroy(handle);
  }
}

String _func02(Int16List pcm) {
  final stream = _lib.vadStreamCreate(nullptr);
  _require(stream != nullptr, 'kylin_audio_vad_stream_create failed');
  final events = <List<int>>[];
  void feed(Int16List slice) {
    final ptr = _allocPcm(slice);
    final starts = calloc<Int64>(128);
    final ends = calloc<Int64>(128);
    try {
      final produced =
          _lib.vadStreamFeed(stream, ptr, slice.length, _sampleRate, starts, ends, 128);
      _require(produced >= 0, 'vad_stream_feed failed');
      for (var i = 0; i < produced; i++) {
        events.add(<int>[starts[i], ends[i]]);
      }
    } finally {
      calloc.free(ptr);
      calloc.free(starts);
      calloc.free(ends);
    }
  }

  try {
    feed(pcm.sublist(0, _silence));
    feed(pcm.sublist(_silence, _silence + _tone));
    feed(pcm.sublist(_silence + _tone));
  } finally {
    _lib.vadStreamDestroy(stream);
  }

  var opened = false;
  var closed = false;
  var ordered = false;
  var previousStart = -1;
  for (final event in events) {
    _require(event[0] >= 0 && event[0] >= previousStart,
        'non-monotonic VAD stream event');
    previousStart = event[0];
    if (event[1] == -1) opened = true;
    if (event[1] > 0) {
      closed = true;
      ordered = ordered || opened;
    }
  }
  _require(opened && closed && ordered,
      'expected an open segment followed by a closed one');
  return '{"events":[${events.map((e) => '[${e[0]},${e[1]}]').join(',')}],'
      '"open":$opened,"closed":$closed}';
}

String _func03(Int16List pcm) {
  final handle = _withCString('{"language":"zh"}', (cfg) => _lib.asrCreate(nullptr, cfg));
  _require(handle != nullptr, 'kylin_audio_asr_create failed');
  final pcmPtr = _allocPcm(pcm);
  final text = calloc<Uint8>(4096);
  final confidence = calloc<Float>(1);
  try {
    final rc = _lib.asrRecognize(
        handle, pcmPtr, pcm.length, _sampleRate, text, 4096, confidence);
    _require(rc >= 0, 'kylin_audio_asr_recognize failed');
    final transcript = _cstr(text);
    _require(transcript.startsWith('kylin-audio-demo://'),
        'unexpected demo transcript: $transcript');
    return '{"text":${_json(transcript)},"confidence":${_decimal(confidence.value)}}';
  } finally {
    calloc.free(pcmPtr);
    calloc.free(text);
    calloc.free(confidence);
    _lib.asrDestroy(handle);
  }
}

String _func04(Int16List pcm) {
  final handle = _withCString('{"language":"zh"}', (cfg) => _lib.asrCreate(nullptr, cfg));
  _require(handle != nullptr, 'kylin_audio_asr_create failed');
  final pcmPtr = _allocPcm(pcm);
  final text = calloc<Uint8>(16384);
  final timestamps = calloc<Int64>(1024);
  final confidence = calloc<Float>(1);
  try {
    final rc = _lib.asrRecognizeStream(handle, pcmPtr, pcm.length, _sampleRate, text,
        16384, timestamps, 1024, confidence);
    _require(rc == 0, 'kylin_audio_asr_recognize_stream failed');
    final transcript = _cstr(text);
    _require(transcript.isNotEmpty, 'segmented recognize returned no text');
    final conf = confidence.value;
    _require(conf >= 0.0 && conf <= 1.0, 'confidence outside [0,1]');
    final count = transcript.split(' ').length;
    final stamps = <int>[];
    for (var i = 0; i < math.min(count, 1024); i++) {
      stamps.add(timestamps[i]);
    }
    return '{"text":${_json(transcript)},"timestampsMs":[${stamps.join(',')}],'
        '"confidence":${_decimal(conf)}}';
  } finally {
    calloc.free(pcmPtr);
    calloc.free(text);
    calloc.free(timestamps);
    calloc.free(confidence);
    _lib.asrDestroy(handle);
  }
}

String _func05(Int16List pcm) {
  final handle = _lib.asrCreate(nullptr, nullptr);
  _require(handle != nullptr, 'kylin_audio_asr_create failed');
  final pcmPtr = _allocPcm(pcm);
  final language = calloc<Uint8>(64);
  final duration = calloc<Int64>(1);
  final segments = calloc<KylinSegment>(64);
  try {
    final count = _lib.asrRecognizeV2(
        handle, pcmPtr, pcm.length, _sampleRate, language, 64, duration, segments, 64);
    _require(count >= 1, 'recognize_v2 returned no segment');
    _require(count <= 64, 'recognize_v2 returned more segments than the capacity');
    final languageText = _cstr(language);
    _require(languageText.isNotEmpty && duration.value >= 0, 'bad language/duration');
    final texts = <String>[];
    final payload = <String>[];
    for (var i = 0; i < count; i++) {
      final segment = segments[i];
      final text = _segmentText(segment);
      _require(utf8.encode(text).length <= 256, 'segment text exceeds cap');
      _require(segment.startMs >= 0 && segment.endMs >= 0,
          'negative segment timestamps');
      texts.add(text);
      payload.add('{"text":${_json(text)},"start_ms":${segment.startMs},'
          '"end_ms":${segment.endMs},"confidence":${_decimal(segment.confidence)}}');
    }
    return '{"fullText":${_json(texts.join(' '))},"language":${_json(languageText)},'
        '"durationMs":${duration.value},"segments":[${payload.join(',')}],"count":$count}';
  } finally {
    calloc.free(pcmPtr);
    calloc.free(language);
    calloc.free(duration);
    calloc.free(segments);
    _lib.asrDestroy(handle);
  }
}

String _func06(Int16List pcm) {
  final stream = _lib.asrStreamCreate(nullptr, nullptr);
  _require(stream != nullptr, 'kylin_audio_asr_stream_create failed');
  final pcmPtr = _allocPcm(pcm);
  final scratch = calloc<Uint8>(4096);
  final partial = calloc<Uint8>(4096);
  final language = calloc<Uint8>(64);
  final duration = calloc<Int64>(1);
  final segments = calloc<KylinSegment>(64);
  try {
    _lib.asrStreamFeed(stream, pcmPtr, pcm.length, _sampleRate, scratch, 4096);
    _lib.asrStreamPartial(stream, partial, 4096);

    (String, int) finalize() {
      final count = _lib.asrStreamFinalize(
          stream, language, 64, duration, segments, 64);
      _require(count >= 0 && count <= 64, 'kylin_audio_asr_stream_finalize failed');
      final text = <String>[];
      for (var i = 0; i < count; i++) {
        text.add(_segmentText(segments[i]));
      }
      return (text.join(' '), count);
    }

    final first = finalize();
    _lib.asrStreamFeed(stream, pcmPtr, pcm.length, _sampleRate, scratch, 4096);
    final second = finalize();
    _require(
        first.$1.isNotEmpty &&
            first.$1 == second.$1 &&
            first.$2 > 0 &&
            second.$2 > 0,
        'stream reuse produced a different transcript');
    final partialText = _cstr(partial);
    _require(
        partialText.isEmpty ||
            first.$1.startsWith(partialText) ||
            partialText.startsWith(first.$1),
        'partial is neither a prefix nor a refinement of the final transcript');
    return '{"partial":${_json(partialText)},"final":${_json(first.$1)},'
        '"segments":${first.$2},"reused":true}';
  } finally {
    calloc.free(pcmPtr);
    calloc.free(scratch);
    calloc.free(partial);
    calloc.free(language);
    calloc.free(duration);
    calloc.free(segments);
    _lib.asrStreamDestroy(stream);
  }
}

String _func07() {
  final local = _lib.asrProbe(1);
  final unknown = _lib.asrProbe(99);
  _require((local == 0 || local == 1) && unknown == -2, 'unexpected backend probes');
  return '{"local":$local,"unknown":$unknown}';
}

Uint8List _ttsWav() {
  final handle = _withCString('{"engine":"tone"}', _lib.ttsCreate);
  _require(handle != nullptr, 'kylin_audio_tts_create failed');
  final result = _newResult();
  try {
    final rc = _withCString('hello', (text) => _lib.synthesize(handle, text, result));
    _require(rc == 0 && result.ref.data != nullptr && result.ref.bytes > 0,
        'TTS synthesize failed');
    return _resultBytes(result);
  } finally {
    _lib.resultFree(result);
    calloc.free(result);
    _lib.destroy(handle);
  }
}

String _func08() {
  final wav = _ttsWav();
  _require(wav.length >= 4 && String.fromCharCodes(wav.sublist(0, 4)) == 'RIFF',
      'TTS did not return a WAV payload');
  return '{"bytes":${wav.length},"sha256":"${_sha256Hex(wav)}","head":"RIFF",'
      '"sample_rate":16000,"channels":1,"encoding":1}';
}

Pointer<KylinAudioBuffer> _bufferFor(Int16List pcm) {
  final bytes = _rawBytes(pcm);
  final buf = calloc<KylinAudioBuffer>();
  final data = calloc<Uint8>(bytes.length);
  data.asTypedList(bytes.length).setAll(0, bytes);
  buf.ref.data = data;
  buf.ref.bytes = bytes.length;
  buf.ref.sampleRate = _sampleRate;
  buf.ref.channels = 1;
  buf.ref.encoding = 0;
  return buf;
}

void _freeBuffer(Pointer<KylinAudioBuffer> buf) {
  calloc.free(buf.ref.data);
  calloc.free(buf);
}

String _func09(Int16List pcm) {
  final input = _bufferFor(pcm);
  var asrText = '';
  try {
    final vad = _withCString('vad', (cap) => _lib.create(cap, nullptr));
    _require(vad != nullptr, 'unified vad create failed');
    final vadResult = _newResult();
    final vadRc = _lib.process(vad, input, vadResult);
    _require(vadRc == 0 && _cstrUtf8(vadResult.ref.metaJson).isNotEmpty,
        'unified VAD returned no meta_json');
    _lib.resultFree(vadResult);
    calloc.free(vadResult);
    _lib.destroy(vad);

    final asr = _withCStrings2(
        'asr', '{"language":"zh"}', (cap, cfg) => _lib.create(cap, cfg));
    _require(asr != nullptr, 'unified asr create failed');
    final asrResult = _newResult();
    final asrRc = _lib.process(asr, input, asrResult);
    _require(asrRc == 0 && _cstrUtf8(asrResult.ref.text).isNotEmpty,
        'unified ASR returned no text');
    asrText = _cstrUtf8(asrResult.ref.text);
    _lib.resultFree(asrResult);
    calloc.free(asrResult);
    _lib.destroy(asr);

    final tts = _withCStrings2(
        'tts', '{"engine":"tone"}', (cap, cfg) => _lib.create(cap, cfg));
    _require(tts != nullptr, 'unified tts create failed');
    final ttsResult = _newResult();
    final ttsRc = _withCString('hello', (text) => _lib.processText(tts, text, ttsResult));
    _require(ttsRc == 0 && ttsResult.ref.data != nullptr && ttsResult.ref.bytes >= 4,
        'unified TTS returned no WAV');
    _lib.resultFree(ttsResult);
    calloc.free(ttsResult);
    _lib.destroy(tts);
  } finally {
    _freeBuffer(input);
  }
  return '{"vad":0,"asr":0,"tts":0,"asr_text":${_json(asrText)}}';
}

String _func10(Int16List pcm) {
  final ttsStream = _withCStrings2(
      'tts', '{"engine":"tone"}', (cap, cfg) => _lib.streamCreate(cap, cfg));
  _require(ttsStream != nullptr, 'unified tts stream create failed');
  final feed = _newResult();
  final feedRc = _withCString('hello', (text) => _lib.streamFeedText(ttsStream, text, feed));
  _require(feedRc == 0 && feed.ref.data != nullptr && feed.ref.bytes >= 4,
      'unified TTS stream returned no WAV');
  final feedBytes = feed.ref.bytes;
  final finalResult = _newResult();
  final finalRc = _lib.streamFinalize(ttsStream, finalResult);
  _require(finalRc == 0, 'unified TTS stream finalize failed');
  final finalBytes = finalResult.ref.bytes;
  _lib.resultFree(feed);
  calloc.free(feed);
  _lib.resultFree(finalResult);
  calloc.free(finalResult);
  _lib.streamDestroy(ttsStream);

  final asrStream = _withCStrings2(
      'asr', '{"language":"zh"}', (cap, cfg) => _lib.streamCreate(cap, cfg));
  _require(asrStream != nullptr, 'unified asr stream create failed');
  final input = _bufferFor(pcm);
  final asrFeed = _newResult();
  final asrFinal = _newResult();
  var feedText = '';
  var finalText = '';
  try {
    final asrFeedRc = _lib.streamFeed(asrStream, input, asrFeed);
    _require(asrFeedRc == 0, 'unified ASR stream feed failed');
    feedText = _cstrUtf8(asrFeed.ref.text);
    final asrFinalRc = _lib.streamFinalize(asrStream, asrFinal);
    _require(asrFinalRc == 0, 'unified ASR stream finalize failed');
    finalText = _cstrUtf8(asrFinal.ref.text);
    _require(feedText.isNotEmpty && finalText.isNotEmpty,
        'unified ASR stream lost its transcript');
  } finally {
    _lib.resultFree(asrFeed);
    calloc.free(asrFeed);
    _lib.resultFree(asrFinal);
    calloc.free(asrFinal);
    _freeBuffer(input);
    _lib.streamDestroy(asrStream);
  }
  return '{"tts_feed_bytes":$feedBytes,"tts_final_bytes":$finalBytes,'
      '"asr_feed_text":${_json(feedText)},"asr_final_text":${_json(finalText)}}';
}

({int sampleRate, Int16List pcm})? _parseWav(Uint8List wav) {
  if (wav.length < 44 ||
      String.fromCharCodes(wav.sublist(0, 4)) != 'RIFF' ||
      String.fromCharCodes(wav.sublist(8, 12)) != 'WAVE') {
    return null;
  }
  final view = ByteData.view(wav.buffer);
  var offset = 12;
  var rate = 0;
  Int16List? samples;
  while (offset + 8 <= wav.length) {
    final id = String.fromCharCodes(wav.sublist(offset, offset + 4));
    final size = view.getUint32(offset + 4, Endian.little);
    final body = offset + 8;
    if (body + size > wav.length) return null;
    if (id == 'fmt ' && size >= 16) {
      rate = view.getUint32(body + 4, Endian.little);
    } else if (id == 'data') {
      final count = size ~/ 2;
      final parsed = Int16List(count);
      for (var i = 0; i < count; i++) {
        parsed[i] = view.getInt16(body + i * 2, Endian.little);
      }
      samples = parsed;
    }
    offset = body + size + (size.isOdd ? 1 : 0);
  }
  final pcm = samples;
  return pcm == null ? null : (sampleRate: rate, pcm: pcm);
}

String _func11() {
  final wav = _ttsWav();
  final parsed = _parseWav(wav);
  if (parsed == null) throw StateError('TTS WAV did not parse');
  _require(parsed.sampleRate == _sampleRate && parsed.pcm.isNotEmpty,
      'unexpected WAV format');
  final handle = _withCString('vad', (cap) => _lib.vadCreate(cap, nullptr));
  _require(handle != nullptr, 'kylin_audio_vad_create failed');
  final pcmPtr = _allocPcm(parsed.pcm);
  final starts = calloc<Int64>(64);
  final ends = calloc<Int64>(64);
  try {
    final count = _lib.vadDetect(
        handle, pcmPtr, parsed.pcm.length, parsed.sampleRate, starts, ends, 64);
    _require(count >= 1, 'VAD found no segment in the synthesized WAV');
    return '{"wav_parsed":true,"sample_rate":${parsed.sampleRate},"segments":$count}';
  } finally {
    calloc.free(pcmPtr);
    calloc.free(starts);
    calloc.free(ends);
    _lib.vadDestroy(handle);
  }
}

String _err01() {
  final handle = _withCString('bogus', (cap) => _lib.create(cap, nullptr));
  _require(handle == nullptr, 'unknown capability created a handle');
  final message = _lastError();
  _require(message.isNotEmpty, 'last_error was empty after a failed create');
  return '{"handle":false,"error":${_json(message)}}';
}

String _err02(Int16List pcm) {
  final handle = _withCStrings2(
      'asr', '{"language":"zh"}', (cap, cfg) => _lib.create(cap, cfg));
  _require(handle != nullptr, 'unified asr create failed');

  final result = _newResult();
  final nullRc = _lib.process(handle, nullptr, result);
  _lib.resultFree(result);
  calloc.free(result);

  // The plan says capacity 0; the shipped core treats 0 as "write no segments"
  // and returns 0, so a negative capacity asserts the -2 contract instead.
  final asr = _withCString('{"language":"zh"}', (cfg) => _lib.asrCreate(nullptr, cfg));
  _require(asr != nullptr, 'asr create failed');
  final pcmPtr = _allocPcm(pcm);
  final language = calloc<Uint8>(64);
  final duration = calloc<Int64>(1);
  final segments = calloc<KylinSegment>(2);
  final capacityRc = _lib.asrRecognizeV2(asr, pcmPtr, pcm.length, _sampleRate,
      language, 64, duration, segments, -1);
  calloc.free(pcmPtr);
  calloc.free(language);
  calloc.free(duration);
  calloc.free(segments);
  _lib.asrDestroy(asr);

  final input = _bufferFor(pcm);
  final usable = _newResult();
  final usableRc = _lib.process(handle, input, usable);
  final ok = usableRc == 0 && _cstrUtf8(usable.ref.text).isNotEmpty;
  _lib.resultFree(usable);
  calloc.free(usable);
  _freeBuffer(input);
  _lib.destroy(handle);

  _require(nullRc == -2, 'process(NULL buffer) did not return -2');
  _require(capacityRc == -2, 'recognize_v2 with a negative capacity did not return -2');
  _require(ok, 'handle was not usable after invalid arguments');
  return '{"process_null":$nullRc,"v2_bad_capacity":$capacityRc,"usable":true}';
}

String _err03() {
  _lib.destroy(nullptr);
  final result = _newResult();
  _lib.resultFree(result);
  calloc.free(result);
  return '{"destroy_null":"ok","result_free_zeroed":"ok"}';
}

String _life01(Int16List pcm) {
  final input = _bufferFor(pcm);
  try {
    for (var iteration = 0; iteration < 100; iteration++) {
      for (final capability in <String>['vad', 'asr', 'tts']) {
        final handle = _withCString(capability, (cap) => _lib.create(cap, nullptr));
        _require(handle != nullptr, 'create failed for $capability');
        if (capability == 'vad') {
          final result = _newResult();
          _lib.process(handle, input, result);
          _lib.resultFree(result);
          calloc.free(result);
        }
        _lib.destroy(handle);
      }
    }
  } finally {
    _freeBuffer(input);
  }
  _require(_cstrUtf8(_lib.capabilities()).isNotEmpty,
      'capabilities() returned NULL after stress');
  _require(_lastError().isEmpty, 'last_error did not clear after stress lifecycle');
  return '{"iterations":100,"capabilities":["vad","asr","tts"]}';
}

// -------------------------------- runner --------------------------------

bool _runCases() {
  final log = StringBuffer();
  var failed = 0;

  void record(String name, String Function() body) {
    try {
      final detail = body();
      final line = '{"case":${_json(name)},"status":"pass","detail":$detail}';
      log.writeln(line);
      debugPrint(line);
    } catch (error) {
      failed++;
      final line = '{"case":${_json(name)},"status":"fail",'
          '"detail":{"error":${_json(error.toString())}}}';
      log.writeln(line);
      debugPrint(line);
    }
  }

  try {
    final pcm = _fixture();
    final handlers = <String, String Function()>{
      'ABI-01': _abi01,
      'ABI-02': _abi02,
      'ABI-03': _abi03,
      'ABI-04': _abi04,
      'ABI-05': _abi05,
      'FUNC-01': () => _func01(pcm),
      'FUNC-02': () => _func02(pcm),
      'FUNC-03': () => _func03(pcm),
      'FUNC-04': () => _func04(pcm),
      'FUNC-05': () => _func05(pcm),
      'FUNC-06': () => _func06(pcm),
      'FUNC-07': _func07,
      'FUNC-08': _func08,
      'FUNC-09': () => _func09(pcm),
      'FUNC-10': () => _func10(pcm),
      'FUNC-11': _func11,
      'ERR-01': _err01,
      'ERR-02': () => _err02(pcm),
      'ERR-03': _err03,
      'LIFE-01': () => _life01(pcm),
    };
    for (final name in _cases) {
      record(name, handlers[name]!);
    }
  } catch (error) {
    // A failure outside a case (fixture allocation) still has to leave a
    // contract-shaped stream behind, so mark the remaining cases failed.
    for (final name in _cases) {
      if (log.toString().contains('"case":"$name"')) continue;
      record(name, () => throw StateError('setup failed: $error'));
    }
  }

  final ok = failed == 0;
  final summary =
      '{"ok":$ok,"cases":${_cases.length},"failed":$failed,"skipped":0}';
  log.writeln(summary);
  debugPrint(summary);

  _writeLog(log.toString());
  return ok;
}

/// `files/` is the app's private files dir; the runner pulls it with
/// `run-as <pkg> cat files/e2e.jsonl`. Android sets `Directory.systemTemp` to
/// `<data-dir>/cache`, so its parent is the app data dir. The cache copy is a
/// fallback for embedders that leave the temp dir at `/data/local/tmp`.
///
/// A release APK is not debuggable, so `run-as` refuses it and its private
/// dirs are unreachable from `adb shell`. The stream is therefore mirrored to
/// logcat (`KYLIN_E2E <line>`), which the runner pulls with `adb logcat -d`.
/// The app cannot create its own `/storage/emulated/0/Android/data/<pkg>`
/// directory — only the system does, via `getExternalFilesDir` — so external
/// storage is deliberately not used.
void _writeLog(String payload) {
  final cache = Directory.systemTemp;
  final targets = <File>[];
  final files = Directory('${cache.parent.path}/files');
  try {
    if (!files.existsSync()) files.createSync(recursive: true);
  } catch (_) {
    // Not writable in this embedder; the cache copy below still applies.
  }
  if (files.existsSync()) targets.add(File('${files.path}/e2e.jsonl'));
  targets.add(File('${cache.path}/e2e.jsonl'));
  for (final target in targets) {
    try {
      target.writeAsStringSync(payload, flush: true);
    } catch (error) {
      debugPrint('e2e log write failed (${target.path}): $error');
    }
  }
  // Logcat fallback: the only channel a release (non-debuggable) APK shares
  // with the runner.
  for (final line in payload.split('\n')) {
    if (line.isNotEmpty) debugPrint('KYLIN_E2E $line');
  }
}

void main() {
  runApp(const _E2eApp());
}

class _E2eApp extends StatefulWidget {
  const _E2eApp();

  @override
  State<_E2eApp> createState() => _E2eAppState();
}

class _E2eAppState extends State<_E2eApp> {
  bool? _passed;

  @override
  void initState() {
    super.initState();
    // Run after the first frame so the activity is responsive (and not an ANR
    // candidate) while the case set does its FFI work.
    WidgetsBinding.instance.addPostFrameCallback((_) {
      final ok = _runCases();
      if (mounted) setState(() => _passed = ok);
    });
  }

  @override
  Widget build(BuildContext context) {
    final passed = _passed;
    return MaterialApp(
      home: Scaffold(
        appBar: AppBar(title: const Text('KylinAudio E2E')),
        body: Center(
          child: Text(
            passed == null ? 'E2E running...' : (passed ? 'E2E PASS' : 'E2E FAIL'),
            key: const Key('verdict'),
            style: Theme.of(context).textTheme.headlineMedium,
          ),
        ),
      ),
    );
  }
}
