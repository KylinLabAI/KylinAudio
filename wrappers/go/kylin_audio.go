// Thin Go binding for libkylin_audio (KylinAudio C ABI) via cgo.
//
// kylin-sdk-architecture.md §4: a language wrapper contains ZERO recognition
// logic — this package only declares the C ABI and forwards calls. Each target
// links the exact app-owned module file from the staged build tree; there is no
// bare `-l` name, no system-linker fallback, no single-architecture assumption,
// and no module-location environment variable.
package kylinaudio

/*
#cgo CFLAGS: -I${SRCDIR}/../../core/local/include
#cgo linux,amd64 LDFLAGS: ${SRCDIR}/../../build/linux-x64/release/stage/lib/libkylin_audio.so -Wl,-rpath,${SRCDIR}/../../build/linux-x64/release/stage/lib -Wl,-rpath,$ORIGIN -Wl,-rpath,$ORIGIN/../lib
#cgo linux,arm64 LDFLAGS: ${SRCDIR}/../../build/linux-arm64/release/stage/lib/libkylin_audio.so -Wl,-rpath,${SRCDIR}/../../build/linux-arm64/release/stage/lib -Wl,-rpath,$ORIGIN -Wl,-rpath,$ORIGIN/../lib
#cgo darwin,amd64 LDFLAGS: ${SRCDIR}/../../build/darwin-x64/release/stage/lib/libkylin_audio.dylib -Wl,-rpath,${SRCDIR}/../../build/darwin-x64/release/stage/lib -Wl,-rpath,@loader_path -Wl,-rpath,@loader_path/../lib
#cgo darwin,arm64 LDFLAGS: ${SRCDIR}/../../build/darwin-arm64/release/stage/lib/libkylin_audio.dylib -Wl,-rpath,${SRCDIR}/../../build/darwin-arm64/release/stage/lib -Wl,-rpath,@loader_path -Wl,-rpath,@loader_path/../lib
#cgo windows,amd64 LDFLAGS: ${SRCDIR}/../../build/windows-x64/release/lib/kylin_audio.dll.lib
#include <kylin_audio.h>
#include <stdlib.h>
#include <string.h>
*/
import "C"
import (
	"errors"
	"unsafe"
)

const segmentTextCap = 256

// Buffer encoding tags (kylin_audio.h).
const (
	EncodingPcmS16LE uint32 = 0
	EncodingWAV      uint32 = 1
	EncodingUTF8     uint32 = 2
)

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
	handle *C.KylinAudioAsrHandle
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

// ------------------------- Unified capability API -------------------------

// AudioResult decodes one KylinAudioResult (core buffers already released).
type AudioResult struct {
	Data       []byte
	Text       string
	MetaJSON   string
	SampleRate uint32
	Channels   uint16
	Encoding   uint32
}

// IsWAV reports whether Data starts with a RIFF/WAVE header.
func (r *AudioResult) IsWAV() bool {
	return len(r.Data) >= 12 &&
		string(r.Data[0:4]) == "RIFF" && string(r.Data[8:12]) == "WAVE"
}

// Capabilities returns the capabilities JSON advertised by the core.
func Capabilities() string {
	return C.GoString(C.kylin_audio_capabilities())
}

// Probe reports one capability: 0 available, 1 unavailable, -2 unknown.
func Probe(capability string) int {
	name := C.CString(capability)
	defer C.free(unsafe.Pointer(name))
	return int(C.kylin_audio_probe(name))
}

// Audio is a unified capability handle ("vad", "asr" or "tts").
type Audio struct {
	handle *C.KylinAudioHandle
}

// NewAudio creates a unified handle. configJSON may be "" for defaults.
func NewAudio(capability, configJSON string) (*Audio, error) {
	name := C.CString(capability)
	defer C.free(unsafe.Pointer(name))
	var cfg *C.char
	if configJSON != "" {
		cfg = C.CString(configJSON)
		defer C.free(unsafe.Pointer(cfg))
	}
	h := C.kylin_audio_create(name, cfg)
	if h == nil {
		return nil, errors.New(lastError())
	}
	return &Audio{handle: h}, nil
}

// Process runs one buffer (PCM/WAV/text depending on encoding).
func (a *Audio) Process(data []byte, sampleRate, channels int, encoding uint32) (*AudioResult, error) {
	input, err := cBuffer(data, sampleRate, channels, encoding)
	if err != nil {
		return nil, err
	}
	defer releaseBuffer(input)
	var out C.KylinAudioResult
	if rc := C.kylin_audio_process(a.handle, &input, &out); rc < 0 {
		return nil, errors.New(lastError())
	}
	return takeResult(&out), nil
}

// ProcessText feeds UTF-8 text (TTS shorthand).
func (a *Audio) ProcessText(text string) (*AudioResult, error) {
	t := C.CString(text)
	defer C.free(unsafe.Pointer(t))
	var out C.KylinAudioResult
	if rc := C.kylin_audio_process_text(a.handle, t, &out); rc < 0 {
		return nil, errors.New(lastError())
	}
	return takeResult(&out), nil
}

// Close destroys the handle.
func (a *Audio) Close() {
	if a.handle != nil {
		C.kylin_audio_destroy(a.handle)
		a.handle = nil
	}
}

// AudioStream is a unified streaming handle: create -> feed -> finalize.
type AudioStream struct {
	stream *C.KylinAudioStream
}

// NewAudioStream creates a stream for "vad", "asr" or "tts".
func NewAudioStream(capability, configJSON string) (*AudioStream, error) {
	name := C.CString(capability)
	defer C.free(unsafe.Pointer(name))
	var cfg *C.char
	if configJSON != "" {
		cfg = C.CString(configJSON)
		defer C.free(unsafe.Pointer(cfg))
	}
	s := C.kylin_audio_stream_create(name, cfg)
	if s == nil {
		return nil, errors.New(lastError())
	}
	return &AudioStream{stream: s}, nil
}

// Feed pushes one chunk into the stream.
func (s *AudioStream) Feed(data []byte, sampleRate, channels int, encoding uint32) (*AudioResult, error) {
	input, err := cBuffer(data, sampleRate, channels, encoding)
	if err != nil {
		return nil, err
	}
	defer releaseBuffer(input)
	var out C.KylinAudioResult
	if rc := C.kylin_audio_stream_feed(s.stream, &input, &out); rc < 0 {
		return nil, errors.New(lastError())
	}
	return takeResult(&out), nil
}

// FeedText pushes UTF-8 text into a streaming TTS handle.
func (s *AudioStream) FeedText(text string) (*AudioResult, error) {
	t := C.CString(text)
	defer C.free(unsafe.Pointer(t))
	var out C.KylinAudioResult
	if rc := C.kylin_audio_stream_feed_text(s.stream, t, &out); rc < 0 {
		return nil, errors.New(lastError())
	}
	return takeResult(&out), nil
}

// Finalize closes the stream and returns the final result.
func (s *AudioStream) Finalize() (*AudioResult, error) {
	var out C.KylinAudioResult
	if rc := C.kylin_audio_stream_finalize(s.stream, &out); rc < 0 {
		return nil, errors.New(lastError())
	}
	return takeResult(&out), nil
}

// Close destroys the stream.
func (s *AudioStream) Close() {
	if s.stream != nil {
		C.kylin_audio_stream_destroy(s.stream)
		s.stream = nil
	}
}

// Tts is the convenience text-to-speech handle (text in, WAV out).
type Tts struct {
	handle *C.KylinAudioHandle
}

// NewTts creates a TTS handle. configJSON may be "" for {"engine":"auto"}.
func NewTts(configJSON string) (*Tts, error) {
	var cfg *C.char
	if configJSON != "" {
		cfg = C.CString(configJSON)
		defer C.free(unsafe.Pointer(cfg))
	}
	h := C.kylin_audio_tts_create(cfg)
	if h == nil {
		return nil, errors.New(lastError())
	}
	return &Tts{handle: h}, nil
}

// Synthesize renders text to a WAV AudioResult.
func (t *Tts) Synthesize(text string) (*AudioResult, error) {
	s := C.CString(text)
	defer C.free(unsafe.Pointer(s))
	var out C.KylinAudioResult
	if rc := C.kylin_audio_tts_synthesize(t.handle, s, &out); rc < 0 {
		return nil, errors.New(lastError())
	}
	return takeResult(&out), nil
}

// Close destroys the TTS handle.
func (t *Tts) Close() {
	if t.handle != nil {
		C.kylin_audio_destroy(t.handle)
		t.handle = nil
	}
}

// cBuffer copies data into C memory: cgo forbids handing C a Go pointer that
// in turn points at Go memory, so the payload must not alias the Go slice.
func cBuffer(data []byte, sampleRate, channels int, encoding uint32) (C.KylinAudioBuffer, error) {
	var input C.KylinAudioBuffer
	if len(data) > 0 {
		payload := C.malloc(C.size_t(len(data)))
		if payload == nil {
			return input, errors.New("kylin_audio: out of memory copying PCM input")
		}
		C.memcpy(payload, unsafe.Pointer(&data[0]), C.size_t(len(data)))
		input.data = (*C.uint8_t)(payload)
		input.bytes = C.size_t(len(data))
	}
	input.sample_rate = C.uint32_t(sampleRate)
	input.channels = C.uint16_t(channels)
	input.encoding = C.uint32_t(encoding)
	return input, nil
}

// releaseBuffer frees the payload allocated by cBuffer.
func releaseBuffer(input C.KylinAudioBuffer) {
	if input.data != nil {
		C.free(unsafe.Pointer(input.data))
	}
}

func takeResult(out *C.KylinAudioResult) *AudioResult {
	defer C.kylin_audio_result_free(out)
	r := &AudioResult{
		SampleRate: uint32(out.sample_rate),
		Channels:   uint16(out.channels),
		Encoding:   uint32(out.encoding),
	}
	if out.data != nil && out.bytes > 0 {
		r.Data = C.GoBytes(unsafe.Pointer(out.data), C.int(out.bytes))
	}
	if out.text != nil {
		r.Text = C.GoString(out.text)
	}
	if out.meta_json != nil {
		r.MetaJSON = C.GoString(out.meta_json)
	}
	return r
}
