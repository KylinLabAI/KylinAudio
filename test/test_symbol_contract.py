"""C ABI symbol contract: every symbol a thin wrapper binds must be exported.

Guards the wrapper/core boundary statically (no build needed): the exported
symbol set is read from `core/local/src/ffi.rs`, the declared set from the
public header, and the bound set from `wrappers/**` sources.
"""
from __future__ import annotations

import re
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[1]
FFI_RS = REPO_ROOT / "core" / "local" / "src" / "ffi.rs"
HEADER = REPO_ROOT / "core" / "local" / "include" / "kylin_audio.h"
WRAPPERS = REPO_ROOT / "wrappers"

SYMBOL_RE = re.compile(r"kylin_(?:audio_)?[a-z0-9_]+")
EXPORT_RE = re.compile(
    r'#\[no_mangle\]\s*(?:#\[[^\]]*\]\s*)*pub extern "C" fn\s+(kylin_[A-Za-z0-9_]+)'
)
HEADER_CALL_RE = re.compile(r"\b(kylin_(?:audio_)?[a-z0-9_]+)\s*\(")
CALL_RE = re.compile(r"\b(kylin_(?:audio_)?[a-z0-9_]+)\s*\(")
ATTR_RE = re.compile(r"\.\s*(kylin_(?:audio_)?[a-z0-9_]+)")
QUOTED_RE = re.compile(r"[\"'][^\"'\n]*?(kylin_(?:audio_)?[a-z0-9_]+)")

SOURCE_SUFFIXES = {
    ".c", ".h", ".cc", ".cpp", ".hpp", ".js", ".mjs", ".ts",
    ".go", ".kt", ".ets", ".dart", ".py", ".rs", ".java",
}
SKIP_DIRS = {"node_modules", "vendor", ".dart_tool", "__pycache__", "build", "test"}

# Identifiers that appear in wrapper sources but are module/package names or
# wrapper-level helpers, not C symbols (e.g. the Python package `kylin_audio`,
# the Dart logger `kylin_log`, the ArkTS NAPI shim module `kylin_native_asr`).
NON_SYMBOLS = {"kylin_audio", "kylin_log", "kylin_native_asr"}


def exported_symbols() -> set[str]:
    text = FFI_RS.read_text(encoding="utf-8")
    return set(EXPORT_RE.findall(text))


def header_symbols() -> set[str]:
    text = HEADER.read_text(encoding="utf-8")
    text = re.sub(r"\/\*.*?\*\/", "", text, flags=re.S)
    text = re.sub(r"//[^\n]*", "", text)
    return set(HEADER_CALL_RE.findall(text))


def _wrapper_sources() -> list[Path]:
    found = []
    for path in WRAPPERS.rglob("*"):
        if not path.is_file() or path.suffix not in SOURCE_SUFFIXES:
            continue
        if any(part in SKIP_DIRS for part in path.parts):
            continue
        found.append(path)
    return found


def bound_symbols() -> dict[str, set[str]]:
    """symbol -> set of wrapper files that bind it."""
    bound: dict[str, set[str]] = {}
    for path in _wrapper_sources():
        text = path.read_text(encoding="utf-8", errors="ignore")
        names = set(CALL_RE.findall(text))
        names.update(ATTR_RE.findall(text))
        names.update(QUOTED_RE.findall(text))
        names -= NON_SYMBOLS
        for name in names:
            bound.setdefault(name, set()).add(str(path.relative_to(REPO_ROOT)))
    return bound


def test_header_declarations_are_exported():
    missing = sorted(header_symbols() - exported_symbols())
    assert not missing, (
        "header declares symbols the core does not export: %s" % ", ".join(missing)
    )


def test_wrappers_bind_only_exported_symbols():
    exports = exported_symbols()
    bound = bound_symbols()
    missing = {
        name: sorted(files)
        for name, files in bound.items()
        if name not in exports
    }
    assert not missing, "wrapper bindings with no core export:\n" + "\n".join(
        "  %s <- %s" % (name, ", ".join(files)) for name, files in sorted(missing.items())
    )


def test_last_error_keeps_the_legacy_compatibility_alias():
    """The C ABI is the stable contract: `kylin_last_error` stays exported and
    declared as a deprecated alias of `kylin_audio_last_error` so published
    consumers that bind the original spelling keep resolving (commit 523b14b)."""
    exports = exported_symbols()
    header = header_symbols()
    assert "kylin_audio_last_error" in exports
    assert "kylin_audio_last_error" in header
    assert "kylin_last_error" in exports
    assert "kylin_last_error" in header
