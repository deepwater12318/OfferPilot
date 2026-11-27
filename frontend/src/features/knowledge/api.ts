import { apiJson } from "../../shared/api";
import type {
  KnowledgeItemDetail,
  KnowledgeListResponse,
  KnowledgeTrack,
  MasteryLevel,
  NowcoderImportResult,
  RagChunkHit,
  RagStatus,
  RepoBatchSyncResult,
  RepoPreset,
  RepoSyncResult,
  SeedStarterResult,
  WrongQuestion,
} from "./types";

export interface KnowledgeQueryParams {
  track?: string;
  category?: string;
  source_tag?: string;
  min_star?: number;
  max_star?: number;
  mastery?: string;
  only_unmastered?: boolean;
  q?: string;
  sort?: "priority" | "star" | "freq" | "updated";
}

export function fetchKnowledgeList(params: KnowledgeQueryParams = {}) {
  const qs = new URLSearchParams();
  if (params.track && params.track !== "all") qs.set("track", params.track);
  if (params.category) qs.set("category", params.category);
  if (params.source_tag && params.source_tag !== "all") qs.set("source_tag", params.source_tag);
  if (params.min_star !== undefined) qs.set("min_star", String(params.min_star));
  if (params.max_star !== undefined) qs.set("max_star", String(params.max_star));
  if (params.mastery && params.mastery !== "all") qs.set("mastery", params.mastery);
  if (params.only_unmastered) qs.set("only_unmastered", "true");
  if (params.q?.trim()) qs.set("q", params.q.trim());
  if (params.sort) qs.set("sort", params.sort);
  const query = qs.toString();
  return apiJson<KnowledgeListResponse>(`/api/interview/knowledge${query ? `?${query}` : ""}`);
}

export function fetchKnowledgeDetail(id: number) {
  return apiJson<KnowledgeItemDetail>(`/api/interview/knowledge/${id}`);
}

export function createKnowledgeItem(payload: {
  title: string;
  track: KnowledgeTrack;
  category: string;
  company_tag?: string;
  summary?: string;
  content_md: string;
  base_weight?: number;
  recent_freq?: number;
  manual_star_override?: number | null;
}) {
  return apiJson<KnowledgeItemDetail>("/api/interview/knowledge", {
    method: "POST",
    body: JSON.stringify(payload),
  });
}

export function updateKnowledgeItem(
  id: number,
  payload: {
    title?: string;
    category?: string;
    company_tag?: string;
    summary?: string;
    content_md?: string;
    mastery?: MasteryLevel;
    manual_star_override?: number | null;
    clear_manual_star?: boolean;
    increment_review?: boolean;
  }
) {
  return apiJson<KnowledgeItemDetail>(`/api/interview/knowledge/${id}`, {
    method: "PATCH",
    body: JSON.stringify(payload),
  });
}

export function deleteKnowledgeItem(id: number) {
  return apiJson<void>(`/api/interview/knowledge/${id}`, { method: "DELETE" });
}

export function batchDeleteKnowledgeItems(ids: number[]) {
  return apiJson<{ deleted_count: number }>("/api/interview/knowledge/batch-delete", {
    method: "POST",
    body: JSON.stringify({ ids }),
  });
}

export function seedStarterKnowledge(refreshExisting = false) {
  return apiJson<SeedStarterResult>(
    `/api/interview/knowledge/seed-starter${refreshExisting ? "?refresh_existing=true" : ""}`,
    { method: "POST" }
  );
}

export function expandKnowledgeItem(id: number) {
  return apiJson<KnowledgeItemDetail>(`/api/interview/knowledge/${id}/expand`, {
    method: "POST",
  });
}

export function fetchRagStatus() {
  return apiJson<RagStatus>("/api/interview/rag/status");
}

export function fetchRepoPresets() {
  return apiJson<RepoPreset[]>("/api/interview/repos/presets");
}

export function syncMarkdownRepo(payload: {
  preset_id?: string | null;
  repo_url?: string;
  mirror_url?: string;
  local_path?: string;
  track?: KnowledgeTrack;
  category?: string;
  max_files?: number;
}) {
  return apiJson<RepoSyncResult>("/api/interview/repos/sync", {
    method: "POST",
    body: JSON.stringify(payload),
  });
}

export function syncAllPresetRepos(maxFilesPerRepo = 1000) {
  return apiJson<RepoBatchSyncResult>(
    `/api/interview/repos/sync-all?max_files_per_repo=${maxFilesPerRepo}`,
    { method: "POST" }
  );
}

export function importNowcoderText(payload: {
  raw_text: string;
  company: string;
  track: KnowledgeTrack;
}) {
  return apiJson<NowcoderImportResult>("/api/interview/import/nowcoder", {
    method: "POST",
    body: JSON.stringify(payload),
  });
}

export async function importLocalDocument(
  file: File,
  track: KnowledgeTrack,
  category: string
): Promise<{ id: number; title: string; category: string; chunk_count: number }> {
  const form = new FormData();
  form.append("file", file);
  form.append("track", track);
  form.append("category", category);
  const resp = await fetch("/api/interview/import/file", {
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
  return (await resp.json()) as { id: number; title: string; category: string; chunk_count: number };
}

export function fetchWrongQuestions(params: { resolved?: boolean; track?: string } = {}) {
  const qs = new URLSearchParams();
  if (params.resolved !== undefined) qs.set("resolved", String(params.resolved));
  if (params.track && params.track !== "all") qs.set("track", params.track);
  const query = qs.toString();
  return apiJson<WrongQuestion[]>(`/api/interview/wrong-questions${query ? `?${query}` : ""}`);
}

export function createWrongQuestion(payload: {
  knowledge_item_id?: number | null;
  session_id?: number | null;
  title?: string;
  track: KnowledgeTrack;
  category?: string;
  question_text: string;
  user_answer?: string;
  ideal_answer?: string;
  weakness_note?: string;
  score?: number | null;
}) {
  return apiJson<WrongQuestion>("/api/interview/wrong-questions", {
    method: "POST",
    body: JSON.stringify(payload),
  });
}

export function updateWrongQuestion(
  id: number,
  payload: { resolved?: boolean; weakness_note?: string; ideal_answer?: string; increment_review?: boolean }
) {
  return apiJson<WrongQuestion>(`/api/interview/wrong-questions/${id}`, {
    method: "PATCH",
    body: JSON.stringify(payload),
  });
}

export function deleteWrongQuestion(id: number) {
  return apiJson<void>(`/api/interview/wrong-questions/${id}`, { method: "DELETE" });
}

export async function streamRagChat(
  payload: {
    query: string;
    track: "all" | KnowledgeTrack;
    history: Array<{ role: "user" | "assistant"; content: string }>;
    top_k?: number;
  },
  callbacks: {
    onCitations: (citations: RagChunkHit[]) => void;
    onDelta: (chunk: string) => void;
    onDone: (evt: { clean_reply: string; citations: RagChunkHit[]; used_fallback?: boolean }) => void;
    onError?: (message: string) => void;
  },
  signal?: AbortSignal
): Promise<void> {
  const resp = await fetch("/api/interview/rag/chat", {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify(payload),
    signal,
  });
  if (!resp.ok || !resp.body) {
    throw new Error(`RAG 问答请求失败：HTTP ${resp.status}`);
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
    if (evt.type === "citations") {
      callbacks.onCitations((evt.citations as RagChunkHit[]) || []);
    } else if (evt.type === "delta" && typeof evt.content === "string") {
      callbacks.onDelta(evt.content);
    } else if (evt.type === "done") {
      callbacks.onDone({
        clean_reply: String(evt.clean_reply ?? ""),
        citations: (evt.citations as RagChunkHit[]) || [],
        used_fallback: Boolean(evt.used_fallback),
      });
    } else if (evt.type === "error") {
      callbacks.onError?.(String(evt.message ?? "RAG 检索异常"));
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
