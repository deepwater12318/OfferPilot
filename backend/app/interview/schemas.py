"""面试知识库、混合 RAG 检索、错题本、模拟面试及语音接口的 Pydantic 数据模型定义。"""

from datetime import datetime
from typing import Literal
from pydantic import BaseModel, Field

# 知识赛道：Java 后端 / AI 应用工程 / 通用基础
KnowledgeTrack = Literal["java_backend", "ai_app", "general"]
# 知识点来源：内置精选 / GitHub 仓库 / 牛客面经 / 本地文件
KnowledgeSourceType = Literal["curated", "github_repo", "nowcoder", "local_file"]
# 掌握程度：未掌握 / 模糊 / 已掌握
MasteryLevel = Literal["unmastered", "fuzzy", "mastered"]
# 模拟面试模式：全流程混合 / 简历深挖 / 高频八股 / 系统设计
InterviewMode = Literal["mixed", "resume_deep_dive", "fundamentals", "system_design"]
# 面试官人设风格
InterviewStyle = Literal["strict_bytedance", "system_architect", "friendly_mentor"]
# 模拟面试五阶段状态
InterviewStage = Literal["intro", "resume_deep_dive", "fundamentals", "system_design", "wrap_up"]


class KnowledgeChunkOut(BaseModel):
    """单条知识点的父子检索切片输出模型。"""

    id: int
    knowledge_item_id: int
    chunk_index: int
    heading_path: str
    child_text: str
    parent_text: str


class KnowledgeItemOut(BaseModel):
    """知识点列表卡片输出模型（包含双维度星级与切片计数）。"""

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
    """知识点详情输出模型，在列表模型基础上附带完整 Markdown 正文与切片列表。"""

    content_md: str
    chunks: list[KnowledgeChunkOut] = Field(default_factory=list)


class KnowledgeCategoryCount(BaseModel):
    """分类维度聚合计数（用于前端侧边栏分类过滤）。"""

    category: str
    track: str
    count: int


class KnowledgeSourceCount(BaseModel):
    """来源维度聚合计数（精选 Top 200 / 各开源仓库 / 本地导入）。"""

    source: str
    count: int


class KnowledgeListOut(BaseModel):
    """知识库列表接口完整返回载荷（含列表、分面计数与星级/错题统计）。"""

    items: list[KnowledgeItemOut]
    total: int
    categories: list[KnowledgeCategoryCount]
    sources: list[KnowledgeSourceCount] = Field(default_factory=list)
    high_star_count: int
    mid_star_count: int
    unmastered_count: int
    wrong_question_count: int


class KnowledgeItemCreate(BaseModel):
    """手动新建知识点请求体。"""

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
    """局部更新知识点请求体（支持修改掌握度、人工星级与累加复习次数）。"""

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
    """预设开源八股仓库元信息响应模型。"""

    id: str
    name: str
    repo_url: str
    mirror_url: str
    track: str
    default_category: str
    description: str


class RepoSyncRequest(BaseModel):
    """同步 Git 仓库或本地 Markdown 目录请求体。"""

    preset_id: str | None = None
    repo_url: str = ""
    mirror_url: str = ""
    local_path: str = ""
    track: KnowledgeTrack = "java_backend"
    category: str = ""
    max_files: int = Field(default=500, ge=1, le=5000)


class RepoSyncResult(BaseModel):
    """单仓同步结果统计。"""

    ok: bool
    created_count: int
    updated_count: int
    chunk_count: int
    message: str


class RepoBatchSyncItemOut(BaseModel):
    """全仓批量同步中单个仓库的执行结果明细。"""

    preset_id: str
    name: str
    ok: bool
    created_count: int
    updated_count: int
    chunk_count: int
    message: str


class RepoBatchSyncResult(BaseModel):
    """一键同步全部预设开源仓库的汇总响应。"""

    ok: bool
    repos_synced: int
    created_count: int
    updated_count: int
    chunk_count: int
    details: list[RepoBatchSyncItemOut] = Field(default_factory=list)
    message: str


class NowcoderImportRequest(BaseModel):
    """牛客/社区面经原文智能拆解导入请求体。"""

    raw_text: str = Field(..., min_length=5)
    company: str = ""
    track: KnowledgeTrack = "java_backend"


class NowcoderImportItemResult(BaseModel):
    """单道拆分面经题目的去重合并/新建结果。"""

    knowledge_item_id: int
    title: str
    category: str
    merged: bool
    similarity: float
    recent_freq: int
    display_star: float


class NowcoderImportResult(BaseModel):
    """牛客面经批量导入响应汇总。"""

    created_count: int
    merged_count: int
    items: list[NowcoderImportItemResult]


class SeedStarterResult(BaseModel):
    """Top 200 种子题库批量初始化结果。"""

    created_count: int
    total_count: int
    chunk_count: int


class RagSearchRequest(BaseModel):
    """混合 RAG 检索请求体。"""

    query: str = Field(..., min_length=1)
    track: Literal["all", "java_backend", "ai_app", "general"] = "all"
    top_k: int = Field(default=5, ge=1, le=15)


class RagChunkHit(BaseModel):
    """混合检索命中切片结果（含向量/FTS 各自排名、RRF 融合分与 Cross-Encoder 精排分）。"""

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
    """RAG 引擎当前运行状态输出（向量模型、精排模型与总切片数）。"""

    embedding_engine: str
    embedding_model: str
    embedding_dim: int
    rerank_enabled: bool
    rerank_engine: str
    rerank_model: str
    chunk_count: int


class RagChatRequest(BaseModel):
    """流式 RAG 私教问答请求体（支持附带近期多轮对话历史）。"""

    query: str = Field(..., min_length=1)
    track: Literal["all", "java_backend", "ai_app", "general"] = "all"
    history: list[dict[str, str]] = Field(default_factory=list)
    top_k: int = Field(default=5, ge=1, le=10)


class WrongQuestionCreate(BaseModel):
    """手动创建错题记录请求体。"""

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
    """更新错题解决状态、短板说明或复习次数请求体。"""

    resolved: bool | None = None
    weakness_note: str | None = None
    ideal_answer: str | None = None
    increment_review: bool = False


class WrongQuestionOut(BaseModel):
    """错题本条目响应模型。"""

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
    """模拟面试单轮对话记录（面试官提问或候选人作答及其评分元数据）。"""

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
    """模拟面试五维能力评分模型。"""

    project_depth: float = 0.0
    fundamentals: float = 0.0
    system_design: float = 0.0
    ai_engineering: float = 0.0
    communication: float = 0.0


class MockSessionCreate(BaseModel):
    """创建模拟面试会话请求体（支持绑定简历版本、目标 JD 或专项考点）。"""

    resume_version_id: int | None = None
    job_posting_id: int | None = None
    focus_knowledge_item_id: int | None = None
    track: KnowledgeTrack = "java_backend"
    mode: InterviewMode = "mixed"
    style: InterviewStyle = "strict_bytedance"


class MockSessionTurnRequest(BaseModel):
    """模拟面试单轮交互请求体（提交作答 ``answer``、切下一阶段 ``next_stage`` 或要提示 ``hint``）。"""

    answer_text: str = ""
    duration_sec: int = Field(default=0, ge=0, le=3600)
    action: Literal["answer", "next_stage", "hint"] = "answer"


class MockSessionOut(BaseModel):
    """模拟面试会话完整详情响应模型。"""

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
    """模拟面试历史列表精简摘要模型。"""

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
    """批量删除知识点请求体。"""

    ids: list[int] = Field(..., min_length=1, max_length=500)


class BatchDeleteKnowledgeResult(BaseModel):
    """批量删除知识点响应结果。"""

    deleted_count: int


class VoiceTtsRequest(BaseModel):
    """文字转语音（TTS）合成请求体。"""

    text: str = Field(..., min_length=1, max_length=2500)
    voice: str | None = None
