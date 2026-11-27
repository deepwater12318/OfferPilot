from datetime import datetime, timezone
from sqlalchemy import Boolean, DateTime, Float, ForeignKey, Integer, String, Text
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.core.database import Base


def _utcnow() -> datetime:
    return datetime.now(timezone.utc)


class AIProviderConfig(Base):
    __tablename__ = "ai_provider_configs"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    preset_name: Mapped[str] = mapped_column(String(64), default="deepseek")
    base_url: Mapped[str] = mapped_column(String(512), default="https://api.deepseek.com/v1")
    api_key_encrypted: Mapped[str] = mapped_column(Text, default="")
    primary_model: Mapped[str] = mapped_column(String(128), default="deepseek-chat")
    fast_model: Mapped[str] = mapped_column(String(128), default="deepseek-chat")
    embedding_mode: Mapped[str] = mapped_column(String(32), default="local")
    embedding_model: Mapped[str] = mapped_column(String(128), default="BAAI/bge-small-zh-v1.5")
    embedding_base_url: Mapped[str] = mapped_column(String(512), default="")
    embedding_api_key_encrypted: Mapped[str] = mapped_column(Text, default="")
    stt_provider: Mapped[str] = mapped_column(String(32), default="web_speech")
    tts_provider: Mapped[str] = mapped_column(String(32), default="edge_tts")
    tts_voice: Mapped[str] = mapped_column(String(64), default="zh-CN-YunxiNeural")
    is_active: Mapped[bool] = mapped_column(Boolean, default=True)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_utcnow, onupdate=_utcnow)


class Resume(Base):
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
    __tablename__ = "resume_versions"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    resume_id: Mapped[int] = mapped_column(ForeignKey("resumes.id", ondelete="CASCADE"), nullable=False)
    version_name: Mapped[str] = mapped_column(String(200), nullable=False)
    render_mode: Mapped[str] = mapped_column(String(32), default="original_style")
    template_id: Mapped[str] = mapped_column(String(64), default="minimal_dev")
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
    __tablename__ = "resume_snapshots"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    version_id: Mapped[int] = mapped_column(ForeignKey("resume_versions.id", ondelete="CASCADE"), nullable=False)
    structured_json: Mapped[str] = mapped_column(Text, default="{}")
    original_layout_json: Mapped[str] = mapped_column(Text, default="{}")
    change_summary: Mapped[str] = mapped_column(String(300), default="")
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_utcnow)

    version: Mapped["ResumeVersion"] = relationship(back_populates="snapshots")


class JobPosting(Base):
    __tablename__ = "job_postings"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    source: Mapped[str] = mapped_column(String(32), default="manual")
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
