// Type surface of `@kylin/native-asr` consumed by KylinAudio.ets.
// Handles are opaque native pointers carried as bigint (0n means failure).

export interface NativeSegment {
  text: string;
  start_ms: number;
  end_ms: number;
  confidence: number;
}

export interface KylinNativeAsr {
  kylin_audio_asr_create(modelPath: string, configJson: string): bigint;
  kylin_audio_asr_destroy(handle: bigint): void;
  kylin_audio_asr_recognize_v2(
    handle: bigint,
    pcm: Int16Array,
    numSamples: number,
    sampleRate: number,
    outLanguage: Uint8Array,
    languageCapacity: number,
    outDurationMs: BigInt64Array,
    outSegments: Array<NativeSegment | null>,
    maxSegments: number,
  ): number;
  /** Fills `out` (Uint8Array) with the pending error; returns 0/1/-1/-2 like the C ABI. */
  kylin_audio_last_error(out: Uint8Array, capacity: number): number;
}

declare const native: KylinNativeAsr;
export default native;
