/**
 * @file 面试知识库、错题本与 RAG 问答后端接口封装
 */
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

/** 知识库列表查询筛选参数 */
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

/** 按条件获取知识点列表与分类/星级统计 */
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

/** 获取单条知识点详情及切片列表 */
export function fetchKnowledgeDetail(id: number) {
  return apiJson<KnowledgeItemDetail>(`/api/interview/knowledge/${id}`);
}

/** 手动新建知识点并生成检索切片 */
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

/** 更新知识点掌握度、手动定星或正文内容 */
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

/** 删除单条知识点及其向量/全文索引 */
export function deleteKnowledgeItem(id: number) {
  return apiJson<void>(`/api/interview/knowledge/${id}`, { method: "DELETE" });
}

/** 批量删除选中的知识点 */
export function batchDeleteKnowledgeItems(ids: number[]) {
  return apiJson<{ deleted_count: number }>("/api/interview/knowledge/batch-delete", {
    method: "POST",
    body: JSON.stringify({ ids }),
  });
}

/** 导入内置精选 Top 200 高频面试题库 */
export function seedStarterKnowledge(refreshExisting = false) {
  return apiJson<SeedStarterResult>(
    `/api/interview/knowledge/seed-starter${refreshExisting ? "?refresh_existing=true" : ""}`,
    { method: "POST" }
  );
}

/** 触发 AI 对指定知识点进行深度源码与追问扩写 */
export function expandKnowledgeItem(id: number) {
  return apiJson<KnowledgeItemDetail>(`/api/interview/knowledge/${id}/expand`, {
    method: "POST",
  });
}

/** 获取 RAG 检索引擎当前模型与切片状态 */
export function fetchRagStatus() {
  return apiJson<RagStatus>("/api/interview/rag/status");
}

/** 获取预置的开源八股 Git 仓库清单 */
export function fetchRepoPresets() {
  return apiJson<RepoPreset[]>("/api/interview/repos/presets");
}

/** 同步单个开源仓库、自定义 Git 地址或本地 Markdown 目录 */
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

/** 一键全量同步所有预置开源八股仓库 */
export function syncAllPresetRepos(maxFilesPerRepo = 1000) {
  return apiJson<RepoBatchSyncResult>(
    `/api/interview/repos/sync-all?max_files_per_repo=${maxFilesPerRepo}`,
    { method: "POST" }
  );
}

/** 导入牛客面经文本，自动拆题并进行语义去重涨星 */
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

/** 上传本地 .md / .txt / .pdf 文件并切分为检索切片（使用 FormData 上传，单独处理非 JSON 异常） */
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
      // 忽略非 JSON 错误体
    }
    throw new Error(detail);
  }
  return (await resp.json()) as { id: number; title: string; category: string; chunk_count: number };
}

/** 查询错题本列表 */
export function fetchWrongQuestions(params: { resolved?: boolean; track?: string } = {}) {
  const qs = new URLSearchParams();
  if (params.resolved !== undefined) qs.set("resolved", String(params.resolved));
  if (params.track && params.track !== "all") qs.set("track", params.track);
  const query = qs.toString();
  return apiJson<WrongQuestion[]>(`/api/interview/wrong-questions${query ? `?${query}` : ""}`);
}

/** 新增错题记录（可来源于 RAG 问答主动收藏或模拟面试低分沉淀） */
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

/** 更新错题掌握状态或增加复习次数 */
export function updateWrongQuestion(
  id: number,
  payload: { resolved?: boolean; weakness_note?: string; ideal_answer?: string; increment_review?: boolean }
) {
  return apiJson<WrongQuestion>(`/api/interview/wrong-questions/${id}`, {
    method: "PATCH",
    body: JSON.stringify(payload),
  });
}

/** 删除错题记录 */
export function deleteWrongQuestion(id: number) {
  return apiJson<void>(`/api/interview/wrong-questions/${id}`, { method: "DELETE" });
}

/**
 * 发起知识库 RAG 流式问答（SSE）
 * 按事件流依次回调引用列表（citations）、增量文本块（delta）、结束态（done）与错误（error）。
 */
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
  // 跨 chunk 缓冲未完整换行的 SSE 数据行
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
    // 保留最后一段可能不完整的行，等待下一个 chunk 拼接
    buffer = lines.pop() ?? "";
    for (const line of lines) {
      dispatch(line);
    }
  }
  // 流结束时冲刷残留缓冲区
  if (buffer.trim()) {
    dispatch(buffer);
  }
}
