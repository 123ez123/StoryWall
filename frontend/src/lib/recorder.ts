import { api } from "./api.ts";
import { deleteClipLocal, listClips, putChunk, putClip, readChunks, sha256Blob } from "./idb.ts";

export type Phase = "idle" | "preparing" | "recording" | "finalizing" | "error";
export type RecordMode = "append" | "replace" | "note";

const RETRY = [2000, 5000, 15000, 30000, 60000];

export class SceneRecorder {
  phase: Phase = "idle";
  clipId = "";
  startedAt = 0;
  seconds = 0;
  level = 0;
  message = "";
  mode: RecordMode = "append";
  cardId = "";
  versionId = "";
  revision = 1;
  private recorder: MediaRecorder | null = null;
  private stream: MediaStream | null = null;
  private audio: AudioContext | null = null;
  private seq = 0;
  private mime = "";
  private chunkWrites: Promise<unknown>[] = [];
  private timer = 0;
  private levelTimer = 0;
  private listeners = new Set<() => void>();

  subscribe(fn: () => void) {
    this.listeners.add(fn);
    return () => {
      this.listeners.delete(fn);
    };
  }

  private emit() {
    this.seconds = this.startedAt ? (performance.now() - this.startedAt) / 1000 : 0;
    this.listeners.forEach((fn) => fn());
  }

  async start(target: { cardId: string; versionId: string; revision: number; mode: RecordMode }) {
    if (this.phase !== "idle") return;
    if (!window.isSecureContext) {
      this.fail("当前地址不是安全上下文。本机请用 http://localhost 或 127.0.0.1；远程必须使用 Tailscale Serve 的 HTTPS，不要用 http://100.x 地址。");
      return;
    }
    if (!navigator.mediaDevices?.getUserMedia) {
      this.fail("这个浏览器不支持录音。");
      return;
    }
    this.phase = "preparing";
    this.message = "正在打开麦克风";
    this.cardId = target.cardId;
    this.versionId = target.versionId;
    this.revision = target.revision;
    this.mode = target.mode;
    this.clipId = crypto.randomUUID();
    this.seq = 0;
    this.emit();
    try {
      const stream = await navigator.mediaDevices.getUserMedia({ audio: true });
      this.stream = stream;
      this.mime = pickMime();
      const recorder = new MediaRecorder(stream, this.mime ? { mimeType: this.mime } : undefined);
      this.recorder = recorder;
      await putClip({
        clipId: this.clipId,
        cardId: this.cardId,
        versionId: this.versionId,
        revision: this.revision,
        mode: this.mode,
        mime: recorder.mimeType || this.mime || "audio/webm",
        createdAt: Date.now(),
        complete: false,
        interrupted: false,
        confirmed: false,
      });
      this.chunkWrites = [];
      recorder.ondataavailable = (event) => {
        if (!event.data || event.data.size === 0) return;
        const seq = this.seq++;
        this.chunkWrites.push(putChunk(this.clipId, seq, event.data));
      };
      recorder.start(1000);
      this.phase = "recording";
      this.startedAt = performance.now();
      this.message = "录音中";
      this.watchLevel(stream);
      this.timer = window.setTimeout(() => void this.finish("max"), 180000);
      this.emit();
    } catch (error) {
      this.fail(micMessage(error));
    }
  }

  async finish(reason: "normal" | "cancel" | "blur" | "hidden" | "max" | "short") {
    if (this.phase !== "recording" && this.phase !== "preparing") return;
    this.phase = "finalizing";
    this.message = "正在收尾";
    window.clearTimeout(this.timer);
    this.emit();
    const elapsed = this.startedAt ? performance.now() - this.startedAt : 0;
    const clipId = this.clipId;
    await this.stopDevices();
    await Promise.all(this.chunkWrites);
    const tooShort = reason !== "cancel" && elapsed < 300;
    const cancel = reason === "cancel" || tooShort;
    if (cancel) {
      await deleteClipLocal(clipId);
      this.phase = "idle";
      this.message = reason === "cancel" ? "已取消，本段未保存" : "录音太短";
      this.startedAt = 0;
      this.emit();
      return;
    }
    await putClip({
      clipId,
      cardId: this.cardId,
      versionId: this.versionId,
      revision: this.revision,
      mode: this.mode,
      mime: this.mime,
      createdAt: Date.now(),
      complete: true,
      interrupted: reason === "blur" || reason === "hidden",
      confirmed: false,
    });
    this.phase = "idle";
    this.startedAt = 0;
    this.message = reason === "max" ? "已到 3 分钟，本段已保存，可以继续追加" : "本段已保存，正在上传";
    this.emit();
    void uploadClip(clipId);
  }

  private fail(message: string) {
    this.phase = "error";
    this.message = message;
    this.emit();
    void this.stopDevices();
    window.setTimeout(() => {
      if (this.phase === "error") {
        this.phase = "idle";
        this.emit();
      }
    }, 50);
  }

  private async stopDevices() {
    window.clearInterval(this.levelTimer);
    const recorder = this.recorder;
    this.recorder = null;
    if (recorder && recorder.state !== "inactive") {
      await new Promise<void>((resolve) => {
        recorder.onstop = () => resolve();
        recorder.stop();
      });
    }
    this.stream?.getTracks().forEach((track) => track.stop());
    this.stream = null;
    if (this.audio) await this.audio.close().catch(() => undefined);
    this.audio = null;
    this.level = 0;
  }

  private watchLevel(stream: MediaStream) {
    const audio = new AudioContext();
    this.audio = audio;
    const source = audio.createMediaStreamSource(stream);
    const analyser = audio.createAnalyser();
    analyser.fftSize = 256;
    source.connect(analyser);
    const data = new Uint8Array(analyser.fftSize);
    this.levelTimer = window.setInterval(() => {
      analyser.getByteTimeDomainData(data);
      let sum = 0;
      for (const value of data) {
        const centered = (value - 128) / 128;
        sum += centered * centered;
      }
      this.level = Math.min(1, Math.sqrt(sum / data.length) * 4);
      this.emit();
    }, 80);
  }
}

function pickMime() {
  const candidates = ["audio/webm;codecs=opus", "audio/mp4"];
  for (const candidate of candidates) {
    if (typeof MediaRecorder !== "undefined" && MediaRecorder.isTypeSupported(candidate)) return candidate;
  }
  return "";
}

function micMessage(error: unknown) {
  const name = error instanceof DOMException ? error.name : "";
  if (name === "NotAllowedError" || name === "SecurityError") {
    return "麦克风权限被拒绝。Chrome / Edge：地址栏锁形图标 → 网站设置 → 麦克风。Safari：设置 → 网站 → 麦克风。";
  }
  if (name === "NotFoundError") return "没有找到麦克风。";
  if (name === "NotReadableError") return "麦克风正被其他程序占用。";
  return "录音没有开始。即使浏览器声称支持这种格式，设备资源不足时仍可能失败。";
}

export async function uploadClip(clipId: string, attempt = 0) {
  const clips = await listClips();
  const clip = clips.find((item) => item.clipId === clipId);
  if (!clip || clip.confirmed) return;
  const parts = await readChunks(clipId);
  if (!parts.length) return;
  const blob = new Blob(parts.map((part) => part.blob), { type: clip.mime || parts[0].blob.type });
  const sha = await sha256Blob(blob);
  try {
    const body = new FormData();
    body.set("clip_id", clip.clipId);
    body.set("card_id", clip.cardId);
    body.set("version_id", clip.versionId);
    body.set("mode", clip.mode);
    body.set("base_revision", String(clip.revision));
    body.set("sha256", sha);
    body.set("mime", clip.mime || blob.type || "application/octet-stream");
    body.set("file", blob, "take.bin");
    await api("/api/clips/upload", { method: "POST", body });
    await deleteClipLocal(clipId);
  } catch {
    const wait = attempt < RETRY.length ? RETRY[attempt] : 60000;
    window.setTimeout(() => void uploadClip(clipId, attempt + 1), wait);
  }
}

export async function resumeCompleteClips() {
  const clips = await listClips();
  for (const clip of clips) {
    if (clip.complete && !clip.confirmed) void uploadClip(clip.clipId);
  }
}

export async function pendingSummary() {
  const clips = await listClips();
  const pending = clips.filter((clip) => !clip.confirmed);
  const interrupted = pending.filter((clip) => !clip.complete);
  return { pending, interrupted };
}

export function approximateSeconds(chunks: number) {
  return chunks;
}
