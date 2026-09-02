//! KylinASR core — offline speech recognition (VAD + ASR).
//!
//! This crate is the single compute layer of the KylinASR SDK. It is fully
//! standalone (no wrapper/framework dependency) and is exposed both as a Rust
//! library and as a stable C ABI (`kylin_vad_*` / `kylin_asr_*`) via `ffi`.

pub mod asr;
pub mod audio;
pub mod ffi;
pub mod vad;

pub use asr::{
    backend_status, AsrConfig, AsrEngine, AsrModel, BackendKind, BackendStatus, DemoAsrModel,
    StreamConfig, StreamResult, StreamSegment, Utterance, WhisperCppModel, WhisperStream,
};
pub use audio::AudioFrame;
pub use vad::{Segment, Vad, VadConfig, VadEvent, VadStream};

/// SDK version (mirrors git tag `vX.Y.Z`).
pub const VERSION: &str = env!("CARGO_PKG_VERSION");
