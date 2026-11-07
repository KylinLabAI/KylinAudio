// sample<Platform>DartTest — desktop E2E sample for the KylinAudio C ABI.
//
// Implements every case in sdk-wrapper-e2e-plan.md §5.2 against the C ABI
// through `dart:ffi` and prints the JSON-lines contract from
// `e2e/contract.json`. The desktop Dart wrapper in `wrappers/dart` models only
// the ASR provider chain, so this sample binds the C ABI directly, like the
// other desktop language cells.
//
// No third-party packages are used: JSON, UTF-8, SHA-256 and the native
// allocator are provided by the Dart SDK or implemented here.
import 'dart:convert';
import 'dart:ffi';
import 'dart:io';
import 'dart:math' as math;
import 'dart:typed_data';

const int _sampleRate = 16000;
const int _silence = 8000;
const int _toneSamples = 12800;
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
  'kylin_audio_result_free', 'kylin_audio_stream_create',
  'kylin_audio_stream_destroy', 'kylin_audio_stream_feed',
  'kylin_audio_stream_feed_text', 'kylin_audio_stream_finalize',
  'kylin_audio_tts_create', 'kylin_audio_tts_synthesize',
  'kylin_audio_vad_create', 'kylin_audio_vad_destroy', 'kylin_audio_vad_detect',
  'kylin_audio_vad_stream_create', 'kylin_audio_vad_stream_destroy',
  'kylin_audio_vad_stream_feed',
  'kylin_audio_asr_create', 'kylin_audio_asr_destroy',
  'kylin_audio_asr_recognize', 'kylin_audio_asr_recognize_stream',
  'kylin_audio_asr_probe', 'kylin_audio_asr_recognize_v2',
  'kylin_audio_asr_stream_create', 'kylin_audio_asr_stream_destroy',
  'kylin_audio_asr_stream_feed', 'kylin_audio_asr_stream_partial',
  'kylin_audio_asr_stream_finalize', 'kylin_audio_last_error',
];

// ------------------------------ allocator ------------------------------

typedef _NativeMalloc = Pointer<Void> Function(IntPtr);
typedef _NativeMallocDart = Pointer<Void> Function(int);
typedef _NativeFree = Void Function(Pointer<Void>);
typedef _NativeFreeDart = void Function(Pointer<Void>);

_NativeMallocDart? _coTaskMemAlloc;
_NativeFreeDart? _coTaskMemFree;
_NativeMallocDart? _posixMalloc;
_NativeFreeDart? _posixFree;

/// `malloc`/`free` on macOS and Linux; `CoTaskMemAlloc`/`CoTaskMemFree` on
/// Windows (the same split `package:ffi` uses, inlined to keep this package
/// dependency-free).
void _initAllocator() {
  if (Platform.isWindows) {
    final ole32 = DynamicLibrary.open('ole32.dll');
    _coTaskMemAlloc =
        ole32.lookupFunction<_NativeMalloc, _NativeMallocDart>('CoTaskMemAlloc');
    _coTaskMemFree =
        ole32.lookupFunction<_NativeFree, _NativeFreeDart>('CoTaskMemFree');
  } else {
    final process = DynamicLibrary.process();
    _posixMalloc =
        process.lookupFunction<_NativeMalloc, _NativeMallocDart>('malloc');
    _posixFree = process.lookupFunction<_NativeFree, _NativeFreeDart>('free');
  }
}

Pointer<Void> _allocBytes(int bytes) {
  final size = bytes < 1 ? 1 : bytes;
  final pointer = Platform.isWindows ? _coTaskMemAlloc!(size) : _posixMalloc!(size);
  if (pointer == nullptr) {
    throw StateError('native allocation of $size bytes failed');
  }
  return pointer;
}

Pointer<T> _allocate<T extends NativeType>(int count, int elementSize) {
  final bytes = elementSize * count;
  final size = bytes < 1 ? 1 : bytes;
  final raw = _allocBytes(size);
  raw.cast<Uint8>().asTypedList(size).fillRange(0, size, 0);
  return raw.cast<T>();
}

Pointer<Uint8> _allocU8(int count) => _allocate<Uint8>(count, sizeOf<Uint8>());
Pointer<Int16> _allocI16(int count) => _allocate<Int16>(count, sizeOf<Int16>());
Pointer<Int64> _allocI64(int count) => _allocate<Int64>(count, sizeOf<Int64>());
Pointer<Float> _allocF32(int count) => _allocate<Float>(count, sizeOf<Float>());
Pointer<KylinAudioBuffer> _allocBuffer() =>
    _allocate<KylinAudioBuffer>(1, sizeOf<KylinAudioBuffer>());
Pointer<KylinAudioResult> _allocResult() =>
    _allocate<KylinAudioResult>(1, sizeOf<KylinAudioResult>());
Pointer<KylinSegment> _allocSegments(int count) =>
    _allocate<KylinSegment>(count, sizeOf<KylinSegment>());

void _freePointer(Pointer<NativeType> pointer) {
  if (pointer == nullptr) return;
  if (Platform.isWindows) {
    _coTaskMemFree!(pointer.cast<Void>());
  } else {
    _posixFree!(pointer.cast<Void>());
  }
}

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
  external Pointer<Uint8> text;
  external Pointer<Uint8> metaJson;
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

typedef _CapabilitiesNative = Pointer<Uint8> Function();
typedef _CapabilitiesDart = Pointer<Uint8> Function();

typedef _ProbeNative = Int32 Function(Pointer<Uint8>);
typedef _ProbeDart = int Function(Pointer<Uint8>);

typedef _LastErrorNative = Int32 Function(Pointer<Uint8>, Int32);
typedef _LastErrorDart = int Function(Pointer<Uint8>, int);

typedef _DestroyNative = Void Function(Pointer<Void>);
typedef _DestroyDart = void Function(Pointer<Void>);

typedef _CreateNative = Pointer<Void> Function(Pointer<Uint8>, Pointer<Uint8>);
typedef _CreateDart = Pointer<Void> Function(Pointer<Uint8>, Pointer<Uint8>);

typedef _CreateOneNative = Pointer<Void> Function(Pointer<Uint8>);
typedef _CreateOneDart = Pointer<Void> Function(Pointer<Uint8>);

typedef _ProcessNative = Int32 Function(
    Pointer<Void>, Pointer<KylinAudioBuffer>, Pointer<KylinAudioResult>);
typedef _ProcessDart = int Function(
    Pointer<Void>, Pointer<KylinAudioBuffer>, Pointer<KylinAudioResult>);

typedef _ProcessTextNative = Int32 Function(
    Pointer<Void>, Pointer<Uint8>, Pointer<KylinAudioResult>);
typedef _ProcessTextDart = int Function(
    Pointer<Void>, Pointer<Uint8>, Pointer<KylinAudioResult>);

typedef _ResultFreeNative = Void Function(Pointer<KylinAudioResult>);
typedef _ResultFreeDart = void Function(Pointer<KylinAudioResult>);

typedef _FeedNative = Int32 Function(
    Pointer<Void>, Pointer<KylinAudioBuffer>, Pointer<KylinAudioResult>);
typedef _FeedDart = int Function(
    Pointer<Void>, Pointer<KylinAudioBuffer>, Pointer<KylinAudioResult>);

typedef _FeedTextNative = Int32 Function(
    Pointer<Void>, Pointer<Uint8>, Pointer<KylinAudioResult>);
typedef _FeedTextDart = int Function(
    Pointer<Void>, Pointer<Uint8>, Pointer<KylinAudioResult>);

typedef _FinalizeNative = Int32 Function(Pointer<Void>, Pointer<KylinAudioResult>);
typedef _FinalizeDart = int Function(Pointer<Void>, Pointer<KylinAudioResult>);

typedef _SynthesizeNative = Int32 Function(
    Pointer<Void>, Pointer<Uint8>, Pointer<KylinAudioResult>);
typedef _SynthesizeDart = int Function(
    Pointer<Void>, Pointer<Uint8>, Pointer<KylinAudioResult>);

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
  final String path;

  _KylinLib(this.lib, this.path);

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
  late final _CreateOneDart ttsCreate =
      lib.lookupFunction<_CreateOneNative, _CreateOneDart>('kylin_audio_tts_create');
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

// ---------------------------- library resolution ----------------------------

_KylinLib? _loadedLib;
String _loadError = '';
List<String> _attempted = <String>[];

_KylinLib get _lib {
  final lib = _loadedLib;
  if (lib == null) {
    throw StateError('core library not loaded: $_loadError');
  }
  return lib;
}

String _libraryFileName() {
  if (Platform.isWindows) return 'kylin_audio.dll';
  if (Platform.isMacOS) return 'libkylin_audio.dylib';
  return 'libkylin_audio.so';
}

String _archSlug() =>
    Abi.current().toString().toLowerCase().contains('arm64') ? 'arm64' : 'x64';

String _platformDir() {
  final os = Platform.isWindows
      ? 'windows'
      : Platform.isMacOS
          ? 'darwin'
          : 'linux';
  return '$os-${_archSlug()}';
}

String _join(String base, String name) =>
    base.endsWith(Platform.pathSeparator) ? '$base$name' : '$base${Platform.pathSeparator}$name';

/// The sample lives at `<repo>/e2e/<Platform>/Dart/sample<Platform>DartTest`.
String _repoRoot() {
  var directory = File(Platform.script.toFilePath()).parent; // bin/
  for (var level = 0; level < 4; level++) {
    directory = directory.parent;
  }
  return directory.path;
}

/// Architecture §8 order: `KYLINAUDIO_LIB` -> `KYLINAUDIO_DIR` -> `build/`.
List<String> _candidates() {
  final name = _libraryFileName();
  final explicit = Platform.environment['KYLINAUDIO_LIB'] ?? '';
  if (explicit.isNotEmpty) {
    // An explicit library is exclusive: a wrong path must fail loudly here
    // instead of quietly loading a build-tree copy (e2e/README.md).
    final asFile = File(explicit);
    if (asFile.existsSync()) return <String>[asFile.path];
    final asDirectory = Directory(explicit);
    if (asDirectory.existsSync()) return <String>[_join(asDirectory.path, name)];
    return <String>[explicit];
  }
  final candidates = <String>[];
  final directory = Platform.environment['KYLINAUDIO_DIR'] ?? '';
  if (directory.isNotEmpty) {
    candidates.add(_join(directory, name));
    candidates.add(_join(_join(directory, 'lib'), name));
    candidates.add(_join(_join(_join(directory, 'lib'), _platformDir()), name));
  }
  final build = _join(_join(_join(_repoRoot(), 'build'), _platformDir()), 'release');
  candidates.add(_join(_join(build, 'bin'), name));
  candidates.add(_join(_join(_join(build, 'stage'), 'lib'), name));
  candidates.add(_join(_join(build, 'lib'), name));
  return candidates;
}

bool _loadLibrary() {
  _attempted = _candidates();
  final errors = <String>[];
  for (final candidate in _attempted) {
    if (!File(candidate).existsSync()) {
      errors.add('$candidate (missing)');
      continue;
    }
    try {
      _loadedLib = _KylinLib(DynamicLibrary.open(candidate), candidate);
      stderr.writeln('kylin_audio loaded from $candidate');
      return true;
    } catch (error) {
      errors.add('$candidate ($error)');
    }
  }
  _loadError = 'failed to open kylin_audio: ${errors.join('; ')}';
  return false;
}

String _basename(String path) {
  final parts = path.split(Platform.pathSeparator);
  return parts.last;
}

// -------------------------------- helpers --------------------------------

void _require(bool condition, String message) {
  if (!condition) throw StateError(message);
}

T _withString<T>(String value, T Function(Pointer<Uint8>) body) {
  final pointer = _nativeString(value);
  try {
    return body(pointer);
  } finally {
    _freePointer(pointer);
  }
}

T _withStrings<T>(
    String first, String second, T Function(Pointer<Uint8>, Pointer<Uint8>) body) {
  final a = _nativeString(first);
  final b = _nativeString(second);
  try {
    return body(a, b);
  } finally {
    _freePointer(a);
    _freePointer(b);
  }
}

Pointer<Uint8> _nativeString(String value) {
  final bytes = utf8.encode(value);
  final pointer = _allocU8(bytes.length + 1);
  pointer.asTypedList(bytes.length + 1).setAll(0, bytes);
  return pointer;
}

String _readString(Pointer<Uint8> pointer) {
  if (pointer == nullptr) return '';
  final bytes = <int>[];
  var index = 0;
  while (true) {
    final value = pointer[index];
    if (value == 0) break;
    bytes.add(value);
    index++;
  }
  return utf8.decode(bytes);
}

Int16List _fixture() {
  final pcm = Int16List(_total);
  for (var i = 0; i < _toneSamples; i++) {
    pcm[_silence + i] =
        (0.5 * math.sin(2 * math.pi * 440.0 * i / _sampleRate) * 32767).toInt();
  }
  return pcm;
}

Pointer<Int16> _allocPcm(Int16List pcm) {
  final pointer = _allocI16(pcm.length);
  pointer.asTypedList(pcm.length).setAll(0, pcm);
  return pointer;
}

Uint8List _rawBytes(Int16List pcm) {
  final bytes = Uint8List(pcm.length * 2);
  final view = ByteData.view(bytes.buffer);
  for (var i = 0; i < pcm.length; i++) {
    view.setInt16(i * 2, pcm[i], Endian.little);
  }
  return bytes;
}

Pointer<KylinAudioBuffer> _bufferFor(Int16List pcm) {
  final bytes = _rawBytes(pcm);
  final buffer = _allocBuffer();
  final data = _allocU8(bytes.length);
  data.asTypedList(bytes.length).setAll(0, bytes);
  buffer.ref.data = data;
  buffer.ref.bytes = bytes.length;
  buffer.ref.sampleRate = _sampleRate;
  buffer.ref.channels = 1;
  buffer.ref.encoding = 0;
  return buffer;
}

void _freeBuffer(Pointer<KylinAudioBuffer> buffer) {
  _freePointer(buffer.ref.data);
  _freePointer(buffer);
}

Pointer<KylinAudioResult> _newResult() => _allocResult();

Uint8List _resultBytes(Pointer<KylinAudioResult> result) {
  final pointer = result.ref.data;
  final bytes = result.ref.bytes;
  if (pointer == nullptr || bytes == 0) return Uint8List(0);
  return Uint8List.fromList(pointer.asTypedList(bytes));
}

String _segmentText(KylinSegment segment) {
  final bytes = <int>[];
  for (var i = 0; i < 256; i++) {
    final value = segment.text[i];
    if (value == 0) break;
    bytes.add(value);
  }
  return utf8.decode(bytes);
}

String _lastError() {
  final buffer = _allocU8(4096);
  try {
    _lib.lastError(buffer, 4096);
    return _readString(buffer);
  } finally {
    _freePointer(buffer);
  }
}

double _round6(double value) => double.parse(value.toStringAsFixed(6));

({int sampleRate, int channels, Int16List pcm})? _parseWav(Uint8List wav) {
  if (wav.length < 44 ||
      String.fromCharCodes(wav.sublist(0, 4)) != 'RIFF' ||
      String.fromCharCodes(wav.sublist(8, 12)) != 'WAVE') {
    return null;
  }
  final view = ByteData.sublistView(wav);
  var offset = 12;
  var sampleRate = 0;
  var channels = 0;
  Int16List? samples;
  while (offset + 8 <= wav.length) {
    final id = String.fromCharCodes(wav.sublist(offset, offset + 4));
    final size = view.getUint32(offset + 4, Endian.little);
    final body = offset + 8;
    if (body + size > wav.length) return null;
    if (id == 'fmt ' && size >= 16) {
      channels = view.getUint16(body + 2, Endian.little);
      sampleRate = view.getUint32(body + 4, Endian.little);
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
  if (pcm == null) return null;
  return (sampleRate: sampleRate, channels: channels, pcm: pcm);
}

// --------------------------------- SHA-256 ---------------------------------

const List<int> _sha256K = <int>[
  0x428a2f98, 0x71374491, 0xb5c0fbcf, 0xe9b5dba5,
  0x3956c25b, 0x59f111f1, 0x923f82a4, 0xab1c5ed5,
  0xd807aa98, 0x12835b01, 0x243185be, 0x550c7dc3,
  0x72be5d74, 0x80deb1fe, 0x9bdc06a7, 0xc19bf174,
  0xe49b69c1, 0xefbe4786, 0x0fc19dc6, 0x240ca1cc,
  0x2de92c6f, 0x4a7484aa, 0x5cb0a9dc, 0x76f988da,
  0x983e5152, 0xa831c66d, 0xb00327c8, 0xbf597fc7,
  0xc6e00bf3, 0xd5a79147, 0x06ca6351, 0x14292967,
  0x27b70a85, 0x2e1b2138, 0x4d2c6dfc, 0x53380d13,
  0x650a7354, 0x766a0abb, 0x81c2c92e, 0x92722c85,
  0xa2bfe8a1, 0xa81a664b, 0xc24b8b70, 0xc76c51a3,
  0xd192e819, 0xd6990624, 0xf40e3585, 0x106aa070,
  0x19a4c116, 0x1e376c08, 0x2748774c, 0x34b0bcb5,
  0x391c0cb3, 0x4ed8aa4a, 0x5b9cca4f, 0x682e6ff3,
  0x748f82ee, 0x78a5636f, 0x84c87814, 0x8cc70208,
  0x90befffa, 0xa4506ceb, 0xbef9a3f7, 0xc67178f2,
];

int _rotr(int value, int shift) =>
    ((value >> shift) | (value << (32 - shift))) & 0xffffffff;

String _sha256Hex(List<int> message) {
  final bitLength = message.length * 8;
  final padded = <int>[...message, 0x80];
  while (padded.length % 64 != 56) {
    padded.add(0);
  }
  for (var i = 7; i >= 0; i--) {
    padded.add((bitLength >> (i * 8)) & 0xff);
  }

  var h0 = 0x6a09e667;
  var h1 = 0xbb67ae85;
  var h2 = 0x3c6ef372;
  var h3 = 0xa54ff53a;
  var h4 = 0x510e527f;
  var h5 = 0x9b05688c;
  var h6 = 0x1f83d9ab;
  var h7 = 0x5be0cd19;

  final words = List<int>.filled(64, 0);
  for (var offset = 0; offset < padded.length; offset += 64) {
    for (var i = 0; i < 16; i++) {
      final j = offset + i * 4;
      words[i] = (padded[j] << 24) |
          (padded[j + 1] << 16) |
          (padded[j + 2] << 8) |
          padded[j + 3];
    }
    for (var i = 16; i < 64; i++) {
      final s0 =
          _rotr(words[i - 15], 7) ^ _rotr(words[i - 15], 18) ^ (words[i - 15] >> 3);
      final s1 =
          _rotr(words[i - 2], 17) ^ _rotr(words[i - 2], 19) ^ (words[i - 2] >> 10);
      words[i] = (words[i - 16] + s0 + words[i - 7] + s1) & 0xffffffff;
    }

    var a = h0;
    var b = h1;
    var c = h2;
    var d = h3;
    var e = h4;
    var f = h5;
    var g = h6;
    var h = h7;
    for (var i = 0; i < 64; i++) {
      final s1 = _rotr(e, 6) ^ _rotr(e, 11) ^ _rotr(e, 25);
      final ch = (e & f) ^ ((~e & 0xffffffff) & g);
      final temp1 = (h + s1 + ch + _sha256K[i] + words[i]) & 0xffffffff;
      final s0 = _rotr(a, 2) ^ _rotr(a, 13) ^ _rotr(a, 22);
      final maj = (a & b) ^ (a & c) ^ (b & c);
      final temp2 = (s0 + maj) & 0xffffffff;
      h = g;
      g = f;
      f = e;
      e = (d + temp1) & 0xffffffff;
      d = c;
      c = b;
      b = a;
      a = (temp1 + temp2) & 0xffffffff;
    }
    h0 = (h0 + a) & 0xffffffff;
    h1 = (h1 + b) & 0xffffffff;
    h2 = (h2 + c) & 0xffffffff;
    h3 = (h3 + d) & 0xffffffff;
    h4 = (h4 + e) & 0xffffffff;
    h5 = (h5 + f) & 0xffffffff;
    h6 = (h6 + g) & 0xffffffff;
    h7 = (h7 + h) & 0xffffffff;
  }

  return <int>[h0, h1, h2, h3, h4, h5, h6, h7]
      .map((value) => value.toRadixString(16).padLeft(8, '0'))
      .join();
}

// --------------------------------- cases ---------------------------------

Map<String, Object?> _abi01(Int16List _pcm) => <String, Object?>{
      'library': _basename(_lib.path),
      'loaded': true,
    };

Map<String, Object?> _abi02(Int16List _pcm) {
  final manifestText = _readString(_lib.capabilities());
  _require(manifestText.isNotEmpty, 'capabilities() returned empty JSON');
  final manifest = jsonDecode(manifestText) as Map<String, dynamic>;
  final capabilities = (manifest['capabilities'] as List<dynamic>? ?? <dynamic>[])
      .cast<String>();
  final missing = <String>['vad', 'asr', 'tts']
      .where((capability) => !capabilities.contains(capability))
      .toList();
  if (missing.isNotEmpty) {
    throw StateError('capabilities manifest is missing $missing');
  }
  return <String, Object?>{
    'capabilities': capabilities,
    'version': manifest['version'] ?? '',
  };
}

Map<String, Object?> _abi03(Int16List _pcm) {
  final tts = _withString('tts', _lib.probe);
  final unknown = _withString('bogus', _lib.probe);
  _require(tts == 0 && unknown == -2,
      'probe results changed: tts=$tts unknown=$unknown');
  return <String, Object?>{'tts': tts, 'unknown': unknown};
}

Map<String, Object?> _abi04(Int16List _pcm) {
  final missing = <String>[];
  for (final symbol in _symbols) {
    try {
      _lib.lib.lookup<NativeFunction<Void Function()>>(symbol);
    } catch (_) {
      missing.add(symbol);
    }
  }
  _require(missing.isEmpty, 'unresolved symbols: $missing');
  return <String, Object?>{'resolved': _symbols.length, 'missing': missing};
}

Map<String, Object?> _abi05(Int16List _pcm) {
  final handle = _withString('bogus', (capability) => _lib.create(capability, nullptr));
  _require(handle == nullptr, 'unknown capability unexpectedly created a handle');
  final first = _lastError();
  final buffer = _allocU8(64);
  final rc = _lib.lastError(buffer, 64);
  final second = _readString(buffer);
  _freePointer(buffer);
  _require(first.isNotEmpty && rc == 1 && second.isEmpty,
      'last_error did not clear: first=$first rc=$rc second=$second');
  return <String, Object?>{'first': first, 'second_rc': rc, 'second': second};
}

Map<String, Object?> _func01(Int16List pcm) {
  final handle = _lib.vadCreate(nullptr, nullptr);
  _require(handle != nullptr, 'kylin_audio_vad_create failed');
  final pcmPointer = _allocPcm(pcm);
  final starts = _allocI64(1024);
  final ends = _allocI64(1024);
  try {
    final count = _lib.vadDetect(
        handle, pcmPointer, pcm.length, _sampleRate, starts, ends, 1024);
    _require(count >= 1, 'VAD returned no segment');
    final segments = <List<int>>[];
    var previousEnd = 0;
    for (var i = 0; i < count; i++) {
      final start = starts[i];
      final end = ends[i];
      _require(
          start >= 0 && start < end && end <= _total && start >= previousEnd,
          'bad/non-monotonic segment [$start,$end]');
      previousEnd = end;
      segments.add(<int>[start, end]);
    }
    return <String, Object?>{'segments': segments, 'count': count};
  } finally {
    _freePointer(pcmPointer);
    _freePointer(starts);
    _freePointer(ends);
    _lib.vadDestroy(handle);
  }
}

Map<String, Object?> _func02(Int16List pcm) {
  final stream = _lib.vadStreamCreate(nullptr);
  _require(stream != nullptr, 'kylin_audio_vad_stream_create failed');
  final events = <List<int>>[];
  void feed(Int16List slice) {
    final pointer = _allocPcm(slice);
    final starts = _allocI64(128);
    final ends = _allocI64(128);
    try {
      final produced = _lib.vadStreamFeed(
          stream, pointer, slice.length, _sampleRate, starts, ends, 128);
      _require(produced >= 0, 'kylin_audio_vad_stream_feed failed: $produced');
      for (var i = 0; i < produced; i++) {
        events.add(<int>[starts[i], ends[i]]);
      }
    } finally {
      _freePointer(pointer);
      _freePointer(starts);
      _freePointer(ends);
    }
  }

  try {
    feed(pcm.sublist(0, _silence));
    feed(pcm.sublist(_silence, _silence + _toneSamples));
    feed(pcm.sublist(_silence + _toneSamples));
  } finally {
    _lib.vadStreamDestroy(stream);
  }

  var opened = false;
  var closed = false;
  var ordered = false;
  var previousStart = -1;
  for (final event in events) {
    _require(event[0] >= 0 && event[0] >= previousStart,
        'non-monotonic VAD stream event ${event[0]}');
    previousStart = event[0];
    if (event[1] == -1) opened = true;
    if (event[1] > 0) {
      closed = true;
      ordered = ordered || opened;
    }
  }
  _require(opened && closed && ordered,
      'expected an open segment followed by a closed one, got $events');
  return <String, Object?>{
    'events': events,
    'open': opened,
    'closed': closed,
  };
}

Map<String, Object?> _func03(Int16List pcm) {
  final handle =
      _withString('{"language":"zh"}', (config) => _lib.asrCreate(nullptr, config));
  _require(handle != nullptr, 'kylin_audio_asr_create failed');
  final pcmPointer = _allocPcm(pcm);
  final text = _allocU8(4096);
  final confidence = _allocF32(1);
  try {
    final rc =
        _lib.asrRecognize(handle, pcmPointer, pcm.length, _sampleRate, text, 4096, confidence);
    _require(rc == 0, 'kylin_audio_asr_recognize returned $rc');
    final transcript = _readString(text);
    _require(transcript.startsWith('kylin-audio-demo://'),
        'unexpected demo transcript $transcript');
    return <String, Object?>{
      'text': transcript,
      'confidence': _round6(confidence.value),
    };
  } finally {
    _freePointer(pcmPointer);
    _freePointer(text);
    _freePointer(confidence);
    _lib.asrDestroy(handle);
  }
}

Map<String, Object?> _func04(Int16List pcm) {
  final handle =
      _withString('{"language":"zh"}', (config) => _lib.asrCreate(nullptr, config));
  _require(handle != nullptr, 'kylin_audio_asr_create failed');
  final pcmPointer = _allocPcm(pcm);
  final text = _allocU8(16384);
  final timestamps = _allocI64(1024);
  final confidence = _allocF32(1);
  try {
    final rc = _lib.asrRecognizeStream(handle, pcmPointer, pcm.length, _sampleRate,
        text, 16384, timestamps, 1024, confidence);
    _require(rc == 0, 'kylin_audio_asr_recognize_stream returned $rc');
    final transcript = _readString(text);
    _require(transcript.isNotEmpty, 'segmented recognize returned no text');
    final value = confidence.value;
    _require(value >= 0.0 && value <= 1.0, 'confidence outside [0,1]: $value');
    final count = transcript.split(' ').length;
    final stamps = <int>[];
    for (var i = 0; i < math.min(count, 1024); i++) {
      stamps.add(timestamps[i]);
    }
    return <String, Object?>{
      'text': transcript,
      'timestampsMs': stamps,
      'confidence': _round6(value),
    };
  } finally {
    _freePointer(pcmPointer);
    _freePointer(text);
    _freePointer(timestamps);
    _freePointer(confidence);
    _lib.asrDestroy(handle);
  }
}

Map<String, Object?> _func05(Int16List pcm) {
  final handle = _lib.asrCreate(nullptr, nullptr);
  _require(handle != nullptr, 'kylin_audio_asr_create failed');
  final pcmPointer = _allocPcm(pcm);
  final language = _allocU8(64);
  final duration = _allocI64(1);
  final segments = _allocSegments(64);
  try {
    final count = _lib.asrRecognizeV2(handle, pcmPointer, pcm.length, _sampleRate,
        language, 64, duration, segments, 64);
    _require(count >= 1, 'recognize_v2 returned no segment');
    _require(count <= 64, 'recognize_v2 returned more segments than the capacity');
    final languageText = _readString(language);
    _require(languageText.isNotEmpty && duration.value >= 0,
        'recognize_v2 returned a bad language/duration');
    final texts = <String>[];
    final payload = <Map<String, Object?>>[];
    for (var i = 0; i < count; i++) {
      final segment = segments[i];
      final text = _segmentText(segment);
      _require(utf8.encode(text).length <= 256,
          'segment text exceeds the 256-byte ABI cap');
      _require(segment.startMs >= 0 && segment.endMs >= 0,
          'recognize_v2 returned a negative timestamp');
      texts.add(text);
      payload.add(<String, Object?>{
        'text': text,
        'start_ms': segment.startMs,
        'end_ms': segment.endMs,
        'confidence': _round6(segment.confidence),
      });
    }
    return <String, Object?>{
      'fullText': texts.join(' '),
      'language': languageText,
      'durationMs': duration.value,
      'segments': payload,
      'count': count,
    };
  } finally {
    _freePointer(pcmPointer);
    _freePointer(language);
    _freePointer(duration);
    _freePointer(segments);
    _lib.asrDestroy(handle);
  }
}

Map<String, Object?> _func06(Int16List pcm) {
  final stream = _lib.asrStreamCreate(nullptr, nullptr);
  _require(stream != nullptr, 'kylin_audio_asr_stream_create failed');
  final pcmPointer = _allocPcm(pcm);
  final scratch = _allocU8(4096);
  final partial = _allocU8(4096);
  final language = _allocU8(64);
  final duration = _allocI64(1);
  final segments = _allocSegments(64);
  try {
    _lib.asrStreamFeed(stream, pcmPointer, pcm.length, _sampleRate, scratch, 4096);
    _lib.asrStreamPartial(stream, partial, 4096);

    (String, int) finalize() {
      final count =
          _lib.asrStreamFinalize(stream, language, 64, duration, segments, 64);
      _require(count >= 0 && count <= 64,
          'kylin_audio_asr_stream_finalize returned $count');
      final texts = <String>[];
      for (var i = 0; i < count; i++) {
        texts.add(_segmentText(segments[i]));
      }
      return (texts.join(' '), count);
    }

    final first = finalize();
    _lib.asrStreamFeed(stream, pcmPointer, pcm.length, _sampleRate, scratch, 4096);
    final second = finalize();
    _require(first.$1.isNotEmpty && second.$1.isNotEmpty,
        'stream finalize produced no text');
    _require(first.$1 == second.$1,
        'reused stream produced a different transcript');
    _require(first.$2 > 0, 'finalize returned no segment');
    final partialText = _readString(partial);
    _require(
        partialText.isEmpty ||
            first.$1.startsWith(partialText) ||
            partialText.startsWith(first.$1),
        'partial is neither a prefix nor a refinement of final');
    return <String, Object?>{
      'partial': partialText,
      'final': first.$1,
      'segments': first.$2,
      'reused': true,
    };
  } finally {
    _freePointer(pcmPointer);
    _freePointer(scratch);
    _freePointer(partial);
    _freePointer(language);
    _freePointer(duration);
    _freePointer(segments);
    _lib.asrStreamDestroy(stream);
  }
}

Map<String, Object?> _func07(Int16List _pcm) {
  final local = _lib.asrProbe(1);
  final unknown = _lib.asrProbe(99);
  _require((local == 0 || local == 1) && unknown == -2,
      'unexpected backend probes: local=$local unknown=$unknown');
  return <String, Object?>{'local': local, 'unknown': unknown};
}

Uint8List _ttsWav() {
  final handle = _withString('{"engine":"tone"}', _lib.ttsCreate);
  _require(handle != nullptr, 'kylin_audio_tts_create failed');
  final result = _newResult();
  try {
    final rc = _withString('hello', (text) => _lib.synthesize(handle, text, result));
    _require(rc == 0, 'kylin_audio_tts_synthesize returned $rc');
    final bytes = _resultBytes(result);
    _require(bytes.isNotEmpty, 'TTS returned no bytes');
    return bytes;
  } finally {
    _lib.resultFree(result);
    _freePointer(result);
    _lib.destroy(handle);
  }
}

Map<String, Object?> _func08(Int16List _pcm) {
  final wav = _ttsWav();
  _require(wav.length >= 4 && String.fromCharCodes(wav.sublist(0, 4)) == 'RIFF',
      'TTS did not return a WAV payload');
  final parsed = _parseWav(wav);
  _require(parsed != null, 'TTS WAV did not parse');
  return <String, Object?>{
    'bytes': wav.length,
    'sha256': _sha256Hex(wav),
    'head': 'RIFF',
    'sample_rate': parsed!.sampleRate,
    'channels': parsed.channels,
    'encoding': 1,
  };
}

Map<String, Object?> _func09(Int16List pcm) {
  final input = _bufferFor(pcm);
  var asrText = '';
  try {
    final vad = _withString('vad', (capability) => _lib.create(capability, nullptr));
    _require(vad != nullptr, 'unified VAD create failed');
    final vadResult = _newResult();
    final vadRc = _lib.process(vad, input, vadResult);
    _require(vadRc == 0 && _readString(vadResult.ref.metaJson).isNotEmpty,
        'unified VAD returned no meta_json');
    _lib.resultFree(vadResult);
    _freePointer(vadResult);
    _lib.destroy(vad);

    final asr = _withStrings(
        'asr', '{"language":"zh"}', (capability, config) => _lib.create(capability, config));
    _require(asr != nullptr, 'unified ASR create failed');
    final asrResult = _newResult();
    final asrRc = _lib.process(asr, input, asrResult);
    _require(asrRc == 0, 'unified ASR process returned $asrRc');
    asrText = _readString(asrResult.ref.text);
    _require(asrText.isNotEmpty, 'unified ASR returned no text');
    _lib.resultFree(asrResult);
    _freePointer(asrResult);
    _lib.destroy(asr);

    final tts = _withStrings(
        'tts', '{"engine":"tone"}', (capability, config) => _lib.create(capability, config));
    _require(tts != nullptr, 'unified TTS create failed');
    final ttsResult = _newResult();
    final ttsRc = _withString('hello', (text) => _lib.processText(tts, text, ttsResult));
    final ttsBytes = _resultBytes(ttsResult);
    _require(
        ttsRc == 0 && ttsBytes.length >= 4 &&
            String.fromCharCodes(ttsBytes.sublist(0, 4)) == 'RIFF',
        'unified TTS returned no WAV');
    _lib.resultFree(ttsResult);
    _freePointer(ttsResult);
    _lib.destroy(tts);
  } finally {
    _freeBuffer(input);
  }
  return <String, Object?>{
    'vad': 0,
    'asr': 0,
    'tts': 0,
    'asr_text': asrText,
  };
}

Map<String, Object?> _func10(Int16List pcm) {
  final ttsStream = _withStrings('tts', '{"engine":"tone"}',
      (capability, config) => _lib.streamCreate(capability, config));
  _require(ttsStream != nullptr, 'unified TTS stream create failed');
  final feed = _newResult();
  final feedRc =
      _withString('hello', (text) => _lib.streamFeedText(ttsStream, text, feed));
  final feedBytes = _resultBytes(feed);
  _require(
      feedRc == 0 && feedBytes.length >= 4 &&
          String.fromCharCodes(feedBytes.sublist(0, 4)) == 'RIFF',
      'unified TTS stream returned no WAV');
  final finalResult = _newResult();
  final finalRc = _lib.streamFinalize(ttsStream, finalResult);
  _require(finalRc == 0, 'unified TTS stream finalize returned $finalRc');
  final finalBytes = _resultBytes(finalResult).length;
  _lib.resultFree(feed);
  _freePointer(feed);
  _lib.resultFree(finalResult);
  _freePointer(finalResult);
  _lib.streamDestroy(ttsStream);

  final asrStream = _withStrings('asr', '{"language":"zh"}',
      (capability, config) => _lib.streamCreate(capability, config));
  _require(asrStream != nullptr, 'unified ASR stream create failed');
  final input = _bufferFor(pcm);
  final asrFeed = _newResult();
  final asrFinal = _newResult();
  var feedText = '';
  var finalText = '';
  try {
    final asrFeedRc = _lib.streamFeed(asrStream, input, asrFeed);
    _require(asrFeedRc == 0, 'unified ASR stream feed returned $asrFeedRc');
    feedText = _readString(asrFeed.ref.text);
    final asrFinalRc = _lib.streamFinalize(asrStream, asrFinal);
    _require(asrFinalRc == 0, 'unified ASR stream finalize returned $asrFinalRc');
    finalText = _readString(asrFinal.ref.text);
    _require(feedText.isNotEmpty && finalText.isNotEmpty,
        'unified ASR stream lost its transcript');
  } finally {
    _lib.resultFree(asrFeed);
    _freePointer(asrFeed);
    _lib.resultFree(asrFinal);
    _freePointer(asrFinal);
    _freeBuffer(input);
    _lib.streamDestroy(asrStream);
  }
  return <String, Object?>{
    'tts_feed_bytes': feedBytes.length,
    'tts_final_bytes': finalBytes,
    'asr_feed_text': feedText,
    'asr_final_text': finalText,
  };
}

Map<String, Object?> _func11(Int16List _pcm) {
  final wav = _ttsWav();
  final parsed = _parseWav(wav);
  _require(parsed != null, 'TTS WAV did not parse');
  _require(parsed!.sampleRate == _sampleRate && parsed.pcm.isNotEmpty,
      'unexpected WAV format');
  final handle = _lib.vadCreate(nullptr, nullptr);
  _require(handle != nullptr, 'kylin_audio_vad_create failed');
  final pcmPointer = _allocPcm(parsed.pcm);
  final starts = _allocI64(64);
  final ends = _allocI64(64);
  try {
    final count = _lib.vadDetect(
        handle, pcmPointer, parsed.pcm.length, parsed.sampleRate, starts, ends, 64);
    _require(count >= 1, 'TTS output produced no VAD segment');
    return <String, Object?>{
      'wav_parsed': true,
      'sample_rate': parsed.sampleRate,
      'segments': count,
    };
  } finally {
    _freePointer(pcmPointer);
    _freePointer(starts);
    _freePointer(ends);
    _lib.vadDestroy(handle);
  }
}

Map<String, Object?> _err01(Int16List _pcm) {
  final handle = _withString('bogus', (capability) => _lib.create(capability, nullptr));
  _require(handle == nullptr, 'invalid capability created a handle');
  final message = _lastError();
  _require(message.isNotEmpty, 'expected a surfaced last_error');
  return <String, Object?>{'handle': false, 'error': message};
}

Map<String, Object?> _err02(Int16List pcm) {
  final handle = _withStrings(
      'tts', '{"engine":"tone"}', (capability, config) => _lib.create(capability, config));
  _require(handle != nullptr, 'cannot create TTS handle');
  final result = _newResult();
  final nullRc = _lib.process(handle, nullptr, result);
  _lib.resultFree(result);
  _freePointer(result);
  _lib.destroy(handle);

  final asr =
      _withString('{"language":"zh"}', (config) => _lib.asrCreate(nullptr, config));
  _require(asr != nullptr, 'cannot create ASR handle');
  final pcmPointer = _allocPcm(pcm);
  final language = _allocU8(64);
  final duration = _allocI64(1);
  final segments = _allocSegments(4);
  final badCapacity = _lib.asrRecognizeV2(asr, pcmPointer, pcm.length, _sampleRate,
      language, 64, duration, segments, -1);
  final usable =
      _lib.asrRecognizeV2(asr, pcmPointer, pcm.length, _sampleRate, language, 64,
          duration, segments, 4);
  _freePointer(pcmPointer);
  _freePointer(language);
  _freePointer(duration);
  _freePointer(segments);
  _lib.asrDestroy(asr);

  _require(nullRc == -2, 'process(NULL buffer) returned $nullRc');
  _require(badCapacity == -2,
      'recognize_v2 with a negative capacity returned $badCapacity');
  _require(usable >= 0, 'recognize_v2 with a usable capacity returned $usable');
  return <String, Object?>{
    'process_null': nullRc,
    'v2_bad_capacity': badCapacity,
    'usable': true,
  };
}

Map<String, Object?> _err03(Int16List _pcm) {
  _lib.destroy(nullptr);
  final result = _newResult();
  _lib.resultFree(result);
  _freePointer(result);
  return <String, Object?>{'destroy_null': 'ok', 'result_free_zeroed': 'ok'};
}

Map<String, Object?> _life01(Int16List pcm) {
  final input = _bufferFor(pcm);
  try {
    for (var iteration = 0; iteration < 100; iteration++) {
      final vad = _withString('vad', (capability) => _lib.create(capability, nullptr));
      _require(vad != nullptr, 'unified VAD create failed');
      final vadResult = _newResult();
      _lib.process(vad, input, vadResult);
      _lib.resultFree(vadResult);
      _freePointer(vadResult);
      _lib.destroy(vad);

      final asr = _withStrings(
          'asr', '{"language":"zh"}', (capability, config) => _lib.create(capability, config));
      _require(asr != nullptr, 'unified ASR create failed');
      final asrResult = _newResult();
      _lib.process(asr, input, asrResult);
      _lib.resultFree(asrResult);
      _freePointer(asrResult);
      _lib.destroy(asr);

      final tts = _withStrings(
          'tts', '{"engine":"tone"}', (capability, config) => _lib.create(capability, config));
      _require(tts != nullptr, 'unified TTS create failed');
      final ttsResult = _newResult();
      _withString('hello', (text) => _lib.processText(tts, text, ttsResult));
      _lib.resultFree(ttsResult);
      _freePointer(ttsResult);
      _lib.destroy(tts);
    }
  } finally {
    _freeBuffer(input);
  }
  _require(_readString(_lib.capabilities()).isNotEmpty,
      'capabilities() returned NULL after stress');
  _require(_lastError().isEmpty, 'last_error pending after clean lifecycle');
  return <String, Object?>{
    'iterations': 100,
    'capabilities': <String>['vad', 'asr', 'tts'],
  };
}

// -------------------------------- runner --------------------------------

void _emit(String name, String status, Map<String, Object?> detail) {
  final record = <String, Object?>{'case': name, 'status': status, 'detail': detail};
  stdout.writeln(jsonEncode(record));
}

void main() {
  _initAllocator();
  final loaded = _loadLibrary();
  final pcm = _fixture();
  final handlers = <String, Map<String, Object?> Function(Int16List)>{
    'ABI-01': _abi01,
    'ABI-02': _abi02,
    'ABI-03': _abi03,
    'ABI-04': _abi04,
    'ABI-05': _abi05,
    'FUNC-01': _func01,
    'FUNC-02': _func02,
    'FUNC-03': _func03,
    'FUNC-04': _func04,
    'FUNC-05': _func05,
    'FUNC-06': _func06,
    'FUNC-07': _func07,
    'FUNC-08': _func08,
    'FUNC-09': _func09,
    'FUNC-10': _func10,
    'FUNC-11': _func11,
    'ERR-01': _err01,
    'ERR-02': _err02,
    'ERR-03': _err03,
    'LIFE-01': _life01,
  };

  var failed = 0;
  for (final name in _cases) {
    if (!loaded) {
      failed++;
      if (name == 'ABI-01') {
        _emit(name, 'fail', <String, Object?>{
          'error': _loadError,
          'attempted': _attempted,
        });
      } else {
        _emit(name, 'fail', <String, Object?>{'error': _loadError});
      }
      continue;
    }
    try {
      _emit(name, 'pass', handlers[name]!(pcm));
    } catch (error) {
      failed++;
      stderr.writeln('$name failed: $error');
      _emit(name, 'fail', <String, Object?>{'error': '$error'});
    }
  }

  final ok = failed == 0;
  stdout.writeln(
      jsonEncode(<String, Object?>{'ok': ok, 'cases': _cases.length, 'failed': failed, 'skipped': 0}));
  exitCode = ok ? 0 : 1;
}
