//! Minimal, dependency-free JSON field extraction used by the C ABI config
//! strings. Only flat `"key": <string|number|array>` lookups are supported;
//! the SDK does not accept arbitrary user JSON as a protocol, just small
//! option objects.

/// Extract a string field (`"key": "value"`).
pub fn str_field(cfg: &str, key: &str) -> Option<String> {
    let needle = format!("\"{}\"", key);
    let pos = cfg.find(&needle)?;
    let rest = &cfg[pos + needle.len()..];
    let colon = rest.find(':')?;
    let trimmed = rest[colon + 1..].trim_start();
    if !trimmed.starts_with('"') {
        return None;
    }
    let inner = &trimmed[1..];
    let end = inner.find('"')?;
    let raw = &inner[..end];
    if raw.is_empty() {
        None
    } else {
        Some(raw.to_string())
    }
}

/// Extract an unsigned integer field (`"key": 123`).
pub fn u32_field(cfg: &str, key: &str) -> Option<u32> {
    let needle = format!("\"{}\"", key);
    let pos = cfg.find(&needle)?;
    let rest = &cfg[pos + needle.len()..];
    let colon = rest.find(':')?;
    let val = rest[colon + 1..].trim_start();
    let end = val
        .find(|ch: char| !ch.is_ascii_digit())
        .unwrap_or(val.len());
    val[..end].parse::<u32>().ok()
}

/// Extract a float field (`"key": 0.5`).
pub fn f32_field(cfg: &str, key: &str) -> Option<f32> {
    let needle = format!("\"{}\"", key);
    let pos = cfg.find(&needle)?;
    let rest = &cfg[pos + needle.len()..];
    let colon = rest.find(':')?;
    let val = rest[colon + 1..].trim_start();
    let end = val
        .find(|ch: char| !ch.is_ascii_digit() && ch != '.' && ch != '-')
        .unwrap_or(val.len());
    val[..end].parse::<f32>().ok()
}

/// List the top-level object keys of a config string, in source order.
///
/// Used to reject unknown fields (capability contract §4). Nested object keys
/// are ignored; malformed input simply yields the keys seen so far, and the
/// per-field extractors report the real error.
pub fn object_keys(cfg: &str) -> Vec<String> {
    let bytes = cfg.as_bytes();
    let mut keys = Vec::new();
    let mut depth = 0i32;
    let mut i = 0usize;
    while i < bytes.len() {
        match bytes[i] {
            b'"' => {
                let start = i + 1;
                let mut end = start;
                let mut escaped = false;
                while end < bytes.len() {
                    if escaped {
                        escaped = false;
                    } else if bytes[end] == b'\\' {
                        escaped = true;
                    } else if bytes[end] == b'"' {
                        break;
                    }
                    end += 1;
                }
                if end >= bytes.len() {
                    break;
                }
                if depth == 1 {
                    let mut next = end + 1;
                    while next < bytes.len() && bytes[next].is_ascii_whitespace() {
                        next += 1;
                    }
                    if next < bytes.len() && bytes[next] == b':' {
                        keys.push(cfg[start..end].to_string());
                    }
                }
                i = end + 1;
            }
            b'{' | b'[' => {
                depth += 1;
                i += 1;
            }
            b'}' | b']' => {
                depth -= 1;
                i += 1;
            }
            _ => i += 1,
        }
    }
    keys
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn extracts_flat_fields() {
        let cfg = r#"{"language":"zh","n_threads":4,"min_confidence":0.5,"model_path":"/x.bin"}"#;
        assert_eq!(str_field(cfg, "language").as_deref(), Some("zh"));
        assert_eq!(u32_field(cfg, "n_threads"), Some(4));
        assert_eq!(f32_field(cfg, "min_confidence"), Some(0.5));
        assert_eq!(str_field(cfg, "model_path").as_deref(), Some("/x.bin"));
        assert_eq!(str_field(cfg, "missing"), None);
    }

    #[test]
    fn lists_only_top_level_keys() {
        assert_eq!(
            object_keys(r#"{"a":1,"b":{"c":2},"d":"x:y"}"#),
            vec!["a".to_string(), "b".to_string(), "d".to_string()]
        );
        assert!(object_keys("{}").is_empty());
        assert!(object_keys("not json").is_empty());
        assert_eq!(
            object_keys(r#"{"key\":with\"quote":1}"#),
            vec![r#"key\":with\"quote"#.to_string()]
        );
    }
}
