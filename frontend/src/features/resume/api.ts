/**
 * 简历工作台 API 封装。
 * 提供简历上传解析、版本派生/删除/切换、单块与多块保存、快照回滚、导出以及 Agent SSE 流式对话接口。
 */
import { apiJson, formatErrorMessage } from "../../shared/api";
import type {
  DiffProposal,
  ResumeExportResult,
  ResumeSnapshot,
  ResumeTemplateId,
  ResumeVersion,
} from "./types";

/** 获取所有简历版本列表 */
export const listResumeVersions = () => apiJson<ResumeVersion[]>("/api/resume/versions");

/** 获取单个简历版本详情 */
export const getResumeVersion = (id: number) => apiJson<ResumeVersion>(`/api/resume/versions/${id}`);

/**
 * 从非 2xx HTTP 响应中尽量提取可读错误信息（优先解析 JSON 的 detail/message 字段）。
 */
async function extractHttpError(resp: Response, fallback: string): Promise<string> {
  try {
    const text = await resp.text();
    if (!text) return fallback;
    try {
      const parsed = JSON.parse(text) as { detail?: unknown; message?: unknown };
      if (typeof parsed.detail === "string" && parsed.detail.trim()) return parsed.detail;
      if (typeof parsed.message === "string" && parsed.message.trim()) return parsed.message;
    } catch {
      // Plain text error body
    }
    return text;
  } catch {
    return fallback;
  }
}

/** 上传 PDF 或 DOCX 简历文件并触发后端解析生成初始版本 */
export async function uploadResumeFile(file: File, track = "java_backend"): Promise<ResumeVersion> {
  const form = new FormData();
  form.append("file", file);
  form.append("track", track);
  const resp = await fetch("/api/resume/upload", { method: "POST", body: form });
  if (!resp.ok) {
    throw new Error(await extractHttpError(resp, `上传失败: HTTP ${resp.status}`));
  }
  return (await resp.json()) as ResumeVersion;
}

/** 基于已有版本派生（Fork）出新简历版本 */
export const forkResumeVersion = (id: number, version_name: string, template_id?: string) =>
  apiJson<ResumeVersion>(`/api/resume/versions/${id}/fork`, {
    method: "POST",
    body: JSON.stringify({ version_name, template_id }),
  });

/** 更新简历版本元信息（名称、渲染模式、模板或关联目标 JD） */
export const updateResumeMeta = (
  id: number,
  body: Partial<{
    version_name: string;
    render_mode: "template" | "original_style";
    template_id: ResumeTemplateId;
    bound_job_id: number;
    clear_bound_job: boolean;
  }>
) =>
  apiJson<ResumeVersion>(`/api/resume/versions/${id}`, {
    method: "PATCH",
    body: JSON.stringify(body),
  });

/** 删除指定简历版本 */
export const deleteResumeVersion = (id: number) =>
  apiJson<void>(`/api/resume/versions/${id}`, {
    method: "DELETE",
  });

/** 更新单个排版文本块内容或字号，并可选择生成历史快照 */
export const updateResumeBlock = (
  id: number,
  body: {
    block_id: string;
    new_text: string;
    mode: "template" | "original_style";
    font_size?: number;
    create_snapshot?: boolean;
    change_summary?: string;
  }
) =>
  apiJson<ResumeVersion>(`/api/resume/versions/${id}/block`, {
    method: "PATCH",
    body: JSON.stringify(body),
  });

/** 批量更新框选的多个文本块（PDF 模式下会自动合并为主块并继承主样式） */
export const updateResumeBlocks = (
  id: number,
  body: {
    block_ids: string[];
    new_text: string;
    mode: "template" | "original_style";
    font_size?: number;
    create_snapshot?: boolean;
    change_summary?: string;
  }
) =>
  apiJson<ResumeVersion>(`/api/resume/versions/${id}/blocks`, {
    method: "PATCH",
    body: JSON.stringify(body),
  });

/** 重新提取原样式版面并调用 AI 解析结构化内容 */
export const reparseResumeVersion = (id: number) =>
  apiJson<ResumeVersion>(`/api/resume/versions/${id}/reparse`, {
    method: "POST",
  });

/** 获取指定简历版本的历史修改快照列表 */
export const listSnapshots = (id: number) =>
  apiJson<ResumeSnapshot[]>(`/api/resume/versions/${id}/snapshots`);

/** 回滚简历版本到指定的历史快照 */
export const restoreSnapshot = (versionId: number, snapshotId: number) =>
  apiJson<ResumeVersion>(`/api/resume/versions/${versionId}/snapshots/${snapshotId}/restore`, {
    method: "POST",
  });

/** 撤回最近一次修改 */
export const undoResumeVersion = (versionId: number) =>
  apiJson<ResumeVersion>(`/api/resume/versions/${versionId}/undo`, {
    method: "POST",
  });

/** 将单个已编辑文本块还原为最初上传时的原文与样式 */
export const revertResumeBlock = (versionId: number, blockId: string) =>
  apiJson<ResumeVersion>(
    `/api/resume/versions/${versionId}/blocks/${encodeURIComponent(blockId)}/revert`,
    {
      method: "POST",
    }
  );

/** 导出简历为 PDF 或高清 PNG 长图 */
export const exportResume = (versionId: number, format: "pdf" | "png") =>
  apiJson<ResumeExportResult>(`/api/resume/versions/${versionId}/export`, {
    method: "POST",
    body: JSON.stringify({ format }),
  });

/** 后端 SSE 流式事件结构 */
interface StreamSseEvent {
  type?: string;
  content?: string;
  proposal?: DiffProposal;
  clean_reply?: string;
  message?: string;
  partial_content?: string;
}

/**
 * 解析并分发单行 SSE `data: {...}` 事件。
 * 返回 true 表示收到终止事件（`done` 或 `error`），用于判断流是否正常结束。
 */
function dispatchSseLine(
  line: string,
  callbacks: {
    onDelta: (chunk: string) => void;
    onProposal: (proposal: DiffProposal) => void;
    onDone: (cleanReply: string) => void;
    onError: (message: string, partialContent?: string) => void;
  }
): boolean {
  const trimmed = line.replace(/\r$/, "");
  if (!trimmed.startsWith("data:")) return false;
  const raw = trimmed.slice(5).trim();
  if (!raw) return false;

  let evt: StreamSseEvent;
  try {
    evt = JSON.parse(raw) as StreamSseEvent;
  } catch {
    // Ignore malformed JSON SSE lines so transient chunks do not abort the stream.
    return false;
  }

  // 按事件类型分发：增量文本、Diff 改写提案、完成或错误
  if (evt.type === "delta" && typeof evt.content === "string") {
    callbacks.onDelta(evt.content);
  } else if (evt.type === "diff_proposal" && evt.proposal) {
    callbacks.onProposal(evt.proposal);
  } else if (evt.type === "done") {
    callbacks.onDone(typeof evt.clean_reply === "string" ? evt.clean_reply : "");
    return true;
  } else if (evt.type === "error") {
    callbacks.onError(evt.message || "流式生成失败", evt.partial_content);
    return true;
  }
  return false;
}

/**
 * 发起简历 Agent 流式对话请求并持续消费 SSE 响应流。
 * 支持通过 `options.signal` 中止旧请求，避免切换段落后出现串流更新。
 */
export async function streamResumeAgentChat(
  versionId: number,
  payload: {
    selected_block_id: string;
    selected_text: string;
    instruction: string;
    quick_action?: "star_quantify" | "match_jd" | "concise_one_page" | "interviewer_critique";
    job_posting_id?: number | null;
  },
  callbacks: {
    onDelta: (chunk: string) => void;
    onProposal: (proposal: DiffProposal) => void;
    onDone: (cleanReply: string) => void;
    onError: (message: string, partialContent?: string) => void;
  },
  options?: { signal?: AbortSignal }
): Promise<void> {
  try {
    const resp = await fetch(`/api/resume/versions/${versionId}/agent/chat`, {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify(payload),
      signal: options?.signal,
    });
    if (!resp.ok || !resp.body) {
      const msg = !resp.ok
        ? await extractHttpError(resp, `请求失败: HTTP ${resp.status}`)
        : `请求失败: HTTP ${resp.status}`;
      callbacks.onError(msg);
      return;
    }

    const reader = resp.body.getReader();
    const decoder = new TextDecoder("utf-8");
    let buffer = "";
    let hasTerminalEvent = false;

    // 逐块读取流并按换行切分 SSE 消息，未完整的一行留在 buffer 等待下一块拼接
    while (true) {
      const { done, value } = await reader.read();
      if (done) break;
      buffer += decoder.decode(value, { stream: true });
      const lines = buffer.split("\n");
      buffer = lines.pop() ?? "";
      for (const line of lines) {
        if (dispatchSseLine(line, callbacks)) {
          hasTerminalEvent = true;
        }
      }
    }

    // 冲刷解码器剩余字节并处理末尾无换行的残留数据
    buffer += decoder.decode();
    if (buffer.trim()) {
      for (const line of buffer.split("\n")) {
        if (dispatchSseLine(line, callbacks)) {
          hasTerminalEvent = true;
        }
      }
    }

    // 流关闭但未收到 done/error 终止事件且非主动取消时，提示连接意外中断
    if (!hasTerminalEvent) {
      if (options?.signal?.aborted) return;
      callbacks.onError("流式连接意外中断，请重试");
    }
  } catch (err) {
    if (options?.signal?.aborted) return;
    callbacks.onError(formatErrorMessage(err));
  }
}
