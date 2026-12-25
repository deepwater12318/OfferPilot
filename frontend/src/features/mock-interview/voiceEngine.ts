/**
 * @file voiceEngine.ts
 * @description 模拟面试真·语音连麦核心引擎：
 * 1. `encodeWav16kMono`：将浏览器麦克风 Float32 PCM 帧重采样并打包为标准 16kHz 16-bit 单声道 WAV（后端零 FFmpeg 即可解码）；
 * 2. `SentenceStreamSplitter`：将 LLM 流式输出的 delta 按标点切成短句，让 AI 面试官在生成第一句话时立刻开口播报；
 * 3. `VoiceAudioPlayer`：同步解锁浏览器 AudioContext 彻底规避自动播放拦截，按序播放 TTS 队列并支持随时打断与播完自动回调；
 * 4. `PcmWavRecorder`：基于通用 `getUserMedia` + RMS 音量静音检测（VAD）实现「说完停顿自动提交」，不依赖 Chrome/Google Web Speech。
 */

const TARGET_SAMPLE_RATE = 16000;
const SENTENCE_END_RE = /[。！？!?;；\n]/;
const FIRST_CLAUSE_END_RE = /[，,、。！？!?;；\n]/;

/** 合并多个 Float32Array 音频块，线性重采样至 16kHz 并编码为标准 44 字节头 RIFF/WAVE 16-bit PCM Blob */
export function encodeWav16kMono(chunks: Float32Array[], inputSampleRate: number): Blob {
  const totalLen = chunks.reduce((sum, c) => sum + c.length, 0);
  const merged = new Float32Array(totalLen);
  let offset = 0;
  for (const chunk of chunks) {
    merged.set(chunk, offset);
    offset += chunk.length;
  }

  // 若设备采集采样率（如 44.1kHz / 48kHz）与 16kHz 不同，做线性插值下采样
  let samples = merged;
  if (inputSampleRate > 0 && inputSampleRate !== TARGET_SAMPLE_RATE && totalLen > 0) {
    const ratio = inputSampleRate / TARGET_SAMPLE_RATE;
    const outLen = Math.max(1, Math.round(totalLen / ratio));
    const resampled = new Float32Array(outLen);
    for (let i = 0; i < outLen; i += 1) {
      const pos = i * ratio;
      const idx = Math.floor(pos);
      const frac = pos - idx;
      const s0 = merged[idx] ?? 0;
      const s1 = merged[Math.min(idx + 1, totalLen - 1)] ?? s0;
      resampled[i] = s0 + (s1 - s0) * frac;
    }
    samples = resampled;
  }

  const byteLength = 44 + samples.length * 2;
  const buffer = new ArrayBuffer(byteLength);
  const view = new DataView(buffer);

  const writeAscii = (pos: number, text: string) => {
    for (let i = 0; i < text.length; i += 1) {
      view.setUint8(pos + i, text.charCodeAt(i));
    }
  };

  // 标准 RIFF / WAVE 文件头
  writeAscii(0, "RIFF");
  view.setUint32(4, 36 + samples.length * 2, true);
  writeAscii(8, "WAVE");
  writeAscii(12, "fmt ");
  view.setUint32(16, 16, true); // PCM fmt chunk size
  view.setUint16(20, 1, true); // audio format = 1 (PCM)
  view.setUint16(22, 1, true); // channels = 1 (mono)
  view.setUint32(24, TARGET_SAMPLE_RATE, true); // sampleRate
  view.setUint32(28, TARGET_SAMPLE_RATE * 2, true); // byteRate = sampleRate * channels * bytesPerSample
  view.setUint16(32, 2, true); // blockAlign = channels * bytesPerSample
  view.setUint16(34, 16, true); // bitsPerSample = 16
  writeAscii(36, "data");
  view.setUint32(40, samples.length * 2, true);

  // 将 [-1, 1] 浮点采样量化为有符号 16-bit 小端整数
  let writePos = 44;
  for (let i = 0; i < samples.length; i += 1) {
    const clamped = Math.max(-1, Math.min(1, samples[i]));
    view.setInt16(writePos, clamped < 0 ? clamped * 0x8000 : clamped * 0x7fff, true);
    writePos += 2;
  }

  return new Blob([buffer], { type: "audio/wav" });
}

/** 将 SSE 流式 delta 实时切分为完整可朗读短句；可选首句按逗号提前切出，让 AI 极速开口 */
export class SentenceStreamSplitter {
  private buffer = "";
  private readonly minLen: number;
  private readonly splitFirstOnComma: boolean;
  private readonly firstClauseMinLen: number;
  private emittedFirst = false;

  constructor(minLen = 10, splitFirstOnComma = false, firstClauseMinLen = 6) {
    this.minLen = minLen;
    this.splitFirstOnComma = splitFirstOnComma;
    this.firstClauseMinLen = firstClauseMinLen;
  }

  /** 追加一段 delta，返回已达到播报条件的短句列表 */
  push(delta: string): string[] {
    if (!delta) return [];
    this.buffer += delta;
    const ready: string[] = [];
    while (true) {
      const useFirstClause = this.splitFirstOnComma && !this.emittedFirst;
      const threshold = useFirstClause ? this.firstClauseMinLen : this.minLen;
      const re = useFirstClause ? FIRST_CLAUSE_END_RE : SENTENCE_END_RE;
      if (this.buffer.length < threshold) break;
      let splitIdx = -1;
      for (let i = threshold - 1; i < this.buffer.length; i += 1) {
        if (re.test(this.buffer[i])) {
          splitIdx = i;
          break;
        }
      }
      if (splitIdx === -1) break;
      const sentence = this.buffer.slice(0, splitIdx + 1).trim();
      this.buffer = this.buffer.slice(splitIdx + 1);
      if (sentence) {
        ready.push(sentence);
        this.emittedFirst = true;
      }
    }
    return ready;
  }

  /** 流结束时吐出缓冲区剩余的尾句 */
  flush(): string[] {
    const tail = this.buffer.trim();
    this.buffer = "";
    if (tail) this.emittedFirst = true;
    return tail ? [tail] : [];
  }

  reset(): void {
    this.buffer = "";
    this.emittedFirst = false;
  }
}

interface PlayerCallbacks {
  onSpeakingChange?: (speaking: boolean) => void;
  onDrain?: () => void;
  onError?: (err: unknown) => void;
}

interface QueueEntry {
  text: string;
  fetcher: (sentence: string) => Promise<Blob>;
  audioPromise: Promise<Blob> | null;
}

const SILENT_WAV_DATA_URI =
  "data:audio/wav;base64,UklGRigAAABXQVZFZm10IBIAAAABAAEARKwAAIhYAQACABAAAABkYXRhAgAAAAEA";

/**
 * 语音播报队列播放器（单实例持久 `<audio>` 优先）：
 * - 在用户点击按钮时同步调用 `unlock()`，用 1 帧静音 WAV 永久解锁同一枚 `<audio>` 元素；
 *   后续即使 Windows 切麦/蓝牙耳机重连导致 `AudioContext` 挂起，或由静音检测自动触发第二轮追问，
 *   复用同一枚 `<audio>` 切 `src` 仍可稳定有声播放！
 * - 采用「当前句播放 + 最多预取下 1 句（1-ahead prefetch）」策略，避免多句并发争抢本地 CPU；
 * - 调用 `stop()` 可随时打断 AI 发言并清空未播放句段，播放受阻时明确通过 `onError` 上报绝不静默吞错。
 */
export class VoiceAudioPlayer {
  private sharedAudio: HTMLAudioElement | null = null;
  private queue: QueueEntry[] = [];
  private processing = false;
  private currentObjectUrl: string | null = null;
  private cancelCurrentPlay: (() => void) | null = null;
  private generation = 0;
  private streamOpen = false;
  private hadErrorInTurn = false;
  private enqueuedInTurn = false;
  private callbacks: PlayerCallbacks;

  constructor(callbacks: PlayerCallbacks = {}) {
    this.callbacks = callbacks;
  }

  updateCallbacks(callbacks: PlayerCallbacks): void {
    this.callbacks = callbacks;
  }

  private ensureAudio(): HTMLAudioElement | null {
    if (typeof Audio === "undefined") return null;
    if (!this.sharedAudio) {
      this.sharedAudio = new Audio();
      this.sharedAudio.preload = "auto";
    }
    return this.sharedAudio;
  }

  /** 必须在用户点击手势的同步栈内调用，用静音 WAV 永久解锁这枚持久 `<audio>` 实例 */
  unlock(): void {
    const audio = this.ensureAudio();
    if (!audio) return;
    if (this.processing) return;
    try {
      audio.src = SILENT_WAV_DATA_URI;
      const p = audio.play();
      if (p && typeof p.catch === "function") {
        p.catch(() => {
          // 某些无音频设备的测试环境（jsdom）会 reject，静默忽略即可
        });
      }
    } catch {
      // ignore
    }
  }

  /** 标记当前流式回答是否仍在产生句子；关闭时若队列已空且已入队过句子，确保补发 onDrain */
  setStreamOpen(open: boolean): void {
    if (open) {
      this.streamOpen = true;
      this.hadErrorInTurn = false;
      this.enqueuedInTurn = false;
      return;
    }
    this.streamOpen = false;
    if (!this.processing && this.queue.length === 0) {
      this.callbacks.onSpeakingChange?.(false);
      if (this.enqueuedInTurn && !this.hadErrorInTurn) {
        this.enqueuedInTurn = false;
        this.callbacks.onDrain?.();
      }
    }
  }

  private startEntryFetch(entry: QueueEntry | undefined): void {
    if (!entry || entry.audioPromise) return;
    entry.audioPromise = entry.fetcher(entry.text);
    // 防止未消费的 Promise 触发 unhandledRejection
    entry.audioPromise.catch(() => {});
  }

  /** 入队一段待朗读文本（最多只提前预取下 1 句，避免多句并发打爆本地 CPU） */
  enqueue(text: string, fetcher: (sentence: string) => Promise<Blob>): void {
    const clean = text.trim();
    if (!clean) return;
    this.enqueuedInTurn = true;
    const entry: QueueEntry = { text: clean, fetcher, audioPromise: null };
    this.queue.push(entry);
    if (!this.processing) {
      this.startEntryFetch(this.queue[0]);
      void this.drainLoop(this.generation);
    }
  }

  private async drainLoop(runGen: number): Promise<void> {
    this.processing = true;
    this.callbacks.onSpeakingChange?.(true);

    while (this.queue.length > 0 && runGen === this.generation) {
      const item = this.queue.shift()!;
      this.startEntryFetch(item);
      try {
        const blob = await item.audioPromise!;
        if (runGen !== this.generation) break;
        // 当前句拿到音频即将开口时，才启动下一句的单句预取，做到首句独占 CPU + 句间零卡顿
        this.startEntryFetch(this.queue[0]);
        await this.playBlob(blob, runGen);
      } catch (err) {
        if (runGen !== this.generation) break;
        this.hadErrorInTurn = true;
        this.callbacks.onError?.(err);
      }
    }

    if (runGen === this.generation) {
      this.processing = false;
      if (this.queue.length === 0) {
        this.callbacks.onSpeakingChange?.(false);
        if (!this.streamOpen && this.enqueuedInTurn && !this.hadErrorInTurn) {
          this.enqueuedInTurn = false;
          this.callbacks.onDrain?.();
        }
      } else {
        void this.drainLoop(runGen);
      }
    }
  }

  private async playBlob(blob: Blob, runGen: number): Promise<void> {
    if (typeof URL.createObjectURL !== "function") return;
    const audio = this.ensureAudio();
    if (!audio) return;

    const url = URL.createObjectURL(blob);
    this.currentObjectUrl = url;
    await new Promise<void>((resolve, reject) => {
      let settled = false;
      const cleanup = () => {
        audio.onended = null;
        audio.onerror = null;
        if (this.currentObjectUrl === url) {
          URL.revokeObjectURL(url);
          this.currentObjectUrl = null;
        }
        if (this.cancelCurrentPlay === finishOk) {
          this.cancelCurrentPlay = null;
        }
      };
      const finishOk = () => {
        if (settled) return;
        settled = true;
        cleanup();
        resolve();
      };
      const finishErr = (err: unknown) => {
        if (settled) return;
        settled = true;
        cleanup();
        reject(err);
      };

      if (runGen !== this.generation) {
        finishOk();
        return;
      }

      this.cancelCurrentPlay = finishOk;
      audio.onended = finishOk;
      audio.onerror = () => finishErr(new Error("音频解码或播放失败"));
      audio.src = url;
      audio.currentTime = 0;
      const playPromise = audio.play();
      if (playPromise && typeof playPromise.catch === "function") {
        playPromise.catch((err) => {
          if (runGen !== this.generation) {
            finishOk();
            return;
          }
          finishErr(new Error(`浏览器拦截了自动播放（${String(err?.message || err)}），请点「恢复播报」`));
        });
      }
    });
  }

  /** 立即打断当前正在播放的语音并清空后续队列 */
  stop(): void {
    this.generation += 1;
    this.streamOpen = false;
    this.enqueuedInTurn = false;
    this.hadErrorInTurn = false;
    this.queue = [];
    this.processing = false;
    if (this.cancelCurrentPlay) {
      this.cancelCurrentPlay();
    }
    if (this.sharedAudio) {
      this.sharedAudio.onended = null;
      this.sharedAudio.onerror = null;
      try {
        this.sharedAudio.pause();
      } catch {
        // ignore
      }
    }
    if (this.currentObjectUrl) {
      URL.revokeObjectURL(this.currentObjectUrl);
      this.currentObjectUrl = null;
    }
    this.callbacks.onSpeakingChange?.(false);
  }
}

export interface RecorderOptions {
  autoStopOnSilence?: boolean;
  silenceMs?: number;
  maxDurationMs?: number;
  onLevel?: (rms: number) => void;
  onComplete: (wavBlob: Blob, durationSec: number) => void;
  onError: (message: string) => void;
}

/** 检测当前浏览器是否支持标准麦克风采集接口 */
export function isLocalRecorderSupported(): boolean {
  return (
    typeof navigator !== "undefined" &&
    Boolean(navigator.mediaDevices && typeof navigator.mediaDevices.getUserMedia === "function")
  );
}

/**
 * 通用 PCM WAV 录音器（支持可选 RMS 静音自动停顿检测 VAD）。
 * 不依赖 Chrome/Google 的 Web Speech API，在 Edge、Chrome、国产 Chromium 浏览器下均可稳定录音。
 */
export class PcmWavRecorder {
  private stream: MediaStream | null = null;
  private ctx: AudioContext | null = null;
  private sourceNode: MediaStreamAudioSourceNode | null = null;
  private processor: ScriptProcessorNode | null = null;
  private muteGain: GainNode | null = null;
  private chunks: Float32Array[] = [];
  private sampleRate = 16000;
  private startedAt = 0;
  private active = false;
  private hasSpoken = false;
  private loudFrames = 0;
  private lastVoiceAt = 0;
  private options: RecorderOptions;

  constructor(options: RecorderOptions) {
    this.options = options;
  }

  async start(): Promise<void> {
    if (!isLocalRecorderSupported()) {
      throw new Error("当前浏览器不支持麦克风采集（getUserMedia）");
    }
    const stream = await navigator.mediaDevices.getUserMedia({
      audio: {
        echoCancellation: true,
        noiseSuppression: true,
        autoGainControl: true,
        channelCount: 1,
      },
    });
    const w = window as unknown as {
      AudioContext?: typeof AudioContext;
      webkitAudioContext?: typeof AudioContext;
    };
    const AudioCtx = w.AudioContext || w.webkitAudioContext;
    if (!AudioCtx) {
      stream.getTracks().forEach((t) => t.stop());
      throw new Error("当前浏览器不支持 Web Audio API");
    }

    this.stream = stream;
    this.ctx = new AudioCtx();
    if (this.ctx.state === "suspended") {
      await this.ctx.resume().catch(() => {});
    }
    this.sampleRate = this.ctx.sampleRate;
    this.chunks = [];
    this.hasSpoken = false;
    this.loudFrames = 0;
    this.startedAt = Date.now();
    this.lastVoiceAt = this.startedAt;
    this.active = true;

    const source = this.ctx.createMediaStreamSource(stream);
    const processor = this.ctx.createScriptProcessor(4096, 1, 1);
    const muteGain = this.ctx.createGain();
    muteGain.gain.value = 0; // 避免将麦克风直通回扬声器产生啸叫

    const silenceMs = this.options.silenceMs ?? 1800;
    const maxDurationMs = this.options.maxDurationMs ?? 120000;

    processor.onaudioprocess = (event) => {
      if (!this.active) return;
      const input = event.inputBuffer.getChannelData(0);
      this.chunks.push(new Float32Array(input));

      let sumSq = 0;
      for (let i = 0; i < input.length; i += 1) {
        sumSq += input[i] * input[i];
      }
      const rms = Math.sqrt(sumSq / input.length);
      this.options.onLevel?.(rms);

      const now = Date.now();
      // 连续 2 帧音量高于阈值判定为用户已开口，避免键盘轻响误触发自动发送
      if (rms > 0.018) {
        this.loudFrames += 1;
        this.lastVoiceAt = now;
        if (this.loudFrames >= 2) {
          this.hasSpoken = true;
        }
      } else {
        this.loudFrames = 0;
        if (rms > 0.012) {
          this.lastVoiceAt = now;
        }
      }

      if (now - this.startedAt >= maxDurationMs) {
        this.stopAndEmit();
        return;
      }

      if (
        this.options.autoStopOnSilence &&
        this.hasSpoken &&
        now - this.startedAt >= 700 &&
        now - this.lastVoiceAt >= silenceMs
      ) {
        this.stopAndEmit();
      }
    };

    source.connect(processor);
    processor.connect(muteGain);
    muteGain.connect(this.ctx.destination);

    this.sourceNode = source;
    this.processor = processor;
    this.muteGain = muteGain;
  }

  /** 手动停止录音并打包触发 onComplete 回调 */
  stopAndEmit(): void {
    if (!this.active) return;
    this.active = false;
    const durationSec = Math.max(1, Math.round((Date.now() - this.startedAt) / 1000));
    const captured = this.chunks;
    const sr = this.sampleRate;
    this.chunks = [];
    this.releaseResources();

    if (captured.length === 0) {
      this.options.onError("未采集到有效音频，请检查麦克风设备");
      return;
    }
    const wavBlob = encodeWav16kMono(captured, sr);
    this.options.onComplete(wavBlob, durationSec);
  }

  /** 取消本次录音并释放麦克风（不触发提交回调） */
  cancel(): void {
    this.active = false;
    this.chunks = [];
    this.releaseResources();
  }

  private releaseResources(): void {
    if (this.processor) {
      this.processor.onaudioprocess = null;
      this.processor.disconnect();
      this.processor = null;
    }
    if (this.sourceNode) {
      this.sourceNode.disconnect();
      this.sourceNode = null;
    }
    if (this.muteGain) {
      this.muteGain.disconnect();
      this.muteGain = null;
    }
    if (this.stream) {
      this.stream.getTracks().forEach((t) => t.stop());
      this.stream = null;
    }
    if (this.ctx) {
      void this.ctx.close().catch(() => {});
      this.ctx = null;
    }
  }
}
