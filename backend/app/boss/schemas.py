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
IncludeMatchMode = Literal["any", "all"]
CompanyLookupProvider = Literal["qichacha", "aiqicha"]
CandidateStatus = Literal["pending", "greeted", "dry_run", "skipped", "blacklisted", "failed"]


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
    ai_match_enabled: bool
    include_keywords: list[str]
    include_match_mode: IncludeMatchMode
    target_cities: list[str]
    batch_size: int
    company_lookup_enabled: bool
    company_lookup_provider: CompanyLookupProvider
    send_resume_image: bool
    headless_worker: bool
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
    ai_match_enabled: bool | None = None
    include_keywords: list[str] | None = None
    include_match_mode: IncludeMatchMode | None = None
    target_cities: list[str] | None = None
    batch_size: int | None = Field(default=None, ge=1, le=30)
    company_lookup_enabled: bool | None = None
    company_lookup_provider: CompanyLookupProvider | None = None
    send_resume_image: bool | None = None
    headless_worker: bool | None = None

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
    ai_skipped: bool = False


class CompanyProfileOut(BaseModel):
    id: int
    query_name: str
    legal_name: str
    source: str
    status: str
    insured_count: str
    insured_count_num: int | None
    registered_capital: str
    paid_in_capital: str
    established_date: str
    operating_years: float | None
    operating_status: str
    company_url: str
    raw_note: str
    fetched_at: datetime


class BossCandidateOut(BaseModel):
    id: int
    batch_id: str
    job_posting_id: int | None
    application_id: int | None
    company_profile_id: int | None
    external_job_id: str
    company: str
    company_full_name: str
    title: str
    salary_range: str
    city: str
    hr_name: str
    hr_active_text: str
    jd_text: str
    url: str
    match_score: float | None
    missing_keywords: list[str]
    greeting_text: str
    evaluation_reason: str
    status: str
    error_message: str
    created_at: datetime
    company_profile: CompanyProfileOut | None = None


class BossCandidateUpdate(BaseModel):
    greeting_text: str | None = None
    status: Literal["pending", "skipped", "blacklisted"] | None = None
    add_company_to_blacklist: bool = False


class BossFetchCandidatesRequest(BaseModel):
    batch_size: int | None = Field(default=None, ge=1, le=30)
    target_cities: list[str] | None = None
    include_keywords: list[str] | None = None
    company_lookup_enabled: bool | None = None
    company_lookup_provider: CompanyLookupProvider | None = None


class BossEnrichCandidatesRequest(BaseModel):
    batch_id: str | None = None
    candidate_ids: list[int] | None = None
    provider: CompanyLookupProvider | None = None
    force_refresh: bool = False


class BossBatchDeliverRequest(BaseModel):
    candidate_ids: list[int] = Field(..., min_length=1)
    dry_run: bool | None = None
    send_resume_image: bool | None = None
    greetings: dict[int, str] = Field(default_factory=dict)


class BossOpenLoginRequest(BaseModel):
    target: Literal["boss", "qichacha", "aiqicha"]


class BossLoginActionRequest(BaseModel):
    action: Literal["click", "drag", "type", "press", "goto", "reload"]
    x: int | None = None
    y: int | None = None
    end_x: int | None = None
    end_y: int | None = None
    text: str = ""
    key: str = ""
    url: str = ""


class BossCookieItem(BaseModel):
    name: str = Field(..., min_length=1)
    value: str = ""
    domain: str = ""
    path: str = "/"
    httpOnly: bool = False
    secure: bool = True
    sameSite: str | None = None
    expirationDate: float | None = None
    expires: float | None = None


class BossImportCookiesRequest(BaseModel):
    target: Literal["boss", "qichacha", "aiqicha"]
    cookie_header: str = ""
    cookies: list[BossCookieItem] = Field(default_factory=list)


class WorkerEventOut(BaseModel):
    ts: str
    level: Literal["info", "warn", "error", "ok"]
    message: str


class BossWorkerStatusOut(BaseModel):
    state: Literal[
        "idle",
        "fetching",
        "enriching",
        "delivering",
        "needs_login",
        "risk_paused",
        "completed",
        "stopped",
        "error",
    ]
    phase_message: str
    current: int
    total: int
    active_batch_id: str
    needs_login_target: Literal["", "boss", "qichacha", "aiqicha"] = ""
    company_lookup_warning: str = ""
    error_detail: str = ""
    login_window_open: bool = False
    login_target: Literal["", "boss", "qichacha", "aiqicha"] = ""
    login_current_url: str = ""
    login_has_screenshot: bool = False
    login_viewport_width: int = 1280
    login_viewport_height: int = 760
    login_detected_authenticated: bool = False
    boss_profile_ready: bool = False
    company_profile_ready: bool = False
    events: list[WorkerEventOut] = Field(default_factory=list)


class BossImportCookiesOut(BaseModel):
    ok: bool
    target: Literal["boss", "qichacha", "aiqicha"]
    imported_count: int
    has_auth_cookie: bool
    message: str
    worker_status: BossWorkerStatusOut


class BossPreflightOut(BaseModel):
    known_external_job_ids: list[str] = Field(default_factory=list)
    blacklist_keywords: list[str] = Field(default_factory=list)
    daily_sent_count: int = 0
    daily_limit: int = 60


class BossBatchEvaluateRequest(BaseModel):
    candidate_ids: list[int] = Field(..., min_length=1)
    resume_version_id: int | None = None


class BossStageCandidateRequest(BaseModel):
    batch_id: str = Field(..., min_length=1)
    external_job_id: str = ""
    company: str = Field(..., min_length=1)
    company_full_name: str = ""
    title: str = Field(..., min_length=1)
    salary_range: str = ""
    city: str = ""
    hr_name: str = ""
    hr_active_text: str = ""
    jd_text: str = Field(..., min_length=1)
    url: str = ""
    track: Literal["java_backend", "ai_app", "general"] = "java_backend"
    resume_version_id: int | None = None
    defer_ai: bool = False


class BossStageCandidateOut(BaseModel):
    accepted: bool
    blocked_reason: str = ""
    duplicate: bool = False
    quota_exceeded: bool = False
    candidate: BossCandidateOut | None = None
    company_lookup_cached: bool = False
    company_search_url: str = ""
    daily_sent_count: int = 0
    daily_limit: int = 60
    ai_pending: bool = False


class BossCompanyRawSubmitRequest(BaseModel):
    provider: CompanyLookupProvider = "qichacha"
    url: str = ""
    title: str = ""
    body_text: str = ""
    picked_name: str = ""
    not_found: bool = False


class BossMarkDeliveredRequest(BaseModel):
    action: Literal["greeted", "dry_run", "failed", "skipped"]
    greeting_sent: str = ""
    image_status: ImageStatus = "not_sent"
    resume_version_id: int | None = None
    reason: str = ""
    dry_run: bool = False


class BossMarkDeliveredOut(BaseModel):
    candidate: BossCandidateOut
    action: str
    daily_sent_count: int
    daily_limit: int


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
