import 'dart:convert';
import 'dart:ffi';
import 'dart:io';
import 'dart:typed_data';

import 'package:ffi/ffi.dart';

import '../asr_config.dart';
import '../asr_provider.dart';
import '../asr_segment.dart';
import '../kylin_log.dart';
import '../wav.dart';

/// Backend kinds / availability (kylin_audio.h).
const int _kylinBackendLocal = 1;
const int _kylinBackendAvailable = 0;
const int _kylinSegmentTextCap = 256;
const int _languageBufCap = 64;
const int _maxSegments = 256;

/// Opaque engine handle (kylin_audio.h `KylinAudioHandle`).
final class KylinAudioHandle extends Opaque {}

/// A single recognized segment (kylin_audio.h `KylinSegment`).
final class KylinSegment extends Struct {
  @Array(_kylinSegmentTextCap)
  external Array<Uint8> text;

  @Int64()
  external int startMs;

  @Int64()
  external int endMs;

  @Float()
  external double confidence;
}

// ------------------------- FFI function types -------------------------

typedef _CreateNative = Pointer<KylinAudioHandle> Function(
    Pointer<Utf8> modelPath, Pointer<Utf8> configJson);
typedef _CreateDart = Pointer<KylinAudioHandle> Function(
    Pointer<Utf8> modelPath, Pointer<Utf8> configJson);

typedef _DestroyNative = Void Function(Pointer<KylinAudioHandle> h);
typedef _DestroyDart = void Function(Pointer<KylinAudioHandle> h);

typedef _RecognizeV2Native = Int32 Function(
    Pointer<KylinAudioHandle> h,
    Pointer<Int16> pcm,
    Int32 numSamples,
    Int32 sampleRate,
    Pointer<Uint8> outLanguage,
    Int32 languageCapacity,
    Pointer<Int64> outDurationMs,
    Pointer<KylinSegment> segments,
    Int32 maxSegments);
typedef _RecognizeV2Dart = int Function(
    Pointer<KylinAudioHandle> h,
    Pointer<Int16> pcm,
    int numSamples,
    int sampleRate,
    Pointer<Uint8> outLanguage,
    int languageCapacity,
    Pointer<Int64> outDurationMs,
    Pointer<KylinSegment> segments,
    int maxSegments);

typedef _ProbeNative = Int32 Function(Int32 backend);
typedef _ProbeDart = int Function(int backend);

typedef _LastErrorNative = Int32 Function(Pointer<Uint8> out, Int32 cap);
typedef _LastErrorDart = int Function(Pointer<Uint8> out, int cap);

/// Lazy, per-path cached FFI binding to `libkylin_audio`.
class _Native {
  final DynamicLibrary lib;
  final _CreateDart create;
  final _DestroyDart destroy;
  final _RecognizeV2Dart recognizeV2;
  final _ProbeDart probe;
  final _LastErrorDart lastError;

  _Native(this.lib)
      : create = lib.lookupFunction<_CreateNative, _CreateDart>('kylin_audio_asr_create'),
        destroy = lib.lookupFunction<_DestroyNative, _DestroyDart>('kylin_audio_asr_destroy'),
        recognizeV2 =
            lib.lookupFunction<_RecognizeV2Native, _RecognizeV2Dart>('kylin_audio_asr_recognize_v2'),
        probe = lib.lookupFunction<_ProbeNative, _ProbeDart>('kylin_audio_asr_probe'),
        lastError =
            lib.lookupFunction<_LastErrorNative, _LastErrorDart>('kylin_audio_last_error');

  static final Map<String, _Native> _cache = {};

  /// Open the shared library (throws if the path is wrong or symbols missing).
  static _Native load(String libraryPath) =>
      _cache.putIfAbsent(libraryPath, () => _Native(DynamicLibrary.open(libraryPath)));
}

/// Local AI model ASR provider — runs a bundled whisper.cpp model on-device.
///
/// This provider delegates to the **KylinAudio C core** (`libkylin_audio`) via
/// `dart:ffi`. The core wraps whisper.cpp and exposes a stable C API
/// (`kylin_audio_asr_create` / `kylin_audio_asr_recognize_v2` / `kylin_audio_asr_destroy` /
/// `kylin_audio_asr_probe`).
///
/// The same C core is shared across all language SDKs (Python / C++ / Dart)
/// and the Python HTTP server — only the FFI binding differs per language.
/// This guarantees identical transcripts on every platform.
///
/// `recognize(wavPath)`:
/// 1. parses the WAV (16-bit PCM, mono/stereo) in Dart,
/// 2. loads the engine handle ONCE per provider instance (whisper model stays
///    in memory — see [dispose]),
/// 3. `kylin_audio_asr_recognize_v2(...)` → `KylinSegment[]` (VAD + whisper.cpp),
/// 4. marshals segments → [AsrResult].
///
/// Audio stays on-device — this is a fully offline, privacy-preserving
/// provider. It is the priority-2 backend (priority 1 is system native SDKs,
/// wired in P6; until then local is the only real backend).
class LocalAiAsrProvider implements AsrProvider {
  /// Path to the bundled ggml model file (e.g. `ggml-base.bin`).
  final String? modelPath;

  /// Path to the `libkylin_audio` shared library
  /// (`libkylin_audio.dylib` / `.so` / `.dll`).
  final String? libraryPath;

  /// Recognition language: `"zh"`, `"en"`, `"auto"`.
  final String language;

  LocalAiAsrProvider({
    this.modelPath,
    this.libraryPath,
    this.language = 'auto',
  });

  /// Lazily-created engine handle — the whisper model is loaded ONCE per
  /// provider instance, not per call (KylinAudio load-once semantics). Released
  /// by [dispose].
  Pointer<KylinAudioHandle>? _handle;

  /// Resolve the core binary (kylin-sdk-architecture §8 consumption order):
  /// explicit `libraryPath` -> $KYLINAUDIO_LIB -> published `vendor/` dir -> null.
  String? _tryResolveLibraryPath() {
    final explicit = libraryPath;
    if (explicit != null && explicit.isNotEmpty) return explicit;
    final env = Platform.environment['KYLINAUDIO_LIB'];
    if (env != null && env.isNotEmpty) return env;
    final vendor = File('vendor/${_libBase()}');
    if (vendor.existsSync()) return vendor.path;
    return null;
  }

  String _resolvedLibraryPath() =>
      _tryResolveLibraryPath() ??
      (throw StateError(
          'LocalAiAsrProvider: libraryPath is required (set it, or KYLINAUDIO_LIB, '
          'or drop libkylin_audio into vendor/)'));

  static String _libBase() {
    if (Platform.isWindows) return 'kylin_audio.dll';
    if (Platform.isMacOS) return 'libkylin_audio.dylib';
    return 'libkylin_audio.so';
  }

  /// Load (or reuse) the engine handle for this provider's model/language.
  Pointer<KylinAudioHandle> _ensureHandle(_Native native) {
    final existing = _handle;
    if (existing != null) return existing;

    final cfg = (language.isEmpty || language == 'auto')
        ? null
        : '{"language": "$language"}';
    final modelPtr = modelPath!.toNativeUtf8();
    final cfgPtr = cfg?.toNativeUtf8();
    try {
      final h = native.create(modelPtr, cfgPtr ?? nullptr);
      if (h == nullptr) {
        final buf = calloc<Uint8>(4096);
        String detail = '';
        try {
          native.lastError(buf, 4096);
          final bytes = <int>[];
          for (var i = 0; i < 4096; i++) {
            final b = buf[i];
            if (b == 0) break;
            bytes.add(b);
          }
          detail = utf8.decode(bytes);
        } finally {
          malloc.free(buf);
        }
        throw StateError('LocalAiAsrProvider: failed to load model: $modelPath'
            '${detail.isNotEmpty ? " ($detail)" : ""}');
      }
      _handle = h;
      return h;
    } finally {
      malloc.free(modelPtr);
      if (cfgPtr != null) malloc.free(cfgPtr);
    }
  }

  /// Release the cached engine handle and free the loaded whisper model.
  /// Call when this provider is no longer used.
  void dispose() {
    final h = _handle;
    if (h != null) {
      _Native.load(_resolvedLibraryPath()).destroy(h);
      _handle = null;
    }
  }

  @override
  AsrEngineType get type => AsrEngineType.localAi;

  @override
  Future<bool> isAvailable() async {
    final lib = _tryResolveLibraryPath();
    if (modelPath == null || modelPath!.isEmpty || lib == null) {
      return false;
    }
    try {
      final native = _Native.load(lib);
      return native.probe(_kylinBackendLocal) == _kylinBackendAvailable;
    } catch (_) {
      return false;
    }
  }

  @override
  Future<AsrResult> recognize(String wavPath) async {
    if (modelPath == null || modelPath!.isEmpty) {
      throw StateError('LocalAiAsrProvider: modelPath is required');
    }
    final lib = _resolvedLibraryPath();
    final log = logger('local-ai');
    log.info('recognize start', {
      'wav': wavPath,
      'model': modelPath,
      'library': lib,
    });

    final native = _Native.load(lib);
    final wav = parseWavFile(wavPath);
    return _recognizeWithHandle(native, _ensureHandle(native), wav, log);
  }

  AsrResult _recognizeWithHandle(
    _Native native,
    Pointer<KylinAudioHandle> h,
    ({int sampleRate, Int16List pcm}) wav,
    KylinLog log,
  ) {
    final n = wav.pcm.length;
    final pcmPtr = calloc<Int16>(n);
    final langBuf = calloc<Uint8>(_languageBufCap);
    final durBuf = calloc<Int64>(1);
    final segsPtr = calloc<KylinSegment>(_maxSegments);
    try {
      for (var i = 0; i < n; i++) {
        pcmPtr[i] = wav.pcm[i];
      }
      final cnt = native.recognizeV2(
        h,
        pcmPtr,
        n,
        wav.sampleRate,
        langBuf,
        _languageBufCap,
        durBuf,
        segsPtr,
        _maxSegments,
      );
      if (cnt < 0) {
        throw StateError('LocalAiAsrProvider: kylin_audio_asr_recognize_v2 error $cnt');
      }

      final segments = <AsrSegment>[];
      for (var i = 0; i < cnt; i++) {
        final s = segsPtr[i];
        segments.add(AsrSegment(
          text: _segmentText(s),
          startSec: s.startMs / 1000.0,
          endSec: s.endMs / 1000.0,
          confidence: s.confidence,
        ));
      }
      final durationMs = durBuf.value;
      final language = _cstr(langBuf);
      final fullText = segments.map((s) => s.text).join(' ');
      log.info('recognize done', {'segments': segments.length, 'durationMs': durationMs});
      return AsrResult(
        fullText: fullText,
        language: language,
        durationMs: durationMs,
        segments: segments,
      );
    } finally {
      calloc.free(pcmPtr);
      calloc.free(langBuf);
      calloc.free(durBuf);
      calloc.free(segsPtr);
    }
  }

  /// Read a NUL-terminated C string from a byte buffer.
  String _cstr(Pointer<Uint8> p) {
    final bytes = <int>[];
    var i = 0;
    while (true) {
      final b = p[i];
      if (b == 0) break;
      bytes.add(b);
      i++;
    }
    return utf8.decode(bytes);
  }

  /// Read the fixed-size segment text array up to its NUL terminator.
  String _segmentText(KylinSegment s) {
    final bytes = <int>[];
    for (var i = 0; i < _kylinSegmentTextCap; i++) {
      final b = s.text[i];
      if (b == 0) break;
      bytes.add(b);
    }
    return utf8.decode(bytes);
  }
}
