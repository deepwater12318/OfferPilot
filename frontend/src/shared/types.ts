export interface AIConfig {
  preset_name: string;
  base_url: string;
  has_api_key: boolean;
  api_key_masked: string;
  primary_model: string;
  fast_model: string;
  embedding_mode: "local" | "api";
  embedding_model: string;
  embedding_base_url: string;
  has_embedding_api_key: boolean;
  stt_provider: "web_speech" | "whisper_api";
  tts_provider: "edge_tts" | "openai_tts";
  tts_voice: string;
}

export interface AITestResult {
  ok: boolean;
  latency_ms: number;
  model: string;
  message: string;
}

export interface AIModelsResult {
  ok: boolean;
  models: string[];
  message: string;
}

export interface HealthCheckItem {
  name: string;
  label: string;
  status: "ok" | "warn" | "error";
  detail: string;
}

export interface SystemHealth {
  overall: "ok" | "warn" | "error";
  checks: HealthCheckItem[];
}

export interface JobPosting {
  id: number;
  source: string;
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
  created_at: string;
}

export interface DashboardSummary {
  resume_version_count: number;
  job_count: number;
  application_count: number;
  knowledge_count?: number;
  wrong_question_count?: number;
  interview_session_count?: number;
  stage_counts: Record<string, number>;
  recent_jobs: JobPosting[];
  recent_versions: Array<{
    id: number;
    resume_id: number;
    version_name: string;
    render_mode: string;
    template_id: string;
    has_exported_image: boolean;
    has_exported_pdf: boolean;
    updated_at: string;
  }>;
}
