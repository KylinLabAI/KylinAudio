// sampleOhosArkTsTest — typed facade over the sample's NAPI module.
//
// `libkylin_e2e.so` is loaded by the OHOS loader from the HAP's libs/<abi>/.
// Every `as` cast needed to cross the NAPI boundary lives here so the case file
// (E2eCases.ets) stays ordinary typed ArkTS.

import native from 'libkylin_e2e.so';

export interface ResultView {
  rc: number;
  text: string;
  metaJson: string;
  bytes: number;
  data: Uint8Array;
  sampleRate: number;
  channels: number;
  encoding: number;
}

export interface VadEvent {
  start: number;
  end: number;
}

export interface VadEventsView {
  rc: number;
  segments: VadEvent[];
  count: number;
}

export interface SegmentView {
  text: string;
  start_ms: number;
  end_ms: number;
  confidence: number;
}

export interface AsrText {
  rc: number;
  text: string;
  confidence: number;
}

export interface AsrTimedText {
  rc: number;
  text: string;
  confidence: number;
  timestampsMs: number[];
}

export interface AsrSegments {
  rc: number;
  language: string;
  durationMs: number;
  segments: SegmentView[];
  count: number;
}

export interface SymbolProbe {
  loaded: boolean;
  resolved: number;
  declared: number;
  missing: string;
}

// ------------------------------- ABI -------------------------------

export function capabilities(): string {
  return native.capabilities() as string;
}

export function probe(capability: string): number {
  return native.probe(capability) as number;
}

export function probeSymbols(): SymbolProbe {
  return native.probeSymbols() as SymbolProbe;
}

export function lastErrorInto(buffer: Uint8Array): number {
  return native.lastError(buffer, buffer.length) as number;
}

export function lastErrorText(): string {
  const buffer = new Uint8Array(4096);
  native.lastError(buffer, buffer.length);
  let text = '';
  for (let i = 0; i < buffer.length; i++) {
    if (buffer[i] === 0) {
      break;
    }
    text += String.fromCharCode(buffer[i]);
  }
  return text;
}

export function sha256(bytes: Uint8Array): string {
  return native.sha256(bytes) as string;
}

// ------------------------------- unified handle -------------------------------

export function create(capability: string, configJson: string): bigint {
  return native.create(capability, configJson) as bigint;
}

export function destroy(handle: bigint): void {
  native.destroy(handle);
}

export function process(handle: bigint, pcm: Int16Array | null, sampleRate: number): ResultView {
  return native.process(handle, pcm, sampleRate) as ResultView;
}

export function processText(handle: bigint, text: string): ResultView {
  return native.processText(handle, text) as ResultView;
}

export function resultFreeZeroed(): void {
  native.resultFreeZeroed();
}

// ------------------------------- unified stream -------------------------------

export function streamCreate(capability: string, configJson: string): bigint {
  return native.streamCreate(capability, configJson) as bigint;
}

export function streamDestroy(stream: bigint): void {
  native.streamDestroy(stream);
}

export function streamFeed(stream: bigint, pcm: Int16Array, sampleRate: number): ResultView {
  return native.streamFeed(stream, pcm, sampleRate) as ResultView;
}

export function streamFeedText(stream: bigint, text: string): ResultView {
  return native.streamFeedText(stream, text) as ResultView;
}

export function streamFinalize(stream: bigint): ResultView {
  return native.streamFinalize(stream) as ResultView;
}

// ------------------------------- TTS -------------------------------

export function ttsCreate(configJson: string): bigint {
  return native.ttsCreate(configJson) as bigint;
}

export function ttsSynthesize(handle: bigint, text: string): ResultView {
  return native.ttsSynthesize(handle, text) as ResultView;
}

// ------------------------------- VAD -------------------------------

export function vadCreate(modelPath: string, configJson: string): bigint {
  return native.vadCreate(modelPath, configJson) as bigint;
}

export function vadDestroy(handle: bigint): void {
  native.vadDestroy(handle);
}

export function vadDetect(handle: bigint, pcm: Int16Array, sampleRate: number,
                          maxSegments: number): VadEventsView {
  return native.vadDetect(handle, pcm, sampleRate, maxSegments) as VadEventsView;
}

export function vadStreamCreate(configJson: string): bigint {
  return native.vadStreamCreate(configJson) as bigint;
}

export function vadStreamDestroy(stream: bigint): void {
  native.vadStreamDestroy(stream);
}

export function vadStreamFeed(stream: bigint, pcm: Int16Array, sampleRate: number,
                              maxEvents: number): VadEventsView {
  return native.vadStreamFeed(stream, pcm, sampleRate, maxEvents) as VadEventsView;
}

// ------------------------------- ASR -------------------------------

export function asrCreate(modelPath: string, configJson: string): bigint {
  return native.asrCreate(modelPath, configJson) as bigint;
}

export function asrDestroy(handle: bigint): void {
  native.asrDestroy(handle);
}

export function asrRecognize(handle: bigint, pcm: Int16Array, sampleRate: number,
                             textCapacity: number): AsrText {
  return native.asrRecognize(handle, pcm, sampleRate, textCapacity) as AsrText;
}

export function asrRecognizeStream(handle: bigint, pcm: Int16Array, sampleRate: number,
                                   textCapacity: number, maxSegments: number): AsrTimedText {
  return native.asrRecognizeStream(handle, pcm, sampleRate, textCapacity,
                                   maxSegments) as AsrTimedText;
}

export function asrProbe(backend: number): number {
  return native.asrProbe(backend) as number;
}

export function asrRecognizeV2(handle: bigint, pcm: Int16Array, sampleRate: number,
                               maxSegments: number): AsrSegments {
  return native.asrRecognizeV2(handle, pcm, sampleRate, maxSegments) as AsrSegments;
}

export function asrStreamCreate(modelPath: string, configJson: string): bigint {
  return native.asrStreamCreate(modelPath, configJson) as bigint;
}

export function asrStreamDestroy(stream: bigint): void {
  native.asrStreamDestroy(stream);
}

export function asrStreamFeed(stream: bigint, pcm: Int16Array, sampleRate: number,
                              textCapacity: number): AsrText {
  return native.asrStreamFeed(stream, pcm, sampleRate, textCapacity) as AsrText;
}

export function asrStreamPartial(stream: bigint, textCapacity: number): AsrText {
  return native.asrStreamPartial(stream, textCapacity) as AsrText;
}

export function asrStreamFinalize(stream: bigint, maxSegments: number): AsrSegments {
  return native.asrStreamFinalize(stream, maxSegments) as AsrSegments;
}
