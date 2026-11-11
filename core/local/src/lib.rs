//! KylinAudio core — offline audio processing (VAD + ASR + TTS + DSP utilities).
//!
//! This crate is the single compute layer of the KylinAudio SDK. It is fully
//! standalone (no wrapper/framework dependency) and is exposed both as a Rust
//! library and as a stable C ABI via `ffi`: the unified capability API
//! (`kylin_audio_create` / `kylin_audio_process`) plus the typed convenience
//! surfaces (`kylin_audio_asr_*`, `kylin_audio_vad_*`, `kylin_audio_tts_*`).

// The C ABI is a deliberately non-Rust-safe surface: every `kylin_*` entry point takes
// raw pointers from the caller and validates them before use. `not_unsafe_ptr_arg_deref`
// is DENY-by-default (clippy `correctness`), so it would reject the whole exported ABI
// and make the `test --lang rust` static check un-passable. Accepted once here, with this
// rationale, instead of scattered per-function allows. `missing_safety_doc` and the
// remaining style/complexity lints stay at their normal level and are printed by
// `cargo clippy` (see scripts/README.md, "Rust static checks").
#![allow(clippy::not_unsafe_ptr_arg_deref)]

// A build with no capability cannot expose a usable ABI surface (the unified
// handle would be uninhabited); fail with a clear message instead of the raw
// non-exhaustive-match errors the empty enums produce.
#[cfg(not(any(
    feature = "vad",
    feature = "asr",
    feature = "tts",
    feature = "resample",
    feature = "convert",
    feature = "probe",
    feature = "level",
    feature = "trim",
    feature = "denoise",
    feature = "agc"
)))]
compile_error!(
    "enable at least one capability feature: vad, asr, tts, resample, convert, probe, level, trim, denoise, agc"
);

// Capability modules are compiled only when their cargo feature is on (see
// `scripts/build.py build --feature` and `Cargo.toml`); `audio`/`json`/`ffi`
// always compile because the unified ABI surface must stay present.
#[cfg(feature = "asr")]
pub mod asr;
pub mod audio;
pub mod ffi;
pub mod json;
#[cfg(any(
    feature = "resample",
    feature = "convert",
    feature = "probe",
    feature = "level",
    feature = "trim",
    feature = "denoise",
    feature = "agc"
))]
pub mod process;
#[cfg(feature = "tts")]
pub mod tts;
#[cfg(feature = "vad")]
pub mod vad;

#[cfg(feature = "asr")]
pub use asr::{
    backend_status, AsrConfig, AsrEngine, AsrModel, BackendKind, BackendStatus, DemoAsrModel,
    StreamConfig, StreamResult, StreamSegment, Utterance, WhisperCppModel, WhisperStream,
};
pub use audio::{encode_wav, parse_wav, AudioBuffer, AudioEncoding, AudioError, AudioFrame};
#[cfg(feature = "agc")]
pub use process::agc::{Agc, AgcConfig};
#[cfg(feature = "convert")]
pub use process::convert::{Convert, ConvertConfig};
#[cfg(feature = "denoise")]
pub use process::denoise::{Denoise, DenoiseConfig};
#[cfg(feature = "level")]
pub use process::level::{Level, LevelConfig};
#[cfg(feature = "probe")]
pub use process::probe::{Probe, ProbeConfig};
#[cfg(feature = "resample")]
pub use process::resample::{Resample, ResampleConfig};
#[cfg(feature = "trim")]
pub use process::trim::{Trim, TrimConfig};
#[cfg(feature = "tts")]
pub use tts::{Tts, TtsConfig, TtsEngineKind, TtsStream};
#[cfg(feature = "vad")]
pub use vad::{Segment, Vad, VadConfig, VadEvent, VadStream};

/// SDK version (mirrors git tag `vX.Y.Z`).
pub const VERSION: &str = env!("CARGO_PKG_VERSION");
