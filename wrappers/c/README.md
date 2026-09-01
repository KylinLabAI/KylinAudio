# C wrapper

The C ABI *is* the integration surface — there is no "wrapper" layer to write.
Consumers `#include "kylin_asr.h"` and link `libkylin_asr`.

- Header: `core/local/include/kylin_asr.h`
- Symbols: `kylin_vad_*` (VAD), `kylin_asr_*` (ASR + combined pipeline)
- Example: `examples/c_example/`

This folder is a placeholder; the real C usage lives in the example above.
