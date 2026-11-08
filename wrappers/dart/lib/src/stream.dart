/// KylinAudio streaming API (P4) — true incremental recognition + online VAD.
///
/// Thin `dart:ffi` bindings over the KylinAudio C-core streaming symbols
/// (`kylin_audio_stream_*` / `kylin_audio_vad_stream_*`). No ASR computation runs in
/// Dart — each method delegates to `libkylin_audio`, the same core the batch
/// [`LocalAiAsrProvider`] uses, so partials and the finalize result are
/// identical across every language wrapper.
///
/// Usage (incremental recognition):
/// ```dart
/// final stream = KylinAudioStream(libraryPath: 'libkylin_audio.dylib', modelPath: 'ggml-base.bin');
/// stream.feed(pcmChunk, sampleRate: 16000); // -> current partial text
/// final result = stream.finalize();          // -> AsrResult (KylinAudio shape)
/// stream.dispose();
/// ```
///
/// Usage (online VAD):
/// ```dart
/// final vad = KylinVadStream(libraryPath: 'libkylin_audio.dylib');
/// for (final ev in vad.feed(pcmChunk, sampleRate: 16000)) {
///   // ev.startSample / ev.endSample (endSample == -1 => still speaking)
/// }
/// vad.dispose();
/// ```
library;

import 'dart:convert';
import 'dart:ffi';
import 'dart:typed_data';

import 'package:ffi/ffi.dart';

import 'asr_segment.dart';

/// Opaque incremental-recognizer handle (kylin_audio.h `KylinAudioAsrStreamHandle`).
final class KylinStreamHandle extends Opaque {}

/// Opaque online-VAD handle (kylin_audio.h `KylinVadStreamHandle`).
final class KylinVadStreamHandle extends Opaque {}

/// A single recognized segment (kylin_audio.h `KylinSegment`).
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

/// A VAD speech event: `[startSample, endSample]`; `endSample == -1` marks a
/// still-open (still-speaking) segment.
class VadSpeechEvent {
  final int startSample;
  final int endSample;

  const VadSpeechEvent(this.startSample, this.endSample);

  /// True while the segment is still open (still being spoken).
  bool get isOpen => endSample == -1;

  @override
  String toString() => 'VadSpeechEvent($startSample, $endSample)';
}

// --------------------------- FFI function types ---------------------------

typedef _StreamCreateNative = Pointer<KylinStreamHandle> Function(
    Pointer<Utf8> modelPath, Pointer<Utf8> configJson);
typedef _StreamCreateDart = Pointer<KylinStreamHandle> Function(
    Pointer<Utf8> modelPath, Pointer<Utf8> configJson);

typedef _StreamDestroyNative = Void Function(Pointer<KylinStreamHandle> h);
typedef _StreamDestroyDart = void Function(Pointer<KylinStreamHandle> h);

typedef _StreamFeedNative = Int32 Function(
    Pointer<KylinStreamHandle> h,
    Pointer<Int16> pcm,
    Int32 numSamples,
    Int32 sampleRate,
    Pointer<Uint8> outText,
    Int32 textCapacity);
typedef _StreamFeedDart = int Function(
    Pointer<KylinStreamHandle> h,
    Pointer<Int16> pcm,
    int numSamples,
    int sampleRate,
    Pointer<Uint8> outText,
    int textCapacity);

typedef _StreamPartialNative = Int32 Function(
    Pointer<KylinStreamHandle> h, Pointer<Uint8> outText, Int32 textCapacity);
typedef _StreamPartialDart = int Function(
    Pointer<KylinStreamHandle> h, Pointer<Uint8> outText, int textCapacity);

typedef _StreamFinalizeNative = Int32 Function(
    Pointer<KylinStreamHandle> h,
    Pointer<Uint8> outLanguage,
    Int32 languageCapacity,
    Pointer<Int64> outDurationMs,
    Pointer<KylinSegment> segments,
    Int32 maxSegments);
typedef _StreamFinalizeDart = int Function(
    Pointer<KylinStreamHandle> h,
    Pointer<Uint8> outLanguage,
    int languageCapacity,
    Pointer<Int64> outDurationMs,
    Pointer<KylinSegment> segments,
    int maxSegments);

typedef _VadStreamCreateNative = Pointer<KylinVadStreamHandle> Function(
    Pointer<Utf8> configJson);
typedef _VadStreamCreateDart = Pointer<KylinVadStreamHandle> Function(
    Pointer<Utf8> configJson);

typedef _VadStreamDestroyNative = Void Function(Pointer<KylinVadStreamHandle> h);
typedef _VadStreamDestroyDart = void Function(Pointer<KylinVadStreamHandle> h);

typedef _VadStreamFeedNative = Int32 Function(
    Pointer<KylinVadStreamHandle> h,
    Pointer<Int16> pcm,
    Int32 numSamples,
    Int32 sampleRate,
    Pointer<Int64> outStarts,
    Pointer<Int64> outEnds,
    Int32 maxEvents);
typedef _VadStreamFeedDart = int Function(
    Pointer<KylinVadStreamHandle> h,
    Pointer<Int16> pcm,
    int numSamples,
    int sampleRate,
    Pointer<Int64> outStarts,
    Pointer<Int64> outEnds,
    int maxEvents);

/// Lazily-loaded `libkylin_audio` streaming binding (per library path).
class _StreamNative {
  final DynamicLibrary lib;
  final _StreamCreateDart streamCreate;
  final _StreamDestroyDart streamDestroy;
  final _StreamFeedDart streamFeed;
  final _StreamPartialDart streamPartial;
  final _StreamFinalizeDart streamFinalize;
  final _VadStreamCreateDart vadStreamCreate;
  final _VadStreamDestroyDart vadStreamDestroy;
  final _VadStreamFeedDart vadStreamFeed;

  _StreamNative(this.lib)
      : streamCreate = lib
            .lookupFunction<_StreamCreateNative, _StreamCreateDart>(
                'kylin_audio_asr_stream_create'),
        streamDestroy = lib
            .lookupFunction<_StreamDestroyNative, _StreamDestroyDart>(
                'kylin_audio_asr_stream_destroy'),
        streamFeed = lib.lookupFunction<_StreamFeedNative, _StreamFeedDart>(
            'kylin_audio_asr_stream_feed'),
        streamPartial =
            lib.lookupFunction<_StreamPartialNative, _StreamPartialDart>(
                'kylin_audio_asr_stream_partial'),
        streamFinalize =
            lib.lookupFunction<_StreamFinalizeNative, _StreamFinalizeDart>(
                'kylin_audio_asr_stream_finalize'),
        vadStreamCreate = lib.lookupFunction<_VadStreamCreateNative,
                _VadStreamCreateDart>('kylin_audio_vad_stream_create'),
        vadStreamDestroy = lib.lookupFunction<_VadStreamDestroyNative,
                _VadStreamDestroyDart>('kylin_audio_vad_stream_destroy'),
        vadStreamFeed =
            lib.lookupFunction<_VadStreamFeedNative, _VadStreamFeedDart>(
                'kylin_audio_vad_stream_feed');

  static final Map<String, _StreamNative> _cache = {};

  static _StreamNative load(String libraryPath) =>
      _cache.putIfAbsent(libraryPath, () => _StreamNative(DynamicLibrary.open(libraryPath)));
}

/// Incremental recognizer (P4): feed PCM chunks, read partial transcripts,
/// then [finalize] for the final [AsrResult]. An empty [modelPath] selects the
/// deterministic Demo stream (no weights) — handy for hermetic tests.
class KylinAudioStream {
  final String libraryPath;
  final String? modelPath;

  /// Recognition language: `"zh"`, `"en"`, `"auto"`. Default auto-detect.
  final String language;

  /// Partial-refresh hop in milliseconds (default 480).
  final int hopMs;

  Pointer<KylinStreamHandle>? _handle;

  KylinAudioStream({
    required this.libraryPath,
    this.modelPath,
    this.language = 'auto',
    this.hopMs = 480,
  });

  Pointer<KylinStreamHandle> _ensureHandle(_StreamNative native) {
    final existing = _handle;
    if (existing != null) return existing;

    final cfgJson = StringBuffer('{');
    var first = true;
    if (language.isNotEmpty && language != 'auto') {
      cfgJson.write('"language": "$language"');
      first = false;
    }
    if (hopMs != 480) {
      if (!first) cfgJson.write(', ');
      cfgJson.write('"hop_ms": $hopMs');
    }
    cfgJson.write('}');
    final cfg = cfgJson.length == 2 ? null : cfgJson.toString();
    final modelPtr = (modelPath ?? '').toNativeUtf8();
    final cfgPtr = cfg?.toNativeUtf8();
    try {
      final h = native.streamCreate(modelPtr, cfgPtr ?? nullptr);
      if (h == nullptr) {
        throw StateError(
            'KylinAudioStream: failed to create stream (model: $modelPath)');
      }
      _handle = h;
      return h;
    } finally {
      malloc.free(modelPtr);
      if (cfgPtr != null) malloc.free(cfgPtr);
    }
  }

  /// Feed a PCM chunk (any sample rate; resampled to 16 kHz mono inside).
  /// Returns the current partial transcript (empty until `hopMs` of new audio
  /// has accumulated).
  String feed(Int16List pcm, {required int sampleRate}) {
    final native = _StreamNative.load(libraryPath);
    final h = _ensureHandle(native);
    final pcmPtr = calloc<Int16>(pcm.length);
    final textPtr = calloc<Uint8>(16384);
    try {
      for (var i = 0; i < pcm.length; i++) {
        pcmPtr[i] = pcm[i];
      }
      final rc = native.streamFeed(
          h, pcmPtr, pcm.length, sampleRate, textPtr, 16384);
      if (rc != 0) {
        throw StateError('KylinAudioStream.feed error $rc');
      }
      return _cstr(textPtr);
    } finally {
      calloc.free(pcmPtr);
      calloc.free(textPtr);
    }
  }

  /// Force a partial refresh without feeding audio.
  String partial() {
    final native = _StreamNative.load(libraryPath);
    final h = _ensureHandle(native);
    final textPtr = calloc<Uint8>(16384);
    try {
      final rc = native.streamPartial(h, textPtr, 16384);
      if (rc != 0) {
        throw StateError('KylinAudioStream.partial error $rc');
      }
      return _cstr(textPtr);
    } finally {
      calloc.free(textPtr);
    }
  }

  /// Finalize the stream into an [AsrResult] (KylinAudio shape) and reset it for
  /// reuse on the next utterance.
  AsrResult finalize({int maxSegments = 256}) {
    final native = _StreamNative.load(libraryPath);
    final h = _ensureHandle(native);
    final langPtr = calloc<Uint8>(64);
    final durPtr = calloc<Int64>(1);
    final segsPtr = calloc<KylinSegment>(maxSegments);
    try {
      final cnt =
          native.streamFinalize(h, langPtr, 64, durPtr, segsPtr, maxSegments);
      if (cnt < 0) {
        throw StateError('KylinAudioStream.finalize error $cnt');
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
      return AsrResult(
        fullText: segments.map((s) => s.text).join(' '),
        language: _cstr(langPtr),
        durationMs: durPtr.value,
        segments: segments,
      );
    } finally {
      calloc.free(langPtr);
      calloc.free(durPtr);
      calloc.free(segsPtr);
    }
  }

  /// Release the stream handle. Call when done.
  void dispose() {
    final h = _handle;
    if (h != null) {
      _StreamNative.load(libraryPath).streamDestroy(h);
      _handle = null;
    }
  }
}

/// Online VAD (P4): feed PCM chunks, receive speech start/end events.
/// Sample offsets are stream-global, starting at 0.
class KylinVadStream {
  final String libraryPath;

  /// RMS energy threshold in [0,1] (default 0.02).
  final double? energyThreshold;

  Pointer<KylinVadStreamHandle>? _handle;

  KylinVadStream({
    required this.libraryPath,
    this.energyThreshold,
  });

  Pointer<KylinVadStreamHandle> _ensureHandle(_StreamNative native) {
    final existing = _handle;
    if (existing != null) return existing;
    final cfg = (energyThreshold == null)
        ? null
        : '{"energy_threshold": $energyThreshold}';
    final cfgPtr = cfg?.toNativeUtf8();
    try {
      final h = native.vadStreamCreate(cfgPtr ?? nullptr);
      if (h == nullptr) {
        throw StateError('KylinVadStream: failed to create');
      }
      _handle = h;
      return h;
    } finally {
      if (cfgPtr != null) malloc.free(cfgPtr);
    }
  }

  /// Feed a PCM chunk; returns any speech events completed (or opened) by it.
  List<VadSpeechEvent> feed(Int16List pcm, {required int sampleRate}) {
    final native = _StreamNative.load(libraryPath);
    final h = _ensureHandle(native);
    final pcmPtr = calloc<Int16>(pcm.length);
    final maxEvents = 1024;
    final startsPtr = calloc<Int64>(maxEvents);
    final endsPtr = calloc<Int64>(maxEvents);
    try {
      for (var i = 0; i < pcm.length; i++) {
        pcmPtr[i] = pcm[i];
      }
      final cnt =
          native.vadStreamFeed(h, pcmPtr, pcm.length, sampleRate, startsPtr, endsPtr, maxEvents);
      if (cnt < 0) {
        throw StateError('KylinVadStream.feed error $cnt');
      }
      return List.generate(cnt, (i) => VadSpeechEvent(startsPtr[i], endsPtr[i]));
    } finally {
      calloc.free(pcmPtr);
      calloc.free(startsPtr);
      calloc.free(endsPtr);
    }
  }

  /// Release the VAD stream handle. Call when done.
  void dispose() {
    final h = _handle;
    if (h != null) {
      _StreamNative.load(libraryPath).vadStreamDestroy(h);
      _handle = null;
    }
  }
}

// ------------------------------ C string utils ------------------------------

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

String _segmentText(KylinSegment s) {
  final bytes = <int>[];
  for (var i = 0; i < 256; i++) {
    final b = s.text[i];
    if (b == 0) break;
    bytes.add(b);
  }
  return utf8.decode(bytes);
}
