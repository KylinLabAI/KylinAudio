# C / C++ wrapper

Thin binding over `libkylin_asr` via the public C header
[`core/local/include/kylin_asr.h`](../../core/local/include/kylin_asr.h). No
recognition logic is reimplemented — every call delegates to the C ABI.

The C and C++ bindings live together here (one thin package, kylin-sdk-architecture
§4). `example.c` is a plain-C program; `example.cpp` wraps the same symbols in a
small RAII class.

## Build (unix)

```sh
cc example.c -lkylin_asr -o kylin_asr_example        # requires libkylin_asr on the linker path
# or point at the staged binary:
cc example.c "$(KYLINASR_LIB)" -o kylin_asr_example
g++ example.cpp "$(KYLIN_ASR_LIB)" -o kylin_asr_example_cpp
```

Set `KYLINASR_LIB` to the staged `build/<platform>/<config>/bin/libkylin_asr.*`
(or a `vendor/`-pulled binary), or install the cdylib system-wide.

## Layout (kylin-sdk-architecture §4 / §9)

```
cpp/
  README.md
  include/kylin_asr.h   # symlink/copy of the public C ABI contract (the ONLY stable boundary)
  example.c            # plain-C thin example
  example.cpp          # RAII C++ thin example
```
