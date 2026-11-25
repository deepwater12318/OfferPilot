from datetime import datetime, timezone
import json
import math
from pathlib import Path
import re
from fastapi import HTTPException
from sqlalchemy.orm import Session

from app.boss.schemas import (
    BossConfigOut,
    BossConfigUpdate,
    BossDeliveryLogOut,
    BossEvaluateOut,
    BossEvaluateRequest,
    BossHeartbeatRequest,
    BossRecordActionOut,
    BossRecordActionRequest,
    BossStatusOut,
)
from app.core.ai_service import AIServiceError
from app.core.job_service import upsert_job_posting
from app.core.models import Application, BossConfig, BossDeliveryLog, JobPosting, ResumeVersion
from app.core.schemas import JobPostingCreate
from app.resume.schemas import OriginalLayoutDocument, ResumeStructuredData
from app.resume.service import TECH_KEYWORDS


def _ensure_utc(dt: datetime | None) -> datetime | None:
    if dt is None:
        return None
    return dt if dt.tzinfo is not None else dt.replace(tzinfo=timezone.utc)


def _is_extension_connected(cfg: BossConfig) -> bool:
    last_seen = _ensure_utc(cfg.extension_last_seen_at)
    if last_seen is None:
        return False
    return (datetime.now(timezone.utc) - last_seen).total_seconds() <= 120


def _parse_str_list(raw: str | None, default: list[str]) -> list[str]:
    if not raw:
        return list(default)
    try:
        parsed = json.loads(raw)
        if isinstance(parsed, list):
            return [str(item).strip() for item in parsed if str(item).strip()]
    except json.JSONDecodeError:
        pass
    return list(default)


def get_or_create_boss_config(db: Session) -> BossConfig:
    cfg = db.query(BossConfig).first()
    if cfg is None:
        cfg = BossConfig()
        db.add(cfg)
        db.commit()
        db.refresh(cfg)
    return cfg


def count_today_real_greetings(db: Session) -> int:
    local_today = datetime.now().astimezone().date()
    rows = (
        db.query(BossDeliveryLog.created_at)
        .filter(BossDeliveryLog.action == "greeted")
        .all()
    )
    count = 0
    for (ts,) in rows:
        aware = _ensure_utc(ts)
        if aware is not None and aware.astimezone().date() == local_today:
            count += 1
    return count


def to_boss_log_out(row: BossDeliveryLog) -> BossDeliveryLogOut:
    return BossDeliveryLogOut(
        id=row.id,
        job_posting_id=row.job_posting_id,
        application_id=row.application_id,
        external_job_id=row.external_job_id,
        company=row.company,
        title=row.title,
        action=row.action,
        score=row.score,
        reason=row.reason,
        greeting_text=row.greeting_text,
        created_at=row.created_at,
    )


def to_boss_config_out(db: Session, cfg: BossConfig) -> BossConfigOut:
    return BossConfigOut(
        default_resume_version_id=cfg.default_resume_version_id,
        mode="auto" if cfg.mode == "auto" else "confirm",
        dry_run=bool(cfg.dry_run),
        score_threshold=cfg.score_threshold,
        delay_min_sec=cfg.delay_min_sec,
        delay_max_sec=cfg.delay_max_sec,
        daily_limit=cfg.daily_limit,
        blacklist_keywords=_parse_str_list(cfg.blacklist_keywords_json, []),
        inactive_hr_patterns=_parse_str_list(cfg.inactive_hr_patterns_json, []),
        greeting_template=cfg.greeting_template,
        extension_connected=_is_extension_connected(cfg),
        extension_last_seen_at=cfg.extension_last_seen_at,
        extension_version=cfg.extension_version or "",
        extension_active_url=cfg.extension_active_url or "",
        daily_sent_count=count_today_real_greetings(db),
    )


def update_boss_config(db: Session, payload: BossConfigUpdate) -> BossConfigOut:
    cfg = get_or_create_boss_config(db)
    if payload.clear_default_resume:
        cfg.default_resume_version_id = None
    elif payload.default_resume_version_id is not None:
        if db.get(ResumeVersion, payload.default_resume_version_id) is None:
            raise HTTPException(status_code=404, detail="指定的默认简历版本不存在")
        cfg.default_resume_version_id = payload.default_resume_version_id

    if payload.mode is not None:
        cfg.mode = payload.mode
    if payload.dry_run is not None:
        cfg.dry_run = payload.dry_run
    if payload.score_threshold is not None:
        cfg.score_threshold = payload.score_threshold

    next_min = payload.delay_min_sec if payload.delay_min_sec is not None else cfg.delay_min_sec
    next_max = payload.delay_max_sec if payload.delay_max_sec is not None else cfg.delay_max_sec
    if next_min > next_max:
        raise HTTPException(status_code=422, detail="最小延迟不能大于最大延迟")
    cfg.delay_min_sec = next_min
    cfg.delay_max_sec = next_max

    if payload.daily_limit is not None:
        cfg.daily_limit = payload.daily_limit
    if payload.blacklist_keywords is not None:
        cleaned = [kw.strip() for kw in payload.blacklist_keywords if kw.strip()]
        cfg.blacklist_keywords_json = json.dumps(cleaned, ensure_ascii=False)
    if payload.inactive_hr_patterns is not None:
        cleaned_hr = [kw.strip() for kw in payload.inactive_hr_patterns if kw.strip()]
        cfg.inactive_hr_patterns_json = json.dumps(cleaned_hr, ensure_ascii=False)
    if payload.greeting_template is not None:
        cfg.greeting_template = payload.greeting_template

    db.commit()
    db.refresh(cfg)
    return to_boss_config_out(db, cfg)


def record_heartbeat(db: Session, payload: BossHeartbeatRequest) -> BossStatusOut:
    cfg = get_or_create_boss_config(db)
    cfg.extension_last_seen_at = datetime.now(timezone.utc)
    if payload.extension_version:
        cfg.extension_version = payload.extension_version.strip()[:32]
    if payload.active_url:
        cfg.extension_active_url = payload.active_url.strip()
    db.commit()
    db.refresh(cfg)
    return get_boss_status(db)


def get_boss_status(db: Session, *, log_limit: int = 20) -> BossStatusOut:
    cfg = get_or_create_boss_config(db)
    logs = (
        db.query(BossDeliveryLog)
        .order_by(BossDeliveryLog.created_at.desc(), BossDeliveryLog.id.desc())
        .limit(log_limit)
        .all()
    )
    return BossStatusOut(
        connected=_is_extension_connected(cfg),
        last_seen_at=cfg.extension_last_seen_at,
        extension_version=cfg.extension_version or "",
        active_url=cfg.extension_active_url or "",
        daily_sent_count=count_today_real_greetings(db),
        daily_limit=cfg.daily_limit,
        recent_logs=[to_boss_log_out(row) for row in logs],
    )


def _load_resume_blob_and_summary(version: ResumeVersion | None) -> tuple[str, str]:
    if version is None:
        return "", "暂无已上传简历（将使用通用求职描述）"

    parts: list[str] = [version.version_name]
    try:
        structured = ResumeStructuredData.model_validate(json.loads(version.structured_json or "{}"))
        parts.append(structured.profile.title)
        parts.append(structured.profile.summary)
        parts.extend(s.text for s in structured.skills)
        for exp in structured.experiences + structured.projects:
            parts.append(f"{exp.organization} {exp.role} {exp.tech_stack}")
            parts.extend(b.text for b in exp.bullets)
    except (json.JSONDecodeError, ValueError):
        pass

    try:
        raw_orig = json.loads(version.original_layout_json or "{}")
        if isinstance(raw_orig, dict) and "source_type" in raw_orig:
            orig = OriginalLayoutDocument.model_validate(raw_orig)
            for page in orig.pages:
                for blk in page.blocks:
                    if not blk.hidden and blk.text.strip():
                        parts.append(blk.text.strip())
    except (json.JSONDecodeError, ValueError):
        pass

    blob = "\n".join(p for p in parts if p).strip()
    summary = blob[:1600] if blob else version.version_name
    return blob, summary


def _compute_missing_from_blob(resume_blob: str, jd_text: str) -> tuple[list[str], int, int]:
    resume_lower = resume_blob.lower()
    jd_lower = jd_text.lower()
    matched = 0
    total = 0
    missing: list[str] = []
    for kw in TECH_KEYWORDS:
        if kw.lower() in jd_lower:
            total += 1
            if kw.lower() in resume_lower:
                matched += 1
            else:
                missing.append(kw)
    return missing, matched, total


def _heuristic_score(matched: int, total: int, title: str, resume_blob: str) -> float:
    if total > 0:
        ratio = matched / total
        return round(min(92.0, 50.0 + ratio * 42.0), 1)
    overlap = 76.0 if ("java" in title.lower() and "java" in resume_blob.lower()) else 68.0
    return overlap


def _extract_json_object(raw: str) -> dict:
    if not isinstance(raw, str) or not raw.strip():
        raise ValueError("AI response is empty or not a string")
    text = raw.strip()
    fence = re.search(r"```(?:json)?\s*(.*?)\s*```", text, flags=re.DOTALL)
    if fence:
        text = fence.group(1).strip()
    decoder = json.JSONDecoder()
    idx = 0
    while True:
        start = text.find("{", idx)
        if start == -1:
            break
        try:
            obj, _ = decoder.raw_decode(text, start)
            if isinstance(obj, dict):
                return obj
        except json.JSONDecodeError:
            pass
        idx = start + 1
    raise ValueError("No valid JSON object found in AI response")


def _resolve_resume_version(db: Session, requested_id: int | None, cfg: BossConfig) -> ResumeVersion | None:
    if requested_id is not None:
        v = db.get(ResumeVersion, requested_id)
        if v is not None:
            return v
    if cfg.default_resume_version_id is not None:
        v = db.get(ResumeVersion, cfg.default_resume_version_id)
        if v is not None:
            return v
    return db.query(ResumeVersion).order_by(ResumeVersion.updated_at.desc(), ResumeVersion.id.desc()).first()


def _ensure_application(db: Session, job_posting_id: int, resume_version_id: int | None) -> Application:
    app_row = (
        db.query(Application)
        .filter(Application.job_posting_id == job_posting_id)
        .order_by(Application.id.desc())
        .first()
    )
    if app_row is None:
        app_row = Application(
            job_posting_id=job_posting_id,
            resume_version_id=resume_version_id,
            stage="to_filter",
            image_status="not_sent",
        )
        db.add(app_row)
        db.commit()
        db.refresh(app_row)
    return app_row


def _write_delivery_log(
    db: Session,
    *,
    job_posting_id: int | None,
    application_id: int | None,
    external_job_id: str,
    company: str,
    title: str,
    action: str,
    score: float | None,
    reason: str,
    greeting_text: str,
) -> BossDeliveryLog:
    row = BossDeliveryLog(
        job_posting_id=job_posting_id,
        application_id=application_id,
        external_job_id=external_job_id,
        company=company,
        title=title,
        action=action,
        score=score,
        reason=reason,
        greeting_text=greeting_text,
    )
    db.add(row)
    db.commit()
    db.refresh(row)
    return row


async def evaluate_boss_job(
    db: Session,
    ai_service,
    payload: BossEvaluateRequest,
) -> BossEvaluateOut:
    cfg = get_or_create_boss_config(db)
    version = _resolve_resume_version(db, payload.resume_version_id, cfg)
    vid = version.id if version else None
    vname = version.version_name if version else "未选择简历版本"
    img_ready = bool(version and version.exported_image_path and Path(version.exported_image_path).is_file())
    daily_sent = count_today_real_greetings(db)

    normalized_ext_id = (payload.external_job_id or "").strip() or None
    if normalized_ext_id is not None:
        existing_job = (
            db.query(JobPosting)
            .filter(JobPosting.external_job_id == normalized_ext_id)
            .first()
        )
        if existing_job is not None:
            existing_app = (
                db.query(Application)
                .filter(Application.job_posting_id == existing_job.id)
                .order_by(Application.id.desc())
                .first()
            )
            if existing_app is not None and existing_app.stage != "to_filter":
                dup_reason = f"该岗位已处于「{existing_app.stage}」阶段，自动去重跳过"
                out_job_id = existing_job.id if payload.persist else None
                out_app_id = existing_app.id if payload.persist else None
                _write_delivery_log(
                    db,
                    job_posting_id=out_job_id,
                    application_id=out_app_id,
                    external_job_id=normalized_ext_id,
                    company=existing_job.company if payload.persist else payload.company,
                    title=existing_job.title if payload.persist else payload.title,
                    action="evaluated" if payload.persist else "dry_run",
                    score=0.0,
                    reason=dup_reason,
                    greeting_text="",
                )
                return BossEvaluateOut(
                    passed=False,
                    blocked_reason=dup_reason,
                    duplicate=True,
                    quota_exceeded=False,
                    match_score=0.0,
                    missing_keywords=[],
                    greeting="",
                    reason=dup_reason,
                    job_posting_id=out_job_id,
                    application_id=out_app_id,
                    resume_version_id=vid,
                    resume_version_name=vname,
                    resume_image_ready=img_ready,
                    daily_sent_count=daily_sent,
                    daily_limit=cfg.daily_limit,
                    used_fallback=False,
                )

    if payload.persist:
        job = upsert_job_posting(
            db,
            JobPostingCreate(
                source="boss",
                external_job_id=normalized_ext_id,
                company=payload.company,
                title=payload.title,
                salary_range=payload.salary_range,
                city=payload.city,
                hr_name=payload.hr_name,
                hr_active_text=payload.hr_active_text,
                jd_text=payload.jd_text,
                track=payload.track,
                url=payload.url,
            ),
        )
        app_row = _ensure_application(db, job.id, vid)
        out_job_id: int | None = job.id
        out_app_id: int | None = app_row.id
        ext_id = job.external_job_id or ""
        company = job.company
        title = job.title
        log_action = "evaluated"
    else:
        job = None
        app_row = None
        out_job_id = None
        out_app_id = None
        ext_id = normalized_ext_id or ""
        company = payload.company
        title = payload.title
        log_action = "dry_run"

    def _blocked_result(*, reason: str, duplicate: bool = False, quota_exceeded: bool = False) -> BossEvaluateOut:
        _write_delivery_log(
            db,
            job_posting_id=out_job_id,
            application_id=out_app_id,
            external_job_id=ext_id,
            company=company,
            title=title,
            action=log_action,
            score=0.0,
            reason=reason,
            greeting_text="",
        )
        return BossEvaluateOut(
            passed=False,
            blocked_reason=reason,
            duplicate=duplicate,
            quota_exceeded=quota_exceeded,
            match_score=0.0,
            missing_keywords=[],
            greeting="",
            reason=reason,
            job_posting_id=out_job_id,
            application_id=out_app_id,
            resume_version_id=vid,
            resume_version_name=vname,
            resume_image_ready=img_ready,
            daily_sent_count=daily_sent,
            daily_limit=cfg.daily_limit,
            used_fallback=False,
        )

    if app_row is not None and app_row.stage != "to_filter":
        return _blocked_result(reason=f"该岗位已处于「{app_row.stage}」阶段，自动去重跳过", duplicate=True)

    if daily_sent >= cfg.daily_limit:
        return _blocked_result(
            reason=f"已达今日安全投递上限（{daily_sent}/{cfg.daily_limit}）",
            quota_exceeded=True,
        )

    blacklist = _parse_str_list(cfg.blacklist_keywords_json, [])
    haystack = f"{payload.company}\n{payload.title}\n{payload.jd_text}".lower()
    for kw in blacklist:
        if kw.lower() in haystack:
            return _blocked_result(reason=f"命中黑名单关键词「{kw}」")

    inactive_patterns = _parse_str_list(cfg.inactive_hr_patterns_json, [])
    hr_active_lower = (payload.hr_active_text or "").lower()
    for pat in inactive_patterns:
        if pat.lower() in hr_active_lower:
            return _blocked_result(reason=f"HR 长期未活跃（{payload.hr_active_text}）")

    resume_blob, resume_summary = _load_resume_blob_and_summary(version)
    missing_kw, matched_cnt, total_kw = _compute_missing_from_blob(resume_blob, payload.jd_text)

    used_fallback = False
    match_score = _heuristic_score(matched_cnt, total_kw, payload.title, resume_blob)
    greeting = cfg.greeting_template
    reason = "关键词启发式匹配"

    ai_cfg = getattr(ai_service, "config", None)
    ai_missing_base = ai_service is None or (
        ai_cfg is not None and not (getattr(ai_cfg, "base_url", None) or "").strip()
    )
    if ai_missing_base:
        used_fallback = True
    else:
        prompt = (
            f"你是资深技术求职顾问。请结合候选人简历摘要与目标岗位 JD：\n"
            f"1. 给出 0~100 的岗位匹配分 match_score（数字）；\n"
            f"2. 用简体中文写一段 60~110 字诚恳专业的 Boss 直聘开场招呼语 greeting（突出与 JD 贴合的亮点，不夸大，可用参考模板：{cfg.greeting_template}）；\n"
            f"3. 用一句话概括评估理由 reason。\n"
            f"严格返回 JSON 对象：{{\"match_score\": 85, \"greeting\": \"...\", \"reason\": \"...\"}}\n\n"
            f"【岗位】{payload.company} · {payload.title}（{payload.salary_range} {payload.city}）\n"
            f"【HR】{payload.hr_name}（{payload.hr_active_text}）\n"
            f"【JD】\n{payload.jd_text[:1800]}\n\n"
            f"【简历摘要】\n{resume_summary}"
        )
        try:
            raw = await ai_service.chat_completion(
                [{"role": "user", "content": prompt}],
                tier="fast",
                temperature=0.3,
                response_format={"type": "json_object"},
            )
            parsed = _extract_json_object(raw)
            raw_score = parsed.get("match_score")
            if (
                not isinstance(raw_score, (int, float))
                or isinstance(raw_score, bool)
                or not math.isfinite(float(raw_score))
            ):
                raise ValueError("Invalid match_score from AI")
            match_score = round(max(0.0, min(100.0, float(raw_score))), 1)
            raw_greeting = parsed.get("greeting")
            if isinstance(raw_greeting, str) and raw_greeting.strip():
                greeting = raw_greeting.strip()
            raw_reason = parsed.get("reason")
            if isinstance(raw_reason, str) and raw_reason.strip():
                reason = raw_reason.strip()
        except (AIServiceError, ValueError, TypeError, json.JSONDecodeError):
            used_fallback = True
            reason = f"AI 暂不可用，已降级为规则打分（匹配 {matched_cnt}/{total_kw} 项关键技术词）"

    if job is not None:
        job.match_score = match_score
        job.missing_keywords_json = json.dumps(missing_kw, ensure_ascii=False)
        db.commit()

    passed = match_score >= cfg.score_threshold
    blocked_reason = "" if passed else f"匹配分 {match_score} 低于设定阈值 {cfg.score_threshold}"
    _write_delivery_log(
        db,
        job_posting_id=out_job_id,
        application_id=out_app_id,
        external_job_id=ext_id,
        company=company,
        title=title,
        action=log_action,
        score=match_score,
        reason=blocked_reason or reason,
        greeting_text=greeting,
    )
    return BossEvaluateOut(
        passed=passed,
        blocked_reason=blocked_reason,
        duplicate=False,
        quota_exceeded=False,
        match_score=match_score,
        missing_keywords=missing_kw,
        greeting=greeting,
        reason=reason,
        job_posting_id=out_job_id,
        application_id=out_app_id,
        resume_version_id=vid,
        resume_version_name=vname,
        resume_image_ready=img_ready,
        daily_sent_count=daily_sent,
        daily_limit=cfg.daily_limit,
        used_fallback=used_fallback,
    )


def record_boss_delivery_action(db: Session, payload: BossRecordActionRequest) -> BossRecordActionOut:
    cfg = get_or_create_boss_config(db)
    app_row: Application | None = None
    matched_job: JobPosting | None = None
    if payload.application_id is not None:
        app_row = db.get(Application, payload.application_id)
    elif payload.job_posting_id is not None:
        matched_job = db.get(JobPosting, payload.job_posting_id)
        if matched_job is not None:
            app_row = (
                db.query(Application)
                .filter(Application.job_posting_id == matched_job.id)
                .order_by(Application.id.desc())
                .first()
            )
    elif payload.external_job_id.strip():
        matched_job = (
            db.query(JobPosting)
            .filter(JobPosting.external_job_id == payload.external_job_id.strip())
            .first()
        )
        if matched_job is not None:
            app_row = (
                db.query(Application)
                .filter(Application.job_posting_id == matched_job.id)
                .order_by(Application.id.desc())
                .first()
            )

    valid_app_id = app_row.id if app_row is not None else None
    valid_job_id: int | None = None
    if app_row is not None:
        valid_job_id = app_row.job_posting_id
    elif matched_job is not None:
        valid_job_id = matched_job.id
    elif payload.job_posting_id is not None and db.get(JobPosting, payload.job_posting_id) is not None:
        valid_job_id = payload.job_posting_id

    effective_action = (
        "dry_run"
        if payload.dry_run and payload.action in ("greeted", "image_sent", "pending_hr_reply")
        else payload.action
    )
    effective_reason = payload.reason

    if not payload.dry_run and effective_action == "greeted":
        if app_row is None:
            effective_action = "skipped"
            effective_reason = (
                payload.reason.strip()
                or "未关联有效投递记录，禁止计入真实打招呼配额"
            )
        elif app_row.stage != "to_filter":
            effective_action = "skipped"
            effective_reason = (
                f"该岗位已打过招呼，跳过重复计数（{payload.reason.strip()}）"
                if payload.reason.strip()
                else "该岗位已打过招呼，跳过重复计数"
            )
        elif count_today_real_greetings(db) >= cfg.daily_limit:
            effective_action = "skipped"
            effective_reason = "已达今日安全投递上限，拦截超额打招呼"

    if app_row is not None and not payload.dry_run:
        if effective_action in ("greeted", "image_sent", "pending_hr_reply"):
            if payload.resume_version_id is not None and db.get(ResumeVersion, payload.resume_version_id) is not None:
                app_row.resume_version_id = payload.resume_version_id
        if effective_action == "greeted":
            if app_row.stage == "to_filter":
                app_row.stage = "greeted"
            if payload.greeting_sent.strip():
                app_row.greeting_sent = payload.greeting_sent.strip()
            if payload.image_status is not None:
                app_row.image_status = payload.image_status
        elif effective_action == "image_sent":
            app_row.image_status = "sent"
        elif effective_action == "pending_hr_reply":
            app_row.image_status = "pending_hr_reply"
        db.commit()
        db.refresh(app_row)

    _write_delivery_log(
        db,
        job_posting_id=valid_job_id,
        application_id=valid_app_id,
        external_job_id=payload.external_job_id,
        company=payload.company,
        title=payload.title,
        action=effective_action,
        score=payload.score,
        reason=effective_reason,
        greeting_text=payload.greeting_sent,
    )

    return BossRecordActionOut(
        ok=True,
        action=effective_action,
        application_id=valid_app_id,
        stage=app_row.stage if app_row else None,
        image_status=app_row.image_status if app_row else payload.image_status,
        daily_sent_count=count_today_real_greetings(db),
        daily_limit=cfg.daily_limit,
    )


def list_boss_logs(db: Session, *, limit: int = 50) -> list[BossDeliveryLogOut]:
    rows = (
        db.query(BossDeliveryLog)
        .order_by(BossDeliveryLog.created_at.desc(), BossDeliveryLog.id.desc())
        .limit(max(1, min(limit, 200)))
        .all()
    )
    return [to_boss_log_out(row) for row in rows]
