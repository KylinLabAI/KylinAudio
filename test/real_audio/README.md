# Real-audio corpus suite

Third test layer. `test/e2e` proves the **published** bytes honour the contract
cases; `test/conformance` proves every language wrapper returns the same shape.
This suite proves the **built library behaves correctly on real recorded audio**:
decoded facts, resampling, level statistics, silence trimming, speech endpoints
and recognition are checked against the corpus' measured expectations instead of
synthetic tones.

Runner: `python test/real_audio/run.py` (or `python scripts/build.py test --real-audio`).

## The corpus is not committed

The corpus is **not** stored in this repository. It is a ~25 MB set of 100
third-party audio files under mixed licences (table below), and this repo does
not commit binaries or generated artifacts. Redistributing a derived corpus here
would also drag every source licence — including share-alike terms — into every
clone.

Provision it out-of-tree and point the suite at it:

| Variable | Meaning |
|---|---|
| `KYLINAUDIO_AUDIO_DATA` | corpus root: the directory that contains `manifest.json` and the `<capability>/` group folders |
| `KYLINAUDIO_LIB` | optional explicit path to the built cdylib; when unset the runner searches `build/<platform>-<arch>/release/{lib,bin,stage/lib}` |

The suite **never downloads anything**. Obtain the corpus from its upstream
sources (or from your internal mirror) under the terms below; the deterministic
generator that produced it (`build_audio_data.py`: scipy `resample_poly`, numpy
mixing) lives outside this repository.

Expected layout:

```text
$KYLINAUDIO_AUDIO_DATA/
  manifest.json          # per-file sha256, format, rate, channels, duration, level, source
  PROVENANCE.md
  asr/      transcripts.csv       vad/     (10 wav)
  tts/      prompts.csv           resample/ (10 wav)
  level/    levels.csv            convert/ (10 mixed-format files)
  trim/     trim_offsets.csv      probe/   (10 mixed-format files)
  denoise/  pairs.csv             10 clean + 10 paired noisy files (0/5/10 dB)
```

`agc` has no corpus group in this suite; it is covered by the core unit tests
and the Python facade tests (level target, gain caps, silence, empty input).

Every file read is verified against its manifest `sha256`; a mismatch skips that
case with the reason printed (never a pass, never a hard failure).

Manifest schema the runner enforces (`manifest.json`):

```jsonc
{
  "capabilities": ["asr", "tts", "vad", "denoise", "resample", "convert", "probe", "level", "trim"],
  "sources": { "<key>": { "corpus": "...", "license": "...", "license_url": "..." } },
  "files": [
    {
      "path": "probe/probe_01_...wav",   // required, relative to the corpus root
      "capability": "probe",             // required: asr|tts|vad|denoise|resample|convert|probe|level|trim
      "format": "WAV",                   // required: WAV|FLAC|OGG|MP3|AIFF
      "subtype": "PCM_16",               // required: PCM_16|PCM_24|PCM_U8|MPEG_LAYER_III|VORBIS
      "sha256": "…",                     // required, 64 hex chars
      "sample_rate": 16000, "channels": 1, "duration_s": 0.2, "bytes": 6444,
      "rms_dbfs": -20.1, "peak_dbfs": -6.0, "source": "librispeech"
    }
  ]
}
```

Group membership comes from the per-entry `capability` field (not the folder
name), and positives are `format == "WAV" && subtype == "PCM_16"`. An unknown
capability, format or subtype skips the affected group with an explicit reason —
a misspelling is never silently reclassified as a negative case.

## Skip semantics

Missing prerequisites do **not** block merging, but they are never reported as
passes:

| Exit | Meaning |
|---|---|
| `0` | no assertion failed (some or all cases may have been skipped) |
| `1` | at least one assertion failed (a real product defect or a stale expectation) |
| `2` | invalid invocation only: unknown `--capability` or an empty selection |

A case is **skipped** (counted and listed individually with its reason) when:

- `KYLINAUDIO_AUDIO_DATA` is unset, or the corpus directory / `manifest.json`
  is missing;
- a corpus file is absent or fails its manifest `sha256`;
- no built library is found (and `KYLINAUDIO_LIB` is not set);
- the selected capability is not advertised by the built library (e.g. ASR on a
  host where the ASR backend cannot be built).

A library that advertises a capability but whose `kylin_audio_probe` reports it
unavailable is **not** a skip: that is an internal inconsistency, so the case
fails.

The summary always prints three separate numbers:

```text
real-audio: 10 cases (probe: 10), 10 passed, 0 skipped, 0 failed [...]
```

and, whenever anything was skipped, an extra line states that skipped cases did
not verify anything and are not passes. A real assertion mismatch still exits
non-zero, even if everything else was skipped.

Because the SDK only decodes 16-bit PCM WAV, non-WAV and non-PCM16 corpus files
are **negative cases**: `probe`/`convert` must reject them with a clear error.
That is a real assertion, not a skip.

## CI

CI hosts must export both `KYLINAUDIO_AUDIO_DATA` (corpus root) and
`KYLINAUDIO_LIB` (built cdylib) before running the gate; provisioning the corpus
is the CI engineer's responsibility. The suite is an explicit gate like
`test --e2e`, not part of the default offline PR gate.

On a developer machine without the corpus, seeing every case **skipped** is the
expected behaviour — the run still exits `0` so PRs are not blocked, and the
summary never claims a pass.

## Coverage

| Group | Files | Asserted |
|---|---|---|
| `probe` | 10 | PCM16 WAV positives: exact `sample_rate`, `channels=1`, `frames`, `duration_ms`, `bytes`, `encoding`; no audio emitted. PCM24 WAV and FLAC/OGG/MP3/AIFF negatives: rejected with the documented error. |
| `resample` | 10 | PCM16 WAV at 8k / 16k / 22.05k / 24k / 44.1k / 48k retargeted to 16 kHz: output WAV rate, mono channel, 16-bit width and frame count follow the product's `round(frames × target / source)` rule; `input_sample_rate` / `output_sample_rate` / `input_samples` / `output_samples` / `duration_ms` are exact. |
| `convert` | 10 | PCM16 WAV → raw PCM and → WAV: the decoded samples are compared byte-for-byte with the mono decode of the input, plus result encoding tag, `input_encoding` / `output_encoding`, `bytes_in` / `bytes_out`, sample rate and frame count; WAV output is re-parsed. PCM24 / PCM_U8 WAV and FLAC / OGG / MP3 / AIFF are rejected with the documented error. |
| `level` | 10 | RMS and peak dBFS within 0.02 dB of `levels.csv`; the clipped fixture reports clipping samples (generation-time count ±10 quantization samples) and `clipping_ratio == clipping_samples / frames`; `true_peak_dbfs >= peak_dbfs` and within a plausible range, DC offset stays near zero, `silent` is false, no audio is emitted, and the result carries the input rate with mono channels. |
| `trim` | 10 | With `pad_ms=0`, the kept span must sit within 0.75 s of the annotated speech boundaries and inside the input; `original_ms` / `trimmed_ms` / `removed_ms` must be exact, the output stays WAV at the input rate with `end_sample - start_sample` frames, and its samples are compared byte-for-byte with the exact input slice `[start_sample, end_sample)`. Each file is trimmed a second time with `pad_ms=100` and must keep exactly 100 ms more on each side, byte-for-byte. |
| `denoise` | 10 pairs | Each noisy file is processed and compared with its clean reference: output length and rate are exact, `meta_json` counts match, output is non-silent and differs from the input, and two runs are byte-identical. Objective gates: whole-clip SNR improvement ≥ 1.2 dB on average, ≥ 8/10 pairs positive, worst pair ≥ -0.3 dB; per-bucket means ≥ 2.0 / 0.6 / 0.2 dB at 0 / 5 / 10 dB with per-pair floors 0.3 / -0.05 / -0.3 dB; 0 dB segmental-SNR gain ≥ 1.5 dB; output/reference energy ratio stays in [-6,+3] dB. |
| `vad` | 10 | Every detected segment must be non-empty, ordered, non-overlapping, inside the input, start on the 10 ms hop grid, last at least the 200 ms minimum, and the total speech coverage must be plausible (5–95%); `vad` emits no audio. |
| `tts` | 10 | Each prompt from `prompts.csv` is synthesized with the deterministic offline `tone` engine: output is mono 16-bit WAV at 16 kHz, its frame count matches the fixture's per-character duration exactly, and its peak sample is non-silent. The recorded `prompt_*.wav` is opened and sha256-verified as a corpus prerequisite even though the synthesis input is the prompt text. |
| `asr` | 10 | Transcription of real speech: non-empty text, `language`, `duration_ms` within 20 ms of the file, ordered in-bounds utterance segments and confidences in `[0, 1]`. Transcript accuracy is **not** asserted: without a `model_path` the build falls back to the deterministic demo recognizer, so comparing against `transcripts.csv` would be meaningless; a real whisper model is a release-stage concern. Where ASR is not compiled in (locally, D-1) the group is skipped with that reason. |

## Source and licence matrix

The manifest also carries this matrix per source (`sources` object), and
`python test/real_audio/run.py --attribution` prints it.

| Source | Corpus | Licence | Terms |
|---|---|---|---|
| Mini LibriSpeech | LibriSpeech `dev-clean-2` subset, 16 kHz mono FLAC speech | CC BY 4.0 | https://www.openslr.org/31/ |
| MS-SNSD | Microsoft Scalable Noisy Speech Dataset (clean speech + noise, used by the `denoise` group) | Repo MIT; clean speech PTDB-TUG (ODbL 1.0) + Edinburgh 56 (CC BY 4.0); noise Freesound CC0 + DEMAND CC BY-SA 3.0 | https://github.com/microsoft/MS-SNSD/blob/master/README.md |
| Open Speech Repository | American English Harvard sentences | Free use, attribution required | https://www.voiptroubleshooter.com/open_speech/about.html |
| SoundHelix | Music excerpts | Free use, credit to SoundHelix and the artist required | https://www.soundhelix.com/audio-examples |

Attribution applies to anyone who provisions or publishes these fixtures:
credit Mini LibriSpeech/OpenSLR (CC BY 4.0), the MS-SNSD authors and its
upstream speech/noise datasets, the Open Speech Repository, and SoundHelix with
the artist credit.

## Running

```bash
# one capability group
python test/real_audio/run.py --capability probe --verbose

# everything the suite implements
python scripts/build.py test --real-audio

# the licence matrix only
python test/real_audio/run.py --attribution
```

On Windows (PowerShell):

```powershell
$env:KYLINAUDIO_AUDIO_DATA = "C:\path\to\audio-data"
$env:KYLINAUDIO_LIB = "C:\path\to\kylin_audio.dll"
python scripts/build.py test --real-audio
```

The library must be built with the tested capability features. For a full DSP run
without the (locally unbuildable) ASR backend:

```bash
cargo build -p kylin-audio-core --release --no-default-features \
  --features vad,tts,resample,convert,probe,level,trim,denoise,agc
```
