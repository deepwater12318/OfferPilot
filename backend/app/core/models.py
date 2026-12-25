"""系统全量 SQLAlchemy ORM 数据模型定义模块。

职责：
集中定义核心配置、简历版本与快照、JD 职位、投递看板、Boss 自动投递与企业背调缓存、
知识库父子切片、模拟面试会话及错题本全部 12 张核心关系表。

上下游调用关系：
- 上游：`app.core.database.init_db` 导入本模块完成元数据建表。
- 下游：Core / Resume / Interview / Boss 各业务 Service 与 Router 直接对这些 ORM 实体执行 CRUD。
"""

from datetime import datetime, timezone
from sqlalchemy import Boolean, DateTime, Float, ForeignKey, Integer, String, Text
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.core.database import Base


def _utcnow() -> datetime:
    """生成带 UTC 时区的当前时间戳，作为 ORM 字段默认创建时间/更新时间工厂。"""
    return datetime.now(timezone.utc)


class AIProviderConfig(Base):
    """AI 大模型、向量 Embedding 与语音（STT/TTS）服务商配置表。"""

    __tablename__ = "ai_provider_configs"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    preset_name: Mapped[str] = mapped_column(String(64), default="deepseek")
    base_url: Mapped[str] = mapped_column(String(512), default="https://api.deepseek.com/v1")
    # 密钥经 SecretBox Fernet 加密后落盘，绝不以明文存入 SQLite
    api_key_encrypted: Mapped[str] = mapped_column(Text, default="")
    primary_model: Mapped[str] = mapped_column(String(128), default="deepseek-chat")
    fast_model: Mapped[str] = mapped_column(String(128), default="deepseek-chat")
    embedding_mode: Mapped[str] = mapped_column(String(32), default="local")
    embedding_model: Mapped[str] = mapped_column(String(128), default="BAAI/bge-small-zh-v1.5")
    embedding_base_url: Mapped[str] = mapped_column(String(512), default="")
    embedding_api_key_encrypted: Mapped[str] = mapped_column(Text, default="")
    stt_provider: Mapped[str] = mapped_column(String(32), default="local_whisper")
    tts_provider: Mapped[str] = mapped_column(String(32), default="local_sherpa")
    tts_voice: Mapped[str] = mapped_column(String(64), default="zh-CN-YunxiNeural")
    is_active: Mapped[bool] = mapped_column(Boolean, default=True)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_utcnow, onupdate=_utcnow)


class Resume(Base):
    """简历主表，对应一份导入的原始简历资产，可派生多个定向改写版本（`ResumeVersion`）。"""

    __tablename__ = "resumes"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    title: Mapped[str] = mapped_column(String(200), nullable=False)
    track: Mapped[str] = mapped_column(String(64), default="java_backend")
    source_file_path: Mapped[str] = mapped_column(Text, default="")
    source_file_type: Mapped[str] = mapped_column(String(16), default="pdf")
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_utcnow)

    versions: Mapped[list["ResumeVersion"]] = relationship(
        back_populates="resume", cascade="all, delete-orphan"
    )


class ResumeVersion(Base):
    """简历版本表，保存结构化简历 JSON、原样式排版树、工作副本及导出 PDF/长图路径。"""

    __tablename__ = "resume_versions"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    resume_id: Mapped[int] = mapped_column(ForeignKey("resumes.id", ondelete="CASCADE"), nullable=False)
    version_name: Mapped[str] = mapped_column(String(200), nullable=False)
    render_mode: Mapped[str] = mapped_column(String(32), default="original_style")
    template_id: Mapped[str] = mapped_column(String(64), default="minimal_dev")
    # 绑定的目标 JD 被删除时仅置空外键，不级联删除用户的简历版本
    bound_job_id: Mapped[int | None] = mapped_column(ForeignKey("job_postings.id", ondelete="SET NULL"), nullable=True)
    structured_json: Mapped[str] = mapped_column(Text, default="{}")
    original_layout_json: Mapped[str] = mapped_column(Text, default="{}")
    working_docx_path: Mapped[str] = mapped_column(Text, default="")
    exported_pdf_path: Mapped[str] = mapped_column(Text, default="")
    exported_image_path: Mapped[str] = mapped_column(Text, default="")
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_utcnow, onupdate=_utcnow)

    resume: Mapped["Resume"] = relationship(back_populates="versions")
    snapshots: Mapped[list["ResumeSnapshot"]] = relationship(
        back_populates="version", cascade="all, delete-orphan"
    )


class ResumeSnapshot(Base):
    """简历版本历史快照表，用于 AI 改写或手动编辑前的回滚与 Diff 对比。"""

    __tablename__ = "resume_snapshots"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    version_id: Mapped[int] = mapped_column(ForeignKey("resume_versions.id", ondelete="CASCADE"), nullable=False)
    structured_json: Mapped[str] = mapped_column(Text, default="{}")
    original_layout_json: Mapped[str] = mapped_column(Text, default="{}")
    change_summary: Mapped[str] = mapped_column(String(300), default="")
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_utcnow)

    version: Mapped["ResumeVersion"] = relationship(back_populates="snapshots")


class JobPosting(Base):
    """目标职位（JD）表，支持手动录入、官网/内推收集以及 Boss 扩展/Worker 自动抓取去重。"""

    __tablename__ = "job_postings"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    source: Mapped[str] = mapped_column(String(32), default="manual")
    # 外部平台岗位唯一标识（nullable+unique 允许多个手动 JD 均为 NULL，同时对抓取岗位防重复入库）
    external_job_id: Mapped[str | None] = mapped_column(String(128), unique=True, nullable=True)
    company: Mapped[str] = mapped_column(String(200), nullable=False)
    title: Mapped[str] = mapped_column(String(200), nullable=False)
    salary_range: Mapped[str] = mapped_column(String(64), default="")
    city: Mapped[str] = mapped_column(String(64), default="")
    hr_name: Mapped[str] = mapped_column(String(64), default="")
    hr_active_text: Mapped[str] = mapped_column(String(64), default="")
    jd_text: Mapped[str] = mapped_column(Text, nullable=False)
    track: Mapped[str] = mapped_column(String(64), default="java_backend")
    match_score: Mapped[float | None] = mapped_column(Float, nullable=True)
    missing_keywords_json: Mapped[str] = mapped_column(Text, default="[]")
    url: Mapped[str] = mapped_column(Text, default="")
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_utcnow)


class Application(Base):
    """求职投递看板记录表，跟踪每个 JD 的投递阶段、打招呼话术、简历图发送状态及面试复盘笔记。"""

    __tablename__ = "applications"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    job_posting_id: Mapped[int] = mapped_column(ForeignKey("job_postings.id", ondelete="CASCADE"), nullable=False)
    resume_version_id: Mapped[int | None] = mapped_column(ForeignKey("resume_versions.id", ondelete="SET NULL"), nullable=True)
    stage: Mapped[str] = mapped_column(String(32), default="to_filter")
    greeting_sent: Mapped[str] = mapped_column(Text, default="")
    image_status: Mapped[str] = mapped_column(String(32), default="not_sent")
    interview_time: Mapped[str] = mapped_column(String(64), default="")
    review_notes: Mapped[str] = mapped_column(Text, default="")
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_utcnow, onupdate=_utcnow)


class BossConfig(Base):
    """Boss直聘自动化策略配置与 Chrome 侧边栏扩展实时心跳状态表。"""

    __tablename__ = "boss_configs"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    default_resume_version_id: Mapped[int | None] = mapped_column(
        ForeignKey("resume_versions.id", ondelete="SET NULL"), nullable=True
    )
    mode: Mapped[str] = mapped_column(String(16), default="confirm")
    dry_run: Mapped[bool] = mapped_column(Boolean, default=True)
    score_threshold: Mapped[int] = mapped_column(Integer, default=75)
    delay_min_sec: Mapped[int] = mapped_column(Integer, default=18)
    delay_max_sec: Mapped[int] = mapped_column(Integer, default=42)
    daily_limit: Mapped[int] = mapped_column(Integer, default=60)
    blacklist_keywords_json: Mapped[str] = mapped_column(
        Text, default='["外包", "驻场", "人力", "劳务派遣", "培训机构"]'
    )
    inactive_hr_patterns_json: Mapped[str] = mapped_column(
        Text, default='["半年前活跃", "年前活跃", "3月前活跃", "近半年活跃"]'
    )
    greeting_template: Mapped[str] = mapped_column(
        Text,
        default="您好，我对贵司该岗位非常感兴趣，我的核心技术栈与项目经历高度契合，期待进一步沟通！",
    )
    ai_match_enabled: Mapped[bool] = mapped_column(Boolean, default=True)
    include_keywords_json: Mapped[str] = mapped_column(Text, default="[]")
    include_match_mode: Mapped[str] = mapped_column(String(16), default="any")
    target_cities_json: Mapped[str] = mapped_column(Text, default="[]")
    batch_size: Mapped[int] = mapped_column(Integer, default=10)
    company_lookup_enabled: Mapped[bool] = mapped_column(Boolean, default=True)
    company_lookup_provider: Mapped[str] = mapped_column(String(32), default="qichacha")
    send_resume_image: Mapped[bool] = mapped_column(Boolean, default=True)
    headless_worker: Mapped[bool] = mapped_column(Boolean, default=True)
    extension_last_seen_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    extension_version: Mapped[str] = mapped_column(String(32), default="")
    extension_active_url: Mapped[str] = mapped_column(Text, default="")
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_utcnow, onupdate=_utcnow)


class CompanyProfile(Base):
    """企业工商与参保人数背调缓存表（如企查查查询结果），用于辅助过滤空壳/外包公司。"""

    __tablename__ = "company_profiles"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    query_name: Mapped[str] = mapped_column(String(200), unique=True, index=True, nullable=False)
    legal_name: Mapped[str] = mapped_column(String(240), default="")
    source: Mapped[str] = mapped_column(String(32), default="qichacha")
    status: Mapped[str] = mapped_column(String(32), default="pending")
    insured_count: Mapped[str] = mapped_column(String(64), default="")
    insured_count_num: Mapped[int | None] = mapped_column(Integer, nullable=True)
    registered_capital: Mapped[str] = mapped_column(String(100), default="")
    paid_in_capital: Mapped[str] = mapped_column(String(100), default="")
    established_date: Mapped[str] = mapped_column(String(32), default="")
    operating_years: Mapped[float | None] = mapped_column(Float, nullable=True)
    operating_status: Mapped[str] = mapped_column(String(64), default="")
    company_url: Mapped[str] = mapped_column(Text, default="")
    raw_note: Mapped[str] = mapped_column(Text, default="")
    fetched_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_utcnow)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_utcnow, onupdate=_utcnow)


class BossCandidate(Base):
    """Boss 自动化批次拉取的候选岗位队列，记录 AI 评分、生成话术、人工确认与投递执行状态。"""

    __tablename__ = "boss_candidates"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    batch_id: Mapped[str] = mapped_column(String(64), index=True, nullable=False)
    job_posting_id: Mapped[int | None] = mapped_column(
        ForeignKey("job_postings.id", ondelete="SET NULL"), nullable=True
    )
    application_id: Mapped[int | None] = mapped_column(
        ForeignKey("applications.id", ondelete="SET NULL"), nullable=True
    )
    company_profile_id: Mapped[int | None] = mapped_column(
        ForeignKey("company_profiles.id", ondelete="SET NULL"), nullable=True
    )
    external_job_id: Mapped[str] = mapped_column(String(128), index=True, default="")
    company: Mapped[str] = mapped_column(String(200), nullable=False)
    company_full_name: Mapped[str] = mapped_column(String(240), default="")
    title: Mapped[str] = mapped_column(String(200), nullable=False)
    salary_range: Mapped[str] = mapped_column(String(64), default="")
    city: Mapped[str] = mapped_column(String(64), default="")
    hr_name: Mapped[str] = mapped_column(String(64), default="")
    hr_active_text: Mapped[str] = mapped_column(String(64), default="")
    jd_text: Mapped[str] = mapped_column(Text, default="")
    url: Mapped[str] = mapped_column(Text, default="")
    match_score: Mapped[float | None] = mapped_column(Float, nullable=True)
    missing_keywords_json: Mapped[str] = mapped_column(Text, default="[]")
    greeting_text: Mapped[str] = mapped_column(Text, default="")
    evaluation_reason: Mapped[str] = mapped_column(Text, default="")
    status: Mapped[str] = mapped_column(String(32), default="pending")
    error_message: Mapped[str] = mapped_column(Text, default="")
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_utcnow)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_utcnow, onupdate=_utcnow)


class BossDeliveryLog(Base):
    """Boss 自动投递行为审计日志表，用于统计每日限额与追溯跳过/拦截/发送原因。"""

    __tablename__ = "boss_delivery_logs"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    job_posting_id: Mapped[int | None] = mapped_column(
        ForeignKey("job_postings.id", ondelete="SET NULL"), nullable=True
    )
    application_id: Mapped[int | None] = mapped_column(
        ForeignKey("applications.id", ondelete="SET NULL"), nullable=True
    )
    external_job_id: Mapped[str] = mapped_column(String(128), default="")
    company: Mapped[str] = mapped_column(String(200), default="")
    title: Mapped[str] = mapped_column(String(200), default="")
    action: Mapped[str] = mapped_column(String(32), default="evaluated")
    score: Mapped[float | None] = mapped_column(Float, nullable=True)
    reason: Mapped[str] = mapped_column(Text, default="")
    greeting_text: Mapped[str] = mapped_column(Text, default="")
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_utcnow)


class KnowledgeItem(Base):
    """面试八股与面经知识库条目表，记录星级权重、频次及个人掌握度。"""

    __tablename__ = "knowledge_items"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    title: Mapped[str] = mapped_column(String(300), nullable=False)
    track: Mapped[str] = mapped_column(String(64), default="java_backend", index=True)
    category: Mapped[str] = mapped_column(String(120), default="JVM 与并发编程", index=True)
    source_type: Mapped[str] = mapped_column(String(32), default="curated")
    source_ref: Mapped[str] = mapped_column(String(512), default="", index=True)
    company_tag: Mapped[str] = mapped_column(String(200), default="")
    summary: Mapped[str] = mapped_column(Text, default="")
    content_md: Mapped[str] = mapped_column(Text, nullable=False)
    base_weight: Mapped[float] = mapped_column(Float, default=3.5)
    recent_freq: Mapped[int] = mapped_column(Integer, default=0)
    computed_star: Mapped[float] = mapped_column(Float, default=3.5)
    manual_star_override: Mapped[float | None] = mapped_column(Float, nullable=True)
    mastery: Mapped[str] = mapped_column(String(32), default="unmastered", index=True)
    review_count: Mapped[int] = mapped_column(Integer, default=0)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_utcnow)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_utcnow, onupdate=_utcnow)

    chunks: Mapped[list["KnowledgeChunk"]] = relationship(
        back_populates="item", cascade="all, delete-orphan"
    )


class KnowledgeChunk(Base):
    """知识库父子文档切片表：小粒度 `child_text` 用于精准检索命中，完整 `parent_text` 用于送入 LLM 保留上下文。"""

    __tablename__ = "knowledge_chunks"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    knowledge_item_id: Mapped[int] = mapped_column(
        ForeignKey("knowledge_items.id", ondelete="CASCADE"), nullable=False, index=True
    )
    chunk_index: Mapped[int] = mapped_column(Integer, default=0)
    heading_path: Mapped[str] = mapped_column(String(300), default="")
    child_text: Mapped[str] = mapped_column(Text, nullable=False)
    parent_text: Mapped[str] = mapped_column(Text, nullable=False)
    track: Mapped[str] = mapped_column(String(64), default="java_backend")
    category: Mapped[str] = mapped_column(String(120), default="JVM 与并发编程")
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_utcnow)

    item: Mapped["KnowledgeItem"] = relationship(back_populates="chunks")


class MockInterviewSession(Base):
    """模拟面试会话表，持久化对话轮次、考核阶段、五维评分及复盘报告。"""

    __tablename__ = "mock_interview_sessions"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    resume_version_id: Mapped[int | None] = mapped_column(
        ForeignKey("resume_versions.id", ondelete="SET NULL"), nullable=True
    )
    job_posting_id: Mapped[int | None] = mapped_column(
        ForeignKey("job_postings.id", ondelete="SET NULL"), nullable=True
    )
    focus_knowledge_item_id: Mapped[int | None] = mapped_column(
        ForeignKey("knowledge_items.id", ondelete="SET NULL"), nullable=True
    )
    track: Mapped[str] = mapped_column(String(64), default="java_backend")
    mode: Mapped[str] = mapped_column(String(32), default="mixed")
    style: Mapped[str] = mapped_column(String(32), default="strict_bytedance")
    current_stage: Mapped[str] = mapped_column(String(32), default="intro")
    status: Mapped[str] = mapped_column(String(32), default="active")
    turn_count: Mapped[int] = mapped_column(Integer, default=0)
    transcript_json: Mapped[str] = mapped_column(Text, default="[]")
    scores_json: Mapped[str] = mapped_column(
        Text,
        default='{"project_depth":0,"fundamentals":0,"system_design":0,"ai_engineering":0,"communication":0}',
    )
    overall_score: Mapped[float | None] = mapped_column(Float, nullable=True)
    summary_md: Mapped[str] = mapped_column(Text, default="")
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_utcnow)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_utcnow, onupdate=_utcnow)


class WrongQuestion(Base):
    """面试错题与薄弱点复盘表，关联模拟面试或手动收录的问题、参考答案及解决状态。"""

    __tablename__ = "wrong_questions"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    knowledge_item_id: Mapped[int | None] = mapped_column(
        ForeignKey("knowledge_items.id", ondelete="SET NULL"), nullable=True
    )
    session_id: Mapped[int | None] = mapped_column(
        ForeignKey("mock_interview_sessions.id", ondelete="SET NULL"), nullable=True
    )
    title: Mapped[str] = mapped_column(String(300), default="")
    track: Mapped[str] = mapped_column(String(64), default="java_backend")
    category: Mapped[str] = mapped_column(String(120), default="牛客高频面经拆解库")
    question_text: Mapped[str] = mapped_column(Text, nullable=False)
    user_answer: Mapped[str] = mapped_column(Text, default="")
    ideal_answer: Mapped[str] = mapped_column(Text, default="")
    weakness_note: Mapped[str] = mapped_column(Text, default="")
    score: Mapped[float | None] = mapped_column(Float, nullable=True)
    review_count: Mapped[int] = mapped_column(Integer, default=0)
    resolved: Mapped[bool] = mapped_column(Boolean, default=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_utcnow)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_utcnow, onupdate=_utcnow)
