// SpeechKitBackend.swift — system ASR backend on iOS/macOS (GC-P1).
//
// CONTRACT: see ../SYSTEM_BACKEND_CONTRACT.md — emit segments with
// text/startSec/endSec/confidence (1.0 when unavailable).
//
// The PCM handed in is wrapped into a temp 16 kHz mono WAV and transcribed via
// SFSpeechURLRecognitionRequest (file-based; works on both iOS and macOS).
// Temp files live in the system temp folder and are always removed.
import Foundation
import Speech

struct KylinSegment {
    let text: String
    let startSec: Double
    let endSec: Double
    /// 1.0 when the platform exposes no per-segment confidence (KylinAudio semantics).
    let confidence: Double

    init(text: String, startSec: Double, endSec: Double, confidence: Double = 1.0) {
        self.text = text
        self.startSec = startSec
        self.endSec = endSec
        self.confidence = confidence
    }
}

/// One recognized span (seconds from audio start); `confidence` is nil when
/// the platform exposes none — mapped to the contract default 1.0 by the backend.
struct TranscribedSpan {
    let text: String
    let startSec: Double
    let endSec: Double
    let confidence: Double?
}

enum SpeechKitError: Error {
    case recognizerUnavailable
    case recognitionFailed(String)
    case recognitionTimeout
}

/// Seam for unit testing: the production adapter is [SystemSpeechRecognizer].
/// The real SFSpeechRecognizer needs mic/speech permission + a live speech
/// service, so tests inject a fake here and exercise the KylinSegment mapping.
protocol SpeechKitRecognizing {
    /// True when this recognizer can run right now (service up, language ready).
    var isAvailable: Bool { get }
    /// Transcribe the 16 kHz mono WAV at `url`.
    func recognize(url: URL) throws -> [TranscribedSpan]
}

/// Production adapter over SFSpeechRecognizer + SFSpeechURLRecognitionRequest.
final class SystemSpeechRecognizer: SpeechKitRecognizing {
    /// Upper bound for one file transcription.
    private static let timeoutSeconds: TimeInterval = 60

    private let locale: Locale

    init(languageCode: String) {
        self.locale = SpeechKitBackend.locale(for: languageCode)
    }

    var isAvailable: Bool {
#if os(iOS)
        guard SFSpeechRecognizer.isSupported() else { return false }
#endif
        return SFSpeechRecognizer(locale: locale)?.isAvailable ?? false
    }

    func recognize(url: URL) throws -> [TranscribedSpan] {
        guard let recognizer = SFSpeechRecognizer(locale: locale), recognizer.isAvailable else {
            throw SpeechKitError.recognizerUnavailable
        }

        let request = SFSpeechURLRecognitionRequest(url: url)
        request.shouldReportPartialResults = false
        if #available(iOS 13.0, macOS 10.15, *) {
            // Privacy-first: prefer the on-device model when the hardware has one.
            if recognizer.supportsOnDeviceRecognition {
                request.requiresOnDeviceRecognition = true
            }
        }

        // Each callback restates the full transcription so far — keep the last.
        var spans: [TranscribedSpan] = []
        var failure: Error?
        let finished = DispatchSemaphore(value: 0)
        let task = recognizer.recognitionTask(with: request) { result, error in
            if let result = result {
                spans = result.bestTranscription.segments.map { segment in
                    // confidence < 0 means "not exposed" -> nil -> 1.0 upstream.
                    let conf = Double(segment.confidence)
                    return TranscribedSpan(
                        text: segment.substring,
                        startSec: segment.timestamp,
                        endSec: segment.timestamp + segment.duration,
                        confidence: (0.0...1.0).contains(conf) ? conf : nil
                    )
                }
            }
            if error != nil || (result?.isFinal ?? false) {
                failure = error
                finished.signal()
            }
        }

        let waitResult = finished.wait(timeout: .now() + Self.timeoutSeconds)
        if waitResult == .timedOut {
            task.finish()
            throw SpeechKitError.recognitionTimeout
        }
        if let failure = failure {
            throw SpeechKitError.recognitionFailed(String(describing: failure))
        }
        return spans
    }
}

/// Minimal RIFF/WAVE writer for 16-bit mono PCM (the SFSpeechURLRecognitionRequest input).
enum WavWriter {
    static func write16kMonoWav(pcm: [Int16], sampleRate: Int = 16000, to url: URL) throws {
        let dataSize = pcm.count * 2
        var data = Data()
        func append(_ value: UInt32) {
            var le = value.littleEndian
            withUnsafeBytes(of: &le) { data.append(contentsOf: $0) }
        }
        func append16(_ value: UInt16) {
            var le = value.littleEndian
            withUnsafeBytes(of: &le) { data.append(contentsOf: $0) }
        }

        data.append(Data("RIFF".utf8))
        append(UInt32(36 + dataSize))
        data.append(Data("WAVE".utf8))
        data.append(Data("fmt ".utf8))
        append(16)                          // fmt chunk size
        append16(1)                         // PCM
        append16(1)                         // mono
        append(UInt32(sampleRate))
        append(UInt32(sampleRate * 2))      // byte rate
        append16(2)                         // block align
        append16(16)                        // bits per sample
        data.append(Data("data".utf8))
        append(UInt32(dataSize))
        for sample in pcm {
            append16(UInt16(bitPattern: sample))
        }
        try data.write(to: url)
    }
}

/// Thin adapter over SpeechKit satisfying the system-backend contract.
final class SpeechKitBackend {
    private let recognizer: SpeechKitRecognizing

    convenience init(languageCode: String = "auto") {
        self.init(recognizer: SystemSpeechRecognizer(languageCode: languageCode))
    }

    /// Test seam: inject a fake recognizer (see SpeechKitBackendTests.swift).
    init(recognizer: SpeechKitRecognizing) {
        self.recognizer = recognizer
    }

    /// Kylin short code ("zh"/"en"/"auto") -> SpeechKit locale identifier.
    static func locale(for language: String) -> Locale {
        switch language {
        case "zh": return Locale(identifier: "zh-CN")
        case "en": return Locale(identifier: "en-US")
        case "auto", "": return Locale.current
        default: return Locale(identifier: language) // assume BCP-47
        }
    }

    /// KylinAudio availability(): speech service supported on this OS && authorized.
    /// Authorization must be granted first (see [requestAuthorization]).
    static func availability() -> Bool {
#if os(iOS)
        guard SFSpeechRecognizer.isSupported() else { return false }
#endif
        return SFSpeechRecognizer.authorizationStatus() == .authorized
    }

    /// Requests speech-recognition authorization; completes on the main queue
    /// with the granted flag. iOS hosts need NSMicrophoneUsageDescription +
    /// NSSpeechRecognitionUsageDescription in Info.plist; macOS apps the
    /// equivalent sandbox/privacy entries.
    static func requestAuthorization(_ completion: @escaping (Bool) -> Void) {
        SFSpeechRecognizer.requestAuthorization { status in
            DispatchQueue.main.async { completion(status == .authorized) }
        }
    }

    /// Batch-recognize 16 kHz mono 16-bit PCM: wrap into a temp WAV, transcribe
    /// file-based (works on iOS and macOS), map result segments with timestamps
    /// -> [KylinSegment] (confidence 1.0 when the platform exposes none).
    /// Returns [] on failure — callers treat that as "try next fallback".
    func recognize(pcm16_16kMono samples: [Int16]) -> [KylinSegment] {
        guard !samples.isEmpty else { return [] }
        let url = FileManager.default.temporaryDirectory
            .appendingPathComponent("kylin_audio_\(UUID().uuidString).wav")
        do {
            try WavWriter.write16kMonoWav(pcm: samples, to: url)
            defer { try? FileManager.default.removeItem(at: url) }
            return try recognizer.recognize(url: url).map { span in
                KylinSegment(
                    text: span.text,
                    startSec: span.startSec,
                    endSec: span.endSec,
                    confidence: span.confidence ?? 1.0
                )
            }
        } catch {
            return []
        }
    }
}
