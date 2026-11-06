#!/usr/bin/env python3
"""KylinAudio TTS example — text to a playable WAV, fully offline.

Run after building the core:

    python scripts/build.py build --lang rust --platform <host-slug>
    KYLINAUDIO_LIB=<path-to-kylin_audio.dll> python examples/tts_example/main.py "你好，世界"

The output file is written under the system temp folder (never the repo).
"""
import os
import sys
import tempfile

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "..", "wrappers", "python"))

from kylin_audio import TTS, capabilities, probe


def main():
    text = " ".join(sys.argv[1:]) or "KylinAudio offline text to speech."
    print("capabilities:", capabilities()["capabilities"], "probe(tts)=", probe("tts"))

    tts = TTS(engine=os.environ.get("KYLINAUDIO_TTS_ENGINE", "auto"), sample_rate=16000)
    wav = tts.synthesize(text)
    sr, pcm = tts.synthesize_pcm(text)

    out_dir = os.path.join(tempfile.gettempdir(), "kylinaudio-examples")
    os.makedirs(out_dir, exist_ok=True)
    out = os.path.join(out_dir, "tts_example.wav")
    with open(out, "wb") as f:
        f.write(wav)
    print("wrote %s (%d bytes, %d samples @ %d Hz, %.2fs)"
          % (out, len(wav), len(pcm), sr, len(pcm) / sr))


if __name__ == "__main__":
    main()
