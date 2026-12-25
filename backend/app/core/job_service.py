"""目标 JD（职位描述）管理与工作台首页概览聚合服务模块。

职责：
1. 提供 `JobPosting` ORM 对象到 `JobPostingOut` 响应结构的序列化转换（安全解析缺失关键词 JSON）。
2. 提供 JD 的幂等写入（按 `external_job_id` 去重更新）、按赛道查询与删除操作。
3. 聚合工作台首页所需的多维度统计指标（简历版本数、JD 数、投递阶段漏斗、知识库与错题数、近期记录）。

上下游调用关系：
- 上游：`app.core.router` 提供 `/api/core/jobs*` 和 `/api/core/dashboard/summary` 接口调用本模块。
- 下游：查询 `app.core.models` 中的多张业务表并组装 `app.core.schemas` 模型返回。
"""

import json
from sqlalchemy import func
from sqlalchemy.orm import Session

from app.core.models import (
    Application,
    JobPosting,
    KnowledgeItem,
    MockInterviewSession,
    ResumeVersion,
    WrongQuestion,
)
from app.core.schemas import DashboardSummaryOut, JobPostingCreate, JobPostingOut


def _normalize_external_job_id(external_job_id: str | None) -> str | None:
    """清洗外部职位 ID：空白字符串归一化为 None，避免触发 SQLite UNIQUE 空串冲突。"""
    if external_job_id is None:
        return None
    stripped = external_job_id.strip()
    return stripped if stripped else None


def to_job_out(job: JobPosting) -> JobPostingOut:
    """将 `JobPosting` ORM 实体转换为接口响应模型 `JobPostingOut`。"""
    try:
        parsed = json.loads(job.missing_keywords_json or "[]")
        missing = parsed if isinstance(parsed, list) else []
    except json.JSONDecodeError:
        missing = []
    return JobPostingOut(
        id=job.id,
        source=job.source,
        external_job_id=job.external_job_id,
        company=job.company,
        title=job.title,
        salary_range=job.salary_range,
        city=job.city,
        hr_name=job.hr_name,
        hr_active_text=job.hr_active_text,
        jd_text=job.jd_text,
        track=job.track,
        match_score=job.match_score,
        missing_keywords=missing,
        url=job.url,
        created_at=job.created_at,
    )


def upsert_job_posting(db: Session, payload: JobPostingCreate) -> JobPosting:
    """创建或更新一条 JD：若传入非空 `external_job_id` 且已存在，则原地覆盖业务字段（幂等去重）。

    参数：
        db: 数据库会话。
        payload: 前端或浏览器插件提交的 JD 载荷。
    返回：
        已持久化并刷新后的 `JobPosting` 对象。
    """
    external_job_id = _normalize_external_job_id(payload.external_job_id)
    existing = None
    if external_job_id is not None:
        existing = (
            db.query(JobPosting)
            .filter(JobPosting.external_job_id == external_job_id)
            .first()
        )
    if existing is not None:
        # 已存在的外部职位仅更新 JD 描述与 HR 活跃度等字段，保留原有的 match_score 与关联记录
        for field in (
            "company",
            "title",
            "salary_range",
            "city",
            "hr_name",
            "hr_active_text",
            "jd_text",
            "track",
            "url",
        ):
            setattr(existing, field, getattr(payload, field))
        db.commit()
        db.refresh(existing)
        return existing

    data = payload.model_dump()
    data["external_job_id"] = external_job_id
    job = JobPosting(**data)
    db.add(job)
    db.commit()
    db.refresh(job)
    return job


def list_job_postings(db: Session, track: str | None = None) -> list[JobPosting]:
    """按创建时间倒序查询 JD 列表，支持按岗位赛道（`track`）过滤。"""
    query = db.query(JobPosting)
    if track and track != "all":
        query = query.filter(JobPosting.track == track)
    return query.order_by(JobPosting.created_at.desc(), JobPosting.id.desc()).all()


def delete_job_posting(db: Session, job_id: int) -> bool:
    """按主键删除 JD，记录不存在时返回 `False`，成功删除返回 `True`。"""
    job = db.get(JobPosting, job_id)
    if job is None:
        return False
    db.delete(job)
    db.commit()
    return True


def build_dashboard_summary(db: Session) -> DashboardSummaryOut:
    """聚合工作台仪表盘概览数据：各模块计数、投递看板阶段分布以及最近 6 条 JD 与简历版本。"""
    resume_version_count = db.query(func.count(ResumeVersion.id)).scalar() or 0
    job_count = db.query(func.count(JobPosting.id)).scalar() or 0
    application_count = db.query(func.count(Application.id)).scalar() or 0
    knowledge_count = db.query(func.count(KnowledgeItem.id)).scalar() or 0
    # 仪表盘仅统计尚未攻克（resolved=False）的待复习错题数
    wrong_question_count = (
        db.query(func.count(WrongQuestion.id)).filter(WrongQuestion.resolved.is_(False)).scalar() or 0
    )
    interview_session_count = db.query(func.count(MockInterviewSession.id)).scalar() or 0

    stage_rows = (
        db.query(Application.stage, func.count(Application.id))
        .group_by(Application.stage)
        .all()
    )
    # 预先初始化五个固定看板阶段键，确保无数据时前端也能拿到完整的 0 值字典
    stage_counts = {
        "to_filter": 0,
        "greeted": 0,
        "chatting": 0,
        "interviewing": 0,
        "offer": 0,
    }
    for stage, cnt in stage_rows:
        stage_counts[stage] = cnt

    recent_jobs = [
        to_job_out(j)
        for j in db.query(JobPosting)
        .order_by(JobPosting.created_at.desc(), JobPosting.id.desc())
        .limit(6)
        .all()
    ]
    recent_versions = [
        {
            "id": v.id,
            "resume_id": v.resume_id,
            "version_name": v.version_name,
            "render_mode": v.render_mode,
            "template_id": v.template_id,
            "has_exported_image": bool(v.exported_image_path),
            "has_exported_pdf": bool(v.exported_pdf_path),
            "updated_at": v.updated_at.isoformat() if v.updated_at else "",
        }
        for v in db.query(ResumeVersion)
        .order_by(ResumeVersion.updated_at.desc(), ResumeVersion.id.desc())
        .limit(6)
        .all()
    ]
    return DashboardSummaryOut(
        resume_version_count=resume_version_count,
        job_count=job_count,
        application_count=application_count,
        knowledge_count=knowledge_count,
        wrong_question_count=wrong_question_count,
        interview_session_count=interview_session_count,
        stage_counts=stage_counts,
        recent_jobs=recent_jobs,
        recent_versions=recent_versions,
    )
