/**
 * @file types.ts
 * @description 前端跨模块共享的核心领域类型定义（AI 模型配置、系统体检、职位 JD 与工作台总览数据）。
 */

/** AI 模型路由、向量检索与语音服务配置 */
export interface AIConfig {
  /** 当前选用的预设服务商标识（如 deepseek / qwen / openai） */
  preset_name: string;
  /** OpenAI 兼容接口的基础地址 */
  base_url: string;
  /** 是否已在后端安全存储主模型 API Key（明文不会下发到前端） */
  has_api_key: boolean;
  /** 脱敏展示用的 API Key 掩码（如 sk-****1234） */
  api_key_masked: string;
  /** 主力强模型 ID（用于简历精修、模拟面试深挖等复杂任务） */
  primary_model: string;
  /** 轻量快模型 ID（用于 JD 匹配打分、打招呼语生成等高频任务） */
  fast_model: string;
  /** 向量检索模式：本地离线向量或远程 API 向量 */
  embedding_mode: "local" | "api";
  /** Embedding 模型名称 */
  embedding_model: string;
  /** 远程 Embedding API 的自定义 Base URL */
  embedding_base_url: string;
  /** 是否已单独配置 Embedding API Key */
  has_embedding_api_key: boolean;
  /** 模拟面试语音识别（STT）引擎 */
  stt_provider: "local_whisper" | "local_sherpa" | "web_speech" | "whisper_api";
  /** 模拟面试语音合成（TTS）引擎 */
  tts_provider: "local_sherpa" | "edge_tts" | "openai_tts";
  /** TTS 播报音色名称 */
  tts_voice: string;
}

/** AI 连通性测试接口返回结果 */
export interface AITestResult {
  ok: boolean;
  /** 本次探测耗时（毫秒） */
  latency_ms: number;
  /** 实际响应探测的模型 ID */
  model: string;
  message: string;
}

/** 中转站可用模型列表拉取结果 */
export interface AIModelsResult {
  ok: boolean;
  models: string[];
  message: string;
}

/** 单项本地依赖或数据目录健康检查结果 */
export interface HealthCheckItem {
  name: string;
  label: string;
  status: "ok" | "warn" | "error";
  detail: string;
}

/** 系统整体健康体检结果 */
export interface SystemHealth {
  overall: "ok" | "warn" | "error";
  checks: HealthCheckItem[];
}

/** 统一 JD 池中的目标岗位信息 */
export interface JobPosting {
  id: number;
  /** 岗位来源渠道（manual / boss / official / referral 等） */
  source: string;
  external_job_id: string | null;
  company: string;
  title: string;
  salary_range: string;
  city: string;
  hr_name: string;
  hr_active_text: string;
  jd_text: string;
  /** 岗位技术方向赛道（如 java_backend） */
  track: string;
  /** 与当前简历的匹配度评分（未评估时为 null） */
  match_score: number | null;
  /** 诊断出的简历缺失关键词列表 */
  missing_keywords: string[];
  url: string;
  created_at: string;
}

/** 工作台首页聚合总览数据结构 */
export interface DashboardSummary {
  resume_version_count: number;
  job_count: number;
  application_count: number;
  knowledge_count?: number;
  wrong_question_count?: number;
  interview_session_count?: number;
  /** 各投递阶段对应的记录数量映射 */
  stage_counts: Record<string, number>;
  /** 最近录入或更新的目标岗位列表 */
  recent_jobs: JobPosting[];
  /** 最近编辑的简历版本列表 */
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
