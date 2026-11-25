from datetime import datetime, timezone
import json
from fastapi import HTTPException
from sqlalchemy.orm import Session

from app.boss.schemas import (
    BossConfigOut,
    BossConfigUpdate,
    BossDeliveryLogOut,
    BossHeartbeatRequest,
    BossStatusOut,
)
from app.core.models import BossConfig, BossDeliveryLog, ResumeVersion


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
