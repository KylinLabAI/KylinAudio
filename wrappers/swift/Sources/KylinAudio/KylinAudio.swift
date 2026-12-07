import Foundation
#if canImport(Darwin)
import Darwin
#elseif canImport(Glibc)
import Glibc
#endif

/// Thin Swift binding over `libkylin_audio` (C ABI, `core/local/include/kylin_audio.h`).
///
/// The library is loaded with `dlopen` from the app-owned bundle at runtime, so
/// this package contains no recognition logic and no C module
/// map — the wrapper is a pure source bundle that is thin by construction
/// (kylin-sdk-architecture.md §4). iOS static linking is tracked separately (§ Phase 3).
public enum KylinAudioError: Error, CustomStringConvertible {
    case libraryNotFound(String)
    case symbolNotFound(String)
    case call(String, Int32, String)

    public var description: String {
        switch self {
        case .libraryNotFound(let path):
            return "KylinAudio library not found: \(path)"
        case .symbolNotFound(let symbol):
            return "KylinAudio symbol not exported: \(symbol)"
        case .call(let name, let code, let message):
            return "\(name) failed (\(code)): \(message)"
        }
    }
}

public enum Encoding: Int32 {
    case pcmS16LE = 0
    case wav = 1
    case utf8 = 2
}

public enum Backend: Int32 {
    case system = 0
    case local = 1
    case cloud = 2
}

public enum ProbeResult: Int32 {
    case available = 0
    case unavailable = 1
}

public struct Segment: Equatable {
    public let text: String
    public let startMs: Int64
    public let endMs: Int64
    public let confidence: Float
}

public struct RecognizeResult {
    public let language: String
    public let durationMs: Int64
    public let segments: [Segment]
}

/// Result buffers are core-owned; copy then release in the same scope.
public final class AudioResult {
    public let data: Data
    public let text: String?
    public let metaJson: String?
    public let sampleRate: Int32
    public let channels: Int16
    public let encoding: Int32

    init(data: Data, text: String?, metaJson: String?,
         sampleRate: Int32, channels: Int16, encoding: Int32) {
        self.data = data
        self.text = text
        self.metaJson = metaJson
        self.sampleRate = sampleRate
        self.channels = channels
        self.encoding = encoding
    }
}

private struct CAudioBuffer {
    var data: UnsafeMutableRawPointer?
    var bytes: Int
    var sampleRate: Int32
    var channels: Int16
    var encoding: Int32
}

private struct CAudioResult {
    var data: UnsafeMutableRawPointer? = nil
    var bytes: Int = 0
    var text: UnsafeMutableRawPointer? = nil
    var metaJson: UnsafeMutableRawPointer? = nil
    var sampleRate: Int32 = 0
    var channels: Int16 = 0
    var encoding: Int32 = 0
}

/// `KylinSegment` is `char text[256]; int64_t start_ms; int64_t end_ms; float
/// confidence;` — stride 280 on every supported ABI (C alignment rules).
private let segmentStride = 280
private let segmentTextOffset = 0
private let segmentStartOffset = 256
private let segmentEndOffset = 264
private let segmentConfidenceOffset = 272

public final class KylinAudio {
    public static let shared = KylinAudio()

    private let lib: UnsafeMutableRawPointer

    private let capabilitiesFn: @convention(c) () -> UnsafePointer<CChar>?
    private let probeFn: @convention(c) (UnsafePointer<CChar>?) -> Int32
    private let lastErrorFn: @convention(c) (UnsafeMutablePointer<CChar>?, Int32) -> Int32
    private let createFn: @convention(c) (UnsafePointer<CChar>?, UnsafePointer<CChar>?) -> UnsafeMutableRawPointer?
    private let destroyFn: @convention(c) (UnsafeMutableRawPointer?) -> Void
    // Struct pointers are declared as raw pointers: `@convention(c)` requires
    // Objective-C-representable types, and Swift structs are not. Call sites pass
    // `&value`, which bridges to the same address.
    private let processFn: @convention(c) (UnsafeMutableRawPointer?, UnsafeMutableRawPointer?, UnsafeMutableRawPointer?) -> Int32
    private let processTextFn: @convention(c) (UnsafeMutableRawPointer?, UnsafePointer<CChar>?, UnsafeMutableRawPointer?) -> Int32
    private let resultFreeFn: @convention(c) (UnsafeMutableRawPointer?) -> Void

    private let vadCreateFn: @convention(c) (UnsafePointer<CChar>?, UnsafePointer<CChar>?) -> UnsafeMutableRawPointer?
    private let vadDestroyFn: @convention(c) (UnsafeMutableRawPointer?) -> Void
    private let vadDetectFn: @convention(c) (UnsafeMutableRawPointer?, UnsafePointer<Int16>?, Int32, Int32, UnsafeMutablePointer<Int64>?, UnsafeMutablePointer<Int64>?, Int32) -> Int32

    private let asrCreateFn: @convention(c) (UnsafePointer<CChar>?, UnsafePointer<CChar>?) -> UnsafeMutableRawPointer?
    private let asrDestroyFn: @convention(c) (UnsafeMutableRawPointer?) -> Void
    private let asrRecognizeFn: @convention(c) (UnsafeMutableRawPointer?, UnsafePointer<Int16>?, Int32, Int32, UnsafeMutablePointer<CChar>?, Int32, UnsafeMutablePointer<Float>?) -> Int32
    private let asrRecognizeV2Fn: @convention(c) (UnsafeMutableRawPointer?, UnsafePointer<Int16>?, Int32, Int32, UnsafeMutablePointer<CChar>?, Int32, UnsafeMutablePointer<Int64>?, UnsafeMutableRawPointer?, Int32) -> Int32
    private let asrProbeFn: @convention(c) (Int32) -> Int32

    private let ttsCreateFn: @convention(c) (UnsafePointer<CChar>?) -> UnsafeMutableRawPointer?
    private let ttsSynthesizeFn: @convention(c) (UnsafeMutableRawPointer?, UnsafePointer<CChar>?, UnsafeMutableRawPointer?) -> Int32

    private static let textCapacity = 4096

    private init() {
        var roots: [URL] = [Bundle.main.bundleURL]
        roots.append(URL(fileURLWithPath: CommandLine.arguments.first ?? "")
            .deletingLastPathComponent())
        var candidates: [String] = []
        for root in roots {
            for name in ["libkylin_audio.dylib", "kylin_audio.dylib"] {
                candidates.append(root.appendingPathComponent("lib/\(name)").path)
                candidates.append(root.appendingPathComponent("Frameworks/\(name)").path)
                candidates.append(root.appendingPathComponent(name).path)
            }
        }
        var opened: UnsafeMutableRawPointer?
        for candidate in candidates {
            opened = dlopen(candidate, RTLD_NOW | RTLD_LOCAL)
            if opened != nil { break }
        }
        guard let handle = opened else {
            let searched = candidates.joined(separator: "\n  ")
            fatalError(KylinAudioError.libraryNotFound(
                "libkylin_audio.dylib. Stage it in the app-owned bundle with scripts/build.py or scripts/pull-kylinaudio.py. Searched:\n  " + searched
            ).description)
        }
        lib = handle

        func resolve<T>(_ name: String, _ type: T.Type) -> T {
            guard let symbol = dlsym(handle, name) else {
                fatalError(KylinAudioError.symbolNotFound(name).description)
            }
            return unsafeBitCast(symbol, to: T.self)
        }

        capabilitiesFn = resolve("kylin_audio_capabilities", (@convention(c) () -> UnsafePointer<CChar>?).self)
        probeFn = resolve("kylin_audio_probe", (@convention(c) (UnsafePointer<CChar>?) -> Int32).self)
        lastErrorFn = resolve("kylin_audio_last_error", (@convention(c) (UnsafeMutablePointer<CChar>?, Int32) -> Int32).self)
        createFn = resolve("kylin_audio_create", (@convention(c) (UnsafePointer<CChar>?, UnsafePointer<CChar>?) -> UnsafeMutableRawPointer?).self)
        destroyFn = resolve("kylin_audio_destroy", (@convention(c) (UnsafeMutableRawPointer?) -> Void).self)
        processFn = resolve("kylin_audio_process", (@convention(c) (UnsafeMutableRawPointer?, UnsafeMutableRawPointer?, UnsafeMutableRawPointer?) -> Int32).self)
        processTextFn = resolve("kylin_audio_process_text", (@convention(c) (UnsafeMutableRawPointer?, UnsafePointer<CChar>?, UnsafeMutableRawPointer?) -> Int32).self)
        resultFreeFn = resolve("kylin_audio_result_free", (@convention(c) (UnsafeMutableRawPointer?) -> Void).self)
        vadCreateFn = resolve("kylin_audio_vad_create", (@convention(c) (UnsafePointer<CChar>?, UnsafePointer<CChar>?) -> UnsafeMutableRawPointer?).self)
        vadDestroyFn = resolve("kylin_audio_vad_destroy", (@convention(c) (UnsafeMutableRawPointer?) -> Void).self)
        vadDetectFn = resolve("kylin_audio_vad_detect", (@convention(c) (UnsafeMutableRawPointer?, UnsafePointer<Int16>?, Int32, Int32, UnsafeMutablePointer<Int64>?, UnsafeMutablePointer<Int64>?, Int32) -> Int32).self)
        asrCreateFn = resolve("kylin_audio_asr_create", (@convention(c) (UnsafePointer<CChar>?, UnsafePointer<CChar>?) -> UnsafeMutableRawPointer?).self)
        asrDestroyFn = resolve("kylin_audio_asr_destroy", (@convention(c) (UnsafeMutableRawPointer?) -> Void).self)
        asrRecognizeFn = resolve("kylin_audio_asr_recognize", (@convention(c) (UnsafeMutableRawPointer?, UnsafePointer<Int16>?, Int32, Int32, UnsafeMutablePointer<CChar>?, Int32, UnsafeMutablePointer<Float>?) -> Int32).self)
        asrRecognizeV2Fn = resolve("kylin_audio_asr_recognize_v2", (@convention(c) (UnsafeMutableRawPointer?, UnsafePointer<Int16>?, Int32, Int32, UnsafeMutablePointer<CChar>?, Int32, UnsafeMutablePointer<Int64>?, UnsafeMutableRawPointer?, Int32) -> Int32).self)
        asrProbeFn = resolve("kylin_audio_asr_probe", (@convention(c) (Int32) -> Int32).self)
        ttsCreateFn = resolve("kylin_audio_tts_create", (@convention(c) (UnsafePointer<CChar>?) -> UnsafeMutableRawPointer?).self)
        ttsSynthesizeFn = resolve("kylin_audio_tts_synthesize", (@convention(c) (UnsafeMutableRawPointer?, UnsafePointer<CChar>?, UnsafeMutableRawPointer?) -> Int32).self)
    }

    deinit {
        dlclose(lib)
    }

    public func capabilities() -> String {
        guard let raw = capabilitiesFn() else { return "{}" }
        return String(cString: raw)
    }

    public func probe(_ capability: String) -> Int32 {
        capability.withCString { probeFn($0) }
    }

    public func lastError() -> String {
        var buffer = [CChar](repeating: 0, count: Self.textCapacity)
        _ = lastErrorFn(&buffer, Int32(buffer.count))
        return String(cString: buffer)
    }

    public func asrProbe(_ backend: Backend) -> Int32 {
        asrProbeFn(backend.rawValue)
    }

    /// Unified capability handle (`vad`/`asr`/`tts`).
    public final class Handle {
        private let api: KylinAudio
        private let handle: UnsafeMutableRawPointer

        fileprivate init(api: KylinAudio, handle: UnsafeMutableRawPointer) {
            self.api = api
            self.handle = handle
        }

        public func process(pcm: [Int16], sampleRate: Int32, channels: Int16 = 1,
                            encoding: Encoding = .pcmS16LE) throws -> AudioResult {
            var input = CAudioBuffer(data: nil, bytes: 0, sampleRate: sampleRate,
                                     channels: channels, encoding: encoding.rawValue)
            var result = CAudioResult()
            var code: Int32 = -1
            pcm.withUnsafeBytes { raw in
                input.data = UnsafeMutableRawPointer(mutating: raw.baseAddress)
                input.bytes = raw.count
                code = api.processFn(handle, &input, &result)
            }
            return try api.takeResult(code, result, "kylin_audio_process")
        }

        public func process(text: String) throws -> AudioResult {
            var result = CAudioResult()
            let code = text.withCString { api.processTextFn(handle, $0, &result) }
            return try api.takeResult(code, result, "kylin_audio_process_text")
        }

        deinit {
            api.destroyFn(handle)
        }
    }

    public func create(capability: String, config: String? = nil) throws -> Handle {
        let handle = capability.withCString { capabilityPtr in
            (config ?? "").withCString { configPtr in
                createFn(capabilityPtr, configPtr)
            }
        }
        guard let created = handle else {
            throw KylinAudioError.call("kylin_audio_create(\(capability))", -1, lastError())
        }
        return Handle(api: self, handle: created)
    }

    public final class Vad {
        private let api: KylinAudio
        private let handle: UnsafeMutableRawPointer

        fileprivate init(api: KylinAudio, handle: UnsafeMutableRawPointer) {
            self.api = api
            self.handle = handle
        }

        /// Returns `(start, end)` sample-index pairs.
        public func detect(pcm: [Int16], sampleRate: Int32, maxSegments: Int = 256) throws -> [(Int64, Int64)] {
            var starts = [Int64](repeating: 0, count: maxSegments)
            var ends = [Int64](repeating: 0, count: maxSegments)
            let count = pcm.withUnsafeBufferPointer { buffer in
                api.vadDetectFn(handle, buffer.baseAddress, Int32(pcm.count), sampleRate,
                                &starts, &ends, Int32(maxSegments))
            }
            if count < 0 {
                throw KylinAudioError.call("kylin_audio_vad_detect", count, api.lastError())
            }
            return (0..<Int(count)).map { (starts[$0], ends[$0]) }
        }

        deinit {
            api.vadDestroyFn(handle)
        }
    }

    public func createVad(modelPath: String? = nil, config: String? = nil) throws -> Vad {
        let handle = (modelPath ?? "").withCString { modelPtr in
            (config ?? "").withCString { configPtr in
                vadCreateFn(modelPath == nil ? nil : modelPtr, configPtr)
            }
        }
        guard let created = handle else {
            throw KylinAudioError.call("kylin_audio_vad_create", -1, lastError())
        }
        return Vad(api: self, handle: created)
    }

    public final class Asr {
        private let api: KylinAudio
        private let handle: UnsafeMutableRawPointer

        fileprivate init(api: KylinAudio, handle: UnsafeMutableRawPointer) {
            self.api = api
            self.handle = handle
        }

        public func recognize(pcm: [Int16], sampleRate: Int32) throws -> String {
            var text = [CChar](repeating: 0, count: KylinAudio.textCapacity)
            var confidence: Float = 0
            let code = pcm.withUnsafeBufferPointer { buffer in
                api.asrRecognizeFn(handle, buffer.baseAddress, Int32(pcm.count), sampleRate,
                                   &text, Int32(text.count), &confidence)
            }
            if code < 0 {
                throw KylinAudioError.call("kylin_audio_asr_recognize", code, api.lastError())
            }
            return String(cString: text)
        }

        public func recognizeV2(pcm: [Int16], sampleRate: Int32,
                                maxSegments: Int = 256) throws -> RecognizeResult {
            var language = [CChar](repeating: 0, count: 64)
            var duration: Int64 = 0
            var segments = [UInt8](repeating: 0, count: segmentStride * maxSegments)
            let rawCount = pcm.withUnsafeBufferPointer { buffer in
                segments.withUnsafeMutableBytes { out in
                    api.asrRecognizeV2Fn(handle, buffer.baseAddress, Int32(pcm.count),
                                         sampleRate, &language, Int32(language.count),
                                         &duration, out.baseAddress, Int32(maxSegments))
                }
            }
            if rawCount < 0 {
                throw KylinAudioError.call("kylin_audio_asr_recognize_v2", rawCount, api.lastError())
            }
            let parsed = segments.withUnsafeBytes { raw -> [Segment] in
                guard let base = raw.baseAddress else { return [] }
                return (0..<Int(rawCount)).map { index in
                    let pointer = base.advanced(by: index * segmentStride)
                    let text = String(cString: pointer.advanced(by: segmentTextOffset)
                        .assumingMemoryBound(to: CChar.self))
                    return Segment(
                        text: text,
                        startMs: pointer.load(fromByteOffset: segmentStartOffset, as: Int64.self),
                        endMs: pointer.load(fromByteOffset: segmentEndOffset, as: Int64.self),
                        confidence: pointer.load(fromByteOffset: segmentConfidenceOffset, as: Float.self))
                }
            }
            return RecognizeResult(language: String(cString: language),
                                   durationMs: duration, segments: parsed)
        }

        deinit {
            api.asrDestroyFn(handle)
        }
    }

    public func createAsr(modelPath: String? = nil, config: String? = nil) throws -> Asr {
        let handle = (modelPath ?? "").withCString { modelPtr in
            (config ?? "").withCString { configPtr in
                asrCreateFn(modelPath == nil ? nil : modelPtr, configPtr)
            }
        }
        guard let created = handle else {
            throw KylinAudioError.call("kylin_audio_asr_create", -1, lastError())
        }
        return Asr(api: self, handle: created)
    }

    public final class Tts {
        private let api: KylinAudio
        private let handle: UnsafeMutableRawPointer

        fileprivate init(api: KylinAudio, handle: UnsafeMutableRawPointer) {
            self.api = api
            self.handle = handle
        }

        public func synthesize(_ text: String) throws -> AudioResult {
            var result = CAudioResult()
            let code = text.withCString { api.ttsSynthesizeFn(handle, $0, &result) }
            return try api.takeResult(code, result, "kylin_audio_tts_synthesize")
        }

        deinit {
            api.destroyFn(handle)
        }
    }

    public func createTts(config: String = "{}") throws -> Tts {
        let handle = config.withCString { ttsCreateFn($0) }
        guard let created = handle else {
            throw KylinAudioError.call("kylin_audio_tts_create", -1, lastError())
        }
        return Tts(api: self, handle: created)
    }

    private func takeResult(_ code: Int32, _ result: CAudioResult, _ name: String) throws -> AudioResult {
        if code < 0 {
            throw KylinAudioError.call(name, code, lastError())
        }
        var mutable = result
        defer { resultFreeFn(&mutable) }
        let bytes: Data
        if let pointer = result.data, result.bytes > 0 {
            bytes = Data(bytes: pointer, count: result.bytes)
        } else {
            bytes = Data()
        }
        return AudioResult(
            data: bytes,
            text: result.text.map { String(cString: $0.assumingMemoryBound(to: CChar.self)) },
            metaJson: result.metaJson.map { String(cString: $0.assumingMemoryBound(to: CChar.self)) },
            sampleRate: result.sampleRate,
            channels: result.channels,
            encoding: result.encoding)
    }
}
