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
    extension_last_seen_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    extension_version: Mapped[str] = mapped_column(String(32), default="")
    extension_active_url: Mapped[str] = mapped_column(Text, default="")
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
