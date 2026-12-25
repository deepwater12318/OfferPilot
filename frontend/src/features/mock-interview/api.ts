/**
 * 语音模拟面试 API 封装。
 * 提供会话增删查、结束复盘、Edge-TTS 语音合成、语音转文字（STT）以及面试轮次 SSE 流式对话接口。
 */
import { apiBlob, apiJson } from "../../shared/api";
import type { KnowledgeTrack } from "../knowledge/types";
import type {
  InterviewMode,
  InterviewScores,
  InterviewStyle,
  InterviewTurn,
  MockSession,
  MockSessionSummary,
} from "./types";

/** 获取历史模拟面试会话摘要列表 */
export function fetchMockSessions(limit = 30) {
  return apiJson<MockSessionSummary[]>(`/api/interview/sessions?limit=${limit}`);
}

/** 获取指定模拟面试会话完整记录 */
export function fetchMockSession(id: number) {
  return apiJson<MockSession>(`/api/interview/sessions/${id}`);
}

/** 创建并开启一场新的模拟面试会话（返回包含开场首问的会话详情） */
export function createMockSession(payload: {
  resume_version_id?: number | null;
  job_posting_id?: number | null;
  focus_knowledge_item_id?: number | null;
  track: KnowledgeTrack;
  mode: InterviewMode;
  style: InterviewStyle;
}) {
  return apiJson<MockSession>("/api/interview/sessions", {
    method: "POST",
    body: JSON.stringify(payload),
  });
}

/** 手动结束本场面试并生成复盘总结报告 */
export function finishMockSession(id: number) {
  return apiJson<MockSession>(`/api/interview/sessions/${id}/finish`, {
    method: "POST",
  });
}

/** 删除一条历史模拟面试会话 */
export function deleteMockSession(id: number) {
  return apiJson<void>(`/api/interview/sessions/${id}`, {
    method: "DELETE",
  });
}

export interface VoiceRuntimeStatus {
  stt_provider: "local_whisper" | "local_sherpa" | "web_speech" | "whisper_api" | string;
  tts_provider: "local_sherpa" | "edge_tts" | "openai_tts" | string;
  tts_voice: string;
  local_sherpa_installed: boolean;
  local_sherpa_model_ready: boolean;
  local_whisper_installed?: boolean;
  local_whisper_model_ready?: boolean;
  local_sherpa_tts_ready?: boolean;
  local_sherpa_tts_engine?: string;
  model_dir: string;
}

/** 获取后端 STT/TTS 运行配置及本地 SenseVoice 模型就绪状态 */
export function fetchVoiceStatus() {
  return apiJson<VoiceRuntimeStatus>("/api/interview/voice/status");
}

/** 调用后端 TTS 接口将面试官文本合成为可播放的音频 Blob */
export function fetchTtsAudioBlob(text: string, voice?: string) {
  return apiBlob("/api/interview/voice/tts", {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ text, voice }),
  });
}

/** 上传录音音频文件至后端 STT 接口完成语音转文字（支持附带技术栈热词 promptHint） */
export async function transcribeAudioFile(
  file: Blob,
  filename = "speech.wav",
  promptHint = ""
): Promise<string> {
  const form = new FormData();
  form.append("file", file, filename);
  if (promptHint.trim()) {
    form.append("prompt_hint", promptHint.trim());
  }
  const resp = await fetch("/api/interview/voice/stt", {
    method: "POST",
    body: form,
  });
  if (!resp.ok) {
    let detail = `HTTP ${resp.status}`;
    try {
      const parsed = (await resp.json()) as { detail?: string };
      if (parsed?.detail) detail = parsed.detail;
    } catch {
      // ignore non-json
    }
    throw new Error(detail);
  }
  const data = (await resp.json()) as { text: string };
  return data.text;
}

/**
 * 提交候选人回答、切换下一环节或请求提示，并流式消费面试官回复 SSE 事件。
 * 事件顺序通常为：`evaluation`（即时评分与五维雷达更新） -> 多个 `delta`（追问/提示逐字流） -> `done`（完整会话快照）。
 */
export async function streamMockTurn(
  sessionId: number,
  payload: {
    answer_text?: string;
    duration_sec?: number;
    action: "answer" | "next_stage" | "hint";
  },
  callbacks: {
    onAnswerRecorded?: (turn: InterviewTurn) => void;
    onEvaluation?: (evt: {
      turn: InterviewTurn;
      scores: InterviewScores;
      overall_score: number | null;
    }) => void;
    onDelta: (chunk: string) => void;
    onDone: (evt: { clean_reply: string; is_hint?: boolean; session?: MockSession }) => void;
    onError?: (msg: string) => void;
  },
  signal?: AbortSignal
): Promise<void> {
  const resp = await fetch(`/api/interview/sessions/${sessionId}/turn`, {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify(payload),
    signal,
  });
  if (!resp.ok || !resp.body) {
    throw new Error(`模拟面试对话请求失败：HTTP ${resp.status}`);
  }
  const reader = resp.body.getReader();
  const decoder = new TextDecoder("utf-8");
  let buffer = "";

  // 解析单行 SSE `data:` 帧并触发对应回调
  const dispatch = (line: string) => {
    const trimmed = line.trim();
    if (!trimmed.startsWith("data:")) return;
    const raw = trimmed.slice(5).trim();
    if (!raw) return;
    const evt = JSON.parse(raw) as Record<string, unknown>;
    if (evt.type === "answer_recorded") {
      callbacks.onAnswerRecorded?.(evt.turn as InterviewTurn);
    } else if (evt.type === "evaluation") {
      callbacks.onEvaluation?.({
        turn: evt.turn as InterviewTurn,
        scores: evt.scores as InterviewScores,
        overall_score: (evt.overall_score as number | null) ?? null,
      });
    } else if (evt.type === "delta" && typeof evt.content === "string") {
      callbacks.onDelta(evt.content);
    } else if (evt.type === "done") {
      callbacks.onDone({
        clean_reply: String(evt.clean_reply ?? ""),
        is_hint: Boolean(evt.is_hint),
        session: evt.session as MockSession | undefined,
      });
    } else if (evt.type === "error") {
      callbacks.onError?.(String(evt.message ?? "模拟面试流式异常"));
    }
  };

  while (true) {
    const { value, done } = await reader.read();
    if (done) break;
    buffer += decoder.decode(value, { stream: true });
    const lines = buffer.split("\n");
    buffer = lines.pop() ?? "";
    for (const line of lines) {
      dispatch(line);
    }
  }
  // 处理流末尾未以换行符结束的最后一条事件
  if (buffer.trim()) {
    dispatch(buffer);
  }
}
