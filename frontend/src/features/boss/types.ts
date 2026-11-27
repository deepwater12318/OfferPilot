export type ApplicationStage = "to_filter" | "greeted" | "chatting" | "interviewing" | "offer";
export type ImageStatus = "not_sent" | "sent" | "pending_hr_reply";
export type JobSource = "boss" | "manual" | "official" | "referral";
export type IncludeMatchMode = "any" | "all";
export type CompanyLookupProvider = "qichacha" | "aiqicha";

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
  extension_connected: boolean;
  extension_last_seen_at: string | null;
  extension_version: string;
  extension_active_url: string;
  daily_sent_count: number;
}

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

export interface WorkerEvent {
  ts: string;
  level: "info" | "warn" | "error" | "ok";
  message: string;
}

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

export interface BossImportCookiesResult {
  ok: boolean;
  target: "boss" | "qichacha" | "aiqicha";
  imported_count: number;
  has_auth_cookie: boolean;
  message: string;
  worker_status: BossWorkerStatus;
}

export interface CityOption {
  name: string;
  code: string;
}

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

export interface KanbanBoard {
  funnel: KanbanFunnel;
  items: ApplicationCard[];
}
