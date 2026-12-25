/**
 * @file Boss 直聘投递控制台、后台 Worker 及投递看板接口封装
 */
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

/** 获取当前 Boss 投递策略配置及扩展在线状态 */
export const getBossConfig = () => apiJson<BossConfig>("/api/boss/config");

/** 更新 Boss 投递策略与风控规则 */
export const updateBossConfig = (payload: BossConfigUpdate) =>
  apiJson<BossConfig>("/api/boss/config", {
    method: "PUT",
    body: JSON.stringify(payload),
  });

/** 查询最近投递、演练与风控审计日志 */
export const listBossLogs = (limit = 30) =>
  apiJson<BossDeliveryLog[]>(`/api/boss/logs?limit=${limit}`);

/** 运行单个 JD 的规则过滤 + AI 匹配评估演练 */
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

/** 获取投递看板数据及各阶段漏斗统计 */
export const getKanbanBoard = (params?: { source?: string; q?: string }) => {
  const qs = new URLSearchParams();
  if (params?.source && params.source !== "all") qs.set("source", params.source);
  if (params?.q?.trim()) qs.set("q", params.q.trim());
  const suffix = qs.toString() ? `?${qs.toString()}` : "";
  return apiJson<KanbanBoard>(`/api/kanban/board${suffix}`);
};

/** 手动新建投递卡片到看板 */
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

/** 更新投递卡片的阶段、简历版本、面试时间或复盘备注 */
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

/** 删除投递卡片 */
export const deleteKanbanApplication = (id: number) =>
  apiJson<void>(`/api/kanban/applications/${id}`, {
    method: "DELETE",
  });

/** 获取支持筛选的城市编码列表 */
export const getBossCities = () => apiJson<CityOption[]>("/api/boss/cities");

/** 轮询后台 Playwright Worker 状态、进度及事件流 */
export const getBossWorkerStatus = () => apiJson<BossWorkerStatus>("/api/boss/worker/status");

/** 打开指定站点（Boss / 企查查 / 爱企查）的实时扫码验证窗口 */
export const openBossLoginWindow = (target: "boss" | "qichacha" | "aiqicha") =>
  apiJson<BossWorkerStatus>("/api/boss/worker/open-login", {
    method: "POST",
    body: JSON.stringify({ target }),
  });

/** 关闭登录窗口并持久化已登录的浏览器会话 */
export const closeBossLoginWindow = (markAuthenticated = true) =>
  apiJson<BossWorkerStatus>(
    `/api/boss/worker/close-login?mark_authenticated=${markAuthenticated ? "true" : "false"}`,
    { method: "POST" }
  );

/** 向内嵌远程浏览器发送点击、拖拽滑块、输入文字或跳转等操作 */
export const sendBossLoginAction = (payload: BossLoginActionPayload) =>
  apiJson<BossWorkerStatus>("/api/boss/worker/login-action", {
    method: "POST",
    body: JSON.stringify(payload),
  });

/** 直接导入浏览器 Cookie 字符串或 JSON 数组以注入后台会话 */
export const importBossCookies = (payload: {
  target: "boss" | "qichacha" | "aiqicha";
  cookie_header: string;
}) =>
  apiJson<BossImportCookiesResult>("/api/boss/worker/import-cookies", {
    method: "POST",
    body: JSON.stringify(payload),
  });

/** 强制停止当前正在执行的后台获取或批量投递任务 */
export const stopBossWorker = () =>
  apiJson<BossWorkerStatus>("/api/boss/worker/stop", { method: "POST" });

/** 查询待审核候选岗位列表 */
export const listBossCandidates = (params?: { batchId?: string; status?: string; limit?: number }) => {
  const qs = new URLSearchParams();
  if (params?.batchId) qs.set("batch_id", params.batchId);
  if (params?.status && params.status !== "all") qs.set("status_filter", params.status);
  if (params?.limit) qs.set("limit", String(params.limit));
  const suffix = qs.toString() ? `?${qs.toString()}` : "";
  return apiJson<BossCandidate[]>(`/api/boss/candidates${suffix}`);
};

/** 触发后台 Worker 抓取候选岗位并可选自动查询工商参保信息 */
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

/** 针对当前批次或指定候选岗位补查/刷新企查查或爱企查工商信息 */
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

/** 批量投递（或 Dry-Run 演练）已勾选的候选岗位 */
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

/** 更新单条候选岗位状态（如跳过、拉黑公司或微调招呼语） */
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

/** 清空待处理候选岗位列表 */
export const clearBossCandidates = (batchId?: string) =>
  apiJson<{ deleted: number }>(
    batchId ? `/api/boss/candidates/clear?batch_id=${encodeURIComponent(batchId)}` : "/api/boss/candidates/clear",
    { method: "POST" }
  );
