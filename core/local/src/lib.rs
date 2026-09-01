//! KylinASR core — offline speech recognition (VAD + ASR).
//!
//! This crate is the single compute layer of the KylinASR SDK. It is fully
//! standalone (no wrapper/framework dependency) and is exposed both as a Rust
//! library and as a stable C ABI (`kylin_vad_*` / `kylin_asr_*`) via `ffi`.

pub mod audio;
pub mod vad;
pub mod asr;
pub mod ffi;

pub use audio::AudioFrame;
pub use vad::{Vad, VadConfig, Segment};
pub use asr::{AsrEngine, AsrConfig, AsrModel, DemoAsrModel, Utterance};

/// SDK version (mirrors git tag `vX.Y.Z`).
pub const VERSION: &str = env!("CARGO_PKG_VERSION");
