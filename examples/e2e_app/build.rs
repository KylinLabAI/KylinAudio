//! Locate `libkylin_audio` for the end-to-end demo and link it through the C ABI.
//!
//! Resolution order (first hit wins), matching the wrapper loader chain:
//!   1. `KYLINAUDIO_LIB` (the library file) / `KYLINAUDIO_LIB_DIR` (its folder)
//!   2. `vendor/kylinaudio/` (the artifact-cli pull: `lib/<slug>/` or `lib/`)
//!   3. the `kylinartifacts.json` declaration (`"link"`, default `vendor/kylinaudio`)
//!   4. this repo's `build/<platform>/release/{lib,stage/lib,bin}` (contributor build)
//!
//! When nothing is found the build still succeeds, but the C-ABI modules are
//! compiled out (`cfg(has_kylinaudio_lib)`) so `cargo check` / `cargo test` work
//! on a clean checkout. Build the core first
//! (`python3 scripts/build.py build --lang rust ...`) or point
//! `KYLINAUDIO_LIB` at a published library to enable the demo and its tests.

use std::env;
use std::path::{Path, PathBuf};

fn main() {
    println!("cargo:rerun-if-env-changed=KYLINAUDIO_LIB");
    println!("cargo:rerun-if-env-changed=KYLINAUDIO_LIB_DIR");
    println!("cargo:rustc-check-cfg=cfg(has_kylinaudio_lib)");

    let manifest = PathBuf::from(env::var("CARGO_MANIFEST_DIR").expect("CARGO_MANIFEST_DIR"));
    let repo = manifest.join("..").join("..");

    // Re-resolve when the library or its declaration changes, not just when the
    // environment changes, so a fresh core build is picked up by the next build.
    println!("cargo:rerun-if-changed={}", repo.join("kylinartifacts.json").display());
    println!("cargo:rerun-if-changed={}", repo.join("vendor").display());
    println!("cargo:rerun-if-changed={}", repo.join("build").join(platform_slug()).display());
    if let Ok(file) = env::var("KYLINAUDIO_LIB") {
        println!("cargo:rerun-if-changed={file}");
    }

    match resolve(&repo) {
        Some(lib) => {
            let dir = lib.parent().expect("library has a parent directory");
            println!("cargo:rustc-link-search=native={}", dir.display());
            println!("cargo:rustc-link-lib=dylib=kylin_audio");
            // Let the built binary find a pulled/vendored dylib without
            // DYLD_LIBRARY_PATH. Not valid for MSVC, which uses the DLL's
            // import library next to the binary instead.
            if env::var("CARGO_CFG_TARGET_FAMILY").as_deref() == Ok("unix") {
                println!("cargo:rustc-link-arg=-Wl,-rpath,{}", dir.display());
            }
            println!("cargo:rustc-cfg=has_kylinaudio_lib");
            println!("cargo:rustc-env=KYLINAUDIO_E2E_LIB={}", lib.display());
        }
        None => {
            println!(
                "cargo:warning=libkylin_audio not found; the e2e demo and its tests are \
                 compiled out. Build the core (`python3 scripts/build.py build --lang rust`) \
                 or set KYLINAUDIO_LIB."
            );
        }
    }
}

fn resolve(repo: &Path) -> Option<PathBuf> {
    if let Ok(file) = env::var("KYLINAUDIO_LIB") {
        let path = PathBuf::from(file);
        // The C ABI is linked dynamically; a static archive needs platform
        // runtime/framework flags this demo does not provide, so it is ignored
        // (the cfg-off warning then explains how to build a shared library).
        if path.is_file() && is_dynamic(&path) {
            return Some(path);
        }
    }
    if let Ok(dir) = env::var("KYLINAUDIO_LIB_DIR") {
        if let Some(hit) = find_in(&PathBuf::from(dir)) {
            return Some(hit);
        }
    }

    let vendor = repo.join("vendor").join("kylinaudio");
    let slug = platform_slug();
    let mut vendor_dirs = vec![
        vendor.join("lib").join(&slug),
        vendor.join("lib"),
        vendor.clone(),
    ];
    vendor_dirs.push(
        repo.join("wrappers")
            .join("python")
            .join("vendor")
            .join("kylinaudio"),
    );
    for dir in vendor_dirs {
        if let Some(hit) = find_in(&dir) {
            return Some(hit);
        }
    }

    // The manifest is the declaration of record; honour its link path explicitly.
    if let Ok(text) = std::fs::read_to_string(repo.join("kylinartifacts.json")) {
        if text.contains("\"kylinaudio\"") {
            let link = json_link(&text).unwrap_or_else(|| "vendor/kylinaudio".to_string());
            let declared = repo.join(link);
            for dir in [declared.join("lib").join(&slug), declared.join("lib"), declared] {
                if let Some(hit) = find_in(&dir) {
                    return Some(hit);
                }
            }
        }
    }

    let build = repo.join("build");
    for candidate in [build.join(&slug), build] {
        if let Some(hit) = find_build_output(&candidate, &slug) {
            return Some(hit);
        }
    }
    None
}

fn json_link(text: &str) -> Option<String> {
    // Minimal scan for `"link": "<path>"` in the first kylinaudio block.
    let start = text.find("\"kylinaudio\"")?;
    let rest = &text[start..];
    let key = rest.find("\"link\"")?;
    let after = &rest[key + 6..];
    let colon = after.find(':')?;
    let quote = after[colon..].find('"')? + colon + 1;
    let tail = &after[quote..];
    let end = tail.find('"')?;
    Some(tail[..end].to_string())
}

fn platform_slug() -> String {
    let os = env::var("CARGO_CFG_TARGET_OS").unwrap_or_default();
    let arch = env::var("CARGO_CFG_TARGET_ARCH").unwrap_or_default();
    let arch = match arch.as_str() {
        "x86_64" => "x64".to_string(),
        "aarch64" | "arm64" => "arm64".to_string(),
        other => other.to_string(),
    };
    match os.as_str() {
        "macos" => format!("darwin-{arch}"),
        "windows" => format!("windows-{arch}"),
        "ios" => format!("ios-{arch}"),
        "android" => format!("android-{arch}"),
        _ => format!("linux-{arch}"),
    }
}

fn find_build_output(build: &Path, slug: &str) -> Option<PathBuf> {
    let preferred = build.join(slug).join("release");
    let roots = if preferred.is_dir() {
        vec![preferred]
    } else if let Ok(entries) = std::fs::read_dir(build) {
        entries
            .filter_map(|e| e.ok())
            .map(|e| e.path().join("release"))
            .filter(|p| p.is_dir())
            .collect()
    } else {
        Vec::new()
    };
    for root in &roots {
        // Only shared libraries are linkable without extra platform framework
        // flags; a static archive falls through to the cfg-off warning instead of
        // failing the link with undefined C++ runtime symbols.
        for sub in ["bin", "lib", "stage/lib"] {
            if let Some(hit) = find_in(&root.join(sub)) {
                return Some(hit);
            }
        }
        if let Some(hit) = find_in(root) {
            return Some(hit);
        }
    }
    None
}

fn find_in(dir: &Path) -> Option<PathBuf> {
    ["libkylin_audio.dylib", "libkylin_audio.so", "kylin_audio.dll"]
        .iter()
        .map(|name| dir.join(name))
        .find(|candidate| is_dynamic(candidate))
}

fn is_dynamic(path: &Path) -> bool {
    path.is_file()
        && matches!(
            path.extension().and_then(|e| e.to_str()),
            Some("dylib" | "so" | "dll")
        )
}
