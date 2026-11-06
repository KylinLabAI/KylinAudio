# Go wrapper

Thin cgo binding over `libkylin_audio` (`kylin_audio.go`). No recognition logic is
reimplemented — all computation stays in the core (kylin-sdk-architecture §4).

## Build

```sh
# Point cgo at the staged cdylib (or install it system-wide):
export CGO_LDFLAGS="-L$(dirname "$KYLINAUDIO_LIB") -lkylin_audio"
export LD_LIBRARY_PATH="$(dirname "$KYLINAUDIO_LIB"):$LD_LIBRARY_PATH"
go build ./...
go test ./...
```

`KYLINAUDIO_LIB` (set by `scripts/build.py`) selects the binary; the published
binary is pulled into `vendor/` via KylinArtifacts (kylin-sdk-architecture §8).

## Status

Registered in `scripts/build.py` `LANGS` (Phase 4) but shipped as a **skeleton** —
the build wiring (`go_build`/`go_test`) is a no-op `skip` until the toolchain
steps land. The binding source is complete and ready to build against a staged
`libkylin_audio`.
