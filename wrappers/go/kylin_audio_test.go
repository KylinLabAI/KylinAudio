package kylinaudio

import (
	"encoding/json"
	"testing"
)

// Exercises the unified capability API against a staged libkylin_audio:
//
//	CGO_CFLAGS="-I<repo>/core/local/include" \
//	CGO_LDFLAGS="-L<repo>/build/darwin-x64/release/bin -lkylin_audio" \
//	go test ./...
func TestCapabilitiesAdvertiseTts(t *testing.T) {
	var caps struct {
		Capabilities []string            `json:"capabilities"`
		Engines      map[string][]string `json:"engines"`
	}
	if err := json.Unmarshal([]byte(Capabilities()), &caps); err != nil {
		t.Fatalf("capabilities JSON: %v", err)
	}
	if !contains(caps.Capabilities, "tts") {
		t.Fatalf("tts missing from capabilities: %v", caps.Capabilities)
	}
	if !contains(caps.Engines["tts"], "model") {
		t.Fatalf("model engine missing for tts: %v", caps.Engines["tts"])
	}
}

func TestProbeUnifiedTts(t *testing.T) {
	if got := Probe("tts"); got != 0 {
		t.Fatalf("Probe(tts) = %d, want 0", got)
	}
	if got := Probe("nope"); got != -2 {
		t.Fatalf("Probe(nope) = %d, want -2", got)
	}
}

func TestTtsSynthesizesWav(t *testing.T) {
	tts, err := NewTts(`{"engine":"model","sample_rate":16000}`)
	if err != nil {
		t.Fatalf("NewTts: %v", err)
	}
	defer tts.Close()

	out, err := tts.Synthesize("Hello from the unified Go wrapper.")
	if err != nil {
		t.Fatalf("Synthesize: %v", err)
	}
	if !out.IsWAV() {
		t.Fatalf("result is not WAV (%d bytes)", len(out.Data))
	}
	if out.Encoding != EncodingWAV {
		t.Fatalf("encoding = %d, want %d", out.Encoding, EncodingWAV)
	}
	if out.SampleRate != 16000 || out.Channels != 1 {
		t.Fatalf("format = %d Hz / %d ch, want 16000 / 1", out.SampleRate, out.Channels)
	}
}

func TestAudioStreamFeedsText(t *testing.T) {
	stream, err := NewAudioStream("tts", `{"engine":"model"}`)
	if err != nil {
		t.Fatalf("NewAudioStream: %v", err)
	}
	defer stream.Close()

	// Streaming TTS is synchronous: feed returns the chunk, finalize flushes.
	out, err := stream.FeedText("Streaming.")
	if err != nil {
		t.Fatalf("FeedText: %v", err)
	}
	if !out.IsWAV() {
		t.Fatalf("feed result is not WAV (%d bytes)", len(out.Data))
	}
	if _, err := stream.Finalize(); err != nil {
		t.Fatalf("Finalize: %v", err)
	}
}

func TestUnifiedProcessVadOnPcm(t *testing.T) {
	vad, err := NewAudio("vad", "{}")
	if err != nil {
		t.Fatalf("NewAudio: %v", err)
	}
	defer vad.Close()

	// 1 s of 16 kHz silence: exercises the cgo PCM buffer path.
	out, err := vad.Process(make([]byte, 32000), 16000, 1, EncodingPcmS16LE)
	if err != nil {
		t.Fatalf("Process: %v", err)
	}
	if out.MetaJSON == "" {
		t.Fatalf("vad returned no meta JSON")
	}
}

func contains(values []string, want string) bool {
	for _, v := range values {
		if v == want {
			return true
		}
	}
	return false
}
