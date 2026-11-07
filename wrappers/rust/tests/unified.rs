//! Unified capability API smoke tests (`capabilities` / `probe` / `Tts`).
//!
//! Run against a staged binary:
//! `KYLINAUDIO_LIB=<repo>/build/darwin-x64/release/bin/libkylin_audio.dylib cargo test`

use kylin_audio::{capabilities, probe, Audio, AudioStream, Tts, ENCODING_WAV};

#[test]
fn capabilities_advertise_tts_and_engines() {
    let json = capabilities().expect("capabilities JSON");
    assert!(json.contains("\"tts\""), "tts missing: {json}");
    assert!(json.contains("\"engines\""), "engines missing: {json}");
}

#[test]
fn probe_reports_unified_capabilities() {
    assert_eq!(probe("tts").expect("probe tts"), 0);
    assert_eq!(probe("nope").expect("probe unknown"), -2);
}

#[test]
fn tts_synthesizes_wav_at_the_requested_rate() {
    let tts = Tts::new(Some(r#"{"engine":"model","sample_rate":16000}"#)).expect("tts handle");
    let out = tts
        .synthesize("Hello from the unified Rust wrapper.")
        .expect("synthesize");
    assert!(out.is_wav(), "not WAV: {} bytes", out.data.len());
    assert_eq!(out.encoding, ENCODING_WAV);
    assert_eq!(out.sample_rate, 16000);
    assert_eq!(out.channels, 1);
}

#[test]
fn unified_handle_and_stream_share_the_tts_contract() {
    let audio = Audio::new("tts", Some(r#"{"engine":"model"}"#)).expect("unified handle");
    assert!(audio.process_text("Hi.").expect("process_text").is_wav());

    let stream = AudioStream::new("tts", Some(r#"{"engine":"model"}"#)).expect("stream");
    // Streaming TTS is synchronous: feed returns the chunk, finalize flushes.
    assert!(stream.feed_text("Streaming.").expect("feed_text").is_wav());
    stream.finalize().expect("finalize");
}
