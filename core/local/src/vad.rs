//! Voice Activity Detection (VAD) — locates speech segments, drops silence.
//!
//! A lightweight energy/periodicity detector operating on fixed-size frames.
//! Configurable; deterministic so it runs with zero model download (offline-first).

use crate::audio::AudioFrame;

/// VAD tunables.
#[derive(Clone, Debug)]
pub struct VadConfig {
    /// Analysis frame length in milliseconds.
    pub frame_ms: usize,
    /// Frame hop in milliseconds.
    pub hop_ms: usize,
    /// RMS energy threshold in [0,1] (normalized by 32768) to mark a frame as speech.
    pub energy_threshold: f32,
    /// Minimum speech segment duration (ms) to keep (filters out clicks).
    pub min_speech_ms: usize,
}

impl Default for VadConfig {
    fn default() -> Self {
        VadConfig {
            frame_ms: 20,
            hop_ms: 10,
            energy_threshold: 0.02,
            min_speech_ms: 200,
        }
    }
}

/// A detected speech segment, expressed in sample indices.
#[derive(Clone, Copy, Debug, PartialEq, Eq)]
pub struct Segment {
    pub start_sample: usize,
    pub end_sample: usize,
}

/// Voice Activity Detector.
pub struct Vad {
    pub config: VadConfig,
}

impl Vad {
    pub fn new(config: VadConfig) -> Self {
        Vad { config }
    }

    /// Detect speech segments in `frame`.
    pub fn detect(&self, frame: &AudioFrame) -> Vec<Segment> {
        let sr = frame.sample_rate as f32;
        let frame_len = (self.config.frame_ms as f32 / 1000.0 * sr).round() as usize;
        let hop = (self.config.hop_ms as f32 / 1000.0 * sr).round() as usize;
        let frame_len = frame_len.max(1);
        let hop = hop.max(1);
        let pcm = &frame.pcm;
        if pcm.is_empty() {
            return vec![];
        }

        // Per-frame speech flags.
        let mut flags = Vec::new();
        let mut i = 0;
        while i + frame_len <= pcm.len() {
            let energy = rms(&pcm[i..i + frame_len]);
            flags.push(energy >= self.config.energy_threshold);
            i += hop;
        }

        // Merge consecutive speech frames; keep segments longer than min_speech_ms.
        let mut segs = Vec::new();
        let mut start: Option<usize> = None;
        for (idx, &sp) in flags.iter().enumerate() {
            let pos = idx * hop;
            if sp && start.is_none() {
                start = Some(pos);
            }
            let last = idx == flags.len() - 1;
            if (!sp || last) && start.is_some() {
                let end = if sp { pos + frame_len } else { pos };
                let dur_ms = (end.saturating_sub(start.unwrap())) as f32 / sr * 1000.0;
                if dur_ms >= self.config.min_speech_ms as f32 {
                    segs.push(Segment {
                        start_sample: start.unwrap(),
                        end_sample: end.min(pcm.len()),
                    });
                }
                start = None;
            }
        }
        segs
    }
}

/// Root-mean-square of an i16 slice, normalized to [0,1].
pub fn rms(s: &[i16]) -> f32 {
    if s.is_empty() {
        return 0.0;
    }
    let sum: f64 = s.iter().map(|&x| (x as f64) * (x as f64)).sum();
    ((sum / s.len() as f64).sqrt() / 32768.0) as f32
}

// ----------------------------- Online VAD --------------------------------

/// A speech event emitted by [`VadStream`].
///
/// `end_sample == -1` marks an **open** (still-speaking) segment — the value
/// is the segment's start offset. A completed segment carries both offsets.
#[derive(Clone, Copy, Debug, PartialEq, Eq)]
pub struct VadEvent {
    pub start_sample: i64,
    pub end_sample: i64,
}

/// Online VAD — a frame-level state machine that emits speech start/end events
/// as PCM chunks are fed, without waiting for the whole buffer (P4/G5).
///
/// Contract (sample offsets are stream-global, starting at 0):
/// * a speech segment that closes during a feed emits `(start, end)`;
/// * the still-open segment at the end of a feed emits `(start, -1)` once, on
///   the transition into speech (callers can track the latest open start).
pub struct VadStream {
    config: VadConfig,
    frame_len: usize,
    hop: usize,
    /// Samples not yet consumed into a full frame.
    residual: Vec<i16>,
    /// Sample offset of the next frame (stream-global).
    absolute_pos: usize,
    /// Open speech candidate start offset (sample index), if any.
    open_start: Option<usize>,
    /// Accumulated speech length of the open candidate (samples).
    open_len: usize,
    /// The open segment start already reported as an open event.
    reported_open: Option<usize>,
}

impl VadStream {
    pub fn new(config: VadConfig) -> Self {
        VadStream {
            config,
            frame_len: 1,
            hop: 1,
            residual: Vec::new(),
            absolute_pos: 0,
            open_start: None,
            open_len: 0,
            reported_open: None,
        }
    }

    /// Feed a PCM chunk (assumed to be a consistent sample rate across the
    /// stream; frame geometry is derived from the current rate). Returns any
    /// speech events completed (or opened) by this chunk.
    pub fn feed(&mut self, pcm: &[i16], sample_rate: u32) -> Vec<VadEvent> {
        let sr = sample_rate as f32;
        self.frame_len = ((self.config.frame_ms as f32 / 1000.0 * sr).round() as usize).max(1);
        self.hop = ((self.config.hop_ms as f32 / 1000.0 * sr).round() as usize).max(1);
        let min_speech_samples = (self.config.min_speech_ms as f32 / 1000.0 * sr) as usize;

        self.residual.extend_from_slice(pcm);
        let mut events = Vec::new();

        while self.residual.len() >= self.frame_len {
            let frame = &self.residual[..self.frame_len];
            let is_speech = rms(frame) >= self.config.energy_threshold;
            let frame_pos = self.absolute_pos;
            self.absolute_pos += self.hop;
            let consumed = self.hop.min(self.residual.len());
            self.residual.drain(..consumed);

            match (is_speech, self.open_start) {
                (true, None) => {
                    self.open_start = Some(frame_pos);
                    self.open_len = self.frame_len;
                }
                (true, Some(_)) => {
                    self.open_len += self.hop;
                }
                (false, Some(start)) => {
                    let end = frame_pos + self.frame_len;
                    if self.open_len >= min_speech_samples {
                        events.push(VadEvent {
                            start_sample: start as i64,
                            end_sample: end as i64,
                        });
                    }
                    self.open_start = None;
                    self.open_len = 0;
                    self.reported_open = None;
                }
                (false, None) => {}
            }
        }

        // Report the open (still-speaking) segment start once per transition.
        if let Some(start) = self.open_start {
            if self.reported_open != Some(start) {
                events.push(VadEvent {
                    start_sample: start as i64,
                    end_sample: -1,
                });
                self.reported_open = Some(start);
            }
        }
        events
    }

    /// Current open speech segment start (sample offset), if any.
    pub fn open_segment_start(&self) -> Option<i64> {
        self.open_start.map(|s| s as i64)
    }
}

#[cfg(test)]
mod tests {
    use super::*;

    fn tone_pcm(sr: u32, seconds: f32, freq: f32, amp: f32) -> Vec<i16> {
        let n = (sr as f32 * seconds) as usize;
        (0..n)
            .map(|i| {
                let t = i as f32 / sr as f32;
                (amp * (2.0 * std::f32::consts::PI * freq * t).sin() * 32767.0) as i16
            })
            .collect()
    }

    fn default_config() -> VadConfig {
        VadConfig {
            frame_ms: 20,
            hop_ms: 10,
            energy_threshold: 0.02,
            min_speech_ms: 200,
        }
    }

    /// P4: an online VAD stream fed with silence + tone + silence emits one
    /// closed speech event whose span covers the tone.
    #[test]
    fn vad_stream_emits_closed_speech_event() {
        let sr = 16000u32;
        let mut vad = VadStream::new(default_config());
        let mut events = Vec::new();
        // 0.5s silence, then 1s tone, then 0.5s silence, fed in 1024-sample
        // chunks (PlaybackCapture-style) to exercise the state machine.
        let mut pcm = vec![0i16; sr as usize / 2];
        pcm.extend(tone_pcm(sr, 1.0, 440.0, 0.5));
        pcm.extend(vec![0i16; sr as usize / 2]);
        for chunk in pcm.chunks(1024) {
            events.extend(vad.feed(chunk, sr));
        }
        let closed: Vec<_> = events
            .iter()
            .filter(|e| e.end_sample >= 0)
            .copied()
            .collect();
        assert_eq!(
            closed.len(),
            1,
            "expected exactly one closed speech event, got {events:?}"
        );
        assert!(closed[0].end_sample > closed[0].start_sample);
    }

    /// P4: an open (still-speaking) segment at the end of a feed is reported
    /// once with `end_sample == -1`, and the VAD keeps the segment open.
    #[test]
    fn vad_stream_reports_open_segment_once() {
        let sr = 16000u32;
        let mut vad = VadStream::new(default_config());
        let pcm = tone_pcm(sr, 0.6, 440.0, 0.5); // still speaking when the feed ends
        let events = vad.feed(&pcm, sr);
        let open: Vec<_> = events
            .iter()
            .filter(|e| e.end_sample == -1)
            .copied()
            .collect();
        assert_eq!(
            open.len(),
            1,
            "expected exactly one open event, got {events:?}"
        );
        assert!(vad.open_segment_start().is_some());
        // A second feed of more tone does not re-report the same open start.
        let again = vad.feed(&pcm, sr);
        assert!(
            again.iter().all(|e| e.end_sample >= 0),
            "open start must be reported only once, got {again:?}"
        );
    }

    /// P4: a too-short speech burst (below min_speech_ms) is dropped, so the
    /// stream never reports it as a closed segment.
    #[test]
    fn vad_stream_drops_brief_burst() {
        let sr = 16000u32;
        let mut vad = VadStream::new(default_config());
        // 50ms tone — well under min_speech_ms=200.
        let burst = tone_pcm(sr, 0.05, 440.0, 0.5);
        let mut events = vad.feed(&burst, sr);
        events.extend(vad.feed(&vec![0i16; sr as usize / 4], sr));
        assert!(
            events.iter().all(|e| e.end_sample == -1),
            "brief burst must not close into a segment, got {events:?}"
        );
    }
}
