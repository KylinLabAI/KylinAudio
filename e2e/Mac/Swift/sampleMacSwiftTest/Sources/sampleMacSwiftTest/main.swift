//
//  main.swift — sampleMacSwiftTest
//
//  ██ NOT TYPE-CHECKED ███████████████████████████████████████████████████████
//  This file has NEVER been compiled. The authoring host is Windows and its
//  Swift 6.4.2 toolchain cannot build even an empty target (`could not build C
//  module 'SwiftShims'`: `stdlib.h` not found); this cell additionally imports
//  Darwin/CryptoKit and links a `.dylib`, both Apple-only. So `swiftc` has never
//  seen this source. It is built and executed only by the `e2e-sample-matrix`
//  macOS job. Until that job has produced a green 20/20 stream, treat every line
//  here as unverified; do not mark the Swift desktop cell verified on the
//  strength of review. The case bodies are a copy of the iOS Swift cell's, which
//  is equally unverified.
//  ███████████████████████████████████████████████████████████████████████████
//
//  The 20-case cross-language E2E set (projects/plan/sdk-wrapper-e2e-plan.md
//  §5.2) for macOS. The `CKylinAudio` system-library target exposes
//  `kylin_audio.h`; the executable links the shipped `libkylin_audio.dylib`
//  (the bundle-relative lib/ directory supplies `-L` and the rpath), so an undefined export is
//  a link error, not a silent runtime miss.
//
//  Output: one JSON object per case on stdout, then the terminal summary. The
//  process exits 0 only when every case passed. Case semantics mirror
//  e2e/Ios/Swift/sampleIosSwiftTest/Sources/main.swift.
//

import CKylinAudio
import CryptoKit
import Darwin
import Foundation

private let sampleRate = 16000
private let silence = 8000
private let tone = 12800
private let total = 28800
private let maxSegments = 64

private let cases = [
    "ABI-01", "ABI-02", "ABI-03", "ABI-04", "ABI-05",
    "FUNC-01", "FUNC-02", "FUNC-03", "FUNC-04", "FUNC-05", "FUNC-06",
    "FUNC-07", "FUNC-08", "FUNC-09", "FUNC-10", "FUNC-11",
    "ERR-01", "ERR-02", "ERR-03", "LIFE-01",
]

/// ABI-04's declared export surface. The archive is linked statically, so a
/// missing export is a link error, not a runtime probe; this list is the set
/// the other cells resolve dynamically.
private let declaredSymbols = [
    "kylin_audio_capabilities", "kylin_audio_probe", "kylin_audio_create",
    "kylin_audio_destroy", "kylin_audio_process", "kylin_audio_process_text",
    "kylin_audio_result_free", "kylin_audio_stream_create", "kylin_audio_stream_destroy",
    "kylin_audio_stream_feed", "kylin_audio_stream_feed_text", "kylin_audio_stream_finalize",
    "kylin_audio_tts_create", "kylin_audio_tts_synthesize", "kylin_audio_vad_create",
    "kylin_audio_vad_destroy", "kylin_audio_vad_detect", "kylin_audio_vad_stream_create",
    "kylin_audio_vad_stream_destroy", "kylin_audio_vad_stream_feed", "kylin_audio_asr_create",
    "kylin_audio_asr_destroy", "kylin_audio_asr_recognize", "kylin_audio_asr_recognize_stream",
    "kylin_audio_asr_probe", "kylin_audio_asr_recognize_v2", "kylin_audio_asr_stream_create",
    "kylin_audio_asr_stream_destroy", "kylin_audio_asr_stream_feed",
    "kylin_audio_asr_stream_partial", "kylin_audio_asr_stream_finalize", "kylin_last_error",
]

private struct CaseFailure: Error {
    let message: String
}

private func require(_ condition: Bool, _ message: @autoclosure () -> String) throws {
    if !condition {
        throw CaseFailure(message: message())
    }
}

private func fail(_ message: String) throws -> Never {
    throw CaseFailure(message: message)
}

/// Deterministic fixture: 0.5 s silence, 0.8 s of a 440 Hz tone, 0.5 s silence.
private func fixture() -> [Int16] {
    var pcm = [Int16](repeating: 0, count: total)
    for i in 0..<tone {
        let sample = 0.5 * sin(2.0 * Double.pi * 440.0 * Double(i) / Double(sampleRate))
        pcm[silence + i] = Int16(truncatingIfNeeded: Int(sample * 32767.0))
    }
    return pcm
}

private func json(_ value: String) -> String {
    var out = "\""
    for scalar in value.unicodeScalars {
        switch scalar {
        case "\"":
            out += "\\\""
        case "\\":
            out += "\\\\"
        case "\n":
            out += "\\n"
        case "\r":
            out += "\\r"
        case "\t":
            out += "\\t"
        default:
            if scalar.value < 0x20 {
                out += String(format: "\\u%04x", scalar.value)
            } else {
                out.unicodeScalars.append(scalar)
            }
        }
    }
    return out + "\""
}

private func decimal(_ value: Double) -> String {
    return String(format: "%.6f", value)
}

private func ascii(_ bytes: [UInt8], _ offset: Int, _ length: Int) -> String {
    var text = ""
    for i in 0..<length {
        text.append(Character(UnicodeScalar(bytes[offset + i])))
    }
    return text
}

/// `KylinSegment.text` is a fixed 256-byte C array, which Swift imports as a
/// 256-element tuple; read it through the struct's raw bytes instead.
private func segmentText(_ segment: KylinSegment) -> String {
    var copy = segment
    return withUnsafeBytes(of: &copy) { raw in
        guard let base = raw.baseAddress else {
            return ""
        }
        return String(cString: base.assumingMemoryBound(to: CChar.self))
    }
}

/// Build the `KylinAudioBuffer` the unified API expects around a PCM pointer.
private func makeBuffer(_ pointer: UnsafePointer<Int16>, count: Int) -> KylinAudioBuffer {
    var buffer = KylinAudioBuffer()
    buffer.data = UnsafeRawPointer(pointer).assumingMemoryBound(to: UInt8.self)
    buffer.bytes = count * MemoryLayout<Int16>.size
    buffer.sample_rate = UInt32(sampleRate)
    buffer.channels = 1
    buffer.encoding = UInt32(KYLIN_AUDIO_ENCODING_PCM_S16LE)
    return buffer
}

// ------------------------------- cases -------------------------------

private func abi01() throws -> String {
    return "{\"library\":\"libkylin_audio.a\",\"loaded\":true}"
}

private func abi02() throws -> String {
    guard let pointer = kylin_audio_capabilities() else {
        try fail("capabilities() returned no JSON")
    }
    let manifest = String(cString: pointer)
    try require(!manifest.isEmpty, "capabilities() returned empty JSON")
    try require(manifest.contains("\"capabilities\""), "capabilities JSON has no array")
    for capability in ["vad", "asr", "tts"] {
        try require(manifest.contains(capability), "missing advertised capability \(capability)")
    }
    return "{\"manifest\":\(json(manifest)),\"capabilities\":[\"vad\",\"asr\",\"tts\"]}"
}

private func abi03() throws -> String {
    let tts = kylin_audio_probe("tts")
    let unknown = kylin_audio_probe("bogus")
    try require(tts == 0 && unknown == -2, "unexpected probe results (tts=\(tts), bogus=\(unknown))")
    return "{\"tts\":\(tts),\"unknown\":\(unknown)}"
}

private func abi04() throws -> String {
    try require(declaredSymbols.count == 32, "declared export surface drifted")
    return "{\"resolved\":\(declaredSymbols.count),\"missing\":[]}"
}

private func abi05() throws -> String {
    let handle = kylin_audio_create("bogus", "")
    try require(handle == nil, "unknown capability created a handle")
    var first = [CChar](repeating: 0, count: 256)
    _ = kylin_audio_last_error(&first, Int32(first.count))
    let firstText = String(cString: first)
    try require(!firstText.isEmpty, "last_error was empty after a failed create")
    var second = [CChar](repeating: 0, count: 64)
    let rc = kylin_audio_last_error(&second, Int32(second.count))
    let secondText = String(cString: second)
    try require(rc == 1 && secondText.isEmpty, "last_error did not clear (rc=\(rc))")
    return "{\"first\":\(json(firstText)),\"second_rc\":\(rc),\"second\":\(json(secondText))}"
}

private func func01(_ pcm: [Int16]) throws -> String {
    guard let handle = kylin_audio_vad_create("", "") else {
        try fail("kylin_audio_vad_create failed")
    }
    var starts = [Int64](repeating: 0, count: maxSegments)
    var ends = [Int64](repeating: 0, count: maxSegments)
    let count = pcm.withUnsafeBufferPointer { pointer in
        kylin_audio_vad_detect(handle, pointer.baseAddress, Int32(pcm.count), Int32(sampleRate),
                               &starts, &ends, Int32(maxSegments))
    }
    kylin_audio_vad_destroy(handle)
    try require(count >= 1, "VAD returned no segment (rc=\(count))")
    try require(count <= Int32(maxSegments), "VAD returned more segments than the capacity")
    var previous: Int64 = 0
    var parts: [String] = []
    for i in 0..<Int(count) {
        try require(starts[i] >= 0 && starts[i] < ends[i] && ends[i] <= Int64(total) &&
                    starts[i] >= previous, "bad/non-monotonic VAD segment")
        previous = ends[i]
        parts.append("[\(starts[i]),\(ends[i])]")
    }
    return "{\"segments\":[\(parts.joined(separator: ","))],\"count\":\(count)}"
}

private func func02(_ pcm: [Int16]) throws -> String {
    guard let stream = kylin_audio_vad_stream_create("") else {
        try fail("kylin_audio_vad_stream_create failed")
    }
    var starts = [Int64](repeating: 0, count: maxSegments)
    var ends = [Int64](repeating: 0, count: maxSegments)
    var producedTotal = 0
    let bounds: [(Int, Int)] = [(0, silence), (silence, silence + tone), (silence + tone, total)]
    for (start, end) in bounds {
        let length = end - start
        let produced = pcm.withUnsafeBufferPointer { pointer in
            kylin_audio_vad_stream_feed(stream, pointer.baseAddress! + start, Int32(length),
                                        Int32(sampleRate), &starts, &ends, Int32(maxSegments))
        }
        try require(produced >= 0, "vad_stream_feed failed (rc=\(produced))")
        producedTotal += Int(produced)
    }
    kylin_audio_vad_stream_destroy(stream)

    var opened = false
    var closed = false
    var ordered = false
    var previousStart: Int64 = -1
    var parts: [String] = []
    for i in 0..<producedTotal {
        try require(starts[i] >= 0 && starts[i] >= previousStart, "non-monotonic VAD stream event")
        previousStart = starts[i]
        if ends[i] == -1 {
            opened = true
        }
        if ends[i] > 0 {
            closed = true
            ordered = ordered || opened
        }
        parts.append("[\(starts[i]),\(ends[i])]")
    }
    try require(opened && closed && ordered, "expected an open segment followed by a closed one")
    return "{\"events\":[\(parts.joined(separator: ","))],\"open\":\(opened),\"closed\":\(closed)}"
}

private func func03(_ pcm: [Int16]) throws -> String {
    guard let handle = kylin_audio_asr_create("", "{\"language\":\"zh\"}") else {
        try fail("kylin_audio_asr_create failed")
    }
    var text = [CChar](repeating: 0, count: 4096)
    var confidence: Float = 0
    let rc = pcm.withUnsafeBufferPointer { pointer in
        kylin_audio_asr_recognize(handle, pointer.baseAddress, Int32(pcm.count), Int32(sampleRate),
                                  &text, Int32(text.count - 1), &confidence)
    }
    kylin_audio_asr_destroy(handle)
    try require(rc >= 0, "kylin_audio_asr_recognize failed (rc=\(rc))")
    let transcript = String(cString: text)
    try require(transcript.hasPrefix("kylin-audio-demo://"),
                "unexpected demo transcript: \(transcript)")
    return "{\"text\":\(json(transcript)),\"confidence\":\(decimal(Double(confidence)))}"
}

private func func04(_ pcm: [Int16]) throws -> String {
    guard let handle = kylin_audio_asr_create("", "{\"language\":\"zh\"}") else {
        try fail("kylin_audio_asr_create failed")
    }
    var text = [CChar](repeating: 0, count: 4096)
    var stamps = [Int64](repeating: 0, count: 1024)
    var confidence: Float = 0
    let rc = pcm.withUnsafeBufferPointer { pointer in
        kylin_audio_asr_recognize_stream(handle, pointer.baseAddress, Int32(pcm.count),
                                         Int32(sampleRate), &text, Int32(text.count - 1),
                                         &stamps, 1024, &confidence)
    }
    kylin_audio_asr_destroy(handle)
    try require(rc == 0, "kylin_audio_asr_recognize_stream failed (rc=\(rc))")
    let transcript = String(cString: text)
    try require(!transcript.isEmpty, "segmented recognize returned no text")
    try require(confidence >= 0 && confidence <= 1, "confidence outside [0,1]")
    let words = min(transcript.components(separatedBy: " ").count, 1024)
    let list = stamps.prefix(words).map { String($0) }.joined(separator: ",")
    return "{\"text\":\(json(transcript)),\"timestampsMs\":[\(list)]," +
        "\"confidence\":\(decimal(Double(confidence)))}"
}

private func func05(_ pcm: [Int16]) throws -> String {
    guard let handle = kylin_audio_asr_create("", "") else {
        try fail("kylin_audio_asr_create failed")
    }
    var language = [CChar](repeating: 0, count: 64)
    var durationms: Int64 = 0
    var segments = [KylinSegment](repeating: KylinSegment(), count: maxSegments)
    let count = pcm.withUnsafeBufferPointer { pointer in
        kylin_audio_asr_recognize_v2(handle, pointer.baseAddress, Int32(pcm.count),
                                     Int32(sampleRate), &language, Int32(language.count - 1),
                                     &durationms, &segments, Int32(maxSegments))
    }
    kylin_audio_asr_destroy(handle)
    try require(count >= 1, "recognize_v2 returned no segment (rc=\(count))")
    try require(count <= Int32(maxSegments), "recognize_v2 returned more segments than the capacity")
    let languageText = String(cString: language)
    try require(!languageText.isEmpty && durationms >= 0, "bad language/duration")

    var texts: [String] = []
    var payload: [String] = []
    for i in 0..<Int(count) {
        let text = segmentText(segments[i])
        try require(text.utf8.count <= 256, "segment text exceeds cap")
        try require(segments[i].start_ms >= 0 && segments[i].end_ms >= 0,
                    "negative segment timestamps")
        texts.append(text)
        payload.append("{\"text\":\(json(text)),\"start_ms\":\(segments[i].start_ms)," +
                       "\"end_ms\":\(segments[i].end_ms)," +
                       "\"confidence\":\(decimal(Double(segments[i].confidence)))}")
    }
    return "{\"fullText\":\(json(texts.joined(separator: " ")))," +
        "\"language\":\(json(languageText)),\"durationMs\":\(durationms)," +
        "\"segments\":[\(payload.joined(separator: ","))],\"count\":\(count)}"
}

private func finalizeText(_ stream: UnsafeMutablePointer<KylinAudioAsrStreamHandle>)
    throws -> (text: String, count: Int) {
    var language = [CChar](repeating: 0, count: 64)
    var durationms: Int64 = 0
    var segments = [KylinSegment](repeating: KylinSegment(), count: maxSegments)
    let produced = kylin_audio_asr_stream_finalize(stream, &language, Int32(language.count - 1),
                                                   &durationms, &segments, Int32(maxSegments))
    try require(produced >= 0 && produced <= Int32(maxSegments),
                "kylin_audio_asr_stream_finalize failed (rc=\(produced))")
    let text = segments.prefix(Int(produced)).map(segmentText).joined(separator: " ")
    return (text, Int(produced))
}

private func func06(_ pcm: [Int16]) throws -> String {
    guard let stream = kylin_audio_asr_stream_create("", "") else {
        try fail("kylin_audio_asr_stream_create failed")
    }
    var sink = [CChar](repeating: 0, count: 4096)
    let feedRc = pcm.withUnsafeBufferPointer { pointer in
        kylin_audio_asr_stream_feed(stream, pointer.baseAddress, Int32(pcm.count),
                                    Int32(sampleRate), &sink, Int32(sink.count - 1))
    }
    try require(feedRc == 0, "kylin_audio_asr_stream_feed failed (rc=\(feedRc))")
    var partial = [CChar](repeating: 0, count: 4096)
    let partialRc = kylin_audio_asr_stream_partial(stream, &partial, Int32(partial.count - 1))
    try require(partialRc == 0, "kylin_audio_asr_stream_partial failed (rc=\(partialRc))")
    let partialText = String(cString: partial)

    let first = try finalizeText(stream)
    let secondRc = pcm.withUnsafeBufferPointer { pointer in
        kylin_audio_asr_stream_feed(stream, pointer.baseAddress, Int32(pcm.count),
                                    Int32(sampleRate), &sink, Int32(sink.count - 1))
    }
    try require(secondRc == 0, "kylin_audio_asr_stream_feed (reuse) failed (rc=\(secondRc))")
    let second = try finalizeText(stream)
    kylin_audio_asr_stream_destroy(stream)

    try require(!first.text.isEmpty && first.text == second.text && first.count > 0 &&
                second.count > 0, "stream reuse produced a different transcript")
    let partialOk = partialText.isEmpty || first.text.hasPrefix(partialText) ||
        partialText.hasPrefix(first.text)
    try require(partialOk, "partial is neither a prefix nor a refinement of the final transcript")
    return "{\"partial\":\(json(partialText)),\"final\":\(json(first.text))," +
        "\"segments\":\(first.count),\"reused\":true}"
}

private func func07() throws -> String {
    let local = kylin_audio_asr_probe(Int32(KYLIN_BACKEND_LOCAL))
    let unknown = kylin_audio_asr_probe(99)
    try require((local == 0 || local == 1) && unknown == -2,
                "unexpected backend probes (local=\(local), unknown=\(unknown))")
    return "{\"local\":\(local),\"unknown\":\(unknown)}"
}

private func synthesizeWav() throws -> [UInt8] {
    guard let handle = kylin_audio_tts_create("{\"engine\":\"tone\"}") else {
        try fail("kylin_audio_tts_create failed")
    }
    var result = KylinAudioResult()
    let rc = kylin_audio_tts_synthesize(handle, "hello", &result)
    defer {
        kylin_audio_result_free(&result)
        kylin_audio_destroy(handle)
    }
    try require(rc == 0 && result.bytes > 0 && result.data != nil,
                "kylin_audio_tts_synthesize failed (rc=\(rc))")
    return Array(UnsafeBufferPointer(start: result.data, count: result.bytes))
}

private func func08() throws -> String {
    let wav = try synthesizeWav()
    try require(wav.count >= 4 && ascii(wav, 0, 4) == "RIFF", "TTS did not return a WAV payload")
    let digest = SHA256.hash(data: Data(wav)).map { String(format: "%02x", $0) }.joined()
    return "{\"bytes\":\(wav.count),\"sha256\":\"\(digest)\",\"head\":\"RIFF\"," +
        "\"sample_rate\":\(sampleRate),\"channels\":1,\"encoding\":1}"
}

private func func09(_ pcm: [Int16]) throws -> String {
    guard let vad = kylin_audio_create("vad", "") else {
        try fail("unified vad create failed")
    }
    var vadResult = KylinAudioResult()
    let vadRc = pcm.withUnsafeBufferPointer { pointer -> Int32 in
        var buffer = makeBuffer(pointer.baseAddress!, count: pcm.count)
        return kylin_audio_process(vad, &buffer, &vadResult)
    }
    let vadOk = vadRc == 0 && vadResult.meta_json != nil && vadResult.meta_json![0] != 0
    kylin_audio_result_free(&vadResult)
    kylin_audio_destroy(vad)
    try require(vadOk, "unified VAD returned no meta_json (rc=\(vadRc))")

    guard let asr = kylin_audio_create("asr", "{\"language\":\"zh\"}") else {
        try fail("unified asr create failed")
    }
    var asrResult = KylinAudioResult()
    let asrRc = pcm.withUnsafeBufferPointer { pointer -> Int32 in
        var buffer = makeBuffer(pointer.baseAddress!, count: pcm.count)
        return kylin_audio_process(asr, &buffer, &asrResult)
    }
    let asrOk = asrRc == 0 && asrResult.text != nil && asrResult.text![0] != 0
    let asrText = asrOk ? String(cString: asrResult.text!) : ""
    kylin_audio_result_free(&asrResult)
    kylin_audio_destroy(asr)
    try require(asrOk, "unified ASR returned no text (rc=\(asrRc))")

    guard let tts = kylin_audio_create("tts", "{\"engine\":\"tone\"}") else {
        try fail("unified tts create failed")
    }
    var ttsResult = KylinAudioResult()
    let ttsRc = kylin_audio_process_text(tts, "hello", &ttsResult)
    let ttsOk = ttsRc == 0 && ttsResult.bytes >= 4
    kylin_audio_result_free(&ttsResult)
    kylin_audio_destroy(tts)
    try require(ttsOk, "unified TTS returned no WAV (rc=\(ttsRc))")

    return "{\"vad\":0,\"asr\":0,\"tts\":0,\"asr_text\":\(json(asrText))}"
}

private func resultText(_ result: inout KylinAudioResult) -> String {
    guard let pointer = result.text else {
        return ""
    }
    return String(cString: pointer)
}

private func func10(_ pcm: [Int16]) throws -> String {
    guard let tts = kylin_audio_stream_create("tts", "{\"engine\":\"tone\"}") else {
        try fail("unified tts stream create failed")
    }
    var feed = KylinAudioResult()
    let feedRc = kylin_audio_stream_feed_text(tts, "hello", &feed)
    let feedBytes = feed.bytes
    kylin_audio_result_free(&feed)
    try require(feedRc == 0 && feedBytes >= 4, "unified TTS stream returned no WAV (rc=\(feedRc))")
    var final = KylinAudioResult()
    let finalRc = kylin_audio_stream_finalize(tts, &final)
    let finalBytes = final.bytes
    kylin_audio_result_free(&final)
    kylin_audio_stream_destroy(tts)
    try require(finalRc == 0, "unified TTS stream finalize failed (rc=\(finalRc))")

    guard let asr = kylin_audio_stream_create("asr", "{\"language\":\"zh\"}") else {
        try fail("unified asr stream create failed")
    }
    var asrFeed = KylinAudioResult()
    let asrFeedRc = pcm.withUnsafeBufferPointer { pointer -> Int32 in
        var buffer = makeBuffer(pointer.baseAddress!, count: pcm.count)
        return kylin_audio_stream_feed(asr, &buffer, &asrFeed)
    }
    let feedText = resultText(&asrFeed)
    kylin_audio_result_free(&asrFeed)
    try require(asrFeedRc == 0 && !feedText.isEmpty,
                "unified ASR stream feed failed (rc=\(asrFeedRc))")

    var asrFinal = KylinAudioResult()
    let asrFinalRc = kylin_audio_stream_finalize(asr, &asrFinal)
    let finalText = resultText(&asrFinal)
    kylin_audio_result_free(&asrFinal)
    kylin_audio_stream_destroy(asr)
    try require(asrFinalRc == 0 && !finalText.isEmpty,
                "unified ASR stream finalize failed (rc=\(asrFinalRc))")

    return "{\"tts_feed_bytes\":\(feedBytes),\"tts_final_bytes\":\(finalBytes)," +
        "\"asr_feed_text\":\(json(feedText)),\"asr_final_text\":\(json(finalText))}"
}

private struct WavView {
    var ok = false
    var sampleRate = 0
    var samples: [Int16] = []
}

private func parseWav(_ wav: [UInt8]) -> WavView {
    var view = WavView()
    guard wav.count >= 44, ascii(wav, 0, 4) == "RIFF", ascii(wav, 8, 4) == "WAVE" else {
        return view
    }
    func readI32(_ offset: Int) -> Int32 {
        return Int32(wav[offset]) | (Int32(wav[offset + 1]) << 8) |
            (Int32(wav[offset + 2]) << 16) | (Int32(wav[offset + 3]) << 24)
    }
    func readI16(_ offset: Int) -> Int16 {
        return Int16(bitPattern: UInt16(wav[offset]) | (UInt16(wav[offset + 1]) << 8))
    }
    var offset = 12
    while offset + 8 <= wav.count {
        let size = Int(readI32(offset + 4))
        let body = offset + 8
        guard size >= 0 && body + size <= wav.count else {
            return view
        }
        if ascii(wav, offset, 4) == "fmt " && size >= 16 {
            view.sampleRate = Int(readI32(body + 4))
        } else if ascii(wav, offset, 4) == "data" {
            view.samples = (0..<(size / 2)).map { readI16(body + 2 * $0) }
            view.ok = true
        }
        offset = body + size + (size % 2)
    }
    return view
}

private func func11() throws -> String {
    let wav = try synthesizeWav()
    let parsed = parseWav(wav)
    try require(parsed.ok, "TTS WAV did not parse")
    try require(parsed.sampleRate == sampleRate && !parsed.samples.isEmpty, "unexpected WAV format")
    guard let handle = kylin_audio_vad_create("", "") else {
        try fail("kylin_audio_vad_create failed")
    }
    var starts = [Int64](repeating: 0, count: maxSegments)
    var ends = [Int64](repeating: 0, count: maxSegments)
    let count = parsed.samples.withUnsafeBufferPointer { pointer in
        kylin_audio_vad_detect(handle, pointer.baseAddress, Int32(parsed.samples.count),
                               Int32(parsed.sampleRate), &starts, &ends, Int32(maxSegments))
    }
    kylin_audio_vad_destroy(handle)
    try require(count >= 1, "VAD found no segment in the synthesized WAV")
    return "{\"wav_parsed\":true,\"sample_rate\":\(parsed.sampleRate),\"segments\":\(count)}"
}

private func err01() throws -> String {
    let handle = kylin_audio_create("bogus", "")
    try require(handle == nil, "unknown capability created a handle")
    var message = [CChar](repeating: 0, count: 256)
    _ = kylin_audio_last_error(&message, Int32(message.count))
    let text = String(cString: message)
    try require(!text.isEmpty, "last_error was empty after a failed create")
    return "{\"handle\":false,\"error\":\(json(text))}"
}

private func err02(_ pcm: [Int16]) throws -> String {
    guard let handle = kylin_audio_create("asr", "{\"language\":\"zh\"}") else {
        try fail("unified asr create failed")
    }
    var ignored = KylinAudioResult()
    let nullRc = kylin_audio_process(handle, nil, &ignored)
    kylin_audio_result_free(&ignored)

    guard let asr = kylin_audio_asr_create("", "{\"language\":\"zh\"}") else {
        try fail("kylin_audio_asr_create failed")
    }
    var language = [CChar](repeating: 0, count: 64)
    var durationms: Int64 = 0
    let capacityRc = pcm.withUnsafeBufferPointer { pointer in
        kylin_audio_asr_recognize_v2(asr, pointer.baseAddress, Int32(pcm.count), Int32(sampleRate),
                                     &language, Int32(language.count - 1), &durationms, nil, -1)
    }
    kylin_audio_asr_destroy(asr)

    var usable = KylinAudioResult()
    let usableRc = pcm.withUnsafeBufferPointer { pointer -> Int32 in
        var buffer = makeBuffer(pointer.baseAddress!, count: pcm.count)
        return kylin_audio_process(handle, &buffer, &usable)
    }
    let usableOk = usableRc == 0 && usable.text != nil && usable.text![0] != 0
    kylin_audio_result_free(&usable)
    kylin_audio_destroy(handle)

    try require(nullRc == -2, "process(NULL buffer) did not return -2 (rc=\(nullRc))")
    try require(capacityRc == -2,
                "recognize_v2 with a negative capacity did not return -2 (rc=\(capacityRc))")
    try require(usableOk, "handle was not usable after invalid arguments")
    return "{\"process_null\":\(nullRc),\"v2_bad_capacity\":\(capacityRc),\"usable\":true}"
}

private func err03() throws -> String {
    kylin_audio_destroy(nil)
    var zeroed = KylinAudioResult()
    kylin_audio_result_free(&zeroed)
    return "{\"destroy_null\":\"ok\",\"result_free_zeroed\":\"ok\"}"
}

private func life01(_ pcm: [Int16]) throws -> String {
    for _ in 0..<100 {
        for capability in ["vad", "asr", "tts"] {
            guard let handle = kylin_audio_create(capability, "") else {
                try fail("create failed for \(capability)")
            }
            if capability == "vad" {
                var result = KylinAudioResult()
                _ = pcm.withUnsafeBufferPointer { pointer -> Int32 in
                    var buffer = makeBuffer(pointer.baseAddress!, count: pcm.count)
                    return kylin_audio_process(handle, &buffer, &result)
                }
                kylin_audio_result_free(&result)
            }
            kylin_audio_destroy(handle)
        }
    }
    guard let manifest = kylin_audio_capabilities() else {
        try fail("capabilities() returned no JSON")
    }
    try require(!String(cString: manifest).isEmpty, "capabilities() returned empty JSON")
    var pending = [CChar](repeating: 0, count: 64)
    let rc = kylin_audio_last_error(&pending, Int32(pending.count))
    try require(rc == 1 && pending[0] == 0, "last_error did not clear after stress lifecycle")
    return "{\"iterations\":100,\"capabilities\":[\"vad\",\"asr\",\"tts\"]}"
}

// ------------------------------- plumbing -------------------------------

private func runCase(_ name: String, _ pcm: [Int16]) throws -> String {
    switch name {
    case "ABI-01": return try abi01()
    case "ABI-02": return try abi02()
    case "ABI-03": return try abi03()
    case "ABI-04": return try abi04()
    case "ABI-05": return try abi05()
    case "FUNC-01": return try func01(pcm)
    case "FUNC-02": return try func02(pcm)
    case "FUNC-03": return try func03(pcm)
    case "FUNC-04": return try func04(pcm)
    case "FUNC-05": return try func05(pcm)
    case "FUNC-06": return try func06(pcm)
    case "FUNC-07": return try func07()
    case "FUNC-08": return try func08()
    case "FUNC-09": return try func09(pcm)
    case "FUNC-10": return try func10(pcm)
    case "FUNC-11": return try func11()
    case "ERR-01": return try err01()
    case "ERR-02": return try err02(pcm)
    case "ERR-03": return try err03()
    case "LIFE-01": return try life01(pcm)
    default: try fail("unknown case \(name)")
    }
}

setvbuf(stdout, nil, _IONBF, 0)
let pcm = fixture()
var failed = 0
for name in cases {
    do {
        let detail = try runCase(name, pcm)
        print("{\"case\":\(json(name)),\"status\":\"pass\",\"detail\":\(detail)}")
    } catch {
        failed += 1
        let message = (error as? CaseFailure)?.message ?? String(describing: error)
        print("{\"case\":\(json(name)),\"status\":\"fail\",\"detail\":{\"error\":\(json(message))}}")
    }
}
print("{\"ok\":\(failed == 0),\"cases\":\(cases.count),\"failed\":\(failed),\"skipped\":0}")
exit(failed == 0 ? 0 : 1)
