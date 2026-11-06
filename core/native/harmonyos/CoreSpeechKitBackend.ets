// CoreSpeechKitBackend.ets — system ASR backend on HarmonyOS NEXT (GC-P1).
//
// CONTRACT: see ../SYSTEM_BACKEND_CONTRACT.md — emit KylinSegment with
// text/startSec/endSec/confidence (1.0 when unavailable).
//
// NOT COMPILED LOCALLY: @kit.CoreSpeechKit needs DevEco Studio + a device;
// this file follows the public CoreSpeechKit docs (API 10+) and was never
// type-checked on a macOS host. Some RecognitionListener members are optional
// in the SDK typings; verify against the target API level when integrating.
import { speechRecognizer } from '@kit.CoreSpeechKit';
import { BusinessError } from '@kit.BasicServicesKit';

export interface KylinSegment {
  text: string;
  startSec: number;
  endSec: number;
  /** 1.0 when the platform exposes no per-segment confidence. */
  confidence: number;
}

export class CoreSpeechKitBackend {
  language: string; // e.g. "zh-CN" / "en-US" / "auto"
  private engine: speechRecognizer.SpeechRecognitionEngine | null = null;

  constructor(language: string = 'auto') {
    this.language = language;
  }

  /**
   * KylinAudio availability(): the device must declare the speech-recognition
   * system capability. Engine creation (service up) is verified lazily in
   * recognize() — probing with a full createEngine here would be too heavy.
   */
  isAvailable(): boolean {
    return canIUse('SystemCapability.AI.SpeechRecognizer');
  }

  /**
   * Recognize 16 kHz mono 16-bit PCM via CoreSpeechKit: createEngine ->
   * setListener -> startListening(pcm audio info) -> writeAudio -> finish.
   * Unlike the Android/Windows adapters, CoreSpeechKit ACCEPTS a PCM buffer,
   * so the audio handed in is really transcribed.
   *
   * CoreSpeechKit exposes neither timestamps nor per-segment confidence, so
   * the final transcript maps to ONE segment covering the whole buffer with
   * the contract default confidence 1.0.
   *
   * Returns a Promise (the CoreSpeechKit surface is callback/promise-based —
   * the sync stub signature cannot drive it). Resolves [] when unavailable,
   * the buffer is empty, the engine errors, or the timeout elapses.
   */
  recognize(pcm16_16kMono: Array<number>): Promise<Array<KylinSegment>> {
    if (pcm16_16kMono.length === 0 || !this.isAvailable()) {
      return Promise.resolve([]);
    }
    const durationSec = pcm16_16kMono.length / 16000;
    return this.ensureEngine().then((engine) => {
      const sessionId = `kylin-audio-${Date.now()}`;
      return new Promise<Array<KylinSegment>>((resolve, reject) => {
        let settled = false;
        const finish = (segments: Array<KylinSegment>): void => {
          if (settled) return;
          settled = true;
          clearTimeout(timer);
          resolve(segments);
        };
        // Grace over the hinted duration; session errors also unblock.
        const timer = setTimeout(() => finish([]), durationSec * 1000 + 5000);

        engine.setListener({
          sessionId,
          onStart: (sid: string, eventMessage: string) => {
            void sid;
            void eventMessage;
          },
          onEvent: (sid: string, event: speechRecognizer.EventId, eventMessage: string) => {
            void sid;
            void event;
            void eventMessage;
          },
          onResult: (sid: string, result: speechRecognizer.SpeechRecognizerResult) => {
            void sid;
            const text = result.result ?? '';
            finish(text.length > 0
              ? [{ text, startSec: 0, endSec: durationSec, confidence: 1.0 }]
              : []);
          },
          onComplete: (sid: string, errorCode: number) => {
            void sid;
            if (errorCode !== 0) {
              if (!settled) {
                settled = true;
                clearTimeout(timer);
                reject(new Error(`CoreSpeechKit error ${errorCode}`));
              }
            }
            // errorCode == 0: onResult already resolved (or resolves []).
          },
        });

        const start: speechRecognizer.StartParams = {
          sessionId,
          audioInfo: {
            audioType: 'pcm',
            sampleRate: 16000,
            soundChannel: 1,
            sampleBit: 16,
          },
          extraParams: {
            recognitionMode: 0, // short-audio mode
            vadBegin: 2000,
            vadEnd: 3000,
            maxAudioDuration: 60000,
          },
        };
        engine.startListening(start);
        // Int16 -> little-endian bytes (device is LE; contract is 16-bit PCM).
        const bytes = new Uint8Array(new Int16Array(pcm16_16kMono).buffer);
        engine.writeAudio(sessionId, bytes);
        engine.finish(sessionId);
      });
    }).catch((err: BusinessError) => {
      throw new Error(`CoreSpeechKitBackend failed: ${err.code} ${err.message}`);
    });
  }

  /** Release the cached engine (call when the backend is no longer used). */
  shutdown(): void {
    if (this.engine !== null) {
      this.engine.shutdown();
      this.engine = null;
    }
  }

  private ensureEngine(): Promise<speechRecognizer.SpeechRecognitionEngine> {
    if (this.engine !== null) {
      return Promise.resolve(this.engine);
    }
    const params: speechRecognizer.CreateEngineParams = {
      language: this.locale(),
      online: 1,
    };
    return speechRecognizer.createEngine(params).then((engine) => {
      this.engine = engine;
      return engine;
    });
  }

  /** Kylin short code -> CoreSpeechKit locale. "auto" falls back to zh-CN
   *  (CoreSpeechKit requires an explicit locale; zh is the primary market). */
  private locale(): string {
    if (this.language === 'zh') return 'zh-CN';
    if (this.language === 'en') return 'en-US';
    if (this.language === 'auto' || this.language === '') return 'zh-CN';
    return this.language;
  }
}
