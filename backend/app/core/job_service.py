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
    if external_job_id is None:
        return None
    stripped = external_job_id.strip()
    return stripped if stripped else None


def to_job_out(job: JobPosting) -> JobPostingOut:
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
    external_job_id = _normalize_external_job_id(payload.external_job_id)
    existing = None
    if external_job_id is not None:
        existing = (
            db.query(JobPosting)
            .filter(JobPosting.external_job_id == external_job_id)
            .first()
        )
    if existing is not None:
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
    query = db.query(JobPosting)
    if track and track != "all":
        query = query.filter(JobPosting.track == track)
    return query.order_by(JobPosting.created_at.desc(), JobPosting.id.desc()).all()


def delete_job_posting(db: Session, job_id: int) -> bool:
    job = db.get(JobPosting, job_id)
    if job is None:
        return False
    db.delete(job)
    db.commit()
    return True


def build_dashboard_summary(db: Session) -> DashboardSummaryOut:
    resume_version_count = db.query(func.count(ResumeVersion.id)).scalar() or 0
    job_count = db.query(func.count(JobPosting.id)).scalar() or 0
    application_count = db.query(func.count(Application.id)).scalar() or 0
    knowledge_count = db.query(func.count(KnowledgeItem.id)).scalar() or 0
    wrong_question_count = (
        db.query(func.count(WrongQuestion.id)).filter(WrongQuestion.resolved.is_(False)).scalar() or 0
    )
    interview_session_count = db.query(func.count(MockInterviewSession.id)).scalar() or 0

    stage_rows = (
        db.query(Application.stage, func.count(Application.id))
        .group_by(Application.stage)
        .all()
    )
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
