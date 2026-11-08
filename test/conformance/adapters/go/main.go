// Cross-language conformance adapter for the Go wrapper (cgo).
//
// Contract (test/conformance/README.md):
//
//	adapter <wav_path> <model_path> <pcm_path> <sample_rate>
//
// Prints one AsrResult JSON line and exits 0. The harness owns WAV decoding and
// shape validation; this file only drives kylinaudio.Asr.RecognizeV2.
package main

import (
	"encoding/binary"
	"encoding/json"
	"fmt"
	"os"
	"strconv"

	kylinaudio "github.com/KylinLab.OPC/KylinAudio/wrappers/go"
)

type segment struct {
	Text       string  `json:"text"`
	StartMs    int64   `json:"start_ms"`
	EndMs      int64   `json:"end_ms"`
	Confidence float32 `json:"confidence"`
}

type result struct {
	FullText   string    `json:"fullText"`
	Language   string    `json:"language"`
	DurationMs int64     `json:"durationMs"`
	Segments   []segment `json:"segments"`
}

func die(format string, args ...any) {
	fmt.Fprintf(os.Stderr, format+"\n", args...)
	os.Exit(1)
}

func main() {
	if len(os.Args) < 5 {
		die("usage: adapter <wav_path> <model_path> <pcm_path> <sample_rate>")
	}
	model := os.Args[2]
	sampleRate, err := strconv.Atoi(os.Args[4])
	if err != nil || sampleRate <= 0 {
		sampleRate = 16000
	}

	raw, err := os.ReadFile(os.Args[3])
	if err != nil {
		die("read %s: %v", os.Args[3], err)
	}
	pcm := make([]int16, len(raw)/2)
	for i := range pcm {
		pcm[i] = int16(binary.LittleEndian.Uint16(raw[i*2:]))
	}

	asr, err := kylinaudio.NewAsr(model, "")
	if err != nil {
		die("NewAsr: %v", err)
	}
	defer asr.Close()

	recognized, err := asr.RecognizeV2(pcm, sampleRate)
	if err != nil {
		die("RecognizeV2: %v", err)
	}

	out := result{
		FullText:   recognized.FullText,
		Language:   recognized.Language,
		DurationMs: recognized.DurationMs,
	}
	for _, s := range recognized.Segments {
		out.Segments = append(out.Segments, segment{
			Text:       s.Text,
			StartMs:    s.StartMs,
			EndMs:      s.EndMs,
			Confidence: s.Confidence,
		})
	}
	encoded, err := json.Marshal(out)
	if err != nil {
		die("json: %v", err)
	}
	fmt.Println(string(encoded))
}
