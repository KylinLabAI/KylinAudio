# Go wrapper (skeleton — thin binding)

**Contract:** a Go package that loads `libkylin_asr` via `cgo` and exposes an
ergonomic `Vad` / `Asr` API. It must **only** delegate to the C ABI
(`kylin_vad_*` / `kylin_asr_*`); no recognition logic is reimplemented here.

```go
/*
#cgo LDFLAGS: -L${SRCDIR}/../../dist/packages/lib -lkylin_asr
#include "kylin_asr.h"
*/
import "C"
```

Follow the same shapes as `wrappers/python` (ctypes) and `examples/c_example`.
Tracked as a follow-up to the v0.1.0 initial release.
