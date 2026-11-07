# C / C++ wrapper

Thin binding over `libkylin_audio` via the public C header
[`core/local/include/kylin_audio.h`](../../core/local/include/kylin_audio.h). No
recognition logic is reimplemented — every call delegates to the C ABI.

The C and C++ bindings live together here (one thin package, kylin-sdk-architecture
§4). `example.c` is a plain-C program; `example.cpp` wraps the same symbols in a
small RAII class.

## Build (unix)

```sh
cc example.c -lkylin_audio -o kylin_audio_example        # requires libkylin_audio on the linker path
# or point at the staged binary:
cc example.c "$(KYLINAUDIO_LIB)" -o kylin_audio_example
g++ example.cpp "$(KYLINAUDIO_LIB)" -o kylin_audio_example_cpp
```

Set `KYLINAUDIO_LIB` to the staged `build/<platform>/<config>/bin/libkylin_audio.*`
(or a `vendor/`-pulled binary), or install the cdylib system-wide.

## Layout (kylin-sdk-architecture §4 / §9)

```
cpp/
  README.md
  include/kylin_audio.h   # symlink/copy of the public C ABI contract (the ONLY stable boundary)
  example.c            # plain-C thin example
  example.cpp          # RAII C++ thin example
```
