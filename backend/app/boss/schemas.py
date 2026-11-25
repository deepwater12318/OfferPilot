from datetime import datetime
from typing import Literal
from pydantic import BaseModel, Field, model_validator

ApplicationStage = Literal["to_filter", "greeted", "chatting", "interviewing", "offer"]
ImageStatus = Literal["not_sent", "sent", "pending_hr_reply"]
BossDeliveryAction = Literal[
    "evaluated",
    "skipped",
    "dry_run",
    "greeted",
    "image_sent",
    "pending_hr_reply",
    "risk_paused",
    "error",
]
JobSource = Literal["boss", "manual", "official", "referral"]


class BossConfigOut(BaseModel):
    default_resume_version_id: int | None
    mode: Literal["confirm", "auto"]
    dry_run: bool
    score_threshold: int
    delay_min_sec: int
    delay_max_sec: int
    daily_limit: int
    blacklist_keywords: list[str]
    inactive_hr_patterns: list[str]
    greeting_template: str
    extension_connected: bool
    extension_last_seen_at: datetime | None
    extension_version: str
    extension_active_url: str
    daily_sent_count: int


class BossConfigUpdate(BaseModel):
    default_resume_version_id: int | None = None
    clear_default_resume: bool = False
    mode: Literal["confirm", "auto"] | None = None
    dry_run: bool | None = None
    score_threshold: int | None = Field(default=None, ge=0, le=100)
    delay_min_sec: int | None = Field(default=None, ge=3, le=300)
    delay_max_sec: int | None = Field(default=None, ge=3, le=600)
    daily_limit: int | None = Field(default=None, ge=1, le=200)
    blacklist_keywords: list[str] | None = None
    inactive_hr_patterns: list[str] | None = None
    greeting_template: str | None = None

    @model_validator(mode="after")
    def _validate_delay_range(self) -> "BossConfigUpdate":
        if (
            self.delay_min_sec is not None
            and self.delay_max_sec is not None
            and self.delay_min_sec > self.delay_max_sec
        ):
            raise ValueError("delay_min_sec 不能大于 delay_max_sec")
        return self


class BossHeartbeatRequest(BaseModel):
    extension_version: str = ""
    active_url: str = ""
    status: str = "ready"


class BossDeliveryLogOut(BaseModel):
    id: int
    job_posting_id: int | None
    application_id: int | None
    external_job_id: str
    company: str
    title: str
    action: str
    score: float | None
    reason: str
    greeting_text: str
    created_at: datetime


class BossStatusOut(BaseModel):
    connected: bool
    last_seen_at: datetime | None
    extension_version: str
    active_url: str
    daily_sent_count: int
    daily_limit: int
    recent_logs: list[BossDeliveryLogOut]


class BossEvaluateRequest(BaseModel):
    external_job_id: str | None = None
    company: str = Field(..., min_length=1)
    title: str = Field(..., min_length=1)
    salary_range: str = ""
    city: str = ""
    hr_name: str = ""
    hr_active_text: str = ""
    jd_text: str = Field(..., min_length=1)
    url: str = ""
    track: Literal["java_backend", "ai_app", "general"] = "java_backend"
    resume_version_id: int | None = None
    persist: bool = True


class BossEvaluateOut(BaseModel):
    passed: bool
    blocked_reason: str
    duplicate: bool
    quota_exceeded: bool
    match_score: float
    missing_keywords: list[str]
    greeting: str
    reason: str
    job_posting_id: int | None
    application_id: int | None
    resume_version_id: int | None
    resume_version_name: str
    resume_image_ready: bool
    daily_sent_count: int
    daily_limit: int
    used_fallback: bool = False


class BossRecordActionRequest(BaseModel):
    job_posting_id: int | None = None
    application_id: int | None = None
    external_job_id: str = ""
    company: str = ""
    title: str = ""
    resume_version_id: int | None = None
    action: BossDeliveryAction
    score: float | None = None
    greeting_sent: str = ""
    image_status: ImageStatus | None = None
    reason: str = ""
    dry_run: bool = False


class BossRecordActionOut(BaseModel):
    ok: bool
    action: str
    application_id: int | None
    stage: str | None
    image_status: str | None
    daily_sent_count: int
    daily_limit: int


class ApplicationCardOut(BaseModel):
    id: int
    job_posting_id: int
    resume_version_id: int | None
    resume_version_name: str
    stage: str
    greeting_sent: str
    image_status: str
    interview_time: str
    review_notes: str
    updated_at: datetime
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


class KanbanFunnelOut(BaseModel):
    total: int
    to_filter: int
    greeted: int
    chatting: int
    interviewing: int
    offer: int
    reply_rate: float
    interview_rate: float
    offer_rate: float


class KanbanBoardOut(BaseModel):
    funnel: KanbanFunnelOut
    items: list[ApplicationCardOut]


class ApplicationCreate(BaseModel):
    job_posting_id: int | None = None
    source: JobSource = "official"
    external_job_id: str | None = None
    company: str | None = None
    title: str | None = None
    salary_range: str = ""
    city: str = ""
    hr_name: str = ""
    hr_active_text: str = ""
    jd_text: str = ""
    track: Literal["java_backend", "ai_app", "general"] = "java_backend"
    url: str = ""
    resume_version_id: int | None = None
    stage: ApplicationStage = "greeted"
    greeting_sent: str = ""
    image_status: ImageStatus = "not_sent"
    interview_time: str = ""
    review_notes: str = ""

    @model_validator(mode="after")
    def _validate_job_or_fields(self) -> "ApplicationCreate":
        if self.job_posting_id is None:
            if not (self.company or "").strip() or not (self.title or "").strip():
                raise ValueError("未指定 job_posting_id 时必须填写公司名称与岗位名称")
        return self


class ApplicationUpdate(BaseModel):
    stage: ApplicationStage | None = None
    resume_version_id: int | None = None
    clear_resume_version: bool = False
    greeting_sent: str | None = None
    image_status: ImageStatus | None = None
    interview_time: str | None = None
    review_notes: str | None = None
