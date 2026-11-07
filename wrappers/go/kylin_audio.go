// Thin Go binding for libkylin_audio (KylinAudio C ABI) via cgo.
//
// kylin-sdk-architecture.md §4: a language wrapper contains ZERO recognition
// logic — this package only declares the C ABI and forwards calls. The cdylib
// is linked at build time from $KYLINAUDIO_LIB / the staged build tree / the
// system linker (set CGO_LDFLAGS accordingly, see README.md).
package kylinaudio

/*
#cgo LDFLAGS: -lkylin_audio
#include <kylin_audio.h>
#include <stdlib.h>
*/
import "C"
import (
	"errors"
	"unsafe"
)

const segmentTextCap = 256

// AsrSegment is one recognized segment (KylinAudio AsrSegment).
type AsrSegment struct {
	Text       string
	StartMs    int64
	EndMs      int64
	Confidence float32
}

// AsrResult is the full recognition result (KylinAudio AsrResult).
type AsrResult struct {
	FullText   string
	Language   string
	DurationMs int64
	Segments   []AsrSegment
}

// Asr is a thin handle over the core recognizer.
type Asr struct {
	handle unsafe.Pointer
}

// NewAsr creates a recognizer. modelPath may be "" for the deterministic Demo backend.
func NewAsr(modelPath, configJSON string) (*Asr, error) {
	var mp, cfg *C.char
	if modelPath != "" {
		mp = C.CString(modelPath)
		defer C.free(unsafe.Pointer(mp))
	}
	if configJSON != "" {
		cfg = C.CString(configJSON)
		defer C.free(unsafe.Pointer(cfg))
	}
	h := C.kylin_audio_asr_create(mp, cfg)
	if h == nil {
		return nil, errors.New(lastError())
	}
	return &Asr{handle: h}, nil
}

// LastError returns the core's most recent error message.
func lastError() string {
	buf := make([]byte, 1024)
	C.kylin_audio_last_error((*C.char)(unsafe.Pointer(&buf[0])), C.int(len(buf)))
	n := 0
	for n < len(buf) && buf[n] != 0 {
		n++
	}
	return string(buf[:n])
}

// RecognizeV2 recognizes PCM (16-bit, sampleRate) into an AsrResult.
func (a *Asr) RecognizeV2(pcm []int16, sampleRate int) (*AsrResult, error) {
	lang := make([]byte, 64)
	var dur C.longlong
	segs := make([]C.KylinSegment, 256)
	rc := C.kylin_audio_asr_recognize_v2(
		a.handle,
		(*C.short)(unsafe.Pointer(&pcm[0])), C.int(len(pcm)), C.int(sampleRate),
		(*C.char)(unsafe.Pointer(&lang[0])), 64, &dur,
		&segs[0], C.int(len(segs)),
	)
	if rc < 0 {
		return nil, errors.New(lastError())
	}
	var out AsrResult
	out.Language = cstr(lang)
	out.DurationMs = int64(dur)
	for i := 0; i < int(rc); i++ {
		out.Segments = append(out.Segments, AsrSegment{
			Text:       cstr(C.GoBytes(unsafe.Pointer(&segs[i].text[0]), segmentTextCap)),
			StartMs:    int64(segs[i].start_ms),
			EndMs:      int64(segs[i].end_ms),
			Confidence: float32(segs[i].confidence),
		})
	}
	for _, s := range out.Segments {
		out.FullText += s.Text + " "
	}
	return &out, nil
}

func (a *Asr) Close() {
	if a.handle != nil {
		C.kylin_audio_asr_destroy(a.handle)
		a.handle = nil
	}
}

func cstr(b []byte) string {
	n := 0
	for n < len(b) && b[n] != 0 {
		n++
	}
	return string(b[:n])
}
