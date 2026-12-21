//! Operating-system speech synthesizers (engine B).
//!
//! * Windows — WinRT `Windows.Media.SpeechSynthesis.SpeechSynthesizer` (invoked
//!   through PowerShell because the WinRT ABI is not reachable from a dependency
//!   free Rust core; the WinRT API itself does the synthesis).
//! * macOS — `NSSpeechSynthesizer` through the Objective-C runtime (no CLI).
//! * Linux — `espeak-ng` / `espeak`.
//!
//! Everything is offline and writes a temporary WAV file under the system temp
//! folder, which is parsed and cleaned up immediately.

use std::path::{Path, PathBuf};
#[cfg(any(target_os = "windows", all(unix, not(target_os = "macos"))))]
use std::process::Command;
use std::sync::atomic::{AtomicU64, Ordering};
use std::sync::OnceLock;
use std::time::{SystemTime, UNIX_EPOCH};

use crate::audio::{parse_aiff, parse_wav, AudioError, AudioFrame};

/// Whether the host has a usable system synthesizer. Probing is cached because
/// it may spawn a process.
pub fn available() -> bool {
    static AVAILABLE: OnceLock<bool> = OnceLock::new();
    *AVAILABLE.get_or_init(available_uncached)
}

fn available_uncached() -> bool {
    #[cfg(target_os = "macos")]
    {
        objc::class_exists()
    }
    #[cfg(target_os = "windows")]
    {
        windows::probe()
    }
    #[cfg(all(unix, not(target_os = "macos")))]
    {
        find_in_path("espeak-ng").is_some() || find_in_path("espeak").is_some()
    }
    #[cfg(not(any(unix, target_os = "windows")))]
    {
        false
    }
}

/// Synthesize `text` with the host synthesizer.
pub fn synthesize(
    text: &str,
    voice: Option<&str>,
    sample_rate: u32,
) -> Result<AudioFrame, AudioError> {
    let dir = temp_dir()?;
    std::fs::create_dir_all(&dir)?;
    let stamp = unique_stamp();
    let text_path = dir.join(format!("tts-{stamp}.txt"));
    let out_path = dir.join(format!("tts-{stamp}.wav"));
    std::fs::write(&text_path, text)?;

    let result = speak_to_file(text, &text_path, &out_path, voice).and_then(|_| {
        let bytes = std::fs::read(&out_path)?;
        // macOS NSSpeechSynthesizer writes AIFF-C; Windows/Linux write WAV.
        parse_wav(&bytes).or_else(|_| parse_aiff(&bytes))
    });
    let _ = std::fs::remove_file(&text_path);
    let _ = std::fs::remove_file(&out_path);

    let mut frame = result?;
    if frame.sample_rate != sample_rate {
        frame = frame.resample(sample_rate);
    }
    if frame.is_empty() {
        return Err(AudioError("system synthesizer produced no audio".into()));
    }
    Ok(frame)
}

fn temp_dir() -> Result<PathBuf, AudioError> {
    Ok(std::env::temp_dir().join("kylinaudio-tts"))
}

fn unique_stamp() -> String {
    static COUNTER: AtomicU64 = AtomicU64::new(0);
    let n = COUNTER.fetch_add(1, Ordering::Relaxed);
    let nanos = SystemTime::now()
        .duration_since(UNIX_EPOCH)
        .map(|d| d.subsec_nanos())
        .unwrap_or(0);
    format!("{}-{}-{}", std::process::id(), n, nanos)
}

#[cfg(target_os = "macos")]
fn speak_to_file(
    text: &str,
    _text_path: &Path,
    out_path: &Path,
    voice: Option<&str>,
) -> Result<(), AudioError> {
    objc::speak_to_file(text, out_path, voice)
}

#[cfg(target_os = "windows")]
fn speak_to_file(
    _text: &str,
    text_path: &Path,
    out_path: &Path,
    voice: Option<&str>,
) -> Result<(), AudioError> {
    windows::speak_to_file(text_path, out_path, voice)
}

#[cfg(all(unix, not(target_os = "macos")))]
fn speak_to_file(
    _text: &str,
    text_path: &Path,
    out_path: &Path,
    voice: Option<&str>,
) -> Result<(), AudioError> {
    let bin = find_in_path("espeak-ng")
        .or_else(|| find_in_path("espeak"))
        .ok_or_else(|| AudioError("neither espeak-ng nor espeak is installed".into()))?;
    let mut cmd = Command::new(bin);
    cmd.arg("-f").arg(text_path);
    cmd.arg("-w").arg(out_path);
    if let Some(v) = voice {
        cmd.arg("-v").arg(v);
    }
    let status = cmd
        .status()
        .map_err(|e| AudioError(format!("failed to launch espeak: {e}")))?;
    if !status.success() {
        return Err(AudioError("espeak synthesis failed".into()));
    }
    Ok(())
}

#[cfg(not(any(unix, target_os = "windows")))]
fn speak_to_file(
    _text: &str,
    _text_path: &Path,
    _out_path: &Path,
    _voice: Option<&str>,
) -> Result<(), AudioError> {
    Err(AudioError("no system synthesizer on this platform".into()))
}

#[cfg(all(unix, not(target_os = "macos")))]
fn find_in_path(bin: &str) -> Option<PathBuf> {
    let path = std::env::var_os("PATH")?;
    for dir in std::env::split_paths(&path) {
        let candidate = dir.join(bin);
        if candidate.is_file() {
            return Some(candidate);
        }
    }
    None
}

/// macOS `NSSpeechSynthesizer` bridge via the Objective-C runtime.
#[cfg(target_os = "macos")]
mod objc {
    use std::ffi::{c_char, c_void, CStr, CString};
    use std::path::Path;
    use std::time::{Duration, Instant};

    use crate::audio::AudioError;

    type Id = *mut c_void;

    #[link(name = "objc")]
    extern "C" {
        fn objc_getClass(name: *const c_char) -> Id;
        fn sel_registerName(name: *const c_char) -> Id;
        fn objc_msgSend();
        fn objc_autoreleasePoolPush() -> *mut c_void;
        fn objc_autoreleasePoolPop(pool: *mut c_void);
    }

    // AppKit provides the NSSpeechSynthesizer implementation at runtime.
    #[link(name = "AppKit", kind = "framework")]
    extern "C" {}

    pub fn class_exists() -> bool {
        !nsspeech_synthesizer_class().is_null()
    }

    pub fn nsspeech_synthesizer_class() -> Id {
        // SAFETY: static C string, no dereference of foreign memory.
        unsafe { objc_getClass(c"NSSpeechSynthesizer".as_ptr()) }
    }

    unsafe fn send0_id(obj: Id, sel: &CStr) -> Id {
        let f: unsafe extern "C" fn(Id, Id) -> Id = std::mem::transmute(objc_msgSend as *const ());
        f(obj, sel_registerName(sel.as_ptr()))
    }

    unsafe fn send1_id(obj: Id, sel: &CStr, arg: Id) -> Id {
        let f: unsafe extern "C" fn(Id, Id, Id) -> Id =
            std::mem::transmute(objc_msgSend as *const ());
        f(obj, sel_registerName(sel.as_ptr()), arg)
    }

    unsafe fn send2_bool(obj: Id, sel: &CStr, a: Id, b: Id) -> i8 {
        let f: unsafe extern "C" fn(Id, Id, Id, Id) -> i8 =
            std::mem::transmute(objc_msgSend as *const ());
        f(obj, sel_registerName(sel.as_ptr()), a, b)
    }

    unsafe fn send0_bool(obj: Id, sel: &CStr) -> i8 {
        let f: unsafe extern "C" fn(Id, Id) -> i8 = std::mem::transmute(objc_msgSend as *const ());
        f(obj, sel_registerName(sel.as_ptr()))
    }

    unsafe fn send0_void(obj: Id, sel: &CStr) {
        let f: unsafe extern "C" fn(Id, Id) = std::mem::transmute(objc_msgSend as *const ());
        f(obj, sel_registerName(sel.as_ptr()))
    }

    /// `[NSString stringWithUTF8String:]`.
    fn ns_string(value: &str) -> Result<Id, AudioError> {
        let c = CString::new(value).map_err(|e| AudioError(format!("invalid string: {e}")))?;
        let cls = unsafe { objc_getClass(c"NSString".as_ptr()) };
        if cls.is_null() {
            return Err(AudioError("NSString class unavailable".into()));
        }
        let obj = unsafe { send1_id(cls, c"stringWithUTF8String:", c.as_ptr() as Id) };
        if obj.is_null() {
            return Err(AudioError("failed to create NSString".into()));
        }
        Ok(obj)
    }

    /// `[NSURL fileURLWithPath:]`.
    fn file_url(path: &Path) -> Result<Id, AudioError> {
        let path_str = path
            .to_str()
            .ok_or_else(|| AudioError("output path is not UTF-8".into()))?;
        let ns_path = ns_string(path_str)?;
        let cls = unsafe { objc_getClass(c"NSURL".as_ptr()) };
        if cls.is_null() {
            return Err(AudioError("NSURL class unavailable".into()));
        }
        let url = unsafe { send1_id(cls, c"fileURLWithPath:", ns_path) };
        if url.is_null() {
            return Err(AudioError("failed to create NSURL".into()));
        }
        Ok(url)
    }

    pub fn speak_to_file(
        text: &str,
        out_path: &Path,
        voice: Option<&str>,
    ) -> Result<(), AudioError> {
        let cls = nsspeech_synthesizer_class();
        if cls.is_null() {
            return Err(AudioError("NSSpeechSynthesizer is unavailable".into()));
        }
        let pool = unsafe { objc_autoreleasePoolPush() };
        let result = speak_inner(cls, text, out_path, voice);
        unsafe { objc_autoreleasePoolPop(pool) };
        result
    }

    fn speak_inner(
        cls: Id,
        text: &str,
        out_path: &Path,
        voice: Option<&str>,
    ) -> Result<(), AudioError> {
        let voice_id: Id = match voice {
            Some(v) => ns_string(v)?,
            None => std::ptr::null_mut(),
        };
        let alloc = unsafe { send0_id(cls, c"alloc") };
        let synth = unsafe { send1_id(alloc, c"initWithVoice:", voice_id) };
        if synth.is_null() {
            return Err(AudioError(format!(
                "NSSpeechSynthesizer could not initialize voice {:?}",
                voice
            )));
        }
        let ns_text = ns_string(text)?;
        let url = file_url(out_path)?;
        let started = unsafe { send2_bool(synth, c"startSpeakingString:toURL:", ns_text, url) };
        if started == 0 {
            unsafe { send0_void(synth, c"release") };
            return Err(AudioError(
                "NSSpeechSynthesizer refused to start synthesis".into(),
            ));
        }
        let deadline = Instant::now() + Duration::from_secs(30);
        let mut last_size = 0u64;
        loop {
            let speaking = unsafe { send0_bool(synth, c"isSpeaking") } != 0;
            let size = std::fs::metadata(out_path).map(|m| m.len()).unwrap_or(0);
            // Wait until speech finished AND the AIFF file has stopped growing,
            // otherwise the file may still be empty or partially flushed.
            if !speaking && size > 0 && size == last_size {
                break;
            }
            last_size = size;
            if Instant::now() > deadline {
                unsafe { send0_void(synth, c"release") };
                return Err(AudioError("NSSpeechSynthesizer timed out".into()));
            }
            std::thread::sleep(Duration::from_millis(40));
        }
        unsafe { send0_void(synth, c"release") };
        Ok(())
    }
}

/// Windows WinRT `SpeechSynthesizer` bridge (PowerShell host for the WinRT ABI).
#[cfg(target_os = "windows")]
mod windows {
    use std::path::Path;
    use std::process::Command;

    use crate::audio::AudioError;

    const PROBE_SCRIPT: &str = "$ErrorActionPreference='Stop'; \
        $t=[Windows.Media.SpeechSynthesis.SpeechSynthesizer,Windows.Media,ContentType=WindowsRuntime]; \
        if ($t::AllVoices.Count -gt 0) { exit 0 } else { exit 1 }";

    pub fn probe() -> bool {
        Command::new("powershell")
            .args(["-NoProfile", "-NonInteractive", "-Command", PROBE_SCRIPT])
            .status()
            .map(|s| s.success())
            .unwrap_or(false)
    }

    pub fn speak_to_file(
        text_path: &Path,
        out_path: &Path,
        voice: Option<&str>,
    ) -> Result<(), AudioError> {
        // Windows PowerShell 5.1 does not load `System.Runtime.WindowsRuntime` by
        // default, so the WinRT interop types below (`WindowsRuntimeSystemExtensions`
        // for `AsTask`, `WindowsRuntimeStreamExtensions` for `AsStreamForRead`) are
        // reported as "Unable to find type" unless the assembly is imported first.
        let mut script = String::from(
            "$ErrorActionPreference='Stop'; \
             Add-Type -AssemblyName System.Runtime.WindowsRuntime; \
             $text=[IO.File]::ReadAllText($env:KYLIN_TTS_TEXT,[Text.Encoding]::UTF8); \
             $s=[Windows.Media.SpeechSynthesis.SpeechSynthesizer,Windows.Media,ContentType=WindowsRuntime]; \
             $synth=New-Object Windows.Media.SpeechSynthesis.SpeechSynthesizer; ",
        );
        if let Some(v) = voice {
            let escaped = v.replace('\'', "''");
            script.push_str(&format!(
                "$v=$s::AllVoices | Where-Object {{ $_.DisplayName -eq '{0}' -or $_.Id -eq '{0}' }} | Select-Object -First 1; \
                 if ($v) {{ $synth.Voice=$v }}; ",
                escaped
            ));
        }
        script.push_str(
            "$op=$synth.SynthesizeTextToStreamAsync($text); \
             $asTask=([System.WindowsRuntimeSystemExtensions].GetMethods() | Where-Object { \
               $_.Name -eq 'AsTask' -and $_.GetParameters().Count -eq 1 -and \
               $_.GetParameters()[0].ParameterType.Name -eq 'IAsyncOperation`1' })[0]; \
             $task=$asTask.MakeGenericMethod([Windows.Media.SpeechSynthesis.SpeechSynthesisStream,Windows.Media,ContentType=WindowsRuntime]).Invoke($null,@($op)); \
             if (-not $task.Wait(30000)) { throw 'SpeechSynthesizer timeout' }; \
             $stream=$task.Result; \
             $reader=[System.IO.WindowsRuntimeStreamExtensions]::AsStreamForRead($stream); \
             $file=[IO.File]::Create($env:KYLIN_TTS_OUT); \
             $reader.CopyTo($file); \
             $file.Dispose(); \
             $synth.Dispose()",
        );
        let status = Command::new("powershell")
            .args([
                "-NoProfile",
                "-NonInteractive",
                "-ExecutionPolicy",
                "Bypass",
                "-Command",
            ])
            .arg(script)
            .env("KYLIN_TTS_TEXT", text_path)
            .env("KYLIN_TTS_OUT", out_path)
            .status()
            .map_err(|e| AudioError(format!("failed to launch PowerShell: {e}")))?;
        if !status.success() {
            return Err(AudioError(
                "WinRT SpeechSynthesizer synthesis failed".into(),
            ));
        }
        Ok(())
    }
}
