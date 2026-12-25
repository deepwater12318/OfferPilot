"""核心模块 Pydantic 请求/响应 Schema 定义模块。

职责：
定义 `/api/core` 路由层及配套 Service 层使用的输入校验模型与输出序列化模型，
涵盖 AI 服务商配置、连通性测速、模型拉取、系统健康检查、JD 管理及工作台概览。

上下游调用关系：
- 上游：`app.core.router` 用于 FastAPI 请求体验证与 `response_model` 序列化。
- 下游：`app.core.health_service` 与 `app.core.job_service` 构造并返回对应 Schema 实例。
"""

from datetime import datetime
from typing import Literal
from pydantic import BaseModel, Field


class AIConfigUpdate(BaseModel):
    """更新 AI 与语音配置请求体；密钥字段传 None 或空串表示保持原值不变。"""

    preset_name: str = "deepseek"
    base_url: str = "https://api.deepseek.com/v1"
    api_key: str | None = None
    primary_model: str = "deepseek-chat"
    fast_model: str = "deepseek-chat"
    embedding_mode: Literal["local", "api"] = "local"
    embedding_model: str = "BAAI/bge-small-zh-v1.5"
    embedding_base_url: str = ""
    embedding_api_key: str | None = None
    stt_provider: Literal["local_whisper", "local_sherpa", "web_speech", "whisper_api"] = "local_whisper"
    tts_provider: Literal["local_sherpa", "edge_tts", "openai_tts"] = "local_sherpa"
    tts_voice: str = "zh-CN-YunxiNeural"


class AIConfigOut(BaseModel):
    """AI 配置查询响应体，仅暴露密钥配置状态与脱敏掩码。"""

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
    """AI 连通性测试请求体，支持传入未保存的临时表单参数。"""

    base_url: str | None = None
    api_key: str | None = None
    primary_model: str | None = None
    fast_model: str | None = None


class AITestResult(BaseModel):
    """AI 连通性测试结果响应体，包含是否成功、耗时（ms）、实际路由模型及提示信息。"""

    ok: bool
    latency_ms: int
    model: str
    message: str


class AIModelsRequest(BaseModel):
    """拉取上游模型列表请求体，支持传入临时 Base URL 与 API Key。"""

    base_url: str | None = None
    api_key: str | None = None


class AIModelsOut(BaseModel):
    """上游模型列表查询响应体。"""

    ok: bool
    models: list[str]
    message: str


class HealthCheckItem(BaseModel):
    """单项基础设施健康检查结果。"""

    name: str
    label: str
    status: Literal["ok", "warn", "error"]
    detail: str


class SystemHealthOut(BaseModel):
    """系统整体健康自检汇总响应体。"""

    overall: Literal["ok", "warn", "error"]
    checks: list[HealthCheckItem]


class JobPostingCreate(BaseModel):
    """创建或更新目标 JD 的请求体。"""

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
    """目标 JD 详情响应体（包含反序列化后的缺失关键词列表）。"""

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
    """工作台首页概览聚合数据响应体。"""

    resume_version_count: int
    job_count: int
    application_count: int
    knowledge_count: int = 0
    wrong_question_count: int = 0
    interview_session_count: int = 0
    stage_counts: dict[str, int]
    recent_jobs: list[JobPostingOut]
    recent_versions: list[dict]
