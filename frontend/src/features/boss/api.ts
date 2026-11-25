import { apiJson } from "../../shared/api";
import type {
  ApplicationCard,
  ApplicationStage,
  BossConfig,
  BossConfigUpdate,
  BossDeliveryLog,
  BossEvaluateResult,
  ImageStatus,
  JobSource,
  KanbanBoard,
} from "./types";

export const getBossConfig = () => apiJson<BossConfig>("/api/boss/config");

export const updateBossConfig = (payload: BossConfigUpdate) =>
  apiJson<BossConfig>("/api/boss/config", {
    method: "PUT",
    body: JSON.stringify(payload),
  });

export const listBossLogs = (limit = 30) =>
  apiJson<BossDeliveryLog[]>(`/api/boss/logs?limit=${limit}`);

export const evaluateBossJob = (payload: {
  external_job_id?: string;
  company: string;
  title: string;
  salary_range?: string;
  city?: string;
  hr_name?: string;
  hr_active_text?: string;
  jd_text: string;
  url?: string;
  track?: "java_backend" | "ai_app" | "general";
  resume_version_id?: number | null;
  persist?: boolean;
}) =>
  apiJson<BossEvaluateResult>("/api/boss/evaluate", {
    method: "POST",
    body: JSON.stringify(payload),
  });

export const getKanbanBoard = (params?: { source?: string; q?: string }) => {
  const qs = new URLSearchParams();
  if (params?.source && params.source !== "all") qs.set("source", params.source);
  if (params?.q?.trim()) qs.set("q", params.q.trim());
  const suffix = qs.toString() ? `?${qs.toString()}` : "";
  return apiJson<KanbanBoard>(`/api/kanban/board${suffix}`);
};

export const createKanbanApplication = (payload: {
  job_posting_id?: number;
  source?: JobSource;
  external_job_id?: string;
  company?: string;
  title?: string;
  salary_range?: string;
  city?: string;
  hr_name?: string;
  hr_active_text?: string;
  jd_text?: string;
  track?: "java_backend" | "ai_app" | "general";
  url?: string;
  resume_version_id?: number | null;
  stage?: ApplicationStage;
  greeting_sent?: string;
  image_status?: ImageStatus;
  interview_time?: string;
  review_notes?: string;
}) =>
  apiJson<ApplicationCard>("/api/kanban/applications", {
    method: "POST",
    body: JSON.stringify(payload),
  });

export const updateKanbanApplication = (
  id: number,
  payload: Partial<{
    stage: ApplicationStage;
    resume_version_id: number | null;
    clear_resume_version: boolean;
    greeting_sent: string;
    image_status: ImageStatus;
    interview_time: string;
    review_notes: string;
  }>
) =>
  apiJson<ApplicationCard>(`/api/kanban/applications/${id}`, {
    method: "PATCH",
    body: JSON.stringify(payload),
  });

export const deleteKanbanApplication = (id: number) =>
  apiJson<void>(`/api/kanban/applications/${id}`, {
    method: "DELETE",
  });
