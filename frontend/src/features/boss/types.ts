export type ApplicationStage = "to_filter" | "greeted" | "chatting" | "interviewing" | "offer";
export type ImageStatus = "not_sent" | "sent" | "pending_hr_reply";
export type JobSource = "boss" | "manual" | "official" | "referral";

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
