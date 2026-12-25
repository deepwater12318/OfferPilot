/**
 * @file Boss 直聘投递控制台与投递看板模块的 TypeScript 类型定义
 * 涵盖策略配置、后台 Worker 轮询状态、企业工商背调档案、候选岗位与看板漏斗统计。
 */

/** 投递看板流转阶段 */
export type ApplicationStage = "to_filter" | "greeted" | "chatting" | "interviewing" | "offer";

/** 简历长图发送状态 */
export type ImageStatus = "not_sent" | "sent" | "pending_hr_reply";

/** 岗位来源渠道 */
export type JobSource = "boss" | "manual" | "official" | "referral";

/** 白名单关键词匹配模式：任意命中 / 全部命中 */
export type IncludeMatchMode = "any" | "all";

/** 企业工商背调数据源：企查查 / 爱企查 */
export type CompanyLookupProvider = "qichacha" | "aiqicha";

/** Boss 投递策略配置及扩展在线状态 */
export interface BossConfig {
  default_resume_version_id: number | null;
  mode: "confirm" | "auto";
  dry_run: boolean;
  score_threshold: number;
  delay_min_sec: number;
  delay_max_sec: number;
  daily_limit: number;
  blacklist_keywords: string[];
  inactive_hr_patterns: string[];
  greeting_template: string;
  ai_match_enabled: boolean;
  include_keywords: string[];
  include_match_mode: IncludeMatchMode;
  target_cities: string[];
  batch_size: number;
  company_lookup_enabled: boolean;
  company_lookup_provider: CompanyLookupProvider;
  send_resume_image: boolean;
  headless_worker: boolean;
  /** Chrome 扩展侧边栏心跳连通状态 */
  extension_connected: boolean;
  extension_last_seen_at: string | null;
  extension_version: string;
  extension_active_url: string;
  daily_sent_count: number;
}

/** 更新 Boss 投递配置请求体（全部字段可选） */
export interface BossConfigUpdate {
  default_resume_version_id?: number | null;
  clear_default_resume?: boolean;
  mode?: "confirm" | "auto";
  dry_run?: boolean;
  score_threshold?: number;
  delay_min_sec?: number;
  delay_max_sec?: number;
  daily_limit?: number;
  blacklist_keywords?: string[];
  inactive_hr_patterns?: string[];
  greeting_template?: string;
  ai_match_enabled?: boolean;
  include_keywords?: string[];
  include_match_mode?: IncludeMatchMode;
  target_cities?: string[];
  batch_size?: number;
  company_lookup_enabled?: boolean;
  company_lookup_provider?: CompanyLookupProvider;
  send_resume_image?: boolean;
  headless_worker?: boolean;
}

/** Boss 投递、演练与风控审计日志条目 */
export interface BossDeliveryLog {
  id: number;
  job_posting_id: number | null;
  application_id: number | null;
  external_job_id: string;
  company: string;
  title: string;
  action: string;
  score: number | null;
  reason: string;
  greeting_text: string;
  created_at: string;
}

/** Dry-Run 单岗位演练评估结果 */
export interface BossEvaluateResult {
  passed: boolean;
  blocked_reason: string;
  duplicate: boolean;
  quota_exceeded: boolean;
  match_score: number;
  missing_keywords: string[];
  greeting: string;
  reason: string;
  job_posting_id: number | null;
  application_id: number | null;
  resume_version_id: number | null;
  resume_version_name: string;
  resume_image_ready: boolean;
  daily_sent_count: number;
  daily_limit: number;
  used_fallback: boolean;
  ai_skipped?: boolean;
}

/** 企业工商核查档案（参保人数、资本、成立年限等） */
export interface CompanyProfile {
  id: number;
  query_name: string;
  legal_name: string;
  source: string;
  status: string;
  insured_count: string;
  insured_count_num: number | null;
  registered_capital: string;
  paid_in_capital: string;
  established_date: string;
  operating_years: number | null;
  operating_status: string;
  company_url: string;
  raw_note: string;
  fetched_at: string;
}

/** 待审核候选岗位（附带工商核查档案与待发送招呼语） */
export interface BossCandidate {
  id: number;
  batch_id: string;
  job_posting_id: number | null;
  application_id: number | null;
  company_profile_id: number | null;
  external_job_id: string;
  company: string;
  company_full_name: string;
  title: string;
  salary_range: string;
  city: string;
  hr_name: string;
  hr_active_text: string;
  jd_text: string;
  url: string;
  match_score: number | null;
  missing_keywords: string[];
  greeting_text: string;
  evaluation_reason: string;
  status: string;
  error_message: string;
  created_at: string;
  company_profile: CompanyProfile | null;
}

/** 后台 Worker 运行事件流日志 */
export interface WorkerEvent {
  ts: string;
  level: "info" | "warn" | "error" | "ok";
  message: string;
}

/** 后台 Playwright Worker 实时运行与登录状态 */
export interface BossWorkerStatus {
  state:
    | "idle"
    | "fetching"
    | "enriching"
    | "delivering"
    | "needs_login"
    | "risk_paused"
    | "completed"
    | "stopped"
    | "error";
  phase_message: string;
  current: number;
  total: number;
  active_batch_id: string;
  needs_login_target: "" | "boss" | "qichacha" | "aiqicha";
  company_lookup_warning: string;
  error_detail: string;
  login_window_open: boolean;
  login_target?: "" | "boss" | "qichacha" | "aiqicha";
  login_current_url?: string;
  login_has_screenshot?: boolean;
  login_viewport_width?: number;
  login_viewport_height?: number;
  login_detected_authenticated?: boolean;
  boss_profile_ready: boolean;
  company_profile_ready: boolean;
  events: WorkerEvent[];
}

/** 远程扫码/验证画面上的鼠键交互动作载荷 */
export interface BossLoginActionPayload {
  action: "click" | "drag" | "type" | "press" | "goto" | "reload";
  x?: number;
  y?: number;
  end_x?: number;
  end_y?: number;
  text?: string;
  key?: string;
  url?: string;
}

/** 导入浏览器 Cookie 后的会话校验结果 */
export interface BossImportCookiesResult {
  ok: boolean;
  target: "boss" | "qichacha" | "aiqicha";
  imported_count: number;
  has_auth_cookie: boolean;
  message: string;
  worker_status: BossWorkerStatus;
}

/** 城市选项条目 */
export interface CityOption {
  name: string;
  code: string;
}

/** 投递看板中的单张投递卡片 */
export interface ApplicationCard {
  id: number;
  job_posting_id: number;
  resume_version_id: number | null;
  resume_version_name: string;
  stage: ApplicationStage;
  greeting_sent: string;
  image_status: ImageStatus;
  interview_time: string;
  review_notes: string;
  updated_at: string;
  source: JobSource | string;
  external_job_id: string | null;
  company: string;
  title: string;
  salary_range: string;
  city: string;
  hr_name: string;
  hr_active_text: string;
  jd_text: string;
  track: string;
  match_score: number | null;
  missing_keywords: string[];
  url: string;
}

/** 投递看板漏斗转化统计 */
export interface KanbanFunnel {
  total: number;
  to_filter: number;
  greeted: number;
  chatting: number;
  interviewing: number;
  offer: number;
  reply_rate: number;
  interview_rate: number;
  offer_rate: number;
}

/** 投递看板完整响应结构 */
export interface KanbanBoard {
  funnel: KanbanFunnel;
  items: ApplicationCard[];
}
