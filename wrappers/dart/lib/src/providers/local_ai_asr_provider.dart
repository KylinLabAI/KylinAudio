import 'dart:convert';
import 'dart:ffi';
import 'dart:typed_data';

import 'package:ffi/ffi.dart';

import '../asr_config.dart';
import '../asr_provider.dart';
import '../asr_segment.dart';
import '../kylin_log.dart';
import '../wav.dart';

/// Backend kinds / availability (kylin_asr.h).
const int _kylinBackendLocal = 1;
const int _kylinBackendAvailable = 0;
const int _kylinSegmentTextCap = 256;
const int _languageBufCap = 64;
const int _maxSegments = 256;

/// Opaque engine handle (kylin_asr.h `KylinAsrHandle`).
final class KylinAsrHandle extends Opaque {}

/// A single recognized segment (kylin_asr.h `KylinSegment`).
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

typedef _CreateNative = Pointer<KylinAsrHandle> Function(
    Pointer<Utf8> modelPath, Pointer<Utf8> configJson);
typedef _CreateDart = Pointer<KylinAsrHandle> Function(
    Pointer<Utf8> modelPath, Pointer<Utf8> configJson);

typedef _DestroyNative = Void Function(Pointer<KylinAsrHandle> h);
typedef _DestroyDart = void Function(Pointer<KylinAsrHandle> h);

typedef _RecognizeV2Native = Int32 Function(
    Pointer<KylinAsrHandle> h,
    Pointer<Int16> pcm,
    Int32 numSamples,
    Int32 sampleRate,
    Pointer<Uint8> outLanguage,
    Int32 languageCapacity,
    Pointer<Int64> outDurationMs,
    Pointer<KylinSegment> segments,
    Int32 maxSegments);
typedef _RecognizeV2Dart = int Function(
    Pointer<KylinAsrHandle> h,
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

/// Lazy, per-path cached FFI binding to `libkylin_asr`.
class _Native {
  final DynamicLibrary lib;
  final _CreateDart create;
  final _DestroyDart destroy;
  final _RecognizeV2Dart recognizeV2;
  final _ProbeDart probe;

  _Native(this.lib)
      : create = lib.lookupFunction<_CreateNative, _CreateDart>('kylin_asr_create'),
        destroy = lib.lookupFunction<_DestroyNative, _DestroyDart>('kylin_asr_destroy'),
        recognizeV2 =
            lib.lookupFunction<_RecognizeV2Native, _RecognizeV2Dart>('kylin_asr_recognize_v2'),
        probe = lib.lookupFunction<_ProbeNative, _ProbeDart>('kylin_asr_probe');

  static final Map<String, _Native> _cache = {};

  /// Open the shared library (throws if the path is wrong or symbols missing).
  static _Native load(String libraryPath) =>
      _cache.putIfAbsent(libraryPath, () => _Native(DynamicLibrary.open(libraryPath)));
}

/// Local AI model ASR provider — runs a bundled whisper.cpp model on-device.
///
/// This provider delegates to the **KylinASR C core** (`libkylin_asr`) via
/// `dart:ffi`. The core wraps whisper.cpp and exposes a stable C API
/// (`kylin_asr_create` / `kylin_asr_recognize_v2` / `kylin_asr_destroy` /
/// `kylin_asr_probe`).
///
/// The same C core is shared across all language SDKs (Python / C++ / Dart)
/// and the Python HTTP server — only the FFI binding differs per language.
/// This guarantees identical transcripts on every platform.
///
/// `recognize(wavPath)`:
/// 1. parses the WAV (16-bit PCM, mono/stereo) in Dart,
/// 2. loads the engine handle ONCE per provider instance (whisper model stays
///    in memory — see [dispose]),
/// 3. `kylin_asr_recognize_v2(...)` → `KylinSegment[]` (VAD + whisper.cpp),
/// 4. marshals segments → [AsrResult].
///
/// Audio stays on-device — this is a fully offline, privacy-preserving
/// provider. It is the priority-2 backend (priority 1 is system native SDKs,
/// wired in P6; until then local is the only real backend).
class LocalAiAsrProvider implements AsrProvider {
  /// Path to the bundled ggml model file (e.g. `ggml-base.bin`).
  final String? modelPath;

  /// Path to the `libkylin_asr` shared library
  /// (`libkylin_asr.dylib` / `.so` / `.dll`).
  final String? libraryPath;

  /// Recognition language: `"zh"`, `"en"`, `"auto"`.
  final String language;

  LocalAiAsrProvider({
    this.modelPath,
    this.libraryPath,
    this.language = 'auto',
  });

  /// Lazily-created engine handle — the whisper model is loaded ONCE per
  /// provider instance, not per call (XiangXia load-once semantics). Released
  /// by [dispose].
  Pointer<KylinAsrHandle>? _handle;

  /// Load (or reuse) the engine handle for this provider's model/language.
  Pointer<KylinAsrHandle> _ensureHandle(_Native native) {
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
        throw StateError('LocalAiAsrProvider: failed to load model: $modelPath');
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
      _Native.load(libraryPath!).destroy(h);
      _handle = null;
    }
  }

  @override
  AsrEngineType get type => AsrEngineType.localAi;

  @override
  Future<bool> isAvailable() async {
    if (modelPath == null ||
        modelPath!.isEmpty ||
        libraryPath == null ||
        libraryPath!.isEmpty) {
      return false;
    }
    try {
      final native = _Native.load(libraryPath!);
      return native.probe(_kylinBackendLocal) == _kylinBackendAvailable;
    } catch (_) {
      return false;
    }
  }

  @override
  Future<AsrResult> recognize(String wavPath) async {
    if (modelPath == null ||
        modelPath!.isEmpty ||
        libraryPath == null ||
        libraryPath!.isEmpty) {
      throw StateError('LocalAiAsrProvider: libraryPath and modelPath are required');
    }
    final log = logger('local-ai');
    log.info('recognize start', {
      'wav': wavPath,
      'model': modelPath,
      'library': libraryPath,
    });

    final native = _Native.load(libraryPath!);
    final wav = parseWavFile(wavPath);
    return _recognizeWithHandle(native, _ensureHandle(native), wav, log);
  }

  AsrResult _recognizeWithHandle(
    _Native native,
    Pointer<KylinAsrHandle> h,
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
        throw StateError('LocalAiAsrProvider: kylin_asr_recognize_v2 error $cnt');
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
