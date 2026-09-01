# C++ wrapper (skeleton — thin binding)

**Contract:** an object-oriented C++ facade over `libkylin_asr` (RAII handles for
`KylinVadHandle` / `KylinAsrHandle`). It must **only** delegate to the C ABI; no
recognition logic is reimplemented here.

```cpp
#include "kylin_asr.h"
class Asr {
  KylinAsrHandle* h_;
 public:
  Asr() : h_(kylin_asr_create(nullptr, nullptr)) {}
  ~Asr() { kylin_asr_destroy(h_); }
  // ... delegate to kylin_asr_recognize_stream
};
```

Tracked as a follow-up to the v0.1.0 initial release.
