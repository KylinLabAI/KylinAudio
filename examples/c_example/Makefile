CC ?= cc
# Point LIBDIR at the staged library (scripts/package.sh puts it in dist/packages/lib).
LIBDIR ?= ../../target/release
CFLAGS += -I../../core/local/include -O2
LDFLAGS += -L$(LIBDIR) -lkylin_asr

all: c_example

c_example: main.c
	$(CC) $(CFLAGS) main.c -o c_example $(LDFLAGS)

clean:
	rm -f c_example

.PHONY: all clean
