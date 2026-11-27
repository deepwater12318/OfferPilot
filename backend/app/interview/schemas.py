from datetime import datetime
from typing import Literal
from pydantic import BaseModel, Field

KnowledgeTrack = Literal["java_backend", "ai_app", "general"]
KnowledgeSourceType = Literal["curated", "github_repo", "nowcoder", "local_file"]
MasteryLevel = Literal["unmastered", "fuzzy", "mastered"]
InterviewMode = Literal["mixed", "resume_deep_dive", "fundamentals", "system_design"]
InterviewStyle = Literal["strict_bytedance", "system_architect", "friendly_mentor"]
InterviewStage = Literal["intro", "resume_deep_dive", "fundamentals", "system_design", "wrap_up"]


class KnowledgeChunkOut(BaseModel):
    id: int
    knowledge_item_id: int
    chunk_index: int
    heading_path: str
    child_text: str
    parent_text: str


class KnowledgeItemOut(BaseModel):
    id: int
    title: str
    track: str
    category: str
    source_type: str
    source_ref: str
    company_tag: str
    summary: str
    base_weight: float
    recent_freq: int
    computed_star: float
    manual_star_override: float | None
    display_star: float
    mastery: str
    review_count: int
    chunk_count: int
    created_at: datetime
    updated_at: datetime


class KnowledgeItemDetailOut(KnowledgeItemOut):
    content_md: str
    chunks: list[KnowledgeChunkOut] = Field(default_factory=list)


class KnowledgeCategoryCount(BaseModel):
    category: str
    track: str
    count: int


class KnowledgeSourceCount(BaseModel):
    source: str
    count: int


class KnowledgeListOut(BaseModel):
    items: list[KnowledgeItemOut]
    total: int
    categories: list[KnowledgeCategoryCount]
    sources: list[KnowledgeSourceCount] = Field(default_factory=list)
    high_star_count: int
    mid_star_count: int
    unmastered_count: int
    wrong_question_count: int


class KnowledgeItemCreate(BaseModel):
    title: str = Field(..., min_length=1, max_length=300)
    track: KnowledgeTrack = "java_backend"
    category: str = Field(default="JVM 与并发编程", min_length=1, max_length=120)
    source_type: KnowledgeSourceType = "local_file"
    source_ref: str = ""
    company_tag: str = ""
    summary: str = ""
    content_md: str = Field(..., min_length=1)
    base_weight: float = Field(default=3.5, ge=1.0, le=5.0)
    recent_freq: int = Field(default=0, ge=0, le=999)
    manual_star_override: float | None = Field(default=None, ge=1.0, le=5.0)
    mastery: MasteryLevel = "unmastered"


class KnowledgeItemUpdate(BaseModel):
    title: str | None = Field(default=None, min_length=1, max_length=300)
    category: str | None = Field(default=None, min_length=1, max_length=120)
    company_tag: str | None = None
    summary: str | None = None
    content_md: str | None = Field(default=None, min_length=1)
    mastery: MasteryLevel | None = None
    manual_star_override: float | None = Field(default=None, ge=1.0, le=5.0)
    clear_manual_star: bool = False
    increment_review: bool = False


class RepoPresetOut(BaseModel):
    id: str
    name: str
    repo_url: str
    mirror_url: str
    track: str
    default_category: str
    description: str


class RepoSyncRequest(BaseModel):
    preset_id: str | None = None
    repo_url: str = ""
    mirror_url: str = ""
    local_path: str = ""
    track: KnowledgeTrack = "java_backend"
    category: str = ""
    max_files: int = Field(default=500, ge=1, le=5000)


class RepoSyncResult(BaseModel):
    ok: bool
    created_count: int
    updated_count: int
    chunk_count: int
    message: str


class RepoBatchSyncItemOut(BaseModel):
    preset_id: str
    name: str
    ok: bool
    created_count: int
    updated_count: int
    chunk_count: int
    message: str


class RepoBatchSyncResult(BaseModel):
    ok: bool
    repos_synced: int
    created_count: int
    updated_count: int
    chunk_count: int
    details: list[RepoBatchSyncItemOut] = Field(default_factory=list)
    message: str


class NowcoderImportRequest(BaseModel):
    raw_text: str = Field(..., min_length=5)
    company: str = ""
    track: KnowledgeTrack = "java_backend"


class NowcoderImportItemResult(BaseModel):
    knowledge_item_id: int
    title: str
    category: str
    merged: bool
    similarity: float
    recent_freq: int
    display_star: float


class NowcoderImportResult(BaseModel):
    created_count: int
    merged_count: int
    items: list[NowcoderImportItemResult]


class SeedStarterResult(BaseModel):
    created_count: int
    total_count: int
    chunk_count: int


class RagSearchRequest(BaseModel):
    query: str = Field(..., min_length=1)
    track: Literal["all", "java_backend", "ai_app", "general"] = "all"
    top_k: int = Field(default=5, ge=1, le=15)


class RagChunkHit(BaseModel):
    chunk_id: int
    knowledge_item_id: int
    title: str
    category: str
    track: str
    heading_path: str
    child_text: str
    parent_text: str
    display_star: float
    mastery: str
    vector_rank: int | None = None
    fts_rank: int | None = None
    rrf_score: float
    rerank_score: float | None = None


class RagStatusOut(BaseModel):
    embedding_engine: str
    embedding_model: str
    embedding_dim: int
    rerank_enabled: bool
    rerank_engine: str
    rerank_model: str
    chunk_count: int


class RagChatRequest(BaseModel):
    query: str = Field(..., min_length=1)
    track: Literal["all", "java_backend", "ai_app", "general"] = "all"
    history: list[dict[str, str]] = Field(default_factory=list)
    top_k: int = Field(default=5, ge=1, le=10)


class WrongQuestionCreate(BaseModel):
    knowledge_item_id: int | None = None
    session_id: int | None = None
    title: str = ""
    track: KnowledgeTrack = "java_backend"
    category: str = "牛客高频面经拆解库"
    question_text: str = Field(..., min_length=1)
    user_answer: str = ""
    ideal_answer: str = ""
    weakness_note: str = ""
    score: float | None = Field(default=None, ge=0.0, le=100.0)


class WrongQuestionUpdate(BaseModel):
    resolved: bool | None = None
    weakness_note: str | None = None
    ideal_answer: str | None = None
    increment_review: bool = False


class WrongQuestionOut(BaseModel):
    id: int
    knowledge_item_id: int | None
    session_id: int | None
    title: str
    track: str
    category: str
    question_text: str
    user_answer: str
    ideal_answer: str
    weakness_note: str
    score: float | None
    review_count: int
    resolved: bool
    created_at: datetime
    updated_at: datetime


class InterviewTurn(BaseModel):
    id: str
    role: Literal["interviewer", "candidate"]
    stage: str
    content: str
    duration_sec: int = 0
    score: float | None = None
    weakness_note: str = ""
    ideal_answer: str = ""
    matched_knowledge_item_id: int | None = None
    matched_knowledge_title: str = ""
    created_at: str


class InterviewScores(BaseModel):
    project_depth: float = 0.0
    fundamentals: float = 0.0
    system_design: float = 0.0
    ai_engineering: float = 0.0
    communication: float = 0.0


class MockSessionCreate(BaseModel):
    resume_version_id: int | None = None
    job_posting_id: int | None = None
    focus_knowledge_item_id: int | None = None
    track: KnowledgeTrack = "java_backend"
    mode: InterviewMode = "mixed"
    style: InterviewStyle = "strict_bytedance"


class MockSessionTurnRequest(BaseModel):
    answer_text: str = ""
    duration_sec: int = Field(default=0, ge=0, le=3600)
    action: Literal["answer", "next_stage", "hint"] = "answer"


class MockSessionOut(BaseModel):
    id: int
    resume_version_id: int | None
    resume_version_name: str = ""
    job_posting_id: int | None
    job_title: str = ""
    job_company: str = ""
    focus_knowledge_item_id: int | None
    focus_knowledge_title: str = ""
    track: str
    mode: str
    style: str
    current_stage: str
    status: str
    turn_count: int
    transcript: list[InterviewTurn] = Field(default_factory=list)
    scores: InterviewScores = Field(default_factory=InterviewScores)
    overall_score: float | None = None
    summary_md: str = ""
    wrong_questions: list[WrongQuestionOut] = Field(default_factory=list)
    created_at: datetime
    updated_at: datetime


class MockSessionSummaryOut(BaseModel):
    id: int
    resume_version_name: str = ""
    job_label: str = ""
    track: str
    mode: str
    style: str
    current_stage: str
    status: str
    turn_count: int
    overall_score: float | None = None
    created_at: datetime
    updated_at: datetime


class BatchDeleteKnowledgeRequest(BaseModel):
    ids: list[int] = Field(..., min_length=1, max_length=500)


class BatchDeleteKnowledgeResult(BaseModel):
    deleted_count: int


class VoiceTtsRequest(BaseModel):
    text: str = Field(..., min_length=1, max_length=2500)
    voice: str | None = None
