# Go wrapper

Thin cgo binding over `libkylin_audio` (`kylin_audio.go`). No recognition logic is
reimplemented — all computation stays in the core (kylin-sdk-architecture §4).

## Build

```sh
# Stage the module in the app-owned build tree for the host slice:
#   build/<platform>/release/stage/lib/libkylin_audio.so    (linux)
#   build/<platform>/release/stage/lib/libkylin_audio.dylib (macOS)
#   build/windows-x64/release/lib/kylin_audio.dll.lib      (Windows import library)
go build ./...
go test ./...
```

The cgo directives name the exact per-architecture module file, so there is no
bare `-lkylin_audio` lookup and no system-linker fallback. `scripts/build.py`
stages that app-owned path; the published binary is pulled into `vendor/` via
KylinArtifacts (kylin-sdk-architecture §8). No module-location environment
variable or `CGO_LDFLAGS` is required.

## Status

Registered in `scripts/build.py` `LANGS` (Phase 4) but shipped as a **skeleton** —
the build wiring (`go_build`/`go_test`) is a no-op `skip` until the toolchain
steps land. The binding source is complete and ready to build against a staged
`libkylin_audio`.
