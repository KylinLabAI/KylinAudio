// Cross-language conformance adapter for the Swift wrapper.
//
// Contract (test/conformance/README.md):
//   adapter <wav_path> <model_path> <pcm_path> <sample_rate>
// prints one AsrResult JSON line and exits 0. The harness owns WAV decoding and
// shape validation; this file only drives KylinAudio.createAsr(...).recognizeV2.
import Foundation
import KylinAudio

func escape(_ input: String) -> String {
    var out = ""
    out.reserveCapacity(input.count)
    for scalar in input.unicodeScalars {
        switch scalar {
        case "\"": out += "\\\""
        case "\\": out += "\\\\"
        case "\n": out += "\\n"
        case "\r": out += "\\r"
        case "\t": out += "\\t"
        default:
            if scalar.value < 0x20 {
                out += String(format: "\\u%04x", scalar.value)
            } else {
                out.unicodeScalars.append(scalar)
            }
        }
    }
    return out
}

let args = CommandLine.arguments
guard args.count >= 5 else {
    FileHandle.standardError.write(
        "usage: adapter <wav_path> <model_path> <pcm_path> <sample_rate>\n".data(using: .utf8)!)
    exit(2)
}

let modelPath = args[2]
let sampleRate = Int32(args[4]) ?? 16000
let raw = try Data(contentsOf: URL(fileURLWithPath: args[3]))
var pcm = [Int16](repeating: 0, count: raw.count / 2)
raw.withUnsafeBytes { bytes in
    for index in pcm.indices {
        pcm[index] = Int16(littleEndian: bytes.load(fromByteOffset: index * 2, as: Int16.self))
    }
}

do {
    let asr = try KylinAudio.shared.createAsr(
        modelPath: modelPath.isEmpty ? nil : modelPath, config: nil)
    let result = try asr.recognizeV2(pcm: pcm, sampleRate: sampleRate)
    let segments = result.segments.map { segment in
        "{\"text\":\"\(escape(segment.text))\",\"start_ms\":\(segment.startMs)," +
            "\"end_ms\":\(segment.endMs),\"confidence\":\(segment.confidence)}"
    }.joined(separator: ",")
    print("{\"fullText\":\"\(escape(result.segments.map { $0.text }.joined(separator: " ")))\"," +
        "\"language\":\"\(escape(result.language))\",\"durationMs\":\(result.durationMs)," +
        "\"segments\":[\(segments)]}")
} catch {
    FileHandle.standardError.write("adapter: \(error)\n".data(using: .utf8)!)
    exit(1)
}
