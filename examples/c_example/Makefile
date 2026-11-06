CC ?= cc

# The native library is staged by `scripts/build.py` into
# build/<platform>/<config>/stage/lib — build/ is the ONE artifact root
# (OutputFolder §0 / §9), so the default below resolves the host platform's
# release stage dir. Override LIBDIR when you built a different platform/config:
#   make LIBDIR=../../build/ios-arm64/release/stage/lib
HOST_OS := $(shell uname -s | tr '[:upper:]' '[:lower:]')
ifeq ($(HOST_OS),darwin)
  HOST_ARCH := $(shell uname -m)
  PLATFORM := $(if $(filter arm64 aarch64,$(HOST_ARCH)),darwin-arm64,darwin-x64)
else ifeq ($(HOST_OS),linux)
  PLATFORM := linux-x64
else
  PLATFORM := windows-x64
endif
LIBDIR ?= ../../build/$(PLATFORM)/release/stage/lib

CFLAGS += -I../../core/local/include -O2
LDFLAGS += -L$(LIBDIR) -lkylin_audio

all: c_example

c_example: main.c
	$(CC) $(CFLAGS) main.c -o c_example $(LDFLAGS)

clean:
	rm -f c_example

.PHONY: all clean
