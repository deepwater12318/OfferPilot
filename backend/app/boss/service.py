"""Boss直聘自动化核心业务服务层。

涵盖四大核心职责：
1. 规则引擎与防反爬解码：WOFF2 PUA 加密薪资解码、黑名单/HR活跃度/城市/白名单过滤、扩展心跳保活；
2. AI 岗位评估与降级策略：基于简历快照与 JD 做 AI 匹配打分并生成招呼语，AI 不可用时自动降级为技术词启发式打分；
3. 投递配额与演练保护：`dry_run` 演练模式绝不扣减每日真实打招呼限额，严格防重与超额拦截；
4. 扩展桥接与并发评估：`batch_evaluate_boss_candidates` 采用 `Semaphore(4)` 限流并发 + `snapshots` 纯字典快照隔离，避免跨协程共享 SQLAlchemy ORM 实例引发会话冲突。
"""

import asyncio
from datetime import datetime, timezone
import json
import math
from pathlib import Path
import re
from fastapi import HTTPException
from sqlalchemy.orm import Session

from app.boss.city_codes import city_matches_targets, normalize_city_name
from app.boss.company_lookup import (
    CompanyLookupResult,
    build_lookup_search_url,
    detect_lookup_risk,
    get_cached_company_profile,
    normalize_company_name,
    parse_company_detail_text,
    upsert_company_profile,
)
from app.boss.schemas import (
    BossBatchEvaluateRequest,
    BossCandidateOut,
    BossCandidateUpdate,
    BossCompanyRawSubmitRequest,
    BossConfigOut,
    BossConfigUpdate,
    BossDeliveryLogOut,
    BossEvaluateOut,
    BossEvaluateRequest,
    BossHeartbeatRequest,
    BossMarkDeliveredOut,
    BossMarkDeliveredRequest,
    BossPreflightOut,
    BossRecordActionOut,
    BossRecordActionRequest,
    BossStageCandidateOut,
    BossStageCandidateRequest,
    BossStatusOut,
    CompanyProfileOut,
)
from app.core.ai_service import AIServiceError
from app.core.job_service import upsert_job_posting
from app.core.models import (
    Application,
    BossCandidate,
    BossConfig,
    BossDeliveryLog,
    CompanyProfile,
    JobPosting,
    ResumeVersion,
)
from app.core.schemas import JobPostingCreate
from app.resume.schemas import OriginalLayoutDocument, ResumeStructuredData
from app.resume.service import TECH_KEYWORDS


def _ensure_utc(dt: datetime | None) -> datetime | None:
    """将数据库取出的 naive datetime 补全 UTC 时区信息，确保时区转换安全。"""
    if dt is None:
        return None
    return dt if dt.tzinfo is not None else dt.replace(tzinfo=timezone.utc)


def decode_boss_pua_text(text: str | None) -> str:
    """解码 Boss直聘字体反爬（WOFF2 私有区 PUA 字符 U+E031..U+E03A -> '0'..'9'）。"""
    if not text:
        return ""
    chars: list[str] = []
    for ch in text:
        code = ord(ch)
        if 0xE031 <= code <= 0xE03A:
            chars.append(chr(ord("0") + (code - 0xE031)))
        else:
            chars.append(ch)
    return "".join(chars).strip()


def _is_extension_connected(cfg: BossConfig) -> bool:
    """判断 Chrome 扩展是否在线：最近一次心跳距今不超过 120 秒视为已连接。"""
    last_seen = _ensure_utc(cfg.extension_last_seen_at)
    if last_seen is None:
        return False
    return (datetime.now(timezone.utc) - last_seen).total_seconds() <= 120


def _parse_str_list(raw: str | None, default: list[str]) -> list[str]:
    """安全解析 JSON 字符串列表配置，解析失败时回退默认值。"""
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
    """获取单行 Boss 全局配置记录，首次访问时自动初始化默认配置。"""
    cfg = db.query(BossConfig).first()
    if cfg is None:
        cfg = BossConfig()
        db.add(cfg)
        db.commit()
        db.refresh(cfg)
    return cfg


def count_today_real_greetings(db: Session) -> int:
    """统计本地自然日内已发生的真实打招呼次数（仅计 action == 'greeted'）。

    注意：dry_run 演练记录的 action 为 'dry_run'，因此演练模式不会消耗每日安全限额。
    """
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
    """将投递日志 ORM 对象转换为接口输出模型。"""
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


def _dedupe_clean_list(items: list[str]) -> list[str]:
    """列表去重并剔除空白字符串，同时保留原始顺序。"""
    seen: set[str] = set()
    cleaned: list[str] = []
    for raw in items:
        item = str(raw).strip()
        if item and item not in seen:
            seen.add(item)
            cleaned.append(item)
    return cleaned


def render_greeting_template(
    template: str,
    *,
    company: str = "",
    title: str = "",
    city: str = "",
    hr_name: str = "",
) -> str:
    """渲染兜底打招呼模板，替换 `{company}` / `{title}` / `{city}` / `{hr_name}` 占位符。"""
    default_tpl = "您好，我对贵司该岗位非常感兴趣，我的核心技术栈与项目经历高度契合，期待进一步沟通！"
    text = (template or "").strip() or default_tpl
    return (
        text.replace("{company}", company or "")
        .replace("{title}", title or "")
        .replace("{city}", city or "")
        .replace("{hr_name}", hr_name or "")
    )


def check_job_rules(
    cfg: BossConfig,
    *,
    company: str,
    title: str,
    city: str,
    hr_active_text: str,
    jd_text: str,
) -> str | None:
    """前置硬规则过滤器：依次校验黑名单、HR 活跃度、目标城市、白名单关键词。

    命中任一拦截规则返回中文原因字符串；全部通过返回 None。
    """
    blacklist = _parse_str_list(cfg.blacklist_keywords_json, [])
    haystack = f"{company}\n{title}\n{jd_text}".lower()
    for kw in blacklist:
        if kw.lower() in haystack:
            return f"命中黑名单关键词「{kw}」"

    inactive_patterns = _parse_str_list(cfg.inactive_hr_patterns_json, [])
    hr_active_lower = (hr_active_text or "").lower()
    for pat in inactive_patterns:
        if pat.lower() in hr_active_lower:
            return f"HR 长期未活跃（{hr_active_text}）"

    target_cities = _parse_str_list(getattr(cfg, "target_cities_json", "[]"), [])
    if target_cities and not city_matches_targets(city, target_cities):
        return f"工作城市「{city or '未知'}」不在目标城市范围（{', '.join(target_cities)}）内"

    include_kws = _parse_str_list(getattr(cfg, "include_keywords_json", "[]"), [])
    if include_kws:
        search_text = f"{title}\n{jd_text}".lower()
        match_mode = getattr(cfg, "include_match_mode", "any") or "any"
        if match_mode == "all":
            missing = [kw for kw in include_kws if kw.lower() not in search_text]
            if missing:
                return f"岗位标题与 JD 未同时包含关键词：{', '.join(missing)}"
        elif not any(kw.lower() in search_text for kw in include_kws):
            return f"岗位标题与 JD 未命中任一白名单关键词（{', '.join(include_kws)}）"

    return None


def to_boss_config_out(db: Session, cfg: BossConfig) -> BossConfigOut:
    """组装 Boss 全局配置响应（附带实时计算的心跳连通态与今日真实发送量）。"""
    provider = getattr(cfg, "company_lookup_provider", "qichacha") or "qichacha"
    match_mode = getattr(cfg, "include_match_mode", "any") or "any"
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
        ai_match_enabled=bool(getattr(cfg, "ai_match_enabled", True)),
        include_keywords=_parse_str_list(getattr(cfg, "include_keywords_json", "[]"), []),
        include_match_mode="all" if match_mode == "all" else "any",
        target_cities=_parse_str_list(getattr(cfg, "target_cities_json", "[]"), []),
        batch_size=int(getattr(cfg, "batch_size", 10) or 10),
        company_lookup_enabled=bool(getattr(cfg, "company_lookup_enabled", True)),
        company_lookup_provider="aiqicha" if provider == "aiqicha" else "qichacha",
        send_resume_image=bool(getattr(cfg, "send_resume_image", True)),
        headless_worker=bool(getattr(cfg, "headless_worker", True)),
        extension_connected=_is_extension_connected(cfg),
        extension_last_seen_at=cfg.extension_last_seen_at,
        extension_version=cfg.extension_version or "",
        extension_active_url=cfg.extension_active_url or "",
        daily_sent_count=count_today_real_greetings(db),
    )


def update_boss_config(db: Session, payload: BossConfigUpdate) -> BossConfigOut:
    """局部更新 Boss 自动化策略配置，校验默认简历有效性及延迟区间合法性。"""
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
        cfg.blacklist_keywords_json = json.dumps(_dedupe_clean_list(payload.blacklist_keywords), ensure_ascii=False)
    if payload.inactive_hr_patterns is not None:
        cfg.inactive_hr_patterns_json = json.dumps(_dedupe_clean_list(payload.inactive_hr_patterns), ensure_ascii=False)
    if payload.greeting_template is not None:
        cfg.greeting_template = payload.greeting_template
    if payload.ai_match_enabled is not None:
        cfg.ai_match_enabled = payload.ai_match_enabled
    if payload.include_keywords is not None:
        cfg.include_keywords_json = json.dumps(_dedupe_clean_list(payload.include_keywords), ensure_ascii=False)
    if payload.include_match_mode is not None:
        cfg.include_match_mode = payload.include_match_mode
    if payload.target_cities is not None:
        cleaned_cities = _dedupe_clean_list([normalize_city_name(c) or c.strip() for c in payload.target_cities])
        cfg.target_cities_json = json.dumps(cleaned_cities, ensure_ascii=False)
    if payload.batch_size is not None:
        cfg.batch_size = payload.batch_size
    if payload.company_lookup_enabled is not None:
        cfg.company_lookup_enabled = payload.company_lookup_enabled
    if payload.company_lookup_provider is not None:
        cfg.company_lookup_provider = payload.company_lookup_provider
    if payload.send_resume_image is not None:
        cfg.send_resume_image = payload.send_resume_image
    if payload.headless_worker is not None:
        cfg.headless_worker = payload.headless_worker

    db.commit()
    db.refresh(cfg)
    return to_boss_config_out(db, cfg)


def record_heartbeat(db: Session, payload: BossHeartbeatRequest) -> BossStatusOut:
    """记录 Chrome 扩展心跳时间与当前所在页面，刷新在线状态。"""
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
    """获取扩展连接态、今日已打招呼数以及最近投递审计日志。"""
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
    """提取简历全文（用于技术词匹配）与前 1600 字摘要（用于 AI Prompt 输入）。"""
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
    """比对 JD 中的核心技术词（TECH_KEYWORDS）与简历全文，输出缺口词与命中统计。"""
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
    """AI 不可用时的兜底启发式打分规则（50~92 分线性映射）。"""
    if total > 0:
        ratio = matched / total
        return round(min(92.0, 50.0 + ratio * 42.0), 1)
    overlap = 76.0 if ("java" in title.lower() and "java" in resume_blob.lower()) else 68.0
    return overlap


def _extract_json_object(raw: str) -> dict:
    """容错解析 LLM 响应中的首个合法 JSON 对象（兼容 Markdown 代码块包裹与前后废话）。"""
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
    """按优先级解析投递使用的简历版本：显式指定 > 全局默认配置 > 最近更新版本。"""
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
    """确保指定岗位在看板中存在对应 Application 记录（不存在则初始化在 to_filter 阶段）。"""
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
    """写入一条投递动作审计日志并提交事务。"""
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


async def _score_job_with_ai(
    ai_service,
    *,
    company: str,
    title: str,
    salary_range: str,
    city: str,
    hr_name: str,
    hr_active_text: str,
    jd_text: str,
    greeting_template: str,
    greeting_fallback: str,
    resume_summary: str,
    resume_blob: str,
    matched_cnt: int,
    total_kw: int,
) -> tuple[float, str, str, bool]:
    """调用大模型 fast tier 对岗位打分并生成定制招呼语；未配置或异常时无感降级为规则打分。"""
    used_fallback = False
    match_score = _heuristic_score(matched_cnt, total_kw, title, resume_blob)
    greeting = greeting_fallback
    reason = "关键词启发式匹配"

    ai_cfg = getattr(ai_service, "config", None)
    ai_missing_base = ai_service is None or (
        ai_cfg is not None and not (getattr(ai_cfg, "base_url", None) or "").strip()
    )
    if ai_missing_base:
        used_fallback = True
        return match_score, greeting, reason, used_fallback

    prompt = (
        f"你是资深技术求职顾问。请结合候选人简历摘要与目标岗位 JD：\n"
        f"1. 给出 0~100 的岗位匹配分 match_score（数字）；\n"
        f"2. 用简体中文写一段 60~110 字诚恳专业的 Boss 直聘开场招呼语 greeting（突出与 JD 贴合的亮点，不夸大，可用参考模板：{greeting_template}）；\n"
        f"3. 用一句话概括评估理由 reason。\n"
        f"严格返回 JSON 对象：{{\"match_score\": 85, \"greeting\": \"...\", \"reason\": \"...\"}}\n\n"
        f"【岗位】{company} · {title}（{salary_range} {city}）\n"
        f"【HR】{hr_name}（{hr_active_text}）\n"
        f"【JD】\n{jd_text[:1800]}\n\n"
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

    return match_score, greeting, reason, used_fallback


async def evaluate_boss_job(
    db: Session,
    ai_service,
    payload: BossEvaluateRequest,
) -> BossEvaluateOut:
    """单岗位完整评估流水线：查重 -> 落库/演练分流 -> 限额熔断 -> 规则过滤 -> AI/跳过打分。"""
    cfg = get_or_create_boss_config(db)
    version = _resolve_resume_version(db, payload.resume_version_id, cfg)
    vid = version.id if version else None
    vname = version.version_name if version else "未选择简历版本"
    img_ready = bool(version and version.exported_image_path and Path(version.exported_image_path).is_file())
    daily_sent = count_today_real_greetings(db)
    decoded_salary = decode_boss_pua_text(payload.salary_range)

    # 1. 在落库前先行按 external_job_id 去重，已投递/沟通中的岗位直接跳过避免重复计算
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
                salary_range=decoded_salary,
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

    rule_block = check_job_rules(
        cfg,
        company=payload.company,
        title=payload.title,
        city=payload.city,
        hr_active_text=payload.hr_active_text,
        jd_text=payload.jd_text,
    )
    if rule_block:
        return _blocked_result(reason=rule_block)

    resume_blob, resume_summary = _load_resume_blob_and_summary(version)
    missing_kw, matched_cnt, total_kw = _compute_missing_from_blob(resume_blob, payload.jd_text)

    rendered_tpl = render_greeting_template(
        cfg.greeting_template,
        company=payload.company,
        title=payload.title,
        city=payload.city,
        hr_name=payload.hr_name,
    )
    if not getattr(cfg, "ai_match_enabled", True):
        if job is not None:
            job.match_score = None
            job.missing_keywords_json = json.dumps(missing_kw, ensure_ascii=False)
            db.commit()
        reason = "已关闭 AI 匹配评估，命中基础筛选条件直接放行"
        _write_delivery_log(
            db,
            job_posting_id=out_job_id,
            application_id=out_app_id,
            external_job_id=ext_id,
            company=company,
            title=title,
            action=log_action,
            score=None,
            reason=reason,
            greeting_text=rendered_tpl,
        )
        return BossEvaluateOut(
            passed=True,
            blocked_reason="",
            duplicate=False,
            quota_exceeded=False,
            match_score=100.0,
            missing_keywords=missing_kw,
            greeting=rendered_tpl,
            reason=reason,
            job_posting_id=out_job_id,
            application_id=out_app_id,
            resume_version_id=vid,
            resume_version_name=vname,
            resume_image_ready=img_ready,
            daily_sent_count=daily_sent,
            daily_limit=cfg.daily_limit,
            used_fallback=False,
            ai_skipped=True,
        )

    match_score, greeting, reason, used_fallback = await _score_job_with_ai(
        ai_service,
        company=payload.company,
        title=payload.title,
        salary_range=decoded_salary,
        city=payload.city,
        hr_name=payload.hr_name,
        hr_active_text=payload.hr_active_text,
        jd_text=payload.jd_text,
        greeting_template=cfg.greeting_template,
        greeting_fallback=rendered_tpl,
        resume_summary=resume_summary,
        resume_blob=resume_blob,
        matched_cnt=matched_cnt,
        total_kw=total_kw,
    )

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
    """记录单次投递动作并联动看板 Application 状态。

    关键防线：
    - `dry_run=True` 时，将 greeted/image_sent/pending_hr_reply 归一化为 `dry_run`，不更新看板且不扣减每日限额；
    - 真实 `greeted` 动作必须关联 `stage == "to_filter"` 的有效投递记录且未超每日上限，否则降级为 `skipped` 防刷配额。
    """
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

    # Dry-Run 演练模式：将实际发送动作降级为 dry_run，确保不影响今日真实配额计数
    effective_action = (
        "dry_run"
        if payload.dry_run and payload.action in ("greeted", "image_sent", "pending_hr_reply")
        else payload.action
    )
    effective_reason = payload.reason

    # 真实打招呼三重校验：必须关联记录、处于待筛选阶段且未突破每日安全上限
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
    """按创建时间倒序查询投递日志（上限限制为 200 条）。"""
    rows = (
        db.query(BossDeliveryLog)
        .order_by(BossDeliveryLog.created_at.desc(), BossDeliveryLog.id.desc())
        .limit(max(1, min(limit, 200)))
        .all()
    )
    return [to_boss_log_out(row) for row in rows]


def to_company_profile_out(row: CompanyProfile) -> CompanyProfileOut:
    """将企业工商档案 ORM 对象转换为接口响应模型。"""
    return CompanyProfileOut(
        id=row.id,
        query_name=row.query_name,
        legal_name=row.legal_name,
        source=row.source,
        status=row.status,
        insured_count=row.insured_count,
        insured_count_num=row.insured_count_num,
        registered_capital=row.registered_capital,
        paid_in_capital=row.paid_in_capital,
        established_date=row.established_date,
        operating_years=row.operating_years,
        operating_status=row.operating_status,
        company_url=row.company_url,
        raw_note=row.raw_note,
        fetched_at=row.fetched_at,
    )


def to_boss_candidate_out(db: Session, row: BossCandidate) -> BossCandidateOut:
    """组装候选岗位卡片数据，附带关联企业工商档案与 PUA 薪资解码。"""
    profile: CompanyProfileOut | None = None
    if row.company_profile_id is not None:
        prof_row = db.get(CompanyProfile, row.company_profile_id)
        if prof_row is not None:
            profile = to_company_profile_out(prof_row)
    return BossCandidateOut(
        id=row.id,
        batch_id=row.batch_id,
        job_posting_id=row.job_posting_id,
        application_id=row.application_id,
        company_profile_id=row.company_profile_id,
        external_job_id=row.external_job_id,
        company=row.company,
        company_full_name=row.company_full_name,
        title=row.title,
        salary_range=decode_boss_pua_text(row.salary_range),
        city=row.city,
        hr_name=row.hr_name,
        hr_active_text=row.hr_active_text,
        jd_text=row.jd_text,
        url=row.url,
        match_score=row.match_score,
        missing_keywords=_parse_str_list(row.missing_keywords_json, []),
        greeting_text=row.greeting_text,
        evaluation_reason=row.evaluation_reason,
        status=row.status,
        error_message=row.error_message,
        created_at=row.created_at,
        company_profile=profile,
    )


def list_boss_candidates(
    db: Session,
    *,
    batch_id: str | None = None,
    status_filter: str | None = None,
    limit: int = 50,
) -> list[BossCandidateOut]:
    """按批次（`latest` 自动取最新批次）与状态列出候选岗位列表。"""
    query = db.query(BossCandidate)
    if batch_id == "latest":
        latest_row = db.query(BossCandidate.batch_id).order_by(BossCandidate.id.desc()).first()
        if not latest_row:
            return []
        query = query.filter(BossCandidate.batch_id == latest_row[0])
    elif batch_id:
        query = query.filter(BossCandidate.batch_id == batch_id)

    if status_filter and status_filter != "all":
        query = query.filter(BossCandidate.status == status_filter)

    rows = query.order_by(BossCandidate.id.asc()).limit(max(1, min(limit, 200))).all()
    return [to_boss_candidate_out(db, row) for row in rows]


def update_boss_candidate(db: Session, candidate_id: int, payload: BossCandidateUpdate) -> BossCandidateOut:
    """更新候选岗位招呼语或状态；若选择拉黑则同步将公司名追加进全局黑名单。"""
    row = db.get(BossCandidate, candidate_id)
    if row is None:
        raise HTTPException(status_code=404, detail="候选岗位记录不存在")

    if payload.greeting_text is not None:
        row.greeting_text = payload.greeting_text.strip()
    if payload.status is not None:
        row.status = payload.status
    if payload.add_company_to_blacklist or payload.status == "blacklisted":
        row.status = "blacklisted"
        cfg = get_or_create_boss_config(db)
        current_bl = _parse_str_list(cfg.blacklist_keywords_json, [])
        company_kw = (row.company or "").strip()
        if company_kw and company_kw not in current_bl:
            current_bl.append(company_kw)
            cfg.blacklist_keywords_json = json.dumps(current_bl, ensure_ascii=False)

    db.commit()
    db.refresh(row)
    return to_boss_candidate_out(db, row)


def clear_pending_candidates(db: Session, *, batch_id: str | None = None) -> int:
    """清理未完成投递的候选岗位（保留已投递 greeted 与已拉黑 blacklisted 记录用于去重）。"""
    query = db.query(BossCandidate).filter(BossCandidate.status.in_(["pending", "failed", "skipped"]))
    if batch_id:
        query = query.filter(BossCandidate.batch_id == batch_id)
    deleted = query.delete(synchronize_session=False)
    db.commit()
    return int(deleted or 0)


def get_boss_preflight(db: Session) -> BossPreflightOut:
    """为 Chrome 扩展收集去重所需的历史 external_job_id 集合、黑名单与当日配额。"""
    cfg = get_or_create_boss_config(db)
    cand_ids = (
        db.query(BossCandidate.external_job_id)
        .filter(
            BossCandidate.external_job_id != "",
            BossCandidate.status.in_(["pending", "greeted", "blacklisted"]),
        )
        .distinct()
        .all()
    )
    app_job_ids = (
        db.query(JobPosting.external_job_id)
        .join(Application, Application.job_posting_id == JobPosting.id)
        .filter(
            JobPosting.external_job_id.is_not(None),
            JobPosting.external_job_id != "",
            Application.stage != "to_filter",
        )
        .distinct()
        .all()
    )
    known_ids = sorted(
        {
            str(eid).strip()
            for (eid,) in (cand_ids + app_job_ids)
            if isinstance(eid, str) and eid.strip()
        }
    )
    return BossPreflightOut(
        known_external_job_ids=known_ids,
        blacklist_keywords=_parse_str_list(cfg.blacklist_keywords_json, []),
        daily_sent_count=count_today_real_greetings(db),
        daily_limit=cfg.daily_limit,
    )


async def stage_boss_candidate(
    db: Session,
    ai_service,
    payload: BossStageCandidateRequest,
) -> BossStageCandidateOut:
    """Chrome 扩展端抓取岗位入池接口。

    支持两种模式：
    - `defer_ai=True`：先完成去重、限额与硬规则过滤并极速入池（先用模板招呼语占位），
      后续由前端批量调用 `batch_evaluate_boss_candidates` 并发补全 AI 评分；
    - `defer_ai=False`：同步调用 `evaluate_boss_job` 完成 AI 评估后再入池。
    """
    cfg = get_or_create_boss_config(db)
    ext_id = payload.external_job_id.strip()
    daily_sent = count_today_real_greetings(db)
    decoded_salary = decode_boss_pua_text(payload.salary_range)
    if ext_id:
        existing_cand = (
            db.query(BossCandidate)
            .filter(
                BossCandidate.external_job_id == ext_id,
                BossCandidate.status.in_(["pending", "greeted", "blacklisted"]),
            )
            .first()
        )
        if existing_cand is not None:
            return BossStageCandidateOut(
                accepted=False,
                blocked_reason="该岗位已在候选池或已投递/拉黑，自动去重跳过",
                duplicate=True,
                quota_exceeded=False,
                daily_sent_count=daily_sent,
                daily_limit=cfg.daily_limit,
            )

    provider = getattr(cfg, "company_lookup_provider", "qichacha") or "qichacha"
    if payload.defer_ai:
        if ext_id:
            existing_job = db.query(JobPosting).filter(JobPosting.external_job_id == ext_id).first()
            if existing_job is not None:
                existing_app = (
                    db.query(Application)
                    .filter(Application.job_posting_id == existing_job.id)
                    .order_by(Application.id.desc())
                    .first()
                )
                if existing_app is not None and existing_app.stage != "to_filter":
                    return BossStageCandidateOut(
                        accepted=False,
                        blocked_reason=f"该岗位已处于「{existing_app.stage}」阶段，自动去重跳过",
                        duplicate=True,
                        quota_exceeded=False,
                        daily_sent_count=daily_sent,
                        daily_limit=cfg.daily_limit,
                    )

        if daily_sent >= cfg.daily_limit:
            return BossStageCandidateOut(
                accepted=False,
                blocked_reason=f"已达今日安全投递上限（{daily_sent}/{cfg.daily_limit}）",
                duplicate=False,
                quota_exceeded=True,
                daily_sent_count=daily_sent,
                daily_limit=cfg.daily_limit,
            )

        rule_block = check_job_rules(
            cfg,
            company=payload.company,
            title=payload.title,
            city=payload.city,
            hr_active_text=payload.hr_active_text,
            jd_text=payload.jd_text,
        )
        if rule_block:
            return BossStageCandidateOut(
                accepted=False,
                blocked_reason=rule_block,
                duplicate=False,
                quota_exceeded=False,
                daily_sent_count=daily_sent,
                daily_limit=cfg.daily_limit,
            )

        version = _resolve_resume_version(db, payload.resume_version_id, cfg)
        vid = version.id if version else None
        job = upsert_job_posting(
            db,
            JobPostingCreate(
                source="boss",
                external_job_id=ext_id or None,
                company=payload.company,
                title=payload.title,
                salary_range=decoded_salary,
                city=payload.city,
                hr_name=payload.hr_name,
                hr_active_text=payload.hr_active_text,
                jd_text=payload.jd_text,
                track=payload.track,
                url=payload.url,
            ),
        )
        app_row = _ensure_application(db, job.id, vid)
        if app_row.stage != "to_filter":
            return BossStageCandidateOut(
                accepted=False,
                blocked_reason=f"该岗位已处于「{app_row.stage}」阶段，自动去重跳过",
                duplicate=True,
                quota_exceeded=False,
                daily_sent_count=daily_sent,
                daily_limit=cfg.daily_limit,
            )

        resume_blob, _ = _load_resume_blob_and_summary(version)
        missing_kw, _, _ = _compute_missing_from_blob(resume_blob, payload.jd_text)
        rendered_tpl = render_greeting_template(
            cfg.greeting_template,
            company=payload.company,
            title=payload.title,
            city=payload.city,
            hr_name=payload.hr_name,
        )
        ai_enabled = bool(getattr(cfg, "ai_match_enabled", True))
        cached = get_cached_company_profile(db, [payload.company_full_name, payload.company])
        cand = BossCandidate(
            batch_id=payload.batch_id.strip(),
            job_posting_id=job.id,
            application_id=app_row.id,
            company_profile_id=cached.id if cached is not None else None,
            external_job_id=ext_id,
            company=payload.company.strip(),
            company_full_name=payload.company_full_name.strip() or (cached.legal_name if cached is not None else ""),
            title=payload.title.strip(),
            salary_range=decoded_salary,
            city=payload.city.strip(),
            hr_name=payload.hr_name.strip(),
            hr_active_text=payload.hr_active_text.strip(),
            jd_text=payload.jd_text,
            url=payload.url.strip(),
            match_score=None,
            missing_keywords_json=json.dumps(missing_kw, ensure_ascii=False),
            greeting_text=rendered_tpl,
            evaluation_reason="AI 评估排队中..." if ai_enabled else "已关闭 AI 匹配评估，命中基础筛选条件直接放行",
            status="pending",
        )
        db.add(cand)
        db.commit()
        db.refresh(cand)
        lookup_name = cand.company_full_name or cand.company
        return BossStageCandidateOut(
            accepted=True,
            candidate=to_boss_candidate_out(db, cand),
            company_lookup_cached=cached is not None,
            company_search_url=build_lookup_search_url(provider, lookup_name),
            daily_sent_count=daily_sent,
            daily_limit=cfg.daily_limit,
            ai_pending=ai_enabled,
        )

    eval_out = await evaluate_boss_job(
        db,
        ai_service,
        BossEvaluateRequest(
            external_job_id=ext_id or None,
            company=payload.company,
            title=payload.title,
            salary_range=decoded_salary,
            city=payload.city,
            hr_name=payload.hr_name,
            hr_active_text=payload.hr_active_text,
            jd_text=payload.jd_text,
            url=payload.url,
            track=payload.track,
            resume_version_id=payload.resume_version_id,
            persist=True,
        ),
    )
    if not eval_out.passed:
        return BossStageCandidateOut(
            accepted=False,
            blocked_reason=eval_out.blocked_reason,
            duplicate=eval_out.duplicate,
            quota_exceeded=eval_out.quota_exceeded,
            daily_sent_count=eval_out.daily_sent_count,
            daily_limit=eval_out.daily_limit,
        )

    cached = get_cached_company_profile(db, [payload.company_full_name, payload.company])
    cand = BossCandidate(
        batch_id=payload.batch_id.strip(),
        job_posting_id=eval_out.job_posting_id,
        application_id=eval_out.application_id,
        company_profile_id=cached.id if cached is not None else None,
        external_job_id=ext_id,
        company=payload.company.strip(),
        company_full_name=payload.company_full_name.strip() or (cached.legal_name if cached is not None else ""),
        title=payload.title.strip(),
        salary_range=decoded_salary,
        city=payload.city.strip(),
        hr_name=payload.hr_name.strip(),
        hr_active_text=payload.hr_active_text.strip(),
        jd_text=payload.jd_text,
        url=payload.url.strip(),
        match_score=None if eval_out.ai_skipped else eval_out.match_score,
        missing_keywords_json=json.dumps(eval_out.missing_keywords, ensure_ascii=False),
        greeting_text=eval_out.greeting,
        evaluation_reason=eval_out.reason,
        status="pending",
    )
    db.add(cand)
    db.commit()
    db.refresh(cand)

    lookup_name = cand.company_full_name or cand.company
    return BossStageCandidateOut(
        accepted=True,
        candidate=to_boss_candidate_out(db, cand),
        company_lookup_cached=cached is not None,
        company_search_url=build_lookup_search_url(provider, lookup_name),
        daily_sent_count=eval_out.daily_sent_count,
        daily_limit=eval_out.daily_limit,
        ai_pending=False,
    )


async def batch_evaluate_boss_candidates(
    db: Session,
    ai_service,
    payload: BossBatchEvaluateRequest,
) -> list[BossCandidateOut]:
    """对多个候选岗位执行并发 AI 匹配评分与招呼语生成。

    并发与事务隔离设计（高频面试考点）：
    1. 先把需要评估的 ORM 对象提取为 `snapshots` 纯字典快照，严禁在异步协程中直接读写 SQLAlchemy ORM 实例；
    2. 使用 `asyncio.Semaphore(4)` 限制最大并发请求数为 4，防止打爆 LLM 接口限流；
    3. 所有协程 `asyncio.gather` 返回后，在主协程统一回写 ORM 对象、同步更新 JobPosting 与审计日志并单次 `db.commit()`。
    """
    ordered_ids: list[int] = []
    seen_ids: set[int] = set()
    for cid in payload.candidate_ids:
        if cid not in seen_ids:
            seen_ids.add(cid)
            ordered_ids.append(cid)
    if not ordered_ids:
        return []

    rows = db.query(BossCandidate).filter(BossCandidate.id.in_(ordered_ids)).all()
    row_map = {r.id: r for r in rows}
    ordered_rows = [row_map[cid] for cid in ordered_ids if cid in row_map]
    if not ordered_rows:
        return []

    cfg = get_or_create_boss_config(db)
    if not getattr(cfg, "ai_match_enabled", True):
        return [to_boss_candidate_out(db, row) for row in ordered_rows]

    version = _resolve_resume_version(db, payload.resume_version_id, cfg)
    resume_blob, resume_summary = _load_resume_blob_and_summary(version)
    greeting_template = cfg.greeting_template
    score_threshold = cfg.score_threshold

    # 构建纯字典快照：隔离数据库会话状态与异步网络 I/O，避免跨协程共享 ORM 实例冲突
    snapshots: list[dict] = []
    for cand in ordered_rows:
        if cand.match_score is not None:
            continue
        missing_kw, matched_cnt, total_kw = _compute_missing_from_blob(resume_blob, cand.jd_text)
        rendered_tpl = render_greeting_template(
            greeting_template,
            company=cand.company,
            title=cand.title,
            city=cand.city,
            hr_name=cand.hr_name,
        )
        snapshots.append(
            {
                "id": cand.id,
                "company": cand.company,
                "title": cand.title,
                "salary_range": decode_boss_pua_text(cand.salary_range),
                "city": cand.city,
                "hr_name": cand.hr_name,
                "hr_active_text": cand.hr_active_text,
                "jd_text": cand.jd_text,
                "missing_kw": missing_kw,
                "matched_cnt": matched_cnt,
                "total_kw": total_kw,
                "rendered_tpl": rendered_tpl,
            }
        )

    if snapshots:
        # 并发度上限为 4，兼顾批量评估速度与上游 LLM API 速率限制
        sem = asyncio.Semaphore(4)

        async def _eval_one(snap: dict):
            async with sem:
                return await _score_job_with_ai(
                    ai_service,
                    company=snap["company"],
                    title=snap["title"],
                    salary_range=snap["salary_range"],
                    city=snap["city"],
                    hr_name=snap["hr_name"],
                    hr_active_text=snap["hr_active_text"],
                    jd_text=snap["jd_text"],
                    greeting_template=greeting_template,
                    greeting_fallback=snap["rendered_tpl"],
                    resume_summary=resume_summary,
                    resume_blob=resume_blob,
                    matched_cnt=snap["matched_cnt"],
                    total_kw=snap["total_kw"],
                )

        results = await asyncio.gather(*(_eval_one(s) for s in snapshots))
        # 主协程统一落库并按分数阈值自动将不达标岗位标记为 skipped
        for snap, (score, greeting, reason, _used_fallback) in zip(snapshots, results, strict=True):
            cand = row_map[snap["id"]]
            cand.match_score = score
            cand.missing_keywords_json = json.dumps(snap["missing_kw"], ensure_ascii=False)
            cand.greeting_text = greeting
            passed = score >= score_threshold
            blocked_reason = "" if passed else f"匹配分 {score} 低于设定阈值 {score_threshold}"
            cand.evaluation_reason = blocked_reason or reason
            if not passed and cand.status == "pending":
                cand.status = "skipped"
            if cand.job_posting_id is not None:
                job = db.get(JobPosting, cand.job_posting_id)
                if job is not None:
                    job.match_score = score
                    job.missing_keywords_json = cand.missing_keywords_json
            db.add(
                BossDeliveryLog(
                    job_posting_id=cand.job_posting_id,
                    application_id=cand.application_id,
                    external_job_id=cand.external_job_id,
                    company=cand.company,
                    title=cand.title,
                    action="evaluated",
                    score=score,
                    reason=blocked_reason or reason,
                    greeting_text=greeting,
                )
            )
        db.commit()
        for snap in snapshots:
            db.refresh(row_map[snap["id"]])

    return [to_boss_candidate_out(db, row) for row in ordered_rows]


def submit_candidate_company_raw(
    db: Session,
    candidate_id: int,
    payload: BossCompanyRawSubmitRequest,
) -> BossCandidateOut:
    """解析 Chrome 扩展采集的工商页原文并入库，同时自动回填同批次同公司的其余候选记录。"""
    cand = db.get(BossCandidate, candidate_id)
    if cand is None:
        raise HTTPException(status_code=404, detail="候选岗位记录不存在")

    query_name = normalize_company_name(cand.company_full_name or cand.company)
    search_url = build_lookup_search_url(payload.provider, query_name)

    risk = detect_lookup_risk(payload.url, payload.title, payload.body_text, payload.provider)
    if risk is not None:
        risk_status, risk_reason = risk
        result = CompanyLookupResult(
            query_name=query_name,
            legal_name=normalize_company_name(payload.picked_name) or query_name,
            source=payload.provider,
            status=risk_status,
            company_url=payload.url or search_url,
            raw_note=risk_reason,
        )
    elif payload.not_found:
        result = CompanyLookupResult(
            query_name=query_name,
            legal_name=query_name,
            source=payload.provider,
            status="not_found",
            company_url=payload.url or search_url,
            raw_note="未在搜索结果中匹配到企业条目，请点链接手动核查",
        )
    else:
        result = parse_company_detail_text(
            body_text=payload.body_text,
            page_title=payload.title,
            url=payload.url or search_url,
            query_name=query_name,
            provider=payload.provider,
        )
        if payload.picked_name.strip() and (not result.legal_name or result.legal_name == query_name):
            result.legal_name = normalize_company_name(payload.picked_name)

    prof = upsert_company_profile(db, result)
    cand.company_profile_id = prof.id
    if prof.legal_name and prof.status == "ok":
        cand.company_full_name = prof.legal_name
        # 同批次关联回填：同一公司多个岗位只需查一次工商，其余兄弟候选直接复用档案 ID
        if cand.batch_id:
            target_keys = {
                k
                for k in (
                    query_name,
                    normalize_company_name(cand.company),
                    normalize_company_name(prof.legal_name),
                )
                if k
            }
            siblings = (
                db.query(BossCandidate)
                .filter(
                    BossCandidate.batch_id == cand.batch_id,
                    BossCandidate.id != cand.id,
                    BossCandidate.company_profile_id.is_(None),
                )
                .all()
            )
            for sib in siblings:
                sib_full = normalize_company_name(sib.company_full_name)
                sib_short = normalize_company_name(sib.company)
                if sib_full in target_keys or sib_short in target_keys:
                    sib.company_profile_id = prof.id
                    if not sib.company_full_name:
                        sib.company_full_name = prof.legal_name
    db.commit()
    db.refresh(cand)
    return to_boss_candidate_out(db, cand)


def mark_candidate_delivered(
    db: Session,
    candidate_id: int,
    payload: BossMarkDeliveredRequest,
) -> BossMarkDeliveredOut:
    """回写扩展端投递执行结果，联动更新候选池状态、投递日志与看板阶段。"""
    cand = db.get(BossCandidate, candidate_id)
    if cand is None:
        raise HTTPException(status_code=404, detail="候选岗位记录不存在")

    is_dry = bool(payload.dry_run or payload.action == "dry_run")
    if payload.greeting_sent.strip():
        cand.greeting_text = payload.greeting_sent.strip()

    record_action = "error" if payload.action == "failed" else ("greeted" if payload.action == "dry_run" else payload.action)
    rec = record_boss_delivery_action(
        db,
        BossRecordActionRequest(
            job_posting_id=cand.job_posting_id,
            application_id=cand.application_id,
            external_job_id=cand.external_job_id,
            company=cand.company,
            title=cand.title,
            resume_version_id=payload.resume_version_id,
            action=record_action,
            score=cand.match_score,
            greeting_sent=cand.greeting_text,
            image_status=payload.image_status,
            reason=payload.reason,
            dry_run=is_dry,
        ),
    )

    if is_dry:
        cand.status = "dry_run"
        cand.error_message = ""
    elif payload.action == "failed":
        cand.status = "failed"
        cand.error_message = payload.reason
    elif rec.action == "greeted":
        cand.status = "greeted"
        cand.error_message = ""
    else:
        cand.status = "skipped"
        cand.error_message = payload.reason if rec.action == "skipped" else ""

    db.commit()
    db.refresh(cand)
    return BossMarkDeliveredOut(
        candidate=to_boss_candidate_out(db, cand),
        action=rec.action,
        daily_sent_count=rec.daily_sent_count,
        daily_limit=rec.daily_limit,
    )
