//! Cross-language conformance adapter for the Rust wrapper.
//!
//! Contract (test/conformance/README.md):
//!   adapter <wav_path> <model_path> <pcm_path> <sample_rate>
//! prints one AsrResult JSON line and exits 0. The harness owns WAV decoding and
//! shape validation; this file only drives `kylin_audio::Asr::recognize_v2`.

use std::io::Read;

fn escape(input: &str) -> String {
    let mut out = String::with_capacity(input.len());
    for ch in input.chars() {
        match ch {
            '"' => out.push_str("\\\""),
            '\\' => out.push_str("\\\\"),
            '\n' => out.push_str("\\n"),
            '\r' => out.push_str("\\r"),
            '\t' => out.push_str("\\t"),
            c if (c as u32) < 0x20 => out.push_str(&format!("\\u{:04x}", c as u32)),
            c => out.push(c),
        }
    }
    out
}

fn fail(message: String) -> ! {
    eprintln!("{}", message);
    std::process::exit(1);
}

fn main() {
    let args: Vec<String> = std::env::args().collect();
    if args.len() < 5 {
        fail("usage: adapter <wav_path> <model_path> <pcm_path> <sample_rate>".to_string());
    }
    let model = if args[2].is_empty() { None } else { Some(args[2].as_str()) };
    let sample_rate: i32 = args[4].parse().unwrap_or(16_000);

    let mut raw = Vec::new();
    std::fs::File::open(&args[3])
        .and_then(|mut file| file.read_to_end(&mut raw))
        .unwrap_or_else(|e| fail(format!("read {}: {}", args[3], e)));
    let pcm: Vec<i16> = raw
        .chunks_exact(2)
        .map(|c| i16::from_le_bytes([c[0], c[1]]))
        .collect();

    let asr = kylin_audio::Asr::new(model, None)
        .unwrap_or_else(|e| fail(format!("kylin_audio::Asr::new: {}", e)));
    let result = asr
        .recognize_v2(&pcm, sample_rate, 256)
        .unwrap_or_else(|e| fail(format!("recognize_v2: {}", e)));

    let segments = result
        .segments
        .iter()
        .map(|seg| {
            format!(
                "{{\"text\":\"{}\",\"start_ms\":{},\"end_ms\":{},\"confidence\":{}}}",
                escape(&seg.text),
                seg.start_ms,
                seg.end_ms,
                seg.confidence
            )
        })
        .collect::<Vec<_>>()
        .join(",");
    println!(
        "{{\"fullText\":\"{}\",\"language\":\"{}\",\"durationMs\":{},\"segments\":[{}]}}",
        escape(&result.full_text),
        escape(&result.language),
        result.duration_ms,
        segments
    );
}
