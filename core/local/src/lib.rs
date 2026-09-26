//! KylinASR core — offline speech recognition (VAD + ASR).
//!
//! This crate is the single compute layer of the KylinASR SDK. It is fully
//! standalone (no wrapper/framework dependency) and is exposed both as a Rust
//! library and as a stable C ABI (`kylin_vad_*` / `kylin_asr_*`) via `ffi`.

// The C ABI is a deliberately non-Rust-safe surface: every `kylin_*` entry point takes
// raw pointers from the caller and validates them before use. `not_unsafe_ptr_arg_deref`
// is DENY-by-default (clippy `correctness`), so it would reject the whole exported ABI
// and make the `test --lang rust` static check un-passable. Accepted once here, with this
// rationale, instead of scattered per-function allows. `missing_safety_doc` and the
// remaining style/complexity lints stay at their normal level and are printed by
// `cargo clippy` (see scripts/README.md, "Rust static checks").
#![allow(clippy::not_unsafe_ptr_arg_deref)]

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
