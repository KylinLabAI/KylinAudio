# wrappers/

Thin per-language packages. Each wrapper only registers a channel and delegates to
`core/` (no speech-recognition logic reimplemented).

| Lang | Status | Delegates to |
| --- | --- | --- |
| python | implemented (ctypes) | `core/local` C ABI |
| c | header + example (`examples/c_example`) | `core/local` C ABI |
| go | skeleton (thin binding) | `core/local` C ABI (cgo) |
| java | skeleton (thin binding) | `core/local` C ABI (JNI) |
| cpp | skeleton (thin binding) | `core/local` C ABI |
| ts | skeleton (thin binding) | `core/local` C ABI (NAPI) |

See each subfolder's README for the delegation contract.
