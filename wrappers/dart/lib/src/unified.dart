import 'dart:convert';
import 'dart:ffi';
import 'dart:io';
import 'dart:typed_data';

import 'package:ffi/ffi.dart';

/// Unified capability API of `libkylin_audio` (`kylin_audio.h`):
/// `capabilities` / `probe` / `create` / `process` / `stream` / `tts`.
///
/// This is the thin `dart:ffi` mirror only — no audio computation happens in
/// Dart. The typed `AsrEngine` providers stay the high-level ASR surface; this
/// file exposes the capability-generic entry point every other wrapper shares.

/// Buffer encoding tags (`kylin_audio.h`).
const int kylinAudioEncodingPcmS16Le = 0;
const int kylinAudioEncodingWav = 1;
const int kylinAudioEncodingUtf8 = 2;

/// Opaque unified handle (`KylinAudioCapabilityHandle`).
final class KylinAudioCapabilityHandle extends Opaque {}

/// Opaque unified stream (`KylinAudioStream`).
final class KylinAudioStreamHandle extends Opaque {}

/// Input buffer (`KylinAudioBuffer`): PCM, WAV or UTF-8 text + its format.
final class KylinAudioBuffer extends Struct {
  external Pointer<Uint8> data;

  @Size()
  external int bytes;

  @Uint32()
  external int sampleRate;

  @Uint16()
  external int channels;

  @Uint32()
  external int encoding;
}

/// Result buffer (`KylinAudioResult`): zero-initialize, release with
/// `kylin_audio_result_free`.
final class KylinAudioResult extends Struct {
  external Pointer<Uint8> data;

  @Size()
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

/// Decoded, already-released core result.
class AudioResultData {
  const AudioResultData({
    required this.data,
    this.text,
    this.metaJson,
    this.sampleRate = 0,
    this.channels = 0,
    this.encoding = kylinAudioEncodingPcmS16Le,
  });

  final Uint8List data;
  final String? text;
  final String? metaJson;
  final int sampleRate;
  final int channels;
  final int encoding;

  /// True when [data] starts with a RIFF/WAVE header.
  bool get isWav =>
      data.length >= 12 &&
      data[0] == 0x52 &&
      data[1] == 0x49 &&
      data[2] == 0x46 &&
      data[3] == 0x46 &&
      data[8] == 0x57 &&
      data[9] == 0x41 &&
      data[10] == 0x56 &&
      data[11] == 0x45;

  /// `meta_json` parsed when present.
  Map<String, dynamic>? get meta =>
      metaJson == null ? null : jsonDecode(metaJson!) as Map<String, dynamic>;
}

// ------------------------- FFI function types -------------------------

typedef _CapabilitiesNative = Pointer<Utf8> Function();
typedef _CapabilitiesDart = Pointer<Utf8> Function();

typedef _ProbeNative = Int32 Function(Pointer<Utf8> capability);
typedef _ProbeDart = int Function(Pointer<Utf8> capability);

typedef _CreateNative = Pointer<KylinAudioCapabilityHandle> Function(
    Pointer<Utf8> capability, Pointer<Utf8> configJson);
typedef _CreateDart = Pointer<KylinAudioCapabilityHandle> Function(
    Pointer<Utf8> capability, Pointer<Utf8> configJson);

typedef _DestroyNative = Void Function(Pointer<KylinAudioCapabilityHandle> handle);
typedef _DestroyDart = void Function(Pointer<KylinAudioCapabilityHandle> handle);

typedef _ProcessNative = Int32 Function(Pointer<KylinAudioCapabilityHandle> handle,
    Pointer<KylinAudioBuffer> input, Pointer<KylinAudioResult> out);
typedef _ProcessDart = int Function(Pointer<KylinAudioCapabilityHandle> handle,
    Pointer<KylinAudioBuffer> input, Pointer<KylinAudioResult> out);

typedef _ProcessTextNative = Int32 Function(Pointer<KylinAudioCapabilityHandle> handle,
    Pointer<Utf8> text, Pointer<KylinAudioResult> out);
typedef _ProcessTextDart = int Function(Pointer<KylinAudioCapabilityHandle> handle,
    Pointer<Utf8> text, Pointer<KylinAudioResult> out);

typedef _ResultFreeNative = Void Function(Pointer<KylinAudioResult> result);
typedef _ResultFreeDart = void Function(Pointer<KylinAudioResult> result);

typedef _StreamCreateNative = Pointer<KylinAudioStreamHandle> Function(
    Pointer<Utf8> capability, Pointer<Utf8> configJson);
typedef _StreamCreateDart = Pointer<KylinAudioStreamHandle> Function(
    Pointer<Utf8> capability, Pointer<Utf8> configJson);

typedef _StreamDestroyNative = Void Function(Pointer<KylinAudioStreamHandle> h);
typedef _StreamDestroyDart = void Function(Pointer<KylinAudioStreamHandle> h);

typedef _StreamFeedNative = Int32 Function(Pointer<KylinAudioStreamHandle> h,
    Pointer<KylinAudioBuffer> input, Pointer<KylinAudioResult> out);
typedef _StreamFeedDart = int Function(Pointer<KylinAudioStreamHandle> h,
    Pointer<KylinAudioBuffer> input, Pointer<KylinAudioResult> out);

typedef _StreamFeedTextNative = Int32 Function(
    Pointer<KylinAudioStreamHandle> h, Pointer<Utf8> text, Pointer<KylinAudioResult> out);
typedef _StreamFeedTextDart = int Function(
    Pointer<KylinAudioStreamHandle> h, Pointer<Utf8> text, Pointer<KylinAudioResult> out);

typedef _StreamFinalizeNative = Int32 Function(
    Pointer<KylinAudioStreamHandle> h, Pointer<KylinAudioResult> out);
typedef _StreamFinalizeDart = int Function(
    Pointer<KylinAudioStreamHandle> h, Pointer<KylinAudioResult> out);

typedef _TtsCreateNative = Pointer<KylinAudioCapabilityHandle> Function(Pointer<Utf8> configJson);
typedef _TtsCreateDart = Pointer<KylinAudioCapabilityHandle> Function(Pointer<Utf8> configJson);

typedef _TtsSynthesizeNative = Int32 Function(Pointer<KylinAudioCapabilityHandle> h,
    Pointer<Utf8> text, Pointer<KylinAudioResult> out);
typedef _TtsSynthesizeDart = int Function(Pointer<KylinAudioCapabilityHandle> h,
    Pointer<Utf8> text, Pointer<KylinAudioResult> out);

/// Raised when the core returns a negative status code.
class KylinAudioException implements Exception {
  KylinAudioException(this.operation, this.code, this.detail);

  final String operation;
  final int code;
  final String detail;

  @override
  String toString() => 'KylinAudioException: $operation failed ($code): $detail';
}

/// Sane library path: explicit -> `$KYLINAUDIO_LIB` -> local `vendor/`.
String? resolveKylinAudioLibraryPath([String? explicit]) {
  if (explicit != null && explicit.isNotEmpty) return explicit;
  final env = Platform.environment['KYLINAUDIO_LIB'];
  if (env != null && env.isNotEmpty) return env;
  final vendor = File('vendor/${_libBase()}');
  return vendor.existsSync() ? vendor.path : null;
}

String _libBase() {
  if (Platform.isWindows) return 'kylin_audio.dll';
  if (Platform.isMacOS) return 'libkylin_audio.dylib';
  return 'libkylin_audio.so';
}

/// Lazy, per-path cached binding to the unified C ABI.
class _UnifiedNative {
  _UnifiedNative(this.lib)
      : capabilities =
            lib.lookupFunction<_CapabilitiesNative, _CapabilitiesDart>('kylin_audio_capabilities'),
        probe = lib.lookupFunction<_ProbeNative, _ProbeDart>('kylin_audio_probe'),
        create = lib.lookupFunction<_CreateNative, _CreateDart>('kylin_audio_create'),
        destroy = lib.lookupFunction<_DestroyNative, _DestroyDart>('kylin_audio_destroy'),
        process = lib.lookupFunction<_ProcessNative, _ProcessDart>('kylin_audio_process'),
        processText =
            lib.lookupFunction<_ProcessTextNative, _ProcessTextDart>('kylin_audio_process_text'),
        resultFree =
            lib.lookupFunction<_ResultFreeNative, _ResultFreeDart>('kylin_audio_result_free'),
        streamCreate = lib.lookupFunction<_StreamCreateNative, _StreamCreateDart>(
            'kylin_audio_stream_create'),
        streamDestroy = lib.lookupFunction<_StreamDestroyNative, _StreamDestroyDart>(
            'kylin_audio_stream_destroy'),
        streamFeed =
            lib.lookupFunction<_StreamFeedNative, _StreamFeedDart>('kylin_audio_stream_feed'),
        streamFeedText = lib.lookupFunction<_StreamFeedTextNative, _StreamFeedTextDart>(
            'kylin_audio_stream_feed_text'),
        streamFinalize = lib.lookupFunction<_StreamFinalizeNative, _StreamFinalizeDart>(
            'kylin_audio_stream_finalize'),
        ttsCreate = lib.lookupFunction<_TtsCreateNative, _TtsCreateDart>('kylin_audio_tts_create'),
        ttsSynthesize = lib.lookupFunction<_TtsSynthesizeNative, _TtsSynthesizeDart>(
            'kylin_audio_tts_synthesize'),
        lastError = lib.lookupFunction<_LastErrorNative, _LastErrorDart>('kylin_audio_last_error');

  final DynamicLibrary lib;
  final _CapabilitiesDart capabilities;
  final _ProbeDart probe;
  final _CreateDart create;
  final _DestroyDart destroy;
  final _ProcessDart process;
  final _ProcessTextDart processText;
  final _ResultFreeDart resultFree;
  final _StreamCreateDart streamCreate;
  final _StreamDestroyDart streamDestroy;
  final _StreamFeedDart streamFeed;
  final _StreamFeedTextDart streamFeedText;
  final _StreamFinalizeDart streamFinalize;
  final _TtsCreateDart ttsCreate;
  final _TtsSynthesizeDart ttsSynthesize;
  final _LastErrorDart lastError;

  static final Map<String, _UnifiedNative> _cache = {};

  static _UnifiedNative load(String libraryPath) =>
      _cache.putIfAbsent(libraryPath, () => _UnifiedNative(DynamicLibrary.open(libraryPath)));

  /// Open the first resolvable library (explicit -> env -> vendor).
  static _UnifiedNative resolve([String? libraryPath]) {
    final path = resolveKylinAudioLibraryPath(libraryPath);
    if (path == null) {
      throw StateError('KylinAudio: libraryPath is required '
          '(pass it, or set KYLINAUDIO_LIB, or drop the binary into vendor/)');
    }
    return load(path);
  }
}

typedef _LastErrorNative = Int32 Function(Pointer<Uint8> out, Int32 cap);
typedef _LastErrorDart = int Function(Pointer<Uint8> out, int cap);

/// Capabilities JSON (`{"capabilities":[...],"engines":{...},...}`).
String capabilitiesJson({String? libraryPath}) => _UnifiedNative.resolve(libraryPath).capabilities().toDartString();

/// Parsed capabilities: `capabilities`, `available`, `engines`, ...
Map<String, dynamic> capabilities({String? libraryPath}) =>
    jsonDecode(capabilitiesJson(libraryPath: libraryPath)) as Map<String, dynamic>;

/// Probe one capability: 0 available, 1 unavailable, -2 unknown.
int probe(String capability, {String? libraryPath}) {
  final native = _UnifiedNative.resolve(libraryPath);
  final name = capability.toNativeUtf8();
  try {
    return native.probe(name);
  } finally {
    malloc.free(name);
  }
}

/// Shared decode/release of a `KylinAudioResult`.
AudioResultData _take(_UnifiedNative native, Pointer<KylinAudioResult> out) {
  try {
    final bytes = out.ref.bytes;
    final data = bytes > 0 && out.ref.data != nullptr
        ? Uint8List.fromList(out.ref.data.asTypedList(bytes))
        : Uint8List(0);
    final textPtr = out.ref.text;
    final metaPtr = out.ref.metaJson;
    return AudioResultData(
      data: data,
      text: textPtr == nullptr ? null : textPtr.toDartString(),
      metaJson: metaPtr == nullptr ? null : metaPtr.toDartString(),
      sampleRate: out.ref.sampleRate,
      channels: out.ref.channels,
      encoding: out.ref.encoding,
    );
  } finally {
    native.resultFree(out);
  }
}

String _lastError(_UnifiedNative native) {
  final buf = calloc<Uint8>(4096);
  try {
    native.lastError(buf, 4096);
    final bytes = <int>[];
    for (var i = 0; i < 4096; i++) {
      final b = buf[i];
      if (b == 0) break;
      bytes.add(b);
    }
    return utf8.decode(bytes);
  } finally {
    malloc.free(buf);
  }
}

void _check(_UnifiedNative native, int rc, String operation) {
  if (rc < 0) throw KylinAudioException(operation, rc, _lastError(native));
}

Pointer<KylinAudioBuffer> _buffer(Uint8List? data, int sampleRate, int channels, int encoding) {
  final input = calloc<KylinAudioBuffer>();
  if (data != null && data.isNotEmpty) {
    final bytes = calloc<Uint8>(data.length);
    bytes.asTypedList(data.length).setAll(0, data);
    // The caller (process/feed) frees the payload after the native call.
    input.ref.data = bytes;
    input.ref.bytes = data.length;
  }
  input.ref.sampleRate = sampleRate;
  input.ref.channels = channels;
  input.ref.encoding = encoding;
  return input;
}

void _freeBuffer(Pointer<KylinAudioBuffer> input) {
  if (input.ref.data != nullptr) malloc.free(input.ref.data);
  calloc.free(input);
}

/// Unified capability handle: `vad` / `asr` / `tts`.
class Audio {
  Audio._(this._native, this._handle);

  factory Audio.create(String capability, {String? configJson, String? libraryPath}) {
    final native = _UnifiedNative.resolve(libraryPath);
    final cap = capability.toNativeUtf8();
    final cfg = configJson == null ? nullptr : configJson.toNativeUtf8();
    try {
      final handle = native.create(cap, cfg);
      if (handle == nullptr) {
        throw KylinAudioException('kylin_audio_create($capability)', -1, _lastError(native));
      }
      return Audio._(native, handle);
    } finally {
      malloc.free(cap);
      if (cfg != nullptr) malloc.free(cfg);
    }
  }

  final _UnifiedNative _native;
  final Pointer<KylinAudioCapabilityHandle> _handle;
  bool _closed = false;

  AudioResultData process(Uint8List data,
      {int sampleRate = 16000,
      int channels = 1,
      int encoding = kylinAudioEncodingPcmS16Le}) {
    final input = _buffer(data, sampleRate, channels, encoding);
    final out = calloc<KylinAudioResult>();
    try {
      _check(_native, _native.process(_handle, input, out), 'kylin_audio_process');
      return _take(_native, out);
    } finally {
      _freeBuffer(input);
      calloc.free(out);
    }
  }

  AudioResultData processText(String text) {
    final out = calloc<KylinAudioResult>();
    final ptr = text.toNativeUtf8();
    try {
      _check(_native, _native.processText(_handle, ptr, out), 'kylin_audio_process_text');
      return _take(_native, out);
    } finally {
      malloc.free(ptr);
      calloc.free(out);
    }
  }

  void close() {
    if (_closed) return;
    _native.destroy(_handle);
    _closed = true;
  }
}

/// Unified streaming handle: create -> feed / feedText -> finalize.
class AudioStream {
  AudioStream._(this._native, this._stream);

  factory AudioStream.create(String capability, {String? configJson, String? libraryPath}) {
    final native = _UnifiedNative.resolve(libraryPath);
    final cap = capability.toNativeUtf8();
    final cfg = configJson == null ? nullptr : configJson.toNativeUtf8();
    try {
      final stream = native.streamCreate(cap, cfg);
      if (stream == nullptr) {
        throw KylinAudioException(
            'kylin_audio_stream_create($capability)', -1, _lastError(native));
      }
      return AudioStream._(native, stream);
    } finally {
      malloc.free(cap);
      if (cfg != nullptr) malloc.free(cfg);
    }
  }

  final _UnifiedNative _native;
  final Pointer<KylinAudioStreamHandle> _stream;
  bool _closed = false;

  AudioResultData feed(Uint8List data,
      {int sampleRate = 16000,
      int channels = 1,
      int encoding = kylinAudioEncodingPcmS16Le}) {
    final input = _buffer(data, sampleRate, channels, encoding);
    final out = calloc<KylinAudioResult>();
    try {
      _check(_native, _native.streamFeed(_stream, input, out), 'kylin_audio_stream_feed');
      return _take(_native, out);
    } finally {
      _freeBuffer(input);
      calloc.free(out);
    }
  }

  AudioResultData feedText(String text) {
    final out = calloc<KylinAudioResult>();
    final ptr = text.toNativeUtf8();
    try {
      _check(_native, _native.streamFeedText(_stream, ptr, out), 'kylin_audio_stream_feed_text');
      return _take(_native, out);
    } finally {
      malloc.free(ptr);
      calloc.free(out);
    }
  }

  AudioResultData finalize() {
    final out = calloc<KylinAudioResult>();
    try {
      _check(_native, _native.streamFinalize(_stream, out), 'kylin_audio_stream_finalize');
      return _take(_native, out);
    } finally {
      calloc.free(out);
    }
  }

  void close() {
    if (_closed) return;
    _native.streamDestroy(_stream);
    _closed = true;
  }
}

/// TTS convenience handle (text in, WAV out).
class Tts {
  Tts._(this._native, this._handle);

  factory Tts({String? configJson, String? libraryPath}) {
    final native = _UnifiedNative.resolve(libraryPath);
    final cfg = configJson == null ? nullptr : configJson.toNativeUtf8();
    try {
      final handle = native.ttsCreate(cfg);
      if (handle == nullptr) {
        throw KylinAudioException('kylin_audio_tts_create', -1, _lastError(native));
      }
      return Tts._(native, handle);
    } finally {
      if (cfg != nullptr) malloc.free(cfg);
    }
  }

  final _UnifiedNative _native;
  final Pointer<KylinAudioCapabilityHandle> _handle;
  bool _closed = false;

  /// Synthesize [text]; the result carries WAV bytes (`encoding == 1`).
  AudioResultData synthesize(String text) {
    final out = calloc<KylinAudioResult>();
    final ptr = text.toNativeUtf8();
    try {
      _check(_native, _native.ttsSynthesize(_handle, ptr, out), 'kylin_audio_tts_synthesize');
      return _take(_native, out);
    } finally {
      malloc.free(ptr);
      calloc.free(out);
    }
  }

  void close() {
    if (_closed) return;
    _native.destroy(_handle);
    _closed = true;
  }
}
