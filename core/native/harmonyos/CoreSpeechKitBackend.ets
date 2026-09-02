// CoreSpeechKitBackend.ets — system ASR backend on HarmonyOS NEXT (P6 scaffold).
//
// CONTRACT: see ../SYSTEM_BACKEND_CONTRACT.md — emit KylinSegment with
// text/startSec/endSec/confidence (1.0 when unavailable).
// SCAFFOLD: real CoreSpeechKit (@hms.ai.speechRecognizer) calls + onResult callbacks
// need DevEco Studio + a device. Not exercised on this host.
import { speechRecognizer } from '@kit.CoreSpeechKit'; // scaffold import surface

export interface KylinSegment {
  text: string;
  startSec: number;
  endSec: number;
  /** 1.0 when the platform exposes no per-segment confidence. */
  confidence: number;
}

export class CoreSpeechKitBackend {
  language: string; // e.g. "zh-CN" / "en-US" / "auto"

  constructor(language: string = 'auto') {
    this.language = language;
  }

  /** approx. RecXia availability(): Recognizer.createEngine success. */
  isAvailable(): boolean {
    return false; // TODO(scaffold)
  }

  /** TODO(scaffold): run Recognizer with PCM, map partial/final results to segments. */
  recognize(pcm16_16kMono: Array<number>): Array<KylinSegment> {
    void pcm16_16kMono;
    return [];
  }
}