import { apiJson } from "../../shared/api";
import type {
  ApplicationCard,
  ApplicationStage,
  BossCandidate,
  BossConfig,
  BossConfigUpdate,
  BossDeliveryLog,
  BossEvaluateResult,
  BossImportCookiesResult,
  BossLoginActionPayload,
  BossWorkerStatus,
  CityOption,
  CompanyLookupProvider,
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

export const getBossCities = () => apiJson<CityOption[]>("/api/boss/cities");

export const getBossWorkerStatus = () => apiJson<BossWorkerStatus>("/api/boss/worker/status");

export const openBossLoginWindow = (target: "boss" | "qichacha" | "aiqicha") =>
  apiJson<BossWorkerStatus>("/api/boss/worker/open-login", {
    method: "POST",
    body: JSON.stringify({ target }),
  });

export const closeBossLoginWindow = (markAuthenticated = true) =>
  apiJson<BossWorkerStatus>(
    `/api/boss/worker/close-login?mark_authenticated=${markAuthenticated ? "true" : "false"}`,
    { method: "POST" }
  );

export const sendBossLoginAction = (payload: BossLoginActionPayload) =>
  apiJson<BossWorkerStatus>("/api/boss/worker/login-action", {
    method: "POST",
    body: JSON.stringify(payload),
  });

export const importBossCookies = (payload: {
  target: "boss" | "qichacha" | "aiqicha";
  cookie_header: string;
}) =>
  apiJson<BossImportCookiesResult>("/api/boss/worker/import-cookies", {
    method: "POST",
    body: JSON.stringify(payload),
  });

export const stopBossWorker = () =>
  apiJson<BossWorkerStatus>("/api/boss/worker/stop", { method: "POST" });

export const listBossCandidates = (params?: { batchId?: string; status?: string; limit?: number }) => {
  const qs = new URLSearchParams();
  if (params?.batchId) qs.set("batch_id", params.batchId);
  if (params?.status && params.status !== "all") qs.set("status_filter", params.status);
  if (params?.limit) qs.set("limit", String(params.limit));
  const suffix = qs.toString() ? `?${qs.toString()}` : "";
  return apiJson<BossCandidate[]>(`/api/boss/candidates${suffix}`);
};

export const fetchBossCandidates = (payload: {
  batch_size?: number;
  target_cities?: string[];
  include_keywords?: string[];
  company_lookup_enabled?: boolean;
  company_lookup_provider?: CompanyLookupProvider;
}) =>
  apiJson<BossWorkerStatus>("/api/boss/candidates/fetch", {
    method: "POST",
    body: JSON.stringify(payload),
  });

export const enrichBossCandidates = (payload: {
  batch_id?: string;
  candidate_ids?: number[];
  provider?: CompanyLookupProvider;
  force_refresh?: boolean;
}) =>
  apiJson<BossWorkerStatus>("/api/boss/candidates/enrich", {
    method: "POST",
    body: JSON.stringify(payload),
  });

export const batchDeliverBossCandidates = (payload: {
  candidate_ids: number[];
  dry_run?: boolean;
  send_resume_image?: boolean;
  greetings?: Record<number, string>;
}) =>
  apiJson<BossWorkerStatus>("/api/boss/candidates/batch-deliver", {
    method: "POST",
    body: JSON.stringify(payload),
  });

export const updateBossCandidate = (
  candidateId: number,
  payload: {
    greeting_text?: string;
    status?: "pending" | "skipped" | "blacklisted";
    add_company_to_blacklist?: boolean;
  }
) =>
  apiJson<BossCandidate>(`/api/boss/candidates/${candidateId}`, {
    method: "PATCH",
    body: JSON.stringify(payload),
  });

export const clearBossCandidates = (batchId?: string) =>
  apiJson<{ deleted: number }>(
    batchId ? `/api/boss/candidates/clear?batch_id=${encodeURIComponent(batchId)}` : "/api/boss/candidates/clear",
    { method: "POST" }
  );
