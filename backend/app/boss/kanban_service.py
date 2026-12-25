"""求职投递看板（Kanban）服务层。

负责管理 5 阶段投递状态机（`to_filter` -> `greeted` -> `chatting` -> `interviewing` -> `offer`），
提供漏斗转化率计算、多条件检索以及手工/Boss 投递卡片的增删改查。
"""

import json
from fastapi import HTTPException
from sqlalchemy.orm import Session

from app.boss.schemas import (
    ApplicationCardOut,
    ApplicationCreate,
    ApplicationUpdate,
    KanbanBoardOut,
    KanbanFunnelOut,
)
from app.boss.service import decode_boss_pua_text
from app.core.job_service import upsert_job_posting
from app.core.models import Application, JobPosting, ResumeVersion
from app.core.schemas import JobPostingCreate


def _parse_missing(raw: str | None) -> list[str]:
    """安全反序列化缺失技术关键词 JSON 字符串。"""
    if not raw:
        return []
    try:
        parsed = json.loads(raw)
        return [str(x) for x in parsed] if isinstance(parsed, list) else []
    except json.JSONDecodeError:
        return []


def _to_card_out(db: Session, app_row: Application, job: JobPosting) -> ApplicationCardOut:
    """将 Application 与关联 JobPosting 组装为看板卡片输出模型，并解码 PUA 加密薪资。"""
    resume_name = ""
    if app_row.resume_version_id is not None:
        rv = db.get(ResumeVersion, app_row.resume_version_id)
        if rv is not None:
            resume_name = rv.version_name
    return ApplicationCardOut(
        id=app_row.id,
        job_posting_id=job.id,
        resume_version_id=app_row.resume_version_id,
        resume_version_name=resume_name,
        stage=app_row.stage,
        greeting_sent=app_row.greeting_sent or "",
        image_status=app_row.image_status or "not_sent",
        interview_time=app_row.interview_time or "",
        review_notes=app_row.review_notes or "",
        updated_at=app_row.updated_at,
        source=job.source,
        external_job_id=job.external_job_id,
        company=job.company,
        title=job.title,
        salary_range=decode_boss_pua_text(job.salary_range),
        city=job.city,
        hr_name=job.hr_name,
        hr_active_text=job.hr_active_text,
        jd_text=job.jd_text,
        track=job.track,
        match_score=job.match_score,
        missing_keywords=_parse_missing(job.missing_keywords_json),
        url=job.url,
    )


def _compute_funnel(items: list[ApplicationCardOut]) -> KanbanFunnelOut:
    """统计各阶段卡片数量并计算求职漏斗转化率（回复率 / 约面率 / Offer 率）。

    转化分母 `delivered` 为已投递阶段总数（`greeted` 及之后阶段，不含待筛选 `to_filter`），
    各率按累计推进口径计算（例如“已约面”必然属于“已回复”）。
    """
    counts = {
        "to_filter": 0,
        "greeted": 0,
        "chatting": 0,
        "interviewing": 0,
        "offer": 0,
    }
    for item in items:
        if item.stage in counts:
            counts[item.stage] += 1

    delivered = counts["greeted"] + counts["chatting"] + counts["interviewing"] + counts["offer"]
    replied = counts["chatting"] + counts["interviewing"] + counts["offer"]
    interviewed = counts["interviewing"] + counts["offer"]
    offers = counts["offer"]

    def _pct(num: int, den: int) -> float:
        return round((num / den) * 100.0, 1) if den > 0 else 0.0

    return KanbanFunnelOut(
        total=len(items),
        to_filter=counts["to_filter"],
        greeted=counts["greeted"],
        chatting=counts["chatting"],
        interviewing=counts["interviewing"],
        offer=counts["offer"],
        reply_rate=_pct(replied, delivered),
        interview_rate=_pct(interviewed, delivered),
        offer_rate=_pct(offers, delivered),
    )


def list_kanban_board(
    db: Session, *, source: str | None = None, query: str | None = None
) -> KanbanBoardOut:
    """查询全量看板数据并按来源与关键词过滤，同时保持漏斗指标基于全量统计。"""
    all_rows = (
        db.query(Application, JobPosting)
        .join(JobPosting, Application.job_posting_id == JobPosting.id)
        .order_by(Application.updated_at.desc(), Application.id.desc())
        .all()
    )
    all_cards = [_to_card_out(db, app_row, job) for app_row, job in all_rows]
    # 漏斗数据基于全局卡片计算，确保前端筛选列表时顶部总览数据不失真
    funnel = _compute_funnel(all_cards)

    src_filter = (source or "").strip().lower()
    q_filter = (query or "").strip().lower()
    filtered = all_cards
    if src_filter and src_filter != "all":
        filtered = [c for c in filtered if c.source.lower() == src_filter]
    if q_filter:
        filtered = [
            c
            for c in filtered
            if q_filter in c.company.lower()
            or q_filter in c.title.lower()
            or q_filter in c.city.lower()
            or q_filter in c.review_notes.lower()
        ]
    return KanbanBoardOut(funnel=funnel, items=filtered)


def create_kanban_application(db: Session, payload: ApplicationCreate) -> ApplicationCardOut:
    """手工新增或关联岗位创建看板投递卡片（同一岗位若已存在投递记录则执行幂等更新）。"""
    if payload.resume_version_id is not None and db.get(ResumeVersion, payload.resume_version_id) is None:
        raise HTTPException(status_code=404, detail="指定的简历版本不存在")

    if payload.job_posting_id is not None:
        job = db.get(JobPosting, payload.job_posting_id)
        if job is None:
            raise HTTPException(status_code=404, detail="关联的岗位 JD 不存在")
    else:
        company = (payload.company or "").strip()
        title = (payload.title or "").strip()
        job = upsert_job_posting(
            db,
            JobPostingCreate(
                source=payload.source,
                external_job_id=payload.external_job_id,
                company=company,
                title=title,
                salary_range=decode_boss_pua_text(payload.salary_range),
                city=payload.city,
                hr_name=payload.hr_name,
                hr_active_text=payload.hr_active_text,
                jd_text=payload.jd_text.strip() or f"{company} · {title}",
                track=payload.track,
                url=payload.url,
            ),
        )

    app_row = (
        db.query(Application)
        .filter(Application.job_posting_id == job.id)
        .order_by(Application.id.desc())
        .first()
    )
    if app_row is None:
        app_row = Application(
            job_posting_id=job.id,
            resume_version_id=payload.resume_version_id,
            stage=payload.stage,
            greeting_sent=payload.greeting_sent,
            image_status=payload.image_status,
            interview_time=payload.interview_time,
            review_notes=payload.review_notes,
        )
        db.add(app_row)
    else:
        app_row.resume_version_id = payload.resume_version_id
        app_row.stage = payload.stage
        app_row.greeting_sent = payload.greeting_sent
        app_row.image_status = payload.image_status
        app_row.interview_time = payload.interview_time
        app_row.review_notes = payload.review_notes
    db.commit()
    db.refresh(app_row)
    return _to_card_out(db, app_row, job)


def update_kanban_application(
    db: Session, application_id: int, payload: ApplicationUpdate
) -> ApplicationCardOut:
    """局部更新投递卡片状态（拖拽流转阶段、绑定简历版本、记录面试时间与复盘笔记）。"""
    app_row = db.get(Application, application_id)
    if app_row is None:
        raise HTTPException(status_code=404, detail="投递记录不存在")
    job = db.get(JobPosting, app_row.job_posting_id)
    if job is None:
        raise HTTPException(status_code=404, detail="关联岗位不存在")

    if payload.clear_resume_version:
        app_row.resume_version_id = None
    elif payload.resume_version_id is not None:
        if db.get(ResumeVersion, payload.resume_version_id) is None:
            raise HTTPException(status_code=404, detail="指定的简历版本不存在")
        app_row.resume_version_id = payload.resume_version_id

    if payload.stage is not None:
        app_row.stage = payload.stage
    if payload.greeting_sent is not None:
        app_row.greeting_sent = payload.greeting_sent
    if payload.image_status is not None:
        app_row.image_status = payload.image_status
    if payload.interview_time is not None:
        app_row.interview_time = payload.interview_time
    if payload.review_notes is not None:
        app_row.review_notes = payload.review_notes

    db.commit()
    db.refresh(app_row)
    return _to_card_out(db, app_row, job)


def delete_kanban_application(db: Session, application_id: int) -> None:
    """删除指定的投递卡片记录（保留底层岗位 JD 以便后续复用或查重）。"""
    app_row = db.get(Application, application_id)
    if app_row is None:
        raise HTTPException(status_code=404, detail="投递记录不存在")
    db.delete(app_row)
    db.commit()
