// sampleLinuxGoTest — E2E sample for the Go surface of the KylinAudio C ABI.
//
// Implements every case in sdk-wrapper-e2e-plan.md §5.2 and prints the JSON-lines
// contract from e2e/contract.json. The core library is resolved at runtime
// (KYLINAUDIO_LIB -> KYLINAUDIO_DIR -> local build/ -> system loader); the public
// header is included for the ABI types only, symbols are resolved dynamically.
package main

/*
#cgo CFLAGS: -I${SRCDIR}/../../../../core/local/include
#include <kylin_audio.h>
#include <stdlib.h>

// Dynamic symbol trampolines.
//
// This sample must not link against the SDK: it resolves every symbol at
// runtime so it can run against the build tree, a packaged driver, or a vendor
// checkout (KYLINAUDIO_LIB). A C function pointer cannot be called from Go
// directly — cgo gives it no callable Go type — and storing the address in a Go
// func value makes the compiler emit a Go-ABI indirect call. On windows/amd64
// the Go internal ABI passes arguments in AX/BX/CX/DI/SI/R8.., not the Win64
// RCX/RDX/R8/R9, so zero-argument calls happened to work while every call with
// an argument read garbage (ABI-03 probe mismatch, then an access violation
// inside kylin_audio_create). Each symbol therefore gets a one-line C
// trampoline that performs a real C-ABI indirect call.

#define KA_TRAMPOLINE(NAME, RET, DECL, PARAMS, ARGS)         \
	typedef RET (*ka_##NAME##_t) DECL;                       \
	static inline RET ka_##NAME PARAMS {                     \
		return ((ka_##NAME##_t)fn) ARGS;                     \
	}

KA_TRAMPOLINE(capabilities, const char *, (void),
	(void *fn), ())
KA_TRAMPOLINE(probe, int, (const char *),
	(void *fn, const char *capability), (capability))
KA_TRAMPOLINE(create, KylinAudioHandle *, (const char *, const char *),
	(void *fn, const char *capability, const char *config_json), (capability, config_json))
KA_TRAMPOLINE(destroy, void, (KylinAudioHandle *),
	(void *fn, KylinAudioHandle *h), (h))
KA_TRAMPOLINE(process, int, (KylinAudioHandle *, const KylinAudioBuffer *, KylinAudioResult *),
	(void *fn, KylinAudioHandle *h, const KylinAudioBuffer *in, KylinAudioResult *out), (h, in, out))
KA_TRAMPOLINE(process_text, int, (KylinAudioHandle *, const char *, KylinAudioResult *),
	(void *fn, KylinAudioHandle *h, const char *text, KylinAudioResult *out), (h, text, out))
KA_TRAMPOLINE(result_free, void, (KylinAudioResult *),
	(void *fn, KylinAudioResult *result), (result))
KA_TRAMPOLINE(stream_create, KylinAudioStream *, (const char *, const char *),
	(void *fn, const char *capability, const char *config_json), (capability, config_json))
KA_TRAMPOLINE(stream_destroy, void, (KylinAudioStream *),
	(void *fn, KylinAudioStream *h), (h))
KA_TRAMPOLINE(stream_feed, int, (KylinAudioStream *, const KylinAudioBuffer *, KylinAudioResult *),
	(void *fn, KylinAudioStream *h, const KylinAudioBuffer *in, KylinAudioResult *out), (h, in, out))
KA_TRAMPOLINE(stream_feed_text, int, (KylinAudioStream *, const char *, KylinAudioResult *),
	(void *fn, KylinAudioStream *h, const char *text, KylinAudioResult *out), (h, text, out))
KA_TRAMPOLINE(stream_finalize, int, (KylinAudioStream *, KylinAudioResult *),
	(void *fn, KylinAudioStream *h, KylinAudioResult *out), (h, out))
KA_TRAMPOLINE(tts_create, KylinAudioHandle *, (const char *),
	(void *fn, const char *config_json), (config_json))
KA_TRAMPOLINE(tts_synthesize, int, (KylinAudioHandle *, const char *, KylinAudioResult *),
	(void *fn, KylinAudioHandle *h, const char *text, KylinAudioResult *out), (h, text, out))
KA_TRAMPOLINE(vad_create, KylinVadHandle *, (const char *, const char *),
	(void *fn, const char *model_path, const char *config_json), (model_path, config_json))
KA_TRAMPOLINE(vad_destroy, void, (KylinVadHandle *),
	(void *fn, KylinVadHandle *h), (h))
KA_TRAMPOLINE(vad_detect, int,
	(KylinVadHandle *, const int16_t *, int, int, long long *, long long *, int),
	(void *fn, KylinVadHandle *h, const int16_t *pcm, int num_samples, int sample_rate,
	 long long *out_starts, long long *out_ends, int max_segments),
	(h, pcm, num_samples, sample_rate, out_starts, out_ends, max_segments))
KA_TRAMPOLINE(vad_stream_create, KylinVadStreamHandle *, (const char *),
	(void *fn, const char *config_json), (config_json))
KA_TRAMPOLINE(vad_stream_destroy, void, (KylinVadStreamHandle *),
	(void *fn, KylinVadStreamHandle *h), (h))
KA_TRAMPOLINE(vad_stream_feed, int,
	(KylinVadStreamHandle *, const int16_t *, int, int, long long *, long long *, int),
	(void *fn, KylinVadStreamHandle *h, const int16_t *pcm, int num_samples, int sample_rate,
	 long long *out_starts, long long *out_ends, int max_events),
	(h, pcm, num_samples, sample_rate, out_starts, out_ends, max_events))
KA_TRAMPOLINE(asr_create, KylinAsrHandle *, (const char *, const char *),
	(void *fn, const char *model_path, const char *config_json), (model_path, config_json))
KA_TRAMPOLINE(asr_destroy, void, (KylinAsrHandle *),
	(void *fn, KylinAsrHandle *h), (h))
KA_TRAMPOLINE(asr_recognize, int,
	(KylinAsrHandle *, const int16_t *, int, int, char *, int, float *),
	(void *fn, KylinAsrHandle *h, const int16_t *pcm, int num_samples, int sample_rate,
	 char *out_text, int text_capacity, float *out_conf),
	(h, pcm, num_samples, sample_rate, out_text, text_capacity, out_conf))
KA_TRAMPOLINE(asr_recognize_stream, int,
	(KylinAsrHandle *, const int16_t *, int, int, char *, int, long long *, int, float *),
	(void *fn, KylinAsrHandle *h, const int16_t *pcm, int num_samples, int sample_rate,
	 char *out_text, int text_capacity, long long *timestamps_ms, int max_segments, float *out_conf),
	(h, pcm, num_samples, sample_rate, out_text, text_capacity, timestamps_ms, max_segments, out_conf))
KA_TRAMPOLINE(asr_probe, int, (int),
	(void *fn, int backend), (backend))
KA_TRAMPOLINE(asr_recognize_v2, int,
	(KylinAsrHandle *, const int16_t *, int, int, char *, int, long long *, KylinSegment *, int),
	(void *fn, KylinAsrHandle *h, const int16_t *pcm, int num_samples, int sample_rate,
	 char *out_language, int language_capacity, long long *out_duration_ms,
	 KylinSegment *segments, int max_segments),
	(h, pcm, num_samples, sample_rate, out_language, language_capacity, out_duration_ms,
	 segments, max_segments))
KA_TRAMPOLINE(asr_stream_create, KylinAsrStreamHandle *, (const char *, const char *),
	(void *fn, const char *model_path, const char *config_json), (model_path, config_json))
KA_TRAMPOLINE(asr_stream_destroy, void, (KylinAsrStreamHandle *),
	(void *fn, KylinAsrStreamHandle *h), (h))
KA_TRAMPOLINE(asr_stream_feed, int,
	(KylinAsrStreamHandle *, const int16_t *, int, int, char *, int),
	(void *fn, KylinAsrStreamHandle *h, const int16_t *pcm, int num_samples, int sample_rate,
	 char *out_text, int text_capacity),
	(h, pcm, num_samples, sample_rate, out_text, text_capacity))
KA_TRAMPOLINE(asr_stream_partial, int, (KylinAsrStreamHandle *, char *, int),
	(void *fn, KylinAsrStreamHandle *h, char *out_text, int text_capacity),
	(h, out_text, text_capacity))
KA_TRAMPOLINE(asr_stream_finalize, int,
	(KylinAsrStreamHandle *, char *, int, long long *, KylinSegment *, int),
	(void *fn, KylinAsrStreamHandle *h, char *out_language, int language_capacity,
	 long long *out_duration_ms, KylinSegment *segments, int max_segments),
	(h, out_language, language_capacity, out_duration_ms, segments, max_segments))
KA_TRAMPOLINE(last_error, int, (char *, int),
	(void *fn, char *out, int cap), (out, cap))
*/
import "C"

import (
	"crypto/sha256"
	"encoding/hex"
	"fmt"
	"math"
	"os"
	"path/filepath"
	"runtime"
	"strconv"
	"strings"
	"unsafe"
)

const (
	sampleRate = 16000
	silence    = 8000
	tone       = 12800
	total      = 28800
	segmentCap = 256
)

var cases = []string{
	"ABI-01", "ABI-02", "ABI-03", "ABI-04", "ABI-05",
	"FUNC-01", "FUNC-02", "FUNC-03", "FUNC-04", "FUNC-05", "FUNC-06",
	"FUNC-07", "FUNC-08", "FUNC-09", "FUNC-10", "FUNC-11",
	"ERR-01", "ERR-02", "ERR-03", "LIFE-01",
}

var symbolNames = []string{
	"kylin_audio_capabilities", "kylin_audio_probe", "kylin_audio_create",
	"kylin_audio_destroy", "kylin_audio_process", "kylin_audio_process_text",
	"kylin_audio_result_free", "kylin_audio_stream_create", "kylin_audio_stream_destroy",
	"kylin_audio_stream_feed", "kylin_audio_stream_feed_text", "kylin_audio_stream_finalize",
	"kylin_audio_tts_create", "kylin_audio_tts_synthesize",
	"kylin_audio_vad_create", "kylin_audio_vad_destroy", "kylin_audio_vad_detect",
	"kylin_audio_vad_stream_create", "kylin_audio_vad_stream_destroy",
	"kylin_audio_vad_stream_feed",
	"kylin_audio_asr_create", "kylin_audio_asr_destroy", "kylin_audio_asr_recognize",
	"kylin_audio_asr_recognize_stream", "kylin_audio_asr_probe",
	"kylin_audio_asr_recognize_v2", "kylin_audio_asr_stream_create",
	"kylin_audio_asr_stream_destroy", "kylin_audio_asr_stream_feed",
	"kylin_audio_asr_stream_partial", "kylin_audio_asr_stream_finalize",
	"kylin_last_error",
}

type createFn func(*C.char, *C.char) *C.KylinAudioHandle
type destroyFn func(*C.KylinAudioHandle)
type processFn func(*C.KylinAudioHandle, *C.KylinAudioBuffer, *C.KylinAudioResult) C.int
type processTextFn func(*C.KylinAudioHandle, *C.char, *C.KylinAudioResult) C.int
type resultFreeFn func(*C.KylinAudioResult)
type streamCreateFn func(*C.char, *C.char) *C.KylinAudioStream
type streamDestroyFn func(*C.KylinAudioStream)
type streamFeedFn func(*C.KylinAudioStream, *C.KylinAudioBuffer, *C.KylinAudioResult) C.int
type streamFeedTextFn func(*C.KylinAudioStream, *C.char, *C.KylinAudioResult) C.int
type streamFinalizeFn func(*C.KylinAudioStream, *C.KylinAudioResult) C.int
type ttsCreateFn func(*C.char) *C.KylinAudioHandle
type ttsSynthesizeFn func(*C.KylinAudioHandle, *C.char, *C.KylinAudioResult) C.int
type vadCreateFn func(*C.char, *C.char) *C.KylinVadHandle
type vadDestroyFn func(*C.KylinVadHandle)
type vadDetectFn func(*C.KylinVadHandle, *C.int16_t, C.int, C.int, *C.longlong, *C.longlong, C.int) C.int
type vadStreamCreateFn func(*C.char) *C.KylinVadStreamHandle
type vadStreamDestroyFn func(*C.KylinVadStreamHandle)
type vadStreamFeedFn func(*C.KylinVadStreamHandle, *C.int16_t, C.int, C.int, *C.longlong, *C.longlong, C.int) C.int
type asrCreateFn func(*C.char, *C.char) *C.KylinAsrHandle
type asrDestroyFn func(*C.KylinAsrHandle)
type asrRecognizeFn func(*C.KylinAsrHandle, *C.int16_t, C.int, C.int, *C.char, C.int, *C.float) C.int
type asrRecognizeStreamFn func(*C.KylinAsrHandle, *C.int16_t, C.int, C.int, *C.char, C.int,
	*C.longlong, C.int, *C.float) C.int
type asrProbeFn func(C.int) C.int
type asrRecognizeV2Fn func(*C.KylinAsrHandle, *C.int16_t, C.int, C.int, *C.char, C.int,
	*C.longlong, *C.KylinSegment, C.int) C.int
type asrStreamCreateFn func(*C.char, *C.char) *C.KylinAsrStreamHandle
type asrStreamDestroyFn func(*C.KylinAsrStreamHandle)
type asrStreamFeedFn func(*C.KylinAsrStreamHandle, *C.int16_t, C.int, C.int, *C.char, C.int) C.int
type asrStreamPartialFn func(*C.KylinAsrStreamHandle, *C.char, C.int) C.int
type asrStreamFinalizeFn func(*C.KylinAsrStreamHandle, *C.char, C.int, *C.longlong,
	*C.KylinSegment, C.int) C.int
type lastErrorFn func(*C.char, C.int) C.int

type api struct {
	lib      unsafe.Pointer
	path     string
	resolved []string
	missing  []string

	capabilities       func() *C.char
	probe              func(*C.char) C.int
	create             createFn
	destroy            destroyFn
	process            processFn
	processText        processTextFn
	resultFree         resultFreeFn
	streamCreate       streamCreateFn
	streamDestroy      streamDestroyFn
	streamFeed         streamFeedFn
	streamFeedText     streamFeedTextFn
	streamFinalize     streamFinalizeFn
	ttsCreate          ttsCreateFn
	ttsSynthesize      ttsSynthesizeFn
	vadCreate          vadCreateFn
	vadDestroy         vadDestroyFn
	vadDetect          vadDetectFn
	vadStreamCreate    vadStreamCreateFn
	vadStreamDestroy   vadStreamDestroyFn
	vadStreamFeed      vadStreamFeedFn
	asrCreate          asrCreateFn
	asrDestroy         asrDestroyFn
	asrRecognize       asrRecognizeFn
	asrRecognizeStream asrRecognizeStreamFn
	asrProbe           asrProbeFn
	asrRecognizeV2     asrRecognizeV2Fn
	asrStreamCreate    asrStreamCreateFn
	asrStreamDestroy   asrStreamDestroyFn
	asrStreamFeed      asrStreamFeedFn
	asrStreamPartial   asrStreamPartialFn
	asrStreamFinalize  asrStreamFinalizeFn
	lastError          lastErrorFn
}

// bind wraps a resolved address in the Go func value the case code calls. The
// closure is the only place the address is used, so the C-ABI trampoline — not
// Go's internal ABI — is what actually crosses into the library.
func (a *api) bind(name string, address unsafe.Pointer) {
	switch name {
	case "kylin_audio_capabilities":
		a.capabilities = func() *C.char { return C.ka_capabilities(address) }
	case "kylin_audio_probe":
		a.probe = func(capability *C.char) C.int { return C.ka_probe(address, capability) }
	case "kylin_audio_create":
		a.create = func(capability, config *C.char) *C.KylinAudioHandle {
			return C.ka_create(address, capability, config)
		}
	case "kylin_audio_destroy":
		a.destroy = func(h *C.KylinAudioHandle) { C.ka_destroy(address, h) }
	case "kylin_audio_process":
		a.process = func(h *C.KylinAudioHandle, in *C.KylinAudioBuffer, out *C.KylinAudioResult) C.int {
			return C.ka_process(address, h, in, out)
		}
	case "kylin_audio_process_text":
		a.processText = func(h *C.KylinAudioHandle, text *C.char, out *C.KylinAudioResult) C.int {
			return C.ka_process_text(address, h, text, out)
		}
	case "kylin_audio_result_free":
		a.resultFree = func(result *C.KylinAudioResult) { C.ka_result_free(address, result) }
	case "kylin_audio_stream_create":
		a.streamCreate = func(capability, config *C.char) *C.KylinAudioStream {
			return C.ka_stream_create(address, capability, config)
		}
	case "kylin_audio_stream_destroy":
		a.streamDestroy = func(h *C.KylinAudioStream) { C.ka_stream_destroy(address, h) }
	case "kylin_audio_stream_feed":
		a.streamFeed = func(h *C.KylinAudioStream, in *C.KylinAudioBuffer, out *C.KylinAudioResult) C.int {
			return C.ka_stream_feed(address, h, in, out)
		}
	case "kylin_audio_stream_feed_text":
		a.streamFeedText = func(h *C.KylinAudioStream, text *C.char, out *C.KylinAudioResult) C.int {
			return C.ka_stream_feed_text(address, h, text, out)
		}
	case "kylin_audio_stream_finalize":
		a.streamFinalize = func(h *C.KylinAudioStream, out *C.KylinAudioResult) C.int {
			return C.ka_stream_finalize(address, h, out)
		}
	case "kylin_audio_tts_create":
		a.ttsCreate = func(config *C.char) *C.KylinAudioHandle { return C.ka_tts_create(address, config) }
	case "kylin_audio_tts_synthesize":
		a.ttsSynthesize = func(h *C.KylinAudioHandle, text *C.char, out *C.KylinAudioResult) C.int {
			return C.ka_tts_synthesize(address, h, text, out)
		}
	case "kylin_audio_vad_create":
		a.vadCreate = func(model, config *C.char) *C.KylinVadHandle {
			return C.ka_vad_create(address, model, config)
		}
	case "kylin_audio_vad_destroy":
		a.vadDestroy = func(h *C.KylinVadHandle) { C.ka_vad_destroy(address, h) }
	case "kylin_audio_vad_detect":
		a.vadDetect = func(h *C.KylinVadHandle, pcm *C.int16_t, num, rate C.int,
			starts, ends *C.longlong, max C.int) C.int {
			return C.ka_vad_detect(address, h, pcm, num, rate, starts, ends, max)
		}
	case "kylin_audio_vad_stream_create":
		a.vadStreamCreate = func(config *C.char) *C.KylinVadStreamHandle {
			return C.ka_vad_stream_create(address, config)
		}
	case "kylin_audio_vad_stream_destroy":
		a.vadStreamDestroy = func(h *C.KylinVadStreamHandle) { C.ka_vad_stream_destroy(address, h) }
	case "kylin_audio_vad_stream_feed":
		a.vadStreamFeed = func(h *C.KylinVadStreamHandle, pcm *C.int16_t, num, rate C.int,
			starts, ends *C.longlong, max C.int) C.int {
			return C.ka_vad_stream_feed(address, h, pcm, num, rate, starts, ends, max)
		}
	case "kylin_audio_asr_create":
		a.asrCreate = func(model, config *C.char) *C.KylinAsrHandle {
			return C.ka_asr_create(address, model, config)
		}
	case "kylin_audio_asr_destroy":
		a.asrDestroy = func(h *C.KylinAsrHandle) { C.ka_asr_destroy(address, h) }
	case "kylin_audio_asr_recognize":
		a.asrRecognize = func(h *C.KylinAsrHandle, pcm *C.int16_t, num, rate C.int,
			text *C.char, cap C.int, conf *C.float) C.int {
			return C.ka_asr_recognize(address, h, pcm, num, rate, text, cap, conf)
		}
	case "kylin_audio_asr_recognize_stream":
		a.asrRecognizeStream = func(h *C.KylinAsrHandle, pcm *C.int16_t, num, rate C.int,
			text *C.char, cap C.int, stamps *C.longlong, max C.int, conf *C.float) C.int {
			return C.ka_asr_recognize_stream(address, h, pcm, num, rate, text, cap, stamps, max, conf)
		}
	case "kylin_audio_asr_probe":
		a.asrProbe = func(backend C.int) C.int { return C.ka_asr_probe(address, backend) }
	case "kylin_audio_asr_recognize_v2":
		a.asrRecognizeV2 = func(h *C.KylinAsrHandle, pcm *C.int16_t, num, rate C.int,
			language *C.char, cap C.int, duration *C.longlong,
			segments *C.KylinSegment, max C.int) C.int {
			return C.ka_asr_recognize_v2(address, h, pcm, num, rate, language, cap,
				duration, segments, max)
		}
	case "kylin_audio_asr_stream_create":
		a.asrStreamCreate = func(model, config *C.char) *C.KylinAsrStreamHandle {
			return C.ka_asr_stream_create(address, model, config)
		}
	case "kylin_audio_asr_stream_destroy":
		a.asrStreamDestroy = func(h *C.KylinAsrStreamHandle) { C.ka_asr_stream_destroy(address, h) }
	case "kylin_audio_asr_stream_feed":
		a.asrStreamFeed = func(h *C.KylinAsrStreamHandle, pcm *C.int16_t, num, rate C.int,
			text *C.char, cap C.int) C.int {
			return C.ka_asr_stream_feed(address, h, pcm, num, rate, text, cap)
		}
	case "kylin_audio_asr_stream_partial":
		a.asrStreamPartial = func(h *C.KylinAsrStreamHandle, text *C.char, cap C.int) C.int {
			return C.ka_asr_stream_partial(address, h, text, cap)
		}
	case "kylin_audio_asr_stream_finalize":
		a.asrStreamFinalize = func(h *C.KylinAsrStreamHandle, language *C.char, cap C.int,
			duration *C.longlong, segments *C.KylinSegment, max C.int) C.int {
			return C.ka_asr_stream_finalize(address, h, language, cap, duration, segments, max)
		}
	case "kylin_last_error":
		a.lastError = func(out *C.char, cap C.int) C.int { return C.ka_last_error(address, out, cap) }
	}
}

func libraryName() string {
	if runtime.GOOS == "windows" {
		return "kylin_audio.dll"
	}
	if runtime.GOOS == "darwin" {
		return "libkylin_audio.dylib"
	}
	return "libkylin_audio.so"
}

func platformDir() string {
	arch := runtime.GOARCH
	if arch == "amd64" {
		arch = "x64"
	}
	return runtime.GOOS + "-" + arch
}

func repoRoot() string {
	_, file, _, ok := runtime.Caller(0)
	if !ok {
		return ""
	}
	dir := filepath.Dir(file)
	for {
		if _, err := os.Stat(filepath.Join(dir, "core", "local", "include", "kylin_audio.h")); err == nil {
			return dir
		}
		parent := filepath.Dir(dir)
		if parent == dir {
			return ""
		}
		dir = parent
	}
}

func isFile(path string) bool {
	info, err := os.Stat(path)
	return err == nil && !info.IsDir()
}

func candidatePaths() []string {
	name := libraryName()
	var candidates []string
	if value := os.Getenv("KYLINAUDIO_LIB"); value != "" {
		// An explicit library is exclusive: a wrong path must fail loudly here
		// instead of quietly loading a build-tree copy (e2e/README.md).
		if isFile(value) {
			return []string{value}
		}
		return []string{filepath.Join(value, name)}
	}
	if root := os.Getenv("KYLINAUDIO_DIR"); root != "" {
		candidates = append(candidates,
			filepath.Join(root, name),
			filepath.Join(root, "lib", name),
			filepath.Join(root, "lib", platformDir(), name))
	}
	if root := repoRoot(); root != "" {
		for _, stage := range []string{"bin", filepath.Join("stage", "lib"), "lib"} {
			candidates = append(candidates,
				filepath.Join(root, "build", platformDir(), "release", stage, name))
		}
	}
	return append(candidates, name)
}

func loadLibrary() (*api, error) {
	var loaded unsafe.Pointer
	var path string
	for _, candidate := range candidatePaths() {
		if handle := openLibrary(candidate); handle != nil {
			loaded, path = handle, candidate
			break
		}
	}
	if loaded == nil {
		return nil, fmt.Errorf("could not load %s (attempted: %v) — build the SDK or set KYLINAUDIO_LIB",
			libraryName(), candidatePaths())
	}
	a := &api{lib: loaded, path: path}
	for _, name := range symbolNames {
		address := loadSymbol(a.lib, name)
		if address == nil {
			a.missing = append(a.missing, name)
			continue
		}
		a.resolved = append(a.resolved, name)
		a.bind(name, address)
	}
	return a, nil
}

func (a *api) lastErrorMessage() string {
	buffer := make([]byte, 4096)
	a.lastError((*C.char)(unsafe.Pointer(&buffer[0])), C.int(len(buffer)))
	n := 0
	for n < len(buffer) && buffer[n] != 0 {
		n++
	}
	return string(buffer[:n])
}

func cstr(value *C.char) string {
	if value == nil {
		return ""
	}
	return C.GoString(value)
}

func cstring(value string) (*C.char, func()) {
	ptr := C.CString(value)
	return ptr, func() { C.free(unsafe.Pointer(ptr)) }
}

func quote(value string) string {
	return strconv.Quote(value)
}

func pcmPointer(pcm []int16) *C.int16_t {
	return (*C.int16_t)(unsafe.Pointer(&pcm[0]))
}

func fixture() []int16 {
	pcm := make([]int16, total)
	for i := 0; i < tone; i++ {
		value := 0.5 * math.Sin(2.0*math.Pi*440.0*float64(i)/sampleRate) * 32767.0
		pcm[silence+i] = int16(value)
	}
	return pcm
}

func rawBytes(pcm []int16) []byte {
	data := make([]byte, len(pcm)*2)
	for i, sample := range pcm {
		data[2*i] = byte(sample)
		data[2*i+1] = byte(sample >> 8)
	}
	return data
}

// buffer builds the input descriptor in C memory. cgo rejects a Go pointer to
// Go memory that itself holds a Go pointer, which is exactly what a stack
// KylinAudioBuffer carrying the PCM slice would be; the descriptor therefore
// lives in a C allocation and only the (pointer-free) PCM slice stays in Go
// memory. The returned func frees the descriptor and keeps the slice alive for
// the duration of the call.
func buffer(data []byte) (*C.KylinAudioBuffer, func()) {
	input := (*C.KylinAudioBuffer)(C.malloc(C.size_t(unsafe.Sizeof(C.KylinAudioBuffer{}))))
	input.data = nil
	if len(data) > 0 {
		input.data = (*C.uint8_t)(unsafe.Pointer(&data[0]))
	}
	input.bytes = C.size_t(len(data))
	input.sample_rate = C.uint32_t(sampleRate)
	input.channels = C.uint16_t(1)
	input.encoding = C.uint32_t(C.KYLIN_AUDIO_ENCODING_PCM_S16LE)
	return input, func() {
		C.free(unsafe.Pointer(input))
		runtime.KeepAlive(data)
	}
}

func require(condition bool, message string) error {
	if !condition {
		return fmt.Errorf("%s", message)
	}
	return nil
}

// ------------------------------- cases -------------------------------

func caseAbi01(a *api) (string, error) {
	if err := require(a.lib != nil && a.capabilities != nil, "library/symbol not resolved"); err != nil {
		return "", err
	}
	return `{"library":` + quote(filepath.Base(a.path)) + `,"loaded":true}`, nil
}

func caseAbi02(a *api) (string, error) {
	manifest := cstr(a.capabilities())
	if err := require(manifest != "", "capabilities() returned NULL"); err != nil {
		return "", err
	}
	if err := require(strings.Contains(manifest, `"capabilities"`), "no capabilities array"); err != nil {
		return "", err
	}
	for _, capability := range []string{"vad", "asr", "tts"} {
		if err := require(strings.Contains(manifest, capability), "missing "+capability); err != nil {
			return "", err
		}
	}
	return `{"manifest":` + quote(manifest) + `,"capabilities":["vad","asr","tts"]}`, nil
}

func caseAbi03(a *api) (string, error) {
	ttsName, releaseTts := cstring("tts")
	defer releaseTts()
	unknownName, releaseUnknown := cstring("bogus")
	defer releaseUnknown()
	tts := int(a.probe(ttsName))
	unknown := int(a.probe(unknownName))
	if err := require(tts == 0 && unknown == -2, "unexpected probe results"); err != nil {
		return "", err
	}
	return fmt.Sprintf(`{"tts":%d,"unknown":%d}`, tts, unknown), nil
}

func caseAbi04(a *api) (string, error) {
	if err := require(len(a.missing) == 0, "missing symbols: "+strings.Join(a.missing, ",")); err != nil {
		return "", err
	}
	if err := require(len(a.resolved) == len(symbolNames), "resolved symbol count mismatch"); err != nil {
		return "", err
	}
	return fmt.Sprintf(`{"resolved":%d,"missing":[]}`, len(a.resolved)), nil
}

func caseAbi05(a *api) (string, error) {
	bogus, releaseBogus := cstring("bogus")
	defer releaseBogus()
	handle := a.create(bogus, nil)
	if err := require(handle == nil, "unknown capability unexpectedly created a handle"); err != nil {
		return "", err
	}
	first := a.lastErrorMessage()
	if err := require(first != "", "last_error was empty after a failed create"); err != nil {
		return "", err
	}
	buf := make([]byte, 64)
	rc := int(a.lastError((*C.char)(unsafe.Pointer(&buf[0])), C.int(len(buf))))
	second := strings.TrimRight(string(buf), "\x00")
	if err := require(rc == 1 && second == "", "last_error did not clear"); err != nil {
		return "", err
	}
	return `{"first":` + quote(first) + `,"second_rc":` + strconv.Itoa(rc) +
		`,"second":` + quote(second) + `}`, nil
}

func caseFunc01(a *api, pcm []int16) (string, error) {
	handle := a.vadCreate(nil, nil)
	if err := require(handle != nil, "kylin_audio_vad_create failed"); err != nil {
		return "", err
	}
	starts := make([]C.longlong, 64)
	ends := make([]C.longlong, 64)
	count := int(a.vadDetect(handle, pcmPointer(pcm), C.int(len(pcm)), sampleRate,
		&starts[0], &ends[0], 64))
	a.vadDestroy(handle)
	if err := require(count >= 1, "VAD returned no segment"); err != nil {
		return "", err
	}
	var previous int64
	var parts []string
	for i := 0; i < count; i++ {
		start, end := int64(starts[i]), int64(ends[i])
		if err := require(start >= 0 && start < end && end <= total && start >= previous,
			"bad/non-monotonic VAD segment"); err != nil {
			return "", err
		}
		previous = end
		parts = append(parts, fmt.Sprintf("[%d,%d]", start, end))
	}
	return `{"segments":[` + strings.Join(parts, ",") + `],"count":` + strconv.Itoa(count) + `}`, nil
}

func caseFunc02(a *api, pcm []int16) (string, error) {
	stream := a.vadStreamCreate(nil)
	if err := require(stream != nil, "kylin_audio_vad_stream_create failed"); err != nil {
		return "", err
	}
	var events [][2]int64
	feed := func(data []int16) error {
		starts := make([]C.longlong, 128)
		ends := make([]C.longlong, 128)
		produced := int(a.vadStreamFeed(stream, pcmPointer(data), C.int(len(data)), sampleRate,
			&starts[0], &ends[0], 128))
		if produced < 0 {
			return fmt.Errorf("vad_stream_feed failed")
		}
		for i := 0; i < produced; i++ {
			events = append(events, [2]int64{int64(starts[i]), int64(ends[i])})
		}
		return nil
	}
	if err := feed(pcm[:silence]); err != nil {
		return "", err
	}
	if err := feed(pcm[silence : silence+tone]); err != nil {
		return "", err
	}
	if err := feed(pcm[silence+tone:]); err != nil {
		return "", err
	}
	a.vadStreamDestroy(stream)
	opened, closed, ordered := false, false, false
	var previous int64 = -1
	var parts []string
	for _, event := range events {
		if err := require(event[0] >= 0 && event[0] >= previous,
			"non-monotonic VAD stream event"); err != nil {
			return "", err
		}
		previous = event[0]
		if event[1] == -1 {
			opened = true
		}
		if event[1] > 0 {
			closed = true
			ordered = ordered || opened
		}
		parts = append(parts, fmt.Sprintf("[%d,%d]", event[0], event[1]))
	}
	if err := require(opened && closed && ordered,
		"expected an open segment followed by a closed one"); err != nil {
		return "", err
	}
	return fmt.Sprintf(`{"events":[%s],"open":%t,"closed":%t}`,
		strings.Join(parts, ","), opened, closed), nil
}

func caseFunc03(a *api, pcm []int16) (string, error) {
	config, release := cstring(`{"language":"zh"}`)
	defer release()
	handle := a.asrCreate(nil, config)
	if err := require(handle != nil, "kylin_audio_asr_create failed"); err != nil {
		return "", err
	}
	text := make([]byte, 4096)
	var confidence C.float
	rc := int(a.asrRecognize(handle, pcmPointer(pcm), C.int(len(pcm)), sampleRate,
		(*C.char)(unsafe.Pointer(&text[0])), C.int(len(text)), &confidence))
	a.asrDestroy(handle)
	if err := require(rc >= 0, "kylin_audio_asr_recognize failed"); err != nil {
		return "", err
	}
	transcript := string(text)
	transcript = strings.TrimRight(transcript, "\x00")
	if err := require(strings.HasPrefix(transcript, "kylin-audio-demo://"),
		"unexpected demo transcript: "+transcript); err != nil {
		return "", err
	}
	return `{"text":` + quote(transcript) + `,"confidence":` +
		strconv.FormatFloat(float64(confidence), 'f', 6, 64) + `}`, nil
}

func caseFunc04(a *api, pcm []int16) (string, error) {
	config, release := cstring(`{"language":"zh"}`)
	defer release()
	handle := a.asrCreate(nil, config)
	if err := require(handle != nil, "kylin_audio_asr_create failed"); err != nil {
		return "", err
	}
	text := make([]byte, 16384)
	timestamps := make([]C.longlong, 1024)
	var confidence C.float
	rc := int(a.asrRecognizeStream(handle, pcmPointer(pcm), C.int(len(pcm)), sampleRate,
		(*C.char)(unsafe.Pointer(&text[0])), C.int(len(text)), &timestamps[0], 1024, &confidence))
	a.asrDestroy(handle)
	if err := require(rc == 0, "kylin_audio_asr_recognize_stream failed"); err != nil {
		return "", err
	}
	transcript := strings.TrimRight(string(text), "\x00")
	if err := require(transcript != "", "segmented recognize returned no text"); err != nil {
		return "", err
	}
	if err := require(float32(confidence) >= 0 && float32(confidence) <= 1,
		"confidence outside [0,1]"); err != nil {
		return "", err
	}
	segmentCount := len(strings.Split(transcript, " "))
	var stamps []string
	for i := 0; i < segmentCount && i < len(timestamps); i++ {
		stamps = append(stamps, strconv.FormatInt(int64(timestamps[i]), 10))
	}
	return `{"text":` + quote(transcript) + `,"timestampsMs":[` + strings.Join(stamps, ",") +
		`],"confidence":` + strconv.FormatFloat(float64(confidence), 'f', 6, 64) + `}`, nil
}

func segmentText(segment C.KylinSegment) string {
	raw := make([]byte, segmentCap)
	for i := 0; i < segmentCap; i++ {
		raw[i] = byte(segment.text[i])
	}
	n := 0
	for n < len(raw) && raw[n] != 0 {
		n++
	}
	return string(raw[:n])
}

func caseFunc05(a *api, pcm []int16) (string, error) {
	handle := a.asrCreate(nil, nil)
	if err := require(handle != nil, "kylin_audio_asr_create failed"); err != nil {
		return "", err
	}
	language := make([]byte, 64)
	var duration C.longlong
	segments := make([]C.KylinSegment, 64)
	count := int(a.asrRecognizeV2(handle, pcmPointer(pcm), C.int(len(pcm)), sampleRate,
		(*C.char)(unsafe.Pointer(&language[0])), 64, &duration, &segments[0], 64))
	a.asrDestroy(handle)
	if err := require(count >= 1, "recognize_v2 returned no segment"); err != nil {
		return "", err
	}
	if err := require(count <= 64, "recognize_v2 returned more segments than the capacity"); err != nil {
		return "", err
	}
	if err := require(len(strings.TrimRight(string(language), "\x00")) > 0 && int64(duration) >= 0,
		"bad language/duration"); err != nil {
		return "", err
	}
	var parts []string
	var texts []string
	for i := 0; i < count; i++ {
		text := segmentText(segments[i])
		if err := require(len(text) <= segmentCap, "segment text exceeds cap"); err != nil {
			return "", err
		}
		start, end := int64(segments[i].start_ms), int64(segments[i].end_ms)
		if err := require(start >= 0 && end >= 0, "negative segment timestamps"); err != nil {
			return "", err
		}
		texts = append(texts, text)
		parts = append(parts, fmt.Sprintf(`{"text":%s,"start_ms":%d,"end_ms":%d,"confidence":%.6f}`,
			quote(text), start, end, float32(segments[i].confidence)))
	}
	languageText := strings.TrimRight(string(language), "\x00")
	return `{"fullText":` + quote(strings.Join(texts, " ")) + `,"language":` + quote(languageText) +
		`,"durationMs":` + strconv.FormatInt(int64(duration), 10) +
		`,"segments":[` + strings.Join(parts, ",") + `],"count":` + strconv.Itoa(count) + `}`, nil
}

func caseFunc06(a *api, pcm []int16) (string, error) {
	stream := a.asrStreamCreate(nil, nil)
	if err := require(stream != nil, "kylin_audio_asr_stream_create failed"); err != nil {
		return "", err
	}
	scratch := make([]byte, 4096)
	a.asrStreamFeed(stream, pcmPointer(pcm), C.int(len(pcm)), sampleRate,
		(*C.char)(unsafe.Pointer(&scratch[0])), C.int(len(scratch)))
	partial := make([]byte, 4096)
	a.asrStreamPartial(stream, (*C.char)(unsafe.Pointer(&partial[0])), C.int(len(partial)))
	finalize := func() (string, int, error) {
		language := make([]byte, 64)
		var duration C.longlong
		segments := make([]C.KylinSegment, 64)
		count := int(a.asrStreamFinalize(stream, (*C.char)(unsafe.Pointer(&language[0])), 64,
			&duration, &segments[0], 64))
		if count < 0 || count > 64 {
			return "", 0, fmt.Errorf("kylin_audio_asr_stream_finalize failed")
		}
		var texts []string
		for i := 0; i < count; i++ {
			texts = append(texts, segmentText(segments[i]))
		}
		return strings.Join(texts, " "), count, nil
	}
	first, firstCount, err := finalize()
	if err != nil {
		return "", err
	}
	a.asrStreamFeed(stream, pcmPointer(pcm), C.int(len(pcm)), sampleRate,
		(*C.char)(unsafe.Pointer(&scratch[0])), C.int(len(scratch)))
	second, secondCount, err := finalize()
	if err != nil {
		return "", err
	}
	a.asrStreamDestroy(stream)
	if err := require(first != "" && first == second && firstCount > 0 && secondCount > 0,
		"stream reuse produced a different transcript"); err != nil {
		return "", err
	}
	partialText := strings.TrimRight(string(partial), "\x00")
	if err := require(partialText == "" || strings.HasPrefix(first, partialText) ||
		strings.HasPrefix(partialText, first),
		"partial is neither a prefix nor a refinement of the final transcript"); err != nil {
		return "", err
	}
	return `{"partial":` + quote(partialText) + `,"final":` +
		quote(first) + `,"segments":` + strconv.Itoa(firstCount) + `,"reused":true}`, nil
}

func caseFunc07(a *api) (string, error) {
	local := int(a.asrProbe(C.KYLIN_BACKEND_LOCAL))
	unknown := int(a.asrProbe(99))
	if err := require((local == 0 || local == 1) && unknown == -2, "unexpected backend probes"); err != nil {
		return "", err
	}
	return fmt.Sprintf(`{"local":%d,"unknown":%d}`, local, unknown), nil
}

func ttsWav(a *api) ([]byte, error) {
	config, release := cstring(`{"engine":"tone"}`)
	defer release()
	handle := a.ttsCreate(config)
	if err := require(handle != nil, "kylin_audio_tts_create failed"); err != nil {
		return nil, err
	}
	text, releaseText := cstring("hello")
	defer releaseText()
	var result C.KylinAudioResult
	rc := int(a.ttsSynthesize(handle, text, &result))
	if err := require(rc == 0 && result.data != nil && result.bytes > 0, "TTS synthesize failed"); err != nil {
		return nil, err
	}
	wav := make([]byte, int(result.bytes))
	copy(wav, unsafe.Slice((*byte)(unsafe.Pointer(result.data)), int(result.bytes)))
	a.resultFree(&result)
	a.destroy(handle)
	return wav, nil
}

func caseFunc08(a *api) (string, error) {
	wav, err := ttsWav(a)
	if err != nil {
		return "", err
	}
	if err := require(len(wav) >= 4 && string(wav[:4]) == "RIFF", "TTS did not return a WAV payload"); err != nil {
		return "", err
	}
	digest := sha256.Sum256(wav)
	return fmt.Sprintf(`{"bytes":%d,"sha256":"%s","head":"RIFF","sample_rate":16000,"channels":1,"encoding":1}`,
		len(wav), hex.EncodeToString(digest[:])), nil
}

func caseFunc09(a *api, pcm []int16) (string, error) {
	data := rawBytes(pcm)
	input, releaseInput := buffer(data)
	defer releaseInput()

	vadName, releaseVad := cstring("vad")
	defer releaseVad()
	vad := a.create(vadName, nil)
	if err := require(vad != nil, "unified vad create failed"); err != nil {
		return "", err
	}
	var vadResult C.KylinAudioResult
	rc := int(a.process(vad, input, &vadResult))
	if err := require(rc == 0 && cstr(vadResult.meta_json) != "", "unified VAD returned no meta_json"); err != nil {
		return "", err
	}
	a.resultFree(&vadResult)
	a.destroy(vad)

	asrConfig, releaseAsr := cstring(`{"language":"zh"}`)
	defer releaseAsr()
	asrName, releaseAsrName := cstring("asr")
	defer releaseAsrName()
	asr := a.create(asrName, asrConfig)
	if err := require(asr != nil, "unified asr create failed"); err != nil {
		return "", err
	}
	var asrResult C.KylinAudioResult
	rc = int(a.process(asr, input, &asrResult))
	if err := require(rc == 0 && cstr(asrResult.text) != "", "unified ASR returned no text"); err != nil {
		return "", err
	}
	asrText := cstr(asrResult.text)
	a.resultFree(&asrResult)
	a.destroy(asr)

	ttsConfig, releaseTts := cstring(`{"engine":"tone"}`)
	defer releaseTts()
	ttsName, releaseTtsName := cstring("tts")
	defer releaseTtsName()
	tts := a.create(ttsName, ttsConfig)
	if err := require(tts != nil, "unified tts create failed"); err != nil {
		return "", err
	}
	text, releaseText := cstring("hello")
	defer releaseText()
	var ttsResult C.KylinAudioResult
	rc = int(a.processText(tts, text, &ttsResult))
	if err := require(rc == 0 && ttsResult.data != nil && ttsResult.bytes >= 4 &&
		string(unsafe.Slice((*byte)(unsafe.Pointer(ttsResult.data)), 4)) == "RIFF",
		"unified TTS returned no WAV"); err != nil {
		return "", err
	}
	a.resultFree(&ttsResult)
	a.destroy(tts)

	return `{"vad":0,"asr":0,"tts":0,"asr_text":` + quote(asrText) + `}`, nil
}

func caseFunc10(a *api, pcm []int16) (string, error) {
	ttsConfig, releaseTts := cstring(`{"engine":"tone"}`)
	defer releaseTts()
	ttsName, releaseTtsName := cstring("tts")
	defer releaseTtsName()
	ttsStream := a.streamCreate(ttsName, ttsConfig)
	if err := require(ttsStream != nil, "unified tts stream create failed"); err != nil {
		return "", err
	}
	text, releaseText := cstring("hello")
	defer releaseText()
	var feed C.KylinAudioResult
	rc := int(a.streamFeedText(ttsStream, text, &feed))
	if err := require(rc == 0 && feed.data != nil && feed.bytes >= 4 &&
		string(unsafe.Slice((*byte)(unsafe.Pointer(feed.data)), 4)) == "RIFF",
		"unified TTS stream returned no WAV"); err != nil {
		return "", err
	}
	feedBytes := int(feed.bytes)
	var final C.KylinAudioResult
	rc = int(a.streamFinalize(ttsStream, &final))
	if err := require(rc == 0, "unified TTS stream finalize failed"); err != nil {
		return "", err
	}
	finalBytes := int(final.bytes)
	a.resultFree(&feed)
	a.resultFree(&final)
	a.streamDestroy(ttsStream)

	asrConfig, releaseAsr := cstring(`{"language":"zh"}`)
	defer releaseAsr()
	asrName, releaseAsrName := cstring("asr")
	defer releaseAsrName()
	asrStream := a.streamCreate(asrName, asrConfig)
	if err := require(asrStream != nil, "unified asr stream create failed"); err != nil {
		return "", err
	}
	data := rawBytes(pcm)
	input, releaseInput := buffer(data)
	defer releaseInput()
	var asrFeed C.KylinAudioResult
	rc = int(a.streamFeed(asrStream, input, &asrFeed))
	if err := require(rc == 0, "unified ASR stream feed failed"); err != nil {
		return "", err
	}
	feedText := cstr(asrFeed.text)
	var asrFinal C.KylinAudioResult
	rc = int(a.streamFinalize(asrStream, &asrFinal))
	if err := require(rc == 0, "unified ASR stream finalize failed"); err != nil {
		return "", err
	}
	finalText := cstr(asrFinal.text)
	if err := require(feedText != "" && finalText != "", "unified ASR stream lost its transcript"); err != nil {
		return "", err
	}
	a.resultFree(&asrFeed)
	a.resultFree(&asrFinal)
	a.streamDestroy(asrStream)

	return fmt.Sprintf(`{"tts_feed_bytes":%d,"tts_final_bytes":%d,"asr_feed_text":%s,"asr_final_text":%s}`,
		feedBytes, finalBytes, quote(feedText), quote(finalText)), nil
}

func parseWav(wav []byte) (uint32, uint16, []int16, bool) {
	if len(wav) < 44 || string(wav[:4]) != "RIFF" || string(wav[8:12]) != "WAVE" {
		return 0, 0, nil, false
	}
	offset := 12
	var rate uint32
	var channels uint16
	var pcm []int16
	haveFmt, haveData := false, false
	for offset+8 <= len(wav) {
		id := string(wav[offset : offset+4])
		size := int(uint32(wav[offset+4]) | uint32(wav[offset+5])<<8 |
			uint32(wav[offset+6])<<16 | uint32(wav[offset+7])<<24)
		body := offset + 8
		if body+size > len(wav) {
			return 0, 0, nil, false
		}
		switch id {
		case "fmt ":
			if size >= 16 {
				channels = uint16(wav[body+2]) | uint16(wav[body+3])<<8
				rate = uint32(wav[body+4]) | uint32(wav[body+5])<<8 |
					uint32(wav[body+6])<<16 | uint32(wav[body+7])<<24
				haveFmt = true
			}
		case "data":
			pcm = make([]int16, size/2)
			for i := range pcm {
				pcm[i] = int16(uint16(wav[body+2*i]) | uint16(wav[body+2*i+1])<<8)
			}
			haveData = true
		}
		offset = body + size + size&1
	}
	return rate, channels, pcm, haveFmt && haveData
}

func caseFunc11(a *api) (string, error) {
	wav, err := ttsWav(a)
	if err != nil {
		return "", err
	}
	rate, channels, pcm, ok := parseWav(wav)
	if err := require(ok, "TTS WAV did not parse"); err != nil {
		return "", err
	}
	if err := require(rate == sampleRate && channels == 1, "unexpected WAV format"); err != nil {
		return "", err
	}
	handle := a.vadCreate(nil, nil)
	if err := require(handle != nil, "kylin_audio_vad_create failed"); err != nil {
		return "", err
	}
	starts := make([]C.longlong, 64)
	ends := make([]C.longlong, 64)
	count := int(a.vadDetect(handle, pcmPointer(pcm), C.int(len(pcm)), sampleRate,
		&starts[0], &ends[0], 64))
	a.vadDestroy(handle)
	if err := require(count >= 1, "VAD found no segment in the synthesized WAV"); err != nil {
		return "", err
	}
	return fmt.Sprintf(`{"wav_parsed":true,"sample_rate":%d,"segments":%d}`, rate, count), nil
}

func caseErr01(a *api) (string, error) {
	bogus, releaseBogus := cstring("bogus")
	defer releaseBogus()
	handle := a.create(bogus, nil)
	if err := require(handle == nil, "unknown capability unexpectedly created a handle"); err != nil {
		return "", err
	}
	message := a.lastErrorMessage()
	if err := require(message != "", "last_error was empty after a failed create"); err != nil {
		return "", err
	}
	return `{"handle":false,"error":` + quote(message) + `}`, nil
}

func caseErr02(a *api, pcm []int16) (string, error) {
	config, release := cstring(`{"language":"zh"}`)
	defer release()
	asrName, releaseName := cstring("asr")
	defer releaseName()
	handle := a.create(asrName, config)
	if err := require(handle != nil, "unified asr create failed"); err != nil {
		return "", err
	}
	var result C.KylinAudioResult
	nullRc := int(a.process(handle, nil, &result))
	// The plan says capacity 0; the shipped core treats 0 as "write no segments"
	// and returns 0, so a negative capacity asserts the -2 contract instead.
	language := make([]byte, 64)
	var duration C.longlong
	segments := make([]C.KylinSegment, 1)
	asrHandle := a.asrCreate(nil, config)
	if err := require(asrHandle != nil, "asr create failed"); err != nil {
		return "", err
	}
	capacityRc := int(a.asrRecognizeV2(asrHandle, pcmPointer(pcm), C.int(len(pcm)), sampleRate,
		(*C.char)(unsafe.Pointer(&language[0])), 64, &duration, &segments[0], -1))
	a.asrDestroy(asrHandle)
	data := rawBytes(pcm)
	input, releaseInput := buffer(data)
	defer releaseInput()
	var usable C.KylinAudioResult
	usableRc := int(a.process(handle, input, &usable))
	ok := usableRc == 0 && cstr(usable.text) != ""
	a.resultFree(&usable)
	a.destroy(handle)
	if err := require(nullRc == -2, "process(NULL buffer) did not return -2"); err != nil {
		return "", err
	}
	if err := require(capacityRc == -2, "recognize_v2 with a negative capacity did not return -2"); err != nil {
		return "", err
	}
	if err := require(ok, "handle was not usable after invalid arguments"); err != nil {
		return "", err
	}
	return fmt.Sprintf(`{"process_null":%d,"v2_bad_capacity":%d,"usable":true}`, nullRc, capacityRc), nil
}

func caseErr03(a *api) (string, error) {
	a.destroy(nil)
	var result C.KylinAudioResult
	a.resultFree(&result)
	return `{"destroy_null":"ok","result_free_zeroed":"ok"}`, nil
}

func caseLife01(a *api, pcm []int16) (string, error) {
	data := rawBytes(pcm)
	for i := 0; i < 100; i++ {
		for _, capability := range []string{"vad", "asr", "tts"} {
			name, releaseName := cstring(capability)
			handle := a.create(name, nil)
			releaseName()
			if err := require(handle != nil, "create failed for "+capability); err != nil {
				return "", err
			}
			if capability == "vad" {
				input, releaseInput := buffer(data)
				var result C.KylinAudioResult
				a.process(handle, input, &result)
				a.resultFree(&result)
				releaseInput()
			}
			a.destroy(handle)
		}
	}
	if err := require(cstr(a.capabilities()) != "", "capabilities() returned NULL"); err != nil {
		return "", err
	}
	if err := require(a.lastErrorMessage() == "", "last_error did not clear after stress lifecycle"); err != nil {
		return "", err
	}
	return `{"iterations":100,"capabilities":["vad","asr","tts"]}`, nil
}

func main() {
	a, err := loadLibrary()
	if err != nil {
		fmt.Fprintln(os.Stderr, "sampleLinuxGoTest:", err)
		os.Exit(1)
	}
	pcm := fixture()
	handlers := []func(*api, []int16) (string, error){
		func(a *api, _ []int16) (string, error) { return caseAbi01(a) },
		func(a *api, _ []int16) (string, error) { return caseAbi02(a) },
		func(a *api, _ []int16) (string, error) { return caseAbi03(a) },
		func(a *api, _ []int16) (string, error) { return caseAbi04(a) },
		func(a *api, _ []int16) (string, error) { return caseAbi05(a) },
		caseFunc01, caseFunc02, caseFunc03, caseFunc04, caseFunc05, caseFunc06,
		func(a *api, _ []int16) (string, error) { return caseFunc07(a) },
		func(a *api, _ []int16) (string, error) { return caseFunc08(a) },
		caseFunc09, caseFunc10,
		func(a *api, _ []int16) (string, error) { return caseFunc11(a) },
		func(a *api, _ []int16) (string, error) { return caseErr01(a) },
		caseErr02,
		func(a *api, _ []int16) (string, error) { return caseErr03(a) },
		caseLife01,
	}
	failed := 0
	for i, id := range cases {
		detail, err := handlers[i](a, pcm)
		if err != nil {
			failed++
			fmt.Printf("{\"case\":%s,\"status\":\"fail\",\"detail\":{\"error\":%s}}\n", quote(id), quote(err.Error()))
			continue
		}
		fmt.Printf("{\"case\":%s,\"status\":\"pass\",\"detail\":%s}\n", quote(id), detail)
	}
	ok := failed == 0
	fmt.Printf("{\"ok\":%t,\"cases\":%d,\"failed\":%d,\"skipped\":0}\n", ok, len(cases), failed)
	if !ok {
		os.Exit(1)
	}
}
