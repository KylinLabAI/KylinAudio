// Thin ArkTS binding for libkylin_audio on OHOS (KylinAudio C ABI), via the NAPI
// shim built for the device ABI. No recognition logic here (kylin-sdk-architecture §4):
// this module only forwards to the native library loaded below.
//
// The native libkylin_audio (.so for the target ABI) is pulled into vendor/ via
// KylinArtifacts (§8) and registered in the module's build-profile / oh-package
// as a native dependency.

// The NAPI shim exposes the C ABI symbols as TS-callable functions.
import native from '@kylin/native-asr';

export class Asr {
  private handle: bigint = 0n;

  constructor(modelPath: string = '', configJson: string = '') {
    this.handle = native.kylin_audio_asr_create(modelPath, configJson) as bigint;
    if (this.handle === 0n) {
      throw new Error('kylin_audio_asr_create failed: ' + Asr.lastError());
    }
  }

  static lastError(): string {
    const buf = new Uint8Array(4096);
    native.kylin_audio_last_error(buf, 4096);
    let n = 0;
    while (n < buf.length && buf[n] !== 0) n++;
    return String.fromCharCode(...buf.subarray(0, n));
  }

  recognizeV2(pcm: Int16Array, sampleRate: number, maxSegments: number = 256): AsrResult {
    const lang = new Uint8Array(64);
    const dur = new BigInt64Array(1);
    const segs = new Array(maxSegments).fill(null);
    const rc = native.kylin_audio_asr_recognize_v2(
      this.handle, pcm, pcm.length, sampleRate, lang, 64, dur, segs, maxSegments
    ) as number;
    if (rc < 0) throw new Error(`kylin_audio_asr_recognize_v2 error ${rc}: ` + Asr.lastError());
    const segments: AsrSegment[] = segs.slice(0, rc).map((s: any) => ({
      text: s.text, startMs: Number(s.start_ms), endMs: Number(s.end_ms), confidence: s.confidence,
    }));
    return {
      fullText: segments.map((s) => s.text).join(' '),
      language: '',
      durationMs: Number(dur[0]),
      segments,
    };
  }

  close(): void {
    if (this.handle !== 0n) {
      native.kylin_audio_asr_destroy(this.handle);
      this.handle = 0n;
    }
  }
}

export interface AsrSegment {
  text: string;
  startMs: number;
  endMs: number;
  confidence: number;
}

export interface AsrResult {
  fullText: string;
  language: string;
  durationMs: number;
  segments: AsrSegment[];
}
