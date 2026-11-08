#![allow(clippy::uninlined_format_args)]

extern crate bindgen;
extern crate semver;

use cmake::Config;
use std::env;
use std::fs::File;
use std::io::{BufRead, BufReader};
use std::path::PathBuf;

fn main() {
    let target = env::var("TARGET").unwrap();
    // Link C++ standard library
    if let Some(cpp_stdlib) = get_cpp_link_stdlib(&target) {
        println!("cargo:rustc-link-lib=dylib={}", cpp_stdlib);
    }
    // Link macOS Accelerate framework for matrix calculations
    if target.contains("apple") {
        println!("cargo:rustc-link-lib=framework=Accelerate");
        #[cfg(feature = "coreml")]
        {
            println!("cargo:rustc-link-lib=framework=Foundation");
            println!("cargo:rustc-link-lib=framework=CoreML");
        }
        #[cfg(feature = "metal")]
        {
            println!("cargo:rustc-link-lib=framework=Foundation");
            println!("cargo:rustc-link-lib=framework=Metal");
            println!("cargo:rustc-link-lib=framework=MetalKit");
        }
    }

    #[cfg(feature = "coreml")]
    println!("cargo:rustc-link-lib=static=whisper.coreml");

    #[cfg(feature = "openblas")]
    {
        if let Ok(openblas_path) = env::var("OPENBLAS_PATH") {
            println!(
                "cargo::rustc-link-search={}",
                PathBuf::from(openblas_path).join("lib").display()
            );
        }
        // Local patch: `cfg!(windows)` was a dead cargo-feature check (no such feature), so the
        // MSVC-style `lib` prefix was chosen for every host including non-Windows. Keyed
        // on the TARGET triple. Same host-vs-target defect class as the /utf-8 gate.
        if target.contains("-windows-") {
            println!("cargo:rustc-link-lib=libopenblas");
        } else {
            println!("cargo:rustc-link-lib=openblas");
        }
    }
    #[cfg(feature = "cuda")]
    {
        println!("cargo:rustc-link-lib=cublas");
        println!("cargo:rustc-link-lib=cudart");
        println!("cargo:rustc-link-lib=cublasLt");
        println!("cargo:rustc-link-lib=cuda");
        cfg_if::cfg_if! {
            if #[cfg(target_os = "windows")] {
                let cuda_path = PathBuf::from(env::var("CUDA_PATH").unwrap()).join("lib/x64");
                println!("cargo:rustc-link-search={}", cuda_path.display());
            } else {
                println!("cargo:rustc-link-lib=culibos");
                println!("cargo:rustc-link-search=/usr/local/cuda/lib64");
                println!("cargo:rustc-link-search=/usr/local/cuda/lib64/stubs");
                println!("cargo:rustc-link-search=/opt/cuda/lib64");
                println!("cargo:rustc-link-search=/opt/cuda/lib64/stubs");
            }
        }
    }
    #[cfg(feature = "hipblas")]
    {
        println!("cargo:rustc-link-lib=hipblas");
        println!("cargo:rustc-link-lib=rocblas");
        println!("cargo:rustc-link-lib=amdhip64");

        cfg_if::cfg_if! {
            if #[cfg(target_os = "windows")] {
                panic!("Due to a problem with the last revision of the ROCm 5.7 library, it is not possible to compile the library for the windows environment.\nSee https://github.com/ggerganov/whisper.cpp/issues/2202 for more details.")
            } else {
                println!("cargo:rerun-if-env-changed=HIP_PATH");

                let hip_path = match env::var("HIP_PATH") {
                    Ok(path) =>PathBuf::from(path),
                    Err(_) => PathBuf::from("/opt/rocm"),
                };
                let hip_lib_path = hip_path.join("lib");

                println!("cargo:rustc-link-search={}",hip_lib_path.display());
            }
        }
    }

    #[cfg(feature = "openmp")]
    {
        if target.contains("gnu") {
            println!("cargo:rustc-link-lib=gomp");
        } else if target.contains("apple") {
            println!("cargo:rustc-link-lib=omp");
            println!("cargo:rustc-link-search=/opt/homebrew/opt/libomp/lib");
        }
    }

    println!("cargo:rerun-if-changed=wrapper.h");

    let out = PathBuf::from(env::var("OUT_DIR").unwrap());
    let whisper_root = out.join("whisper.cpp");

    if !whisper_root.exists() {
        std::fs::create_dir_all(&whisper_root).unwrap();
        fs_extra::dir::copy("./whisper.cpp", &out, &Default::default()).unwrap_or_else(|e| {
            panic!(
                "Failed to copy whisper sources into {}: {}",
                whisper_root.display(),
                e
            )
        });
    }

    // CROSS-COMPILE FIX (KylinAudio): bindgen drops every FunctionDecl when the
    // clang target is wasm32 (it still emits the type definitions), so the
    // generated file cannot be used for the wasm32 core. `bindings_wasm32.rs`
    // holds wasm32-layout types plus the target-width-independent extern
    // declarations (pointer widths are 32-bit on both the wasm32 target and the
    // 32-bit non-wasm target the declarations were read from).
    if env::var("TARGET").unwrap_or_default().starts_with("wasm32") {
        let _: u64 = std::fs::copy("src/bindings_wasm32.rs", out.join("bindings.rs"))
            .expect("Failed to copy bindings_wasm32.rs");
    } else if env::var("WHISPER_DONT_GENERATE_BINDINGS").is_ok() {
        let _: u64 = std::fs::copy("src/bindings.rs", out.join("bindings.rs"))
            .expect("Failed to copy bindings.rs");
    } else {
        // https://github.com/rust-lang/rust-bindgen/issues/2691
        // https://github.com/rust-lang/rust-bindgen/issues/3264
        // https://gitlab.freedesktop.org/gstreamer/gst-plugins-rs/-/issues/779
        let package_msrv = match option_env!("CARGO_PKG_RUST_VERSION") {
            Some(v) if !v.is_empty() => {
                let v = semver::Version::parse(v).expect("Invalid CARGO_PKG_RUST_VERSION");
                bindgen::RustTarget::stable(v.minor, v.patch)
            }
            // as_chunks in utilities.rs requires 1.88+
            _ => bindgen::RustTarget::stable(88, 0),
        }
        .map_err(|v| v.to_string())
        .unwrap();

        let mut bindings = bindgen::Builder::default()
            .rust_edition(bindgen::RustEdition::Edition2021)
            .rust_target(package_msrv)
            .header("wrapper.h");

        #[cfg(feature = "metal")]
        {
            bindings = bindings.header("whisper.cpp/ggml/include/ggml-metal.h");
        }
        #[cfg(feature = "vulkan")]
        {
            bindings = bindings
                .header("whisper.cpp/ggml/include/ggml-vulkan.h")
                .clang_arg("-DGGML_USE_VULKAN=1");
        }

        let bindings = bindings
            .clang_arg("-I./whisper.cpp/")
            .clang_arg("-I./whisper.cpp/include")
            .clang_arg("-I./whisper.cpp/ggml/include")
            .parse_callbacks(Box::new(bindgen::CargoCallbacks::new()))
            .generate();

        match bindings {
            Ok(b) => {
                let out_path = PathBuf::from(env::var("OUT_DIR").unwrap());
                b.write_to_file(out_path.join("bindings.rs"))
                    .expect("Couldn't write bindings!");
            }
            Err(e) => {
                println!("cargo:warning=Unable to generate bindings: {}", e);
                println!("cargo:warning=Using bundled bindings.rs, which may be out of date");
                // copy src/bindings.rs to OUT_DIR
                std::fs::copy("src/bindings.rs", out.join("bindings.rs"))
                    .expect("Unable to copy bindings.rs");
            }
        }
    };

    // stop if we're on docs.rs
    if env::var("DOCS_RS").is_ok() {
        return;
    }

    let mut config = Config::new(&whisper_root);

    config
        .profile("Release")
        .define("BUILD_SHARED_LIBS", "OFF")
        .define("WHISPER_ALL_WARNINGS", "OFF")
        .define("WHISPER_ALL_WARNINGS_3RD_PARTY", "OFF")
        .define("WHISPER_BUILD_TESTS", "OFF")
        .define("WHISPER_BUILD_EXAMPLES", "OFF")
        // CROSS-COMPILE FIX (KylinAudio): CMake reads a toolchain file ONLY as a -D
        // definition -- a CMAKE_TOOLCHAIN_FILE environment variable is ignored -- so
        // without this CMake silently used the HOST compiler and every whisper.cpp /
        // ggml object came out host-arch, failing the link with
        //   ld.lld: error: ...(ggml.c.o) is incompatible with aarch64linux
        // Same for the ABI/platform the NDK toolchain file requires.
        .very_verbose(true)
        .pic(true);

    // Local patch: gate on the TARGET triple, not the host.
    //
    // `cfg!(target_os = "windows")` describes the machine running the build, so on a
    // Windows host cross-compiling to OHOS/Android it was true and `/utf-8` was handed
    // to the C++ compiler — an MSVC flag clang does not accept:
    //
    //     clang++: error: no such file or directory: '/utf-8'
    //
    // which killed the ohos-arm64 C++ leg. The flag and the advapi32 import are both
    // genuinely WINDOWS-TARGET concerns: they only make sense when the artifact being
    // produced is a Windows one. Keyed on `target` (already read above) they apply for
    // windows-x64 and stay off for every cross target. Same host-vs-target confusion as
    // the ggml-blas gate patched below.
    // Publishing note: this patch is committed in the vendored copy under
    // `third_party/whisper-rs-sys` and must be carried forward on every re-vendor.
    if target.contains("-windows-") {
        // Local patch: `/utf-8` is an MSVC-only flag. Gating it on the wider
        // "-windows-" matched `x86_64-pc-windows-gnu` too, where g++ treats it as a
        // linker input and the CMake C++ compiler check fails outright:
        //
        //     g++.exe: error: /utf-8: linker input file not found: No such file or directory
        //
        // which broke the whole core build on any Windows host without MSVC. The
        // flag now follows the actual MSVC C++ compiler; the advapi32 import stays
        // a Windows-target concern for every ABI.
        if target.contains("-msvc") {
            config.cxxflag("/utf-8");
        }
        println!("cargo:rustc-link-lib=advapi32");
    }

    if cfg!(feature = "coreml") {
        config.define("WHISPER_COREML", "ON");
        config.define("WHISPER_COREML_ALLOW_FALLBACK", "1");
    }

    if cfg!(feature = "cuda") {
        config.define("GGML_CUDA", "ON");
        config.define("CMAKE_POSITION_INDEPENDENT_CODE", "ON");
        config.define("CMAKE_CUDA_FLAGS", "-Xcompiler=-fPIC");
    }

    // Android: hand CMake the NDK toolchain file (see the note above).
    //
    // Local patch (KylinAudio): this used to match `aarch64-linux-android` only,
    // so an x86_64 Android build (the emulator ABI) reached CMake with the
    // toolchain file but no ANDROID_ABI. The NDK toolchain then defaults to
    // armeabi-v7a/android-21, mixes `--target=armv7-...` into an x86_64
    // translation unit and dies in the compiler check with
    // `error: unknown target CPU 'armv7-a'`. Derive the ABI from the target
    // triple so every registered Android target is configured correctly.
    if target.ends_with("-linux-android") || target.ends_with("-linux-androideabi") {
        let android_abi = if target.starts_with("aarch64") {
            "arm64-v8a"
        } else if target.starts_with("x86_64") {
            "x86_64"
        } else if target.starts_with("armv7") || target.starts_with("arm-") {
            "armeabi-v7a"
        } else if target.starts_with("i686") {
            "x86"
        } else if target.starts_with("riscv64") {
            "riscv64"
        } else {
            ""
        };
        if let Ok(ndk) = env::var("ANDROID_NDK_HOME") {
            config.define("CMAKE_TOOLCHAIN_FILE", format!("{}/build/cmake/android.toolchain.cmake", ndk));
            if !android_abi.is_empty() {
                config.define("ANDROID_ABI", android_abi);
            }
            config.define("ANDROID_PLATFORM", "android-24");
        }
    }

    if cfg!(feature = "hipblas") {
        config.define("GGML_HIP", "ON");
        config.define("CMAKE_C_COMPILER", "hipcc");
        config.define("CMAKE_CXX_COMPILER", "hipcc");
        println!("cargo:rerun-if-env-changed=AMDGPU_TARGETS");
        if let Ok(gpu_targets) = env::var("AMDGPU_TARGETS") {
            config.define("AMDGPU_TARGETS", gpu_targets);
        }
    }

    if cfg!(feature = "vulkan") {
        config.define("GGML_VULKAN", "ON");
        // Local patch: gate on the TARGET triple, and drop a dead feature check.
        //
        // Upstream tested `cfg!(windows)` — a cargo FEATURE named "windows", which does
        // not exist, so that branch was dead — and `cfg!(target_os = "macos")`, which
        // describes the host. On a Windows or Linux host cross-compiling to OHOS/Android
        // the wrong branch was taken, producing host-shaped link flags and paths. Keyed
        // on `target`, the Windows and Apple SDK layouts are chosen by the artifact
        // actually being produced. Not hit by the default feature set, but the same
        // host-vs-target defect as the /utf-8 gate above.
        if target.contains("-windows-") {
            println!("cargo:rerun-if-env-changed=VULKAN_SDK");
            println!("cargo:rustc-link-lib=vulkan-1");
            let vulkan_path = match env::var("VULKAN_SDK") {
                Ok(path) => PathBuf::from(path),
                Err(_) => panic!(
                    "Please install Vulkan SDK and ensure that VULKAN_SDK env variable is set"
                ),
            };
            let vulkan_lib_path = vulkan_path.join("Lib");
            println!("cargo:rustc-link-search={}", vulkan_lib_path.display());
        } else if target.contains("-apple-") {
            println!("cargo:rerun-if-env-changed=VULKAN_SDK");
            println!("cargo:rustc-link-lib=vulkan");
            let vulkan_path = match env::var("VULKAN_SDK") {
                Ok(path) => PathBuf::from(path),
                Err(_) => panic!(
                    "Please install Vulkan SDK and ensure that VULKAN_SDK env variable is set"
                ),
            };
            let vulkan_lib_path = vulkan_path.join("lib");
            println!("cargo:rustc-link-search={}", vulkan_lib_path.display());
        } else {
            println!("cargo:rustc-link-lib=vulkan");
        }
    }

    if cfg!(feature = "openblas") {
        config.define("GGML_BLAS", "ON");
        config.define("GGML_BLAS_VENDOR", "OpenBLAS");
        if env::var("BLAS_INCLUDE_DIRS").is_err() {
            panic!("BLAS_INCLUDE_DIRS environment variable must be set when using OpenBLAS");
        }
        config.define("BLAS_INCLUDE_DIRS", env::var("BLAS_INCLUDE_DIRS").unwrap());
        println!("cargo:rerun-if-env-changed=BLAS_INCLUDE_DIRS");
    }

    if cfg!(feature = "metal") {
        config.define("GGML_METAL", "ON");
        config.define("GGML_METAL_NDEBUG", "ON");
        config.define("GGML_METAL_EMBED_LIBRARY", "ON");
    } else {
        // Metal is enabled by default, so we need to explicitly disable it
        config.define("GGML_METAL", "OFF");
    }

    if cfg!(debug_assertions) || cfg!(feature = "force-debug") {
        // debug builds are too slow to even remotely be usable,
        // so we build with optimizations even in debug mode
        config.define("CMAKE_BUILD_TYPE", "RelWithDebInfo");
        config.cxxflag("-DWHISPER_DEBUG");
    } else {
        // we're in release mode, explicitly set to release mode
        // see also https://codeberg.org/tazz4843/whisper-rs/issues/226
        config.define("CMAKE_BUILD_TYPE", "Release");
    }

    // Allow passing any WHISPER or CMAKE compile flags
    for (key, value) in env::vars() {
        let is_whisper_flag =
            key.starts_with("WHISPER_") && key != "WHISPER_DONT_GENERATE_BINDINGS";
        let is_ggml_flag = key.starts_with("GGML_");
        let is_cmake_flag = key.starts_with("CMAKE_");
        if is_whisper_flag || is_ggml_flag || is_cmake_flag {
            config.define(&key, &value);
        }
    }

    if cfg!(not(feature = "openmp")) {
        config.define("GGML_OPENMP", "OFF");
    }

    if cfg!(feature = "intel-sycl") {
        config.define("BUILD_SHARED_LIBS", "ON");
        config.define("GGML_SYCL", "ON");
        config.define("GGML_SYCL_TARGET", "INTEL");
        config.define("CMAKE_C_COMPILER", "icx");
        config.define("CMAKE_CXX_COMPILER", "icpx");
    }

    let destination = config.build();

    add_link_search_path(&out.join("build")).unwrap();

    // Local patch: on OHOS the C++ runtime is NOT in the sysroot the wrapper points at,
    // so the link cannot find libc++ even under the right name. It ships in the SDK's
    // BiSheng toolchain tree — the very toolchain the ohos clang wrapper invokes — at
    // <sdk>/default/hms/native/BiSheng/lib/<triple>. Resolved from OHOS_SDK_ROOT when
    // set, otherwise derived from the sysroot we were already given for bindgen
    // (…/sdk/default/openharmony/native/sysroot -> …/sdk/default/hms/native/BiSheng/…),
    // so no extra configuration is needed. A directory that does not exist is simply not
    // emitted, which leaves the linker's own search to fail loudly as before rather than
    // erroring here on a host that has a different SDK layout.
    if target.contains("ohos") {
        if let Some(dir) = ohos_cxx_runtime_dir(&target) {
            println!("cargo:rustc-link-search=native={}", dir.display());
        }
    }

    println!("cargo:rustc-link-search=native={}", destination.display());
    if cfg!(feature = "intel-sycl") {
        println!("cargo:rustc-link-lib=whisper");
        println!("cargo:rustc-link-lib=ggml");
        println!("cargo:rustc-link-lib=ggml-base");
        println!("cargo:rustc-link-lib=ggml-cpu");
    } else {
        println!("cargo:rustc-link-lib=static=whisper");
        println!("cargo:rustc-link-lib=static=ggml");
        println!("cargo:rustc-link-lib=static=ggml-base");
        println!("cargo:rustc-link-lib=static=ggml-cpu");
    }
    // CROSS-COMPILE FIX (KylinAudio). Upstream tests `cfg!(target_os = "macos")`,
    // which describes the HOST running this build script, not the TARGET being
    // built. On a macOS agent that made every cross build -- android-arm64,
    // ohos-arm64, linux-* -- emit `rustc-link-lib=static=ggml-blas`, while CMake
    // only produces ggml-blas when a BLAS backend actually exists (Accelerate on
    // Apple). The link then died with:
    //   could not find native static library `ggml-blas`, perhaps an -L flag is missing?
    // Gate on the TARGET instead: `target` is already read at the top of this file.
    if target.contains("-apple-") || cfg!(feature = "openblas") {
        println!("cargo:rustc-link-lib=static=ggml-blas");
    }
    if cfg!(feature = "vulkan") {
        if cfg!(feature = "intel-sycl") {
            println!("cargo:rustc-link-lib=ggml-vulkan");
        } else {
            println!("cargo:rustc-link-lib=static=ggml-vulkan");
        }
    }

    if cfg!(feature = "hipblas") {
        println!("cargo:rustc-link-lib=static=ggml-hip");
    }

    if cfg!(feature = "metal") {
        println!("cargo:rustc-link-lib=static=ggml-metal");
    }

    if cfg!(feature = "cuda") {
        println!("cargo:rustc-link-lib=static=ggml-cuda");
    }

    if cfg!(feature = "openblas") {
        println!("cargo:rustc-link-lib=static=ggml-blas");
    }

    if cfg!(feature = "intel-sycl") {
        println!("cargo:rustc-link-lib=ggml-sycl");
    }

    println!(
        "cargo:WHISPER_CPP_VERSION={}",
        get_whisper_cpp_version(&whisper_root)
            .expect("Failed to read whisper.cpp CMake config")
            .expect("Could not find whisper.cpp version declaration"),
    );

    // for whatever reason this file is generated during build and triggers cargo complaining
    _ = std::fs::remove_file("bindings/javascript/package.json");
}

// From https://github.com/alexcrichton/cc-rs/blob/fba7feded71ee4f63cfe885673ead6d7b4f2f454/src/lib.rs#L2462
fn get_cpp_link_stdlib(target: &str) -> Option<&'static str> {
    if target.contains("msvc") {
        None
    } else if target.contains("apple") || target.contains("freebsd") || target.contains("openbsd") {
        Some("c++")
    } else if target.contains("android") {
        Some("c++_shared")
    } else if target.contains("ohos") {
        // Local patch: OHOS is a musl target that ships LLVM's libc++, NOT libstdc++.
        // Upstream's `else` branch returned "stdc++", so the link died with
        //   ld.lld: error: unable to find library -lstdc++
        // on the one fleet agent that can build ohos. Verified on the agent: the SDK
        // provides libc++.a / libc++_static.a and no libstdc++ anywhere.
        Some("c++")
    } else {
        Some("stdc++")
    }
}

// Local patch (KylinAudio): locate the OHOS C++ runtime directory.
//
// OHOS is built against LLVM libc++, and the archives live in the SDK's BiSheng
// toolchain tree rather than in the sysroot. Returns the first existing candidate.
fn ohos_cxx_runtime_dir(target: &str) -> Option<std::path::PathBuf> {
    let mut bases: Vec<std::path::PathBuf> = Vec::new();
    if let Ok(root) = env::var("OHOS_SDK_ROOT") {
        bases.push(std::path::PathBuf::from(root).join("sdk").join("default"));
    }
    // Fall back to the sysroot already handed to bindgen. THREE pops, not two:
    // the flag ends `.../default/openharmony/native/sysroot`, and we want `.../default`,
    // so `sysroot` + `native` + `openharmony` must come off. Popping twice leaves
    // `.../default/openharmony` and the hms/openharmony join below then misses.
    if let Ok(args) = env::var("BINDGEN_EXTRA_CLANG_ARGS_aarch64-unknown-linux-ohos") {
        if let Some(idx) = args.find("--sysroot=") {
            let raw = args[idx + "--sysroot=".len()..].trim();
            if let Some(path) = raw.split('"').find(|s| !s.is_empty()) {
                let mut p = std::path::PathBuf::from(path);
                for _ in 0..3 {
                    p.pop();
                }
                bases.push(p);
            }
        }
    }
    for base in bases {
        for kind in ["hms", "openharmony"] {
            let dir = base.join(kind).join("native").join("BiSheng").join("lib").join(target);
            if dir.is_dir() {
                return Some(dir);
            }
        }
    }
    None
}

fn add_link_search_path(dir: &std::path::Path) -> std::io::Result<()> {
    if dir.is_dir() {
        println!("cargo:rustc-link-search={}", dir.display());
        for entry in std::fs::read_dir(dir)? {
            add_link_search_path(&entry?.path())?;
        }
    }
    Ok(())
}

fn get_whisper_cpp_version(whisper_root: &std::path::Path) -> std::io::Result<Option<String>> {
    let cmake_lists = BufReader::new(File::open(whisper_root.join("CMakeLists.txt"))?);

    for line in cmake_lists.lines() {
        let line = line?;

        if let Some(suffix) = line.strip_prefix(r#"project("whisper.cpp" VERSION "#) {
            let whisper_cpp_version = suffix.trim_end_matches(')');
            return Ok(Some(whisper_cpp_version.into()));
        }
    }

    Ok(None)
}
