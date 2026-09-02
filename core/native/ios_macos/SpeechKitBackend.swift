// SpeechKitBackend.swift — system ASR backend on iOS/macOS (P6 scaffold).
//
// CONTRACT: see ../SYSTEM_BACKEND_CONTRACT.md — must emit segments with
// text/startSec/endSec/confidence (1.0 when unavailable).
// SCAFFOLD: the real SpeechKit calls (SFSpeechRecognizer, partial-result
// callbacks, AVAudioSession perms, language availability) require Xcode + a
// device/simulator to compile & run. Not exercised on this host.
import Foundation
import Speech

struct KylinSegment {
    let text: String
    let startSec: Double
    let endSec: Double
    /// 1.0 when the platform exposes no per-segment confidence (RecXia semantics).
    let confidence: Double = 1.0
}

/// Thin adapter over SpeechKit. Fill the SDK-specific calls to actually recognize.
final class SpeechKitBackend {
    private let recognizer: SFSpeechRecognizer?
    private let languageCode: String  // e.g. "zh-CN" / "en-US" / "auto"

    init(languageCode: String = "auto") {
        self.languageCode = languageCode
        self.recognizer = SFSpeechRecognizer(locale: .init(identifier: languageCode))
    }

    /// SFSpeechRecognizer.isAvailable roughly maps to RecXia availability().
    static func availability() -> Bool {
        SFSpeechRecognizer.isSupported() && SFSpeechRecognizer.authorizationStatus() == .authorized
    }

    /// TODO(scaffold): drive an SFSpeechRecognizer request over the 16k mono PCM
    /// buffer and map its results (bestTranscription, timeline ranges) →
    /// [KylinSegment]. Return [] until implemented.
    func recognize(pcm16_16kMono samples: [Int16]) -> [KylinSegment] {
        _ = samples
        return []
    }
}