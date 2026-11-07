/// KylinAudio — offline-first, cross-platform speech-recognition SDK.
///
/// This package is the **Dart/Flutter language wrapper** for the KylinAudio SDK.
/// It is intentionally thin: it only orchestrates provider selection and
/// fallback — no ASR computation runs in Dart. Heavy lifting lives in the
/// native core (libkylin_audio, a whisper.cpp binding) reached through
/// `dart:ffi`:
/// - System ASR → OS API via Platform Channel (interface spot; wired in P6)
/// - Local AI  → C core via `dart:ffi` (whisper.cpp, works offline)
/// - Cloud ASR → HTTP (network I/O only, opt-in)
///
/// The public API follows the KylinAudio `kylin_audio` contract
/// (`AsrEngine` / `AsrConfig` / `AsrSegment` / `AsrResult` / providers), shared
/// across every language wrapper, so consumers get identical behavior.
///
/// Usage (Dart):
/// ```dart
/// import 'package:kylin_audio/kylin_audio.dart';
///
/// final engine = AsrEngine(
///   config: const AsrConfig(preferred: AsrEngineType.localAi),
///   providers: {
///     AsrEngineType.localAi: LocalAiAsrProvider(
///       libraryPath: 'path/to/libkylin_audio.dylib',
///       modelPath: 'path/to/ggml-base.bin',
///     ),
///   },
/// );
/// final result = await engine.recognize('/path/to/audio.wav');
/// print(result.fullText);
/// ```
library kylin_audio;

export 'src/asr_engine.dart';
export 'src/kylin_log.dart';
export 'src/asr_provider.dart';
export 'src/asr_config.dart';
export 'src/asr_segment.dart';
export 'src/unified.dart';
export 'src/wav.dart';
// `KylinSegment` (the FFI struct) is defined in both stream.dart and
// local_ai_asr_provider.dart; it is an internal dart:ffi detail, not public API.
export 'src/stream.dart' hide KylinSegment;
export 'src/providers/system_asr_provider.dart';
export 'src/providers/local_ai_asr_provider.dart';
export 'src/providers/cloud_asr_provider.dart';
