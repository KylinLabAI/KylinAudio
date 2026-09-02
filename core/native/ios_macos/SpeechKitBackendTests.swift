// SpeechKitBackendTests.swift — unit tests for SpeechKitBackend (GC-P1).
//
// The real SFSpeechRecognizer needs mic/speech permission and a live speech
// service, so the tests drive the SpeechKitRecognizing seam with a fake and
// verify the KylinSegment mapping and the temp-WAV contract. Standalone Swift
// asserts (no XCTest target needed):
//
//   xcrun swiftc -typecheck SpeechKitBackend.swift
//   xcrun swiftc -DSELFTEST SpeechKitBackend.swift SpeechKitBackendTests.swift \
//     -o "$TMPDIR/kylin_swift_selftest" && "$TMPDIR/kylin_swift_selftest"
import Foundation

/// Fake recognizer: records the WAV it receives, parses it back, and returns
/// canned spans — the injected-SFSpeechRecognizer seam.
final class FakeSpeechRecognizer: SpeechKitRecognizing {
    var isAvailable = true
    let spans: [TranscribedSpan]
    let error: Error?

    private(set) var receivedSampleRate = 0
    private(set) var receivedPcm: [Int16] = []
    private(set) var receivedUrl: URL?

    init(spans: [TranscribedSpan], error: Error? = nil) {
        self.spans = spans
        self.error = error
    }

    func recognize(url: URL) throws -> [TranscribedSpan] {
        if let error = error { throw error }
        receivedUrl = url
        let data = try Data(contentsOf: url)

        func u16(_ off: Int) -> UInt16 {
            UInt16(data[off]) | (UInt16(data[off + 1]) << 8)
        }
        func u32(_ off: Int) -> UInt32 {
            UInt32(data[off]) | (UInt32(data[off + 1]) << 8)
                | (UInt32(data[off + 2]) << 16) | (UInt32(data[off + 3]) << 24)
        }

        precondition(String(bytes: data[0..<4], encoding: .ascii) == "RIFF")
        precondition(String(bytes: data[8..<12], encoding: .ascii) == "WAVE")
        precondition(String(bytes: data[12..<16], encoding: .ascii) == "fmt ")
        precondition(u32(16) == 16 && u16(20) == 1 && u16(22) == 1)
        receivedSampleRate = Int(u32(24))
        precondition(u16(34) == 16)

        precondition(String(bytes: data[36..<40], encoding: .ascii) == "data")
        let dataLen = Int(u32(40))
        precondition(dataLen == data.count - 44)
        var pcm: [Int16] = []
        for i in stride(from: 44, to: 44 + dataLen, by: 2) {
            pcm.append(Int16(bitPattern: u16(i)))
        }
        receivedPcm = pcm
        return spans
    }
}

enum SpeechKitBackendTests {
    /// Spans with and without platform confidence -> 1.0 default (contract).
    static func testMapsSpansToSegments() {
        let fake = FakeSpeechRecognizer(spans: [
            TranscribedSpan(text: "你好世界", startSec: 0.0, endSec: 1.2, confidence: nil),
            TranscribedSpan(text: "hello", startSec: 1.2, endSec: 2.5, confidence: 0.87),
        ])
        let backend = SpeechKitBackend(recognizer: fake)
        let segments = backend.recognize(pcm16_16kMono: [0, 100, -100])

        precondition(segments.count == 2, "expected 2 segments, got \(segments.count)")
        precondition(segments[0].text == "你好世界")
        precondition(segments[0].startSec == 0.0 && segments[0].endSec == 1.2)
        precondition(segments[0].confidence == 1.0, "nil platform confidence must map to 1.0")
        precondition(segments[1].text == "hello")
        precondition(segments[1].confidence == 0.87)
    }

    /// The PCM must arrive at the recognizer as a 16 kHz mono WAV and the temp
    /// file must be removed afterwards.
    static func testTempWavPayloadAndCleanup() {
        let samples: [Int16] = [0, 1000, -1000, 32767, -32768]
        let fake = FakeSpeechRecognizer(spans: [])
        let backend = SpeechKitBackend(recognizer: fake)
        _ = backend.recognize(pcm16_16kMono: samples)

        precondition(fake.receivedUrl != nil, "recognizer never received a WAV url")
        precondition(fake.receivedSampleRate == 16000, "WAV sample rate must be 16000")
        precondition(fake.receivedPcm == samples,
                     "PCM must round-trip through the WAV payload")
        precondition(!FileManager.default.fileExists(atPath: fake.receivedUrl!.path),
                     "temp WAV must be removed after recognize")
    }

    /// An empty PCM hint short-circuits — no recognizer session, no temp file.
    static func testEmptyPcmShortCircuits() {
        let fake = FakeSpeechRecognizer(spans: [
            TranscribedSpan(text: "should not happen", startSec: 0, endSec: 0, confidence: nil),
        ])
        let backend = SpeechKitBackend(recognizer: fake)
        let segments = backend.recognize(pcm16_16kMono: [])

        precondition(segments.isEmpty)
        precondition(fake.receivedUrl == nil, "empty PCM must not reach the recognizer")
    }

    /// Recognizer failures map to [] (the facade tries the next fallback).
    static func testRecognizerFailureMapsToEmpty() {
        let fake = FakeSpeechRecognizer(spans: [], error: SpeechKitError.recognizerUnavailable)
        let backend = SpeechKitBackend(recognizer: fake)
        precondition(backend.recognize(pcm16_16kMono: [0, 1, 2]).isEmpty)
    }

    /// Kylin short codes map to SpeechKit locale identifiers.
    static func testLocaleMapping() {
        precondition(SpeechKitBackend.locale(for: "zh").identifier == "zh-CN")
        precondition(SpeechKitBackend.locale(for: "en").identifier == "en-US")
        precondition(SpeechKitBackend.locale(for: "fr-FR").identifier == "fr-FR")
        // "auto" follows the current locale; only check it does not crash.
        _ = SpeechKitBackend.locale(for: "auto").identifier
    }

    static func runAll() {
        testMapsSpansToSegments()
        testTempWavPayloadAndCleanup()
        testEmptyPcmShortCircuits()
        testRecognizerFailureMapsToEmpty()
        testLocaleMapping()
    }
}

#if SELFTEST
@main
enum KylinSwiftSelfTest {
    static func main() {
        SpeechKitBackendTests.runAll()
        print("SWIFT SELFTEST PASSED")
    }
}
#endif
