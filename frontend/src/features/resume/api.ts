import { apiJson, formatErrorMessage } from "../../shared/api";
import type {
  DiffProposal,
  ResumeExportResult,
  ResumeSnapshot,
  ResumeTemplateId,
  ResumeVersion,
} from "./types";

export const listResumeVersions = () => apiJson<ResumeVersion[]>("/api/resume/versions");

export const getResumeVersion = (id: number) => apiJson<ResumeVersion>(`/api/resume/versions/${id}`);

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

export const forkResumeVersion = (id: number, version_name: string, template_id?: string) =>
  apiJson<ResumeVersion>(`/api/resume/versions/${id}/fork`, {
    method: "POST",
    body: JSON.stringify({ version_name, template_id }),
  });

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

export const deleteResumeVersion = (id: number) =>
  apiJson<void>(`/api/resume/versions/${id}`, {
    method: "DELETE",
  });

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

export const reparseResumeVersion = (id: number) =>
  apiJson<ResumeVersion>(`/api/resume/versions/${id}/reparse`, {
    method: "POST",
  });

export const listSnapshots = (id: number) =>
  apiJson<ResumeSnapshot[]>(`/api/resume/versions/${id}/snapshots`);

export const restoreSnapshot = (versionId: number, snapshotId: number) =>
  apiJson<ResumeVersion>(`/api/resume/versions/${versionId}/snapshots/${snapshotId}/restore`, {
    method: "POST",
  });

export const undoResumeVersion = (versionId: number) =>
  apiJson<ResumeVersion>(`/api/resume/versions/${versionId}/undo`, {
    method: "POST",
  });

export const revertResumeBlock = (versionId: number, blockId: string) =>
  apiJson<ResumeVersion>(
    `/api/resume/versions/${versionId}/blocks/${encodeURIComponent(blockId)}/revert`,
    {
      method: "POST",
    }
  );

export const exportResume = (versionId: number, format: "pdf" | "png") =>
  apiJson<ResumeExportResult>(`/api/resume/versions/${versionId}/export`, {
    method: "POST",
    body: JSON.stringify({ format }),
  });

interface StreamSseEvent {
  type?: string;
  content?: string;
  proposal?: DiffProposal;
  clean_reply?: string;
  message?: string;
  partial_content?: string;
}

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

    buffer += decoder.decode();
    if (buffer.trim()) {
      for (const line of buffer.split("\n")) {
        if (dispatchSseLine(line, callbacks)) {
          hasTerminalEvent = true;
        }
      }
    }

    if (!hasTerminalEvent) {
      if (options?.signal?.aborted) return;
      callbacks.onError("流式连接意外中断，请重试");
    }
  } catch (err) {
    if (options?.signal?.aborted) return;
    callbacks.onError(formatErrorMessage(err));
  }
}
