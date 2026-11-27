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

export function fetchMockSessions(limit = 30) {
  return apiJson<MockSessionSummary[]>(`/api/interview/sessions?limit=${limit}`);
}

export function fetchMockSession(id: number) {
  return apiJson<MockSession>(`/api/interview/sessions/${id}`);
}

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

export function finishMockSession(id: number) {
  return apiJson<MockSession>(`/api/interview/sessions/${id}/finish`, {
    method: "POST",
  });
}

export function deleteMockSession(id: number) {
  return apiJson<void>(`/api/interview/sessions/${id}`, {
    method: "DELETE",
  });
}

export function fetchTtsAudioBlob(text: string, voice?: string) {
  return apiBlob("/api/interview/voice/tts", {
    method: "POST",
    body: JSON.stringify({ text, voice }),
  });
}

export async function transcribeAudioFile(file: Blob, filename = "speech.webm"): Promise<string> {
  const form = new FormData();
  form.append("file", file, filename);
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

export async function streamMockTurn(
  sessionId: number,
  payload: {
    answer_text?: string;
    duration_sec?: number;
    action: "answer" | "next_stage" | "hint";
  },
  callbacks: {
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

  const dispatch = (line: string) => {
    const trimmed = line.trim();
    if (!trimmed.startsWith("data:")) return;
    const raw = trimmed.slice(5).trim();
    if (!raw) return;
    const evt = JSON.parse(raw) as Record<string, unknown>;
    if (evt.type === "evaluation") {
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
  if (buffer.trim()) {
    dispatch(buffer);
  }
}
