//! Provider strategy layer (KylinAudio `AsrConfig.preferred/fallback` contract).
//!
//! Defines the three backend kinds (system / local / cloud), their availability
//! probe semantics (`availability()`), and the `AsrBackend` trait each backend
//! will implement. Only `Local` (whisper.cpp / Demo) is implemented in this
//! phase; `System` and `Cloud` are reserved placeholders that report
//! `Unavailable` until P3 (cloud) / P6 (system) land.

/// Backend kinds (KylinAudio `AsrConfig.preferred` chain, C ABI `int`).
#[repr(i32)]
#[derive(Clone, Copy, PartialEq, Eq, Debug)]
pub enum BackendKind {
    /// OS built-in recognizer (Apple SpeechKit / Android SpeechRecognizer /
    /// HarmonyOS CoreSpeechKit / Windows WinRT). Reserved (P6).
    System = 0,
    /// On-device model (whisper.cpp / Demo). The only implemented backend.
    Local = 1,
    /// HTTP cloud ASR. Opt-in only — OFF by default (privacy-first). (P3/G4)
    Cloud = 2,
}

impl BackendKind {
    pub fn from_i32(v: i32) -> Option<Self> {
        match v {
            0 => Some(BackendKind::System),
            1 => Some(BackendKind::Local),
            2 => Some(BackendKind::Cloud),
            _ => None,
        }
    }
}

/// Availability of a backend (KylinAudio `availability()`), C ABI `int`.
#[repr(i32)]
#[derive(Clone, Copy, PartialEq, Eq, Debug)]
pub enum BackendStatus {
    Available = 0,
    Unavailable = 1,
}

/// Single source of truth for current availability. Kept next to the trait so
/// `AsrEngine::probe` and every `AsrBackend` impl report the same answer.
pub fn backend_status(kind: BackendKind) -> BackendStatus {
    match kind {
        BackendKind::Local => BackendStatus::Available,
        BackendKind::System | BackendKind::Cloud => BackendStatus::Unavailable,
    }
}

/// A pluggable ASR provider. Implementations are dispatched by the
/// `preferred` fallback chain in `AsrConfig`; unavailable providers are skipped
/// in order until an available one is found (or recognition yields nothing).
pub trait AsrBackend {
    fn kind(&self) -> BackendKind;
    fn probe(&self) -> BackendStatus {
        backend_status(self.kind())
    }
}

/// On-device backend backed by an `AsrModel` (whisper.cpp / Demo).
pub struct LocalBackend {
    model: Box<dyn crate::asr::AsrModel>,
}

impl LocalBackend {
    pub fn new(model: Box<dyn crate::asr::AsrModel>) -> Self {
        LocalBackend { model }
    }
    pub fn model(&self) -> &dyn crate::asr::AsrModel {
        &*self.model
    }
}

impl AsrBackend for LocalBackend {
    fn kind(&self) -> BackendKind {
        BackendKind::Local
    }
}

/// Reserved system backend (P6/GC-P1): platform SpeechKit/SpeechRecognizer
/// glue. The real recognizers are platform-native code in `core/native/`
/// (outside this Rust core), so the core-side probe reports `Unavailable` by
/// design — callers ask the platform layer (e.g. the Dart `asr/system`
/// channel) for true system availability.
#[derive(Clone, Copy, Debug, Default)]
pub struct SystemBackend;

impl AsrBackend for SystemBackend {
    fn kind(&self) -> BackendKind {
        BackendKind::System
    }
}

/// Reserved cloud backend (P3/G4): HTTP provider, opt-in.
#[derive(Clone, Copy, Debug, Default)]
pub struct CloudBackend;

impl AsrBackend for CloudBackend {
    fn kind(&self) -> BackendKind {
        BackendKind::Cloud
    }
}
