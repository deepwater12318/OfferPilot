from datetime import datetime
from typing import Literal
from pydantic import BaseModel, Field


class AIConfigUpdate(BaseModel):
    preset_name: str = "deepseek"
    base_url: str = "https://api.deepseek.com/v1"
    api_key: str | None = None
    primary_model: str = "deepseek-chat"
    fast_model: str = "deepseek-chat"
    embedding_mode: Literal["local", "api"] = "local"
    embedding_model: str = "BAAI/bge-small-zh-v1.5"
    embedding_base_url: str = ""
    embedding_api_key: str | None = None
    stt_provider: Literal["web_speech", "whisper_api"] = "web_speech"
    tts_provider: Literal["edge_tts", "openai_tts"] = "edge_tts"
    tts_voice: str = "zh-CN-YunxiNeural"


class AIConfigOut(BaseModel):
    preset_name: str
    base_url: str
    has_api_key: bool
    api_key_masked: str
    primary_model: str
    fast_model: str
    embedding_mode: str
    embedding_model: str
    embedding_base_url: str
    has_embedding_api_key: bool
    stt_provider: str
    tts_provider: str
    tts_voice: str


class AITestRequest(BaseModel):
    base_url: str | None = None
    api_key: str | None = None
    primary_model: str | None = None
    fast_model: str | None = None


class AITestResult(BaseModel):
    ok: bool
    latency_ms: int
    model: str
    message: str


class AIModelsRequest(BaseModel):
    base_url: str | None = None
    api_key: str | None = None


class AIModelsOut(BaseModel):
    ok: bool
    models: list[str]
    message: str


class HealthCheckItem(BaseModel):
    name: str
    label: str
    status: Literal["ok", "warn", "error"]
    detail: str


class SystemHealthOut(BaseModel):
    overall: Literal["ok", "warn", "error"]
    checks: list[HealthCheckItem]


class JobPostingCreate(BaseModel):
    source: Literal["boss", "manual", "official", "referral"] = "manual"
    external_job_id: str | None = None
    company: str = Field(..., min_length=1)
    title: str = Field(..., min_length=1)
    salary_range: str = ""
    city: str = ""
    hr_name: str = ""
    hr_active_text: str = ""
    jd_text: str = Field(..., min_length=1)
    track: Literal["java_backend", "ai_app", "general"] = "java_backend"
    url: str = ""


class JobPostingOut(BaseModel):
    id: int
    source: str
    external_job_id: str | None
    company: str
    title: str
    salary_range: str
    city: str
    hr_name: str
    hr_active_text: str
    jd_text: str
    track: str
    match_score: float | None
    missing_keywords: list[str]
    url: str
    created_at: datetime


class DashboardSummaryOut(BaseModel):
    resume_version_count: int
    job_count: int
    application_count: int
    knowledge_count: int = 0
    wrong_question_count: int = 0
    interview_session_count: int = 0
    stage_counts: dict[str, int]
    recent_jobs: list[JobPostingOut]
    recent_versions: list[dict]
