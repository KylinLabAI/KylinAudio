//! Audio primitive types shared across the SDK.

/// A mono 16-bit PCM audio buffer at a fixed sample rate.
#[derive(Clone, Debug, Default)]
pub struct AudioFrame {
    pub pcm: Vec<i16>,
    pub sample_rate: u32,
}

impl AudioFrame {
    /// Build an `AudioFrame` from a slice of 16-bit PCM samples.
    pub fn from_i16(pcm: &[i16], sample_rate: u32) -> Self {
        AudioFrame {
            pcm: pcm.to_vec(),
            sample_rate,
        }
    }

    /// Number of samples in the buffer.
    pub fn len(&self) -> usize {
        self.pcm.len()
    }

    pub fn is_empty(&self) -> bool {
        self.pcm.is_empty()
    }
}
