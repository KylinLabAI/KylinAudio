//! Capability registry — the single source of truth for the capabilities the
//! core advertises and the backends each capability can select.
//!
//! The C ABI (`kylin_audio_capabilities`) and the unified handle factory both
//! read from this table instead of duplicating a capability list in strings.

use std::sync::OnceLock;

/// Capability identifiers advertised by the core, in display order.
///
/// Only capabilities compiled into this build appear here (capability-roadmap
/// §3 Feature flag): a `--feature vad,tts` build must not advertise `asr`.
pub const CAPABILITIES: &[&str] = &[
    #[cfg(feature = "vad")]
    "vad",
    #[cfg(feature = "asr")]
    "asr",
    #[cfg(feature = "tts")]
    "tts",
    #[cfg(feature = "resample")]
    "resample",
    #[cfg(feature = "convert")]
    "convert",
    #[cfg(feature = "probe")]
    "probe",
    #[cfg(feature = "level")]
    "level",
    #[cfg(feature = "trim")]
    "trim",
    #[cfg(feature = "denoise")]
    "denoise",
    #[cfg(feature = "agc")]
    "agc",
];

/// A backend a capability can select through `config_json`.
#[derive(Clone, Copy, Debug, PartialEq, Eq)]
pub struct BackendSpec {
    /// Backend identifier (`energy`, `whisper_cpp`, `system`, `model`, `tone`,
    /// `builtin`, `cloud`).
    pub id: &'static str,
    /// Whether the backend runs without a network connection.
    pub offline: bool,
}

/// One capability and its backends.
#[derive(Clone, Copy, Debug, PartialEq, Eq)]
pub struct CapabilitySpec {
    pub id: &'static str,
    pub backends: &'static [BackendSpec],
}

#[cfg(feature = "vad")]
const VAD_BACKENDS: &[BackendSpec] = &[BackendSpec {
    id: "energy",
    offline: true,
}];
#[cfg(feature = "asr")]
const ASR_BACKENDS: &[BackendSpec] = &[
    BackendSpec {
        id: "local",
        offline: true,
    },
    BackendSpec {
        id: "system",
        offline: true,
    },
    BackendSpec {
        id: "demo",
        offline: true,
    },
    BackendSpec {
        id: "cloud",
        offline: false,
    },
];
#[cfg(feature = "tts")]
const TTS_BACKENDS: &[BackendSpec] = &[
    BackendSpec {
        id: "system",
        offline: true,
    },
    BackendSpec {
        id: "model",
        offline: true,
    },
    BackendSpec {
        id: "tone",
        offline: true,
    },
];

#[cfg(feature = "resample")]
const RESAMPLE_BACKENDS: &[BackendSpec] = &[BackendSpec {
    id: "builtin",
    offline: true,
}];
#[cfg(feature = "convert")]
const CONVERT_BACKENDS: &[BackendSpec] = &[BackendSpec {
    id: "builtin",
    offline: true,
}];
#[cfg(feature = "probe")]
const PROBE_BACKENDS: &[BackendSpec] = &[BackendSpec {
    id: "builtin",
    offline: true,
}];
#[cfg(feature = "level")]
const LEVEL_BACKENDS: &[BackendSpec] = &[BackendSpec {
    id: "builtin",
    offline: true,
}];
#[cfg(feature = "trim")]
const TRIM_BACKENDS: &[BackendSpec] = &[BackendSpec {
    id: "builtin",
    offline: true,
}];
#[cfg(feature = "denoise")]
const DENOISE_BACKENDS: &[BackendSpec] = &[BackendSpec {
    id: "builtin",
    offline: true,
}];
#[cfg(feature = "agc")]
const AGC_BACKENDS: &[BackendSpec] = &[BackendSpec {
    id: "builtin",
    offline: true,
}];

/// Every advertised capability with its backend list.
pub const CAPABILITY_SPECS: &[CapabilitySpec] = &[
    #[cfg(feature = "vad")]
    CapabilitySpec {
        id: "vad",
        backends: VAD_BACKENDS,
    },
    #[cfg(feature = "asr")]
    CapabilitySpec {
        id: "asr",
        backends: ASR_BACKENDS,
    },
    #[cfg(feature = "tts")]
    CapabilitySpec {
        id: "tts",
        backends: TTS_BACKENDS,
    },
    #[cfg(feature = "resample")]
    CapabilitySpec {
        id: "resample",
        backends: RESAMPLE_BACKENDS,
    },
    #[cfg(feature = "convert")]
    CapabilitySpec {
        id: "convert",
        backends: CONVERT_BACKENDS,
    },
    #[cfg(feature = "probe")]
    CapabilitySpec {
        id: "probe",
        backends: PROBE_BACKENDS,
    },
    #[cfg(feature = "level")]
    CapabilitySpec {
        id: "level",
        backends: LEVEL_BACKENDS,
    },
    #[cfg(feature = "trim")]
    CapabilitySpec {
        id: "trim",
        backends: TRIM_BACKENDS,
    },
    #[cfg(feature = "denoise")]
    CapabilitySpec {
        id: "denoise",
        backends: DENOISE_BACKENDS,
    },
    #[cfg(feature = "agc")]
    CapabilitySpec {
        id: "agc",
        backends: AGC_BACKENDS,
    },
];

/// Whether `capability` is advertised by the core.
pub fn is_known(capability: &str) -> bool {
    CAPABILITIES.contains(&capability)
}

/// Look up a capability spec by identifier.
pub fn spec(capability: &str) -> Option<&'static CapabilitySpec> {
    CAPABILITY_SPECS.iter().find(|s| s.id == capability)
}

/// Whether a backend identifier belongs to `capability`.
pub fn has_backend(capability: &str, backend: &str) -> bool {
    spec(capability)
        .map(|s| s.backends.iter().any(|b| b.id == backend))
        .unwrap_or(false)
}

/// Capabilities JSON advertised by `kylin_audio_capabilities()`.
///
/// Shape: `{"capabilities":[…],"available":[…],"engines":{…},"encodings":[…],"version":"…"}`.
pub fn capabilities_json() -> String {
    let caps = json_array(CAPABILITIES);
    let engines = CAPABILITY_SPECS
        .iter()
        .map(|spec| {
            let ids: Vec<&str> = spec.backends.iter().map(|b| b.id).collect();
            format!("\"{}\":{}", spec.id, json_array(&ids))
        })
        .collect::<Vec<_>>()
        .join(",");
    format!(
        "{{\"capabilities\":{},\"available\":{},\"engines\":{{{}}},\"encodings\":[\"pcm_s16le\",\"wav\",\"utf8\"],\"version\":\"{}\"}}",
        caps,
        caps,
        engines,
        env!("CARGO_PKG_VERSION")
    )
}

/// Cached capabilities JSON (built once per process).
pub fn capabilities_json_cached() -> &'static str {
    static JSON: OnceLock<String> = OnceLock::new();
    JSON.get_or_init(capabilities_json)
}

fn json_array(items: &[&str]) -> String {
    let quoted: Vec<String> = items.iter().map(|i| format!("\"{i}\"")).collect();
    format!("[{}]", quoted.join(","))
}

#[cfg(test)]
mod tests {
    use super::*;

    /// Capabilities this build compiles, in registry order.
    fn compiled_capabilities() -> Vec<&'static str> {
        let mut caps = Vec::new();
        #[cfg(feature = "vad")]
        caps.push("vad");
        #[cfg(feature = "asr")]
        caps.push("asr");
        #[cfg(feature = "tts")]
        caps.push("tts");
        #[cfg(feature = "resample")]
        caps.push("resample");
        #[cfg(feature = "convert")]
        caps.push("convert");
        #[cfg(feature = "probe")]
        caps.push("probe");
        #[cfg(feature = "level")]
        caps.push("level");
        #[cfg(feature = "trim")]
        caps.push("trim");
        #[cfg(feature = "denoise")]
        caps.push("denoise");
        #[cfg(feature = "agc")]
        caps.push("agc");
        caps
    }

    #[test]
    fn registry_lists_exactly_the_compiled_capabilities() {
        assert_eq!(CAPABILITIES, compiled_capabilities().as_slice());
        for cap in CAPABILITIES {
            assert!(is_known(cap));
            assert!(spec(cap).is_some());
        }
        assert!(!is_known("emotion"));
    }

    #[cfg(any(
        feature = "resample",
        feature = "convert",
        feature = "probe",
        feature = "level",
        feature = "trim",
        feature = "denoise",
        feature = "agc"
    ))]
    #[test]
    fn dsp_capabilities_use_the_offline_builtin_backend() {
        for capability in [
            "resample", "convert", "probe", "level", "trim", "denoise", "agc",
        ] {
            if is_known(capability) {
                assert!(has_backend(capability, "builtin"));
                assert!(!has_backend(capability, "cloud"));
            }
        }
    }

    #[cfg(feature = "tts")]
    #[test]
    fn tts_backends_include_the_offline_engines() {
        for backend in ["system", "model", "tone"] {
            assert!(has_backend("tts", backend), "missing tts backend {backend}");
        }
        assert!(!has_backend("tts", "cloud"));
    }

    #[test]
    fn capabilities_json_advertises_every_capability_and_engine() {
        let json = capabilities_json();
        let quoted: Vec<String> = compiled_capabilities()
            .iter()
            .map(|cap| format!("\"{cap}\""))
            .collect();
        assert!(json.contains(&format!("\"capabilities\":[{}]", quoted.join(","))));
        for spec in CAPABILITY_SPECS {
            assert!(
                json.contains(&format!("\"{}\":[", spec.id)),
                "missing engines for {}",
                spec.id
            );
        }
        assert!(json.contains("\"version\":\""));
    }
}
