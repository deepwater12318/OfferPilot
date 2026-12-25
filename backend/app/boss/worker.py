"""Boss直聘后台 Playwright 自动化 Worker 与远程登录会话协调器。

核心架构与关键设计：
1. 独立持久化浏览器 Profile 隔离：将 Boss直聘（`boss`）与工商查重（`company_lookup`）的
   Chromium 用户数据目录拆开，互不干扰 Cookie 与登录态；
2. 后台状态机与并发控制（`BossWorkerManager`）：通过 `threading.Lock` 保护共享状态字段，
   同一时刻仅允许运行一个抓取/补查/投递任务，支持 `threading.Event` 安全可中断休眠；
3. 远程交互登录窗口：通过 `_login_action_queue` 接收前端鼠标点击/滑块拖拽指令，并以
   0.7s 周期推送 JPEG 画面帧，实现无需离开 Web 控制台即可完成扫码与滑块验证；
4. 风控熔断异常（`BossWorkerPauseError`）：遇到滑块验证、登录墙或每日沟通上限时立即中断并保存进度；
5. 可测试性设计：支持注入 `boss_scraper` / `company_lookup_runner` / `boss_greeter` / `cookie_injector` / `delay_fn`。
"""

import asyncio
from datetime import datetime, timezone
import json
from pathlib import Path
import queue
import random
import re
import shutil
import threading
import time
from typing import Callable, Literal
from urllib.parse import quote_plus, urljoin, urlparse
import uuid

from fastapi import HTTPException
from playwright.sync_api import sync_playwright
from sqlalchemy.orm import Session, sessionmaker

from app.boss.city_codes import city_matches_targets, resolve_boss_city_code
from app.boss.company_lookup import (
    CompanyLookupResult,
    detect_lookup_risk,
    get_cached_company_profile,
    lookup_company_on_page,
    normalize_company_name,
    upsert_company_profile,
)
from app.boss.schemas import (
    BossBatchDeliverRequest,
    BossCookieItem,
    BossEnrichCandidatesRequest,
    BossFetchCandidatesRequest,
    BossImportCookiesOut,
    BossImportCookiesRequest,
    BossLoginActionRequest,
    BossRecordActionRequest,
    BossWorkerStatusOut,
    WorkerEventOut,
)
from app.boss.service import (
    _ensure_application,
    _parse_str_list,
    _resolve_resume_version,
    check_job_rules,
    count_today_real_greetings,
    decode_boss_pua_text,
    evaluate_boss_job,
    get_or_create_boss_config,
    record_boss_delivery_action,
)
from app.config import Settings
from app.core.ai_service import build_ai_service
from app.core.crypto import SecretBox
from app.core.health_service import detect_system_browser
from app.core.job_service import upsert_job_posting
from app.core.models import Application, BossCandidate, BossConfig, CompanyProfile, JobPosting
from app.core.schemas import JobPostingCreate
from app.boss.schemas import BossEvaluateRequest


class BossWorkerPauseError(Exception):
    """风控或登录失效熔断异常，用于在抓取/投递循环任意深层立即安全暂停 Worker。"""

    def __init__(
        self,
        *,
        state: Literal["needs_login", "risk_paused"],
        target: Literal["", "boss", "qichacha", "aiqicha"],
        reason: str,
    ) -> None:
        super().__init__(reason)
        self.state = state
        self.target = target
        self.reason = reason


def _now_hhmmss() -> str:
    """生成用于事件日志的时间戳字符串（HH:MM:SS）。"""
    return datetime.now().strftime("%H:%M:%S")


def resolve_playwright_browser() -> str | None:
    """优先查找本机已安装的 Chrome 或 Edge 可执行文件，免去额外下载 Chromium 内核。"""
    candidates = [
        Path(r"C:\Program Files\Google\Chrome\Application\chrome.exe"),
        Path(r"C:\Program Files (x86)\Google\Chrome\Application\chrome.exe"),
        Path(r"C:\Program Files (x86)\Microsoft\Edge\Application\msedge.exe"),
        Path(r"C:\Program Files\Microsoft\Edge\Application\msedge.exe"),
    ]
    for path in candidates:
        if path.exists():
            return str(path)
    return detect_system_browser() or shutil.which("chrome") or shutil.which("msedge")


def _launch_persistent(
    playwright,
    profile_dir: Path,
    *,
    headless: bool,
    viewport: dict[str, int] | None = None,
):
    """启动带持久化用户目录的 Chromium 上下文，并关闭 AutomationControlled 特征标识。"""
    profile_dir.mkdir(parents=True, exist_ok=True)
    browser_exe = resolve_playwright_browser()
    kwargs: dict = {
        "user_data_dir": str(profile_dir),
        "headless": headless,
        "viewport": viewport or {"width": 1366, "height": 860},
        "locale": "zh-CN",
        "args": ["--disable-blink-features=AutomationControlled", "--no-default-browser-check"],
    }
    if browser_exe:
        kwargs["executable_path"] = browser_exe
    return playwright.chromium.launch_persistent_context(**kwargs)


# 远程登录窗导航白名单域名，防止 SSRF 或误跳外部站点
_ALLOWED_LOGIN_DOMAINS = ("zhipin.com", "qcc.com", "aiqicha.baidu.com", "baidu.com")


def _is_allowed_login_url(raw_url: str) -> bool:
    """校验远程交互窗口的 `goto` 目标 URL 是否在允许的招聘/工商白名单域名内。"""
    try:
        parsed = urlparse((raw_url or "").strip())
    except ValueError:
        return False
    if parsed.scheme not in ("http", "https") or not parsed.hostname:
        return False
    host = parsed.hostname.lower()
    return any(host == dom or host.endswith(f".{dom}") for dom in _ALLOWED_LOGIN_DOMAINS)


def _session_meta_path(profile_dir: Path) -> Path:
    """返回持久化会话元信息文件 `session_meta.json` 路径。"""
    return profile_dir / "session_meta.json"


def _write_session_meta(
    profile_dir: Path,
    *,
    authenticated: bool,
    target: str,
    last_url: str = "",
) -> None:
    """持久化记录本地浏览器 Profile 的登录就绪状态，供前端展示状态灯。"""
    profile_dir.mkdir(parents=True, exist_ok=True)
    payload = {
        "authenticated": bool(authenticated),
        "target": target,
        "last_url": last_url,
        "updated_at": datetime.now(timezone.utc).isoformat(),
    }
    _session_meta_path(profile_dir).write_text(json.dumps(payload, ensure_ascii=False), encoding="utf-8")


def _read_session_meta(profile_dir: Path) -> dict | None:
    """读取持久化会话元信息，不存在或损坏时返回 None。"""
    path = _session_meta_path(profile_dir)
    if not path.is_file():
        return None
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
        return data if isinstance(data, dict) else None
    except (OSError, json.JSONDecodeError):
        return None


# 各目标站点的 Cookie 域名白名单及核心鉴权 Cookie 名称（如 Boss 的 HttpOnly wt2）
_COOKIE_TARGET_RULES: dict[str, dict] = {
    "boss": {
        "default_domain": ".zhipin.com",
        "allowed_domains": ("zhipin.com",),
        "auth_names": {"wt2", "wbg", "geek_zp_token"},
    },
    "qichacha": {
        "default_domain": ".qcc.com",
        "allowed_domains": ("qcc.com",),
        "auth_names": {"QCCSESSID", "qcc_user_id", "qcc_sid", "uinfo"},
    },
    "aiqicha": {
        "default_domain": ".baidu.com",
        "allowed_domains": ("baidu.com", "aiqicha.baidu.com"),
        "auth_names": {"BDUSS", "STOKEN"},
    },
}


def _map_samesite(raw: str | None) -> str | None:
    """将浏览器扩展或导出 JSON 中的 SameSite 值归一化为 Playwright 要求的枚举。"""
    if not raw:
        return None
    val = raw.strip().lower()
    if val in ("no_restriction", "none"):
        return "None"
    if val == "strict":
        return "Strict"
    if val == "lax":
        return "Lax"
    return None


def parse_cookies_for_target(
    target: Literal["boss", "qichacha", "aiqicha"],
    *,
    cookie_header: str = "",
    cookies: list[BossCookieItem] | None = None,
) -> tuple[list[dict], bool]:
    """解析并标准化 Cookie 列表（兼容 Request Header 字符串与 JSON 数组），过滤跨域 Cookie。

    返回 `(Playwright 格式 Cookie 列表, 是否包含核心鉴权 Cookie)`；
    对 `__Host-` / `__Secure-` 前缀及 `SameSite=None` 自动补齐安全属性以满足 Chromium 注入要求。
    """
    rule = _COOKIE_TARGET_RULES[target]
    raw_items: list[BossCookieItem] = list(cookies or [])

    text = (cookie_header or "").strip()
    if not raw_items and text:
        parsed_json = None
        if text.startswith("[") or text.startswith("{"):
            try:
                loaded = json.loads(text)
                if isinstance(loaded, dict) and isinstance(loaded.get("cookies"), list):
                    loaded = loaded["cookies"]
                if isinstance(loaded, list):
                    parsed_json = loaded
            except json.JSONDecodeError:
                parsed_json = None

        if parsed_json is not None:
            for item in parsed_json:
                if isinstance(item, dict) and str(item.get("name") or "").strip():
                    raw_items.append(BossCookieItem.model_validate(item))
        else:
            cleaned_header = re.sub(r"^\s*cookie\s*:\s*", "", text, flags=re.IGNORECASE).strip()
            for part in cleaned_header.split(";"):
                chunk = part.strip()
                if not chunk:
                    continue
                name, sep, value = chunk.partition("=")
                clean_name = name.strip()
                if not sep or not clean_name:
                    continue
                raw_items.append(BossCookieItem(name=clean_name, value=value.strip()))

    default_exp = int(time.time()) + 14 * 86400
    deduped: dict[tuple[str, str, str], dict] = {}
    has_auth_cookie = False
    allowed_domains = rule["allowed_domains"]
    auth_names = rule["auth_names"]

    for item in raw_items:
        name = (item.name or "").strip()
        if not name:
            continue
        raw_dom = (item.domain or "").strip().lower()
        if raw_dom:
            host = raw_dom.lstrip(".")
            if not any(host == d or host.endswith(f".{d}") for d in allowed_domains):
                continue
            domain = raw_dom
        else:
            domain = rule["default_domain"]

        path_val = (item.path or "/").strip() or "/"
        secure_val = bool(item.secure)
        if name.startswith("__Host-"):
            domain = domain.lstrip(".")
            path_val = "/"
            secure_val = True
        elif name.startswith("__Secure-"):
            secure_val = True

        same_site = _map_samesite(item.sameSite)
        if same_site == "None":
            secure_val = True

        raw_exp = item.expires if item.expires is not None else item.expirationDate
        try:
            exp_val = float(raw_exp) if raw_exp is not None and float(raw_exp) > 0 else float(default_exp)
        except (TypeError, ValueError):
            exp_val = float(default_exp)

        cookie_dict: dict = {
            "name": name,
            "value": str(item.value or ""),
            "domain": domain,
            "path": path_val,
            "httpOnly": bool(item.httpOnly),
            "secure": secure_val,
            "expires": exp_val,
        }
        if same_site is not None:
            cookie_dict["sameSite"] = same_site

        deduped[(domain, path_val, name)] = cookie_dict
        if name in auth_names and cookie_dict["value"]:
            has_auth_cookie = True

    return list(deduped.values()), has_auth_cookie


def inject_cookies_into_profile_sync(profile_dir: Path, cookies: list[dict]) -> None:
    """以无头模式短暂启动持久化上下文并写入 Cookie 到本地浏览器 Profile。"""
    if not cookies:
        return
    with sync_playwright() as p:
        ctx = _launch_persistent(p, profile_dir, headless=True)
        try:
            ctx.add_cookies(cookies)
            pg = ctx.pages[0] if ctx.pages else ctx.new_page()
            pg.wait_for_timeout(250)
        finally:
            ctx.close()


def detect_boss_risk(
    *, url: str = "", title: str = "", body_text: str = "", visible_selectors: list[str] | None = None
) -> tuple[Literal["needs_login", "risk_paused"], str] | None:
    """检测 Boss直聘页面是否出现滑块校验、每日沟通上限提示或登录失效。"""
    lower_url = (url or "").lower()
    head_text = f"{title}\n{body_text}"[:3500]

    if (
        "/safe/verify" in lower_url
        or "/verify-slider" in lower_url
        or "/captcha" in lower_url
        or (visible_selectors and len(visible_selectors) > 0)
    ):
        return ("risk_paused", "检测到 Boss 直聘安全校验或滑块弹窗，已自动暂停，请打开 Boss 窗口手动完成验证")

    risk_keywords = ("拖动滑块", "完成安全验证", "异常访问", "今日沟通人数已达上限", "打招呼人数已达上限")
    for kw in risk_keywords:
        if kw in head_text:
            return ("risk_paused", f"Boss 直聘页面出现「{kw}」，为保护账号已安全暂停")

    if "/web/user/" in lower_url or "login.zhipin.com" in lower_url:
        return ("needs_login", "Boss 直聘未登录或登录已过期，请点击「打开 Boss 扫码登录」")

    login_keywords = ("APP扫码登录", "微信扫码登录", "请先登录后查看", "登录后查看更多职位")
    for kw in login_keywords:
        if kw in head_text:
            return ("needs_login", f"Boss 直聘出现「{kw}」，请先点击「打开 Boss 扫码登录」")

    return None


def _inspect_boss_page_risk(page) -> tuple[Literal["needs_login", "risk_paused"], str] | None:
    """在浏览器页面执行 JS 检查可见验证码 DOM 弹窗及页面文本，判断是否触发风控。"""
    try:
        info = page.evaluate(
            """() => {
                const sels = ['.geetest_panel', '.geetest_wind', '.verify-slider', '.captcha-box', '#captcha-wrapper'];
                const visible = sels.filter((sel) => {
                    return Array.from(document.querySelectorAll(sel)).some((el) => {
                        const st = window.getComputedStyle(el);
                        const rect = el.getBoundingClientRect();
                        return st.display !== 'none' && st.visibility !== 'hidden' && rect.width > 0 && rect.height > 0;
                    });
                });
                return {
                    url: window.location.href,
                    title: document.title || '',
                    bodyText: (document.body?.innerText || '').slice(0, 3500),
                    visibleSelectors: visible,
                };
            }"""
        )
        return detect_boss_risk(
            url=info.get("url", ""),
            title=info.get("title", ""),
            body_text=info.get("bodyText", ""),
            visible_selectors=info.get("visibleSelectors", []),
        )
    except Exception:  # noqa: BLE001
        return None


def _extract_company_full_name_from_detail(detail_text: str, raw_link_text: str = "") -> str:
    """从 Boss 职位详情右侧栏提取企业工商全称（优先使用指向 /gongsi/ 的链接文本）。"""
    cand = normalize_company_name(raw_link_text)
    if cand and re.search(r"(?:有限公司|股份有限公司|有限责任公司|集团|研究院|中心|工作室)$", cand):
        return cand
    m = re.search(
        r"(?:公司全称|企业名称|公司名称|工商名称)\s*[:：]?\s*([^\n\r|]{4,64}(?:有限公司|股份有限公司|有限责任公司|集团|研究院|中心|工作室))",
        detail_text or "",
    )
    if m:
        return normalize_company_name(m.group(1))
    return ""


def scrape_boss_jobs_sync(
    params: dict,
    accept_job_cb: Callable[[dict], bool],
) -> None:
    """同步 Playwright 爬虫：按目标城市与关键词遍历 Boss 推荐列表并点击提取 JD 详情。

    每采集到一条未命中黑名单与已知 ID 集合的岗位，即通过 `accept_job_cb` 回调入池，
    直至达到 `batch_size` 或收到 `cancel_event` 停止信号。
    """
    profile_dir: Path = params["profile_dir"]
    headless: bool = bool(params.get("headless", True))
    target_cities: list[str] = list(params.get("target_cities") or [])
    include_keywords: list[str] = list(params.get("include_keywords") or [])
    known_external_ids: set[str] = set(params.get("known_external_ids") or set())
    blacklist_keywords: list[str] = list(params.get("blacklist_keywords") or [])
    batch_size: int = int(params.get("batch_size") or 10)
    cancel_event: threading.Event = params["cancel_event"]

    cities_to_search = target_cities or ["全国"]
    keywords_to_search = include_keywords or [""]
    accepted = 0
    seen_card_ids: set[str] = set(known_external_ids)

    with sync_playwright() as p:
        ctx = _launch_persistent(p, profile_dir, headless=headless)
        try:
            page = ctx.pages[0] if ctx.pages else ctx.new_page()
            for city in cities_to_search:
                if accepted >= batch_size or cancel_event.is_set():
                    break
                city_code = resolve_boss_city_code(city)
                for kw in keywords_to_search:
                    if accepted >= batch_size or cancel_event.is_set():
                        break
                    search_url = f"https://www.zhipin.com/web/geek/jobs?city={city_code}"
                    if kw.strip():
                        search_url += f"&query={quote_plus(kw.strip())}"

                    page.goto(search_url, wait_until="domcontentloaded", timeout=30000)
                    page.wait_for_timeout(2000)

                    risk = _inspect_boss_page_risk(page)
                    if risk:
                        raise BossWorkerPauseError(state=risk[0], target="boss", reason=risk[1])

                    scroll_rounds = 0
                    processed_indices = 0
                    while accepted < batch_size and not cancel_event.is_set() and scroll_rounds < 4:
                        cards = page.evaluate(
                            """() => {
                                const cardSelectors = ['.rec-job-list .job-card-box', '.job-card-box', '.job-card-wrapper', 'li.job-card-wrapper'];
                                let list = [];
                                for (const s of cardSelectors) {
                                    const found = Array.from(document.querySelectorAll(s));
                                    if (found.length > 0) { list = found; break; }
                                }
                                return list.map((card, idx) => {
                                    const q = (sels) => {
                                        for (const s of sels) {
                                            const el = card.querySelector(s);
                                            if (el) return el;
                                        }
                                        return null;
                                    };
                                    const titleEl = q(['.job-name', 'a.job-name', '.job-title .name', "a[href*='/job_detail/']"]);
                                    const compEl = q(['.company-name a', '.company-name', '.boss-info .boss-name', '.boss-name']);
                                    const salEl = q(['.job-salary', '.salary', '.job-limit .red']);
                                    const cityEl = q(['.company-location', '.job-area', '.job-area-wrapper']);
                                    const linkEl = card.querySelector("a[href*='/job_detail/']") || titleEl;
                                    const href = linkEl?.getAttribute('href') || '';
                                    const m = href.match(/\\/job_detail\\/([A-Za-z0-9_~-]+)(?:\\.html)?/);
                                    const extId = (m && m[1]) || card.getAttribute('data-jobid') || card.getAttribute('data-jid') || '';
                                    return {
                                        idx,
                                        external_job_id: extId,
                                        title: (titleEl?.textContent || '').trim(),
                                        company: (compEl?.textContent || '').trim(),
                                        salary_range: (salEl?.textContent || '').trim(),
                                        city: (cityEl?.textContent || '').trim(),
                                        href,
                                    };
                                });
                            }"""
                        )
                        if not cards:
                            break

                        if processed_indices >= len(cards):
                            scroll_rounds += 1
                            page.mouse.wheel(0, 1200)
                            page.wait_for_timeout(1400)
                            continue

                        for card in cards[processed_indices:]:
                            processed_indices += 1
                            if accepted >= batch_size or cancel_event.is_set():
                                break
                            ext_id = (card.get("external_job_id") or "").strip()
                            title = (card.get("title") or "").strip()
                            company = (card.get("company") or "").strip()
                            card_city = (card.get("city") or "").strip()
                            if not title or not company:
                                continue
                            if ext_id and ext_id in seen_card_ids:
                                continue
                            if blacklist_keywords and any(
                                b.lower() in f"{company}\n{title}".lower() for b in blacklist_keywords
                            ):
                                continue
                            if target_cities and not city_matches_targets(card_city, target_cities):
                                continue

                            # Click card to load right-pane JD & HR active status
                            clicked = page.evaluate(
                                """(idx) => {
                                    const cardSelectors = ['.rec-job-list .job-card-box', '.job-card-box', '.job-card-wrapper', 'li.job-card-wrapper'];
                                    let list = [];
                                    for (const s of cardSelectors) {
                                        const found = Array.from(document.querySelectorAll(s));
                                        if (found.length > 0) { list = found; break; }
                                    }
                                    const el = list[idx];
                                    if (!el) return false;
                                    el.scrollIntoView({ block: 'center' });
                                    el.click();
                                    return true;
                                }""",
                                card["idx"],
                            )
                            if not clicked:
                                continue
                            page.wait_for_timeout(random.randint(900, 1500))

                            risk_mid = _inspect_boss_page_risk(page)
                            if risk_mid:
                                raise BossWorkerPauseError(state=risk_mid[0], target="boss", reason=risk_mid[1])

                            meta = page.evaluate(
                                """() => {
                                    const q = (sels) => {
                                        for (const s of sels) {
                                            const el = document.querySelector(s);
                                            if (el) return el;
                                        }
                                        return null;
                                    };
                                    const jdEl = q(['.job-detail-body .desc', '.job-detail-box .desc', '.job-sec-text', 'p.desc']);
                                    const hrActiveEl = q(['.boss-active-time', '.boss-online-tag', '.job-boss-info .active-time']);
                                    const hrNameEl = q(['.job-boss-info .name', '.job-detail-box .boss-name', '.boss-info-section .name']);
                                    const compFullEl = q([".company-info-box a[href*='/gongsi/']", ".sider-company a[href*='/gongsi/']", ".job-detail-company .company-name", ".sider-company .company-name"]);
                                    const detailWrap = q(['.job-detail-container', '.job-detail-box', '.job-detail-body']);
                                    return {
                                        jd_text: (jdEl?.innerText || jdEl?.textContent || '').trim(),
                                        hr_active_text: (hrActiveEl?.textContent || '').trim(),
                                        hr_name: (hrNameEl?.textContent || '').trim(),
                                        company_link_text: (compFullEl?.textContent || '').trim(),
                                        detail_text: (detailWrap?.innerText || '').slice(0, 2500),
                                    };
                                }"""
                            )
                            jd_text = (meta.get("jd_text") or "").strip() or f"{company} · {title}"
                            hr_active = (meta.get("hr_active_text") or "").strip()
                            hr_name = (meta.get("hr_name") or "").replace(hr_active, "").strip()
                            company_full = _extract_company_full_name_from_detail(
                                meta.get("detail_text") or "",
                                meta.get("company_link_text") or "",
                            )
                            job_url = urljoin(page.url, card.get("href") or "") or page.url
                            final_ext_id = ext_id or f"boss-{uuid.uuid4().hex[:12]}"
                            seen_card_ids.add(final_ext_id)

                            did_accept = accept_job_cb(
                                {
                                    "external_job_id": final_ext_id,
                                    "company": company,
                                    "company_full_name": company_full,
                                    "title": title,
                                    "salary_range": card.get("salary_range") or "",
                                    "city": card_city or (city if city != "全国" else ""),
                                    "hr_name": hr_name,
                                    "hr_active_text": hr_active,
                                    "jd_text": jd_text,
                                    "url": job_url,
                                }
                            )
                            if did_accept:
                                accepted += 1

                        if accepted < batch_size:
                            scroll_rounds += 1
                            page.mouse.wheel(0, 1200)
                            page.wait_for_timeout(1300)
        finally:
            ctx.close()


def enrich_companies_with_browser_sync(
    items: list[dict],
    *,
    provider: str,
    headless: bool,
    profile_dir: Path,
    cancel_event: threading.Event,
    delay_fn: Callable[[float, float], None],
    on_result: Callable[[dict, CompanyLookupResult], None],
) -> None:
    """使用独立工商 Profile 串行查询未命中缓存的企业，遇到登录墙/验证码立即熔断退出循环。"""
    with sync_playwright() as p:
        ctx = _launch_persistent(p, profile_dir, headless=headless)
        try:
            page = ctx.pages[0] if ctx.pages else ctx.new_page()
            for idx, item in enumerate(items):
                if cancel_event.is_set():
                    break
                query_target = (item.get("company_full_name") or item.get("company") or "").strip()
                result = lookup_company_on_page(
                    page,
                    query_target,
                    city=item.get("city") or "",
                    provider=provider,
                )
                on_result(item, result)
                # 一旦被企查查/爱企查要求登录或出现滑块，立刻停止后续查询防止账号受限
                if result.status in ("needs_login", "captcha_blocked"):
                    break
                if idx + 1 < len(items) and not cancel_event.is_set():
                    delay_fn(3.0, 5.5)
        finally:
            ctx.close()


def _deliver_single_greeting_on_page(
    page,
    *,
    url: str,
    greeting_text: str,
    resume_image_path: Path | None,
    send_resume_image: bool,
) -> dict:
    """在单岗位详情页执行自动打招呼流程：点击沟通 -> 处理确认弹窗 -> 发送定制招呼语 -> 可选发送图片简历。"""
    page.goto(url, wait_until="domcontentloaded", timeout=30000)
    page.wait_for_timeout(1600)

    risk = _inspect_boss_page_risk(page)
    if risk:
        raise BossWorkerPauseError(state=risk[0], target="boss", reason=risk[1])

    greet_btn = None
    for sel in (
        ".op-btn-chat",
        "a.op-btn-chat",
        "button.op-btn-chat",
        "a.btn-startchat",
        "button.btn-startchat",
        ".job-detail-op a",
        "a:has-text('立即沟通')",
        "button:has-text('立即沟通')",
        "a:has-text('继续沟通')",
        "button:has-text('继续沟通')",
    ):
        loc = page.locator(sel).first
        if loc.count() > 0 and loc.is_visible():
            greet_btn = loc
            break

    if greet_btn is None:
        return {"ok": False, "error": "未找到可见的「立即沟通」或「继续沟通」按钮"}

    greet_btn.click()
    page.wait_for_timeout(1200)

    # Handle Boss "继续沟通 / 已沟通确认" modal dialog if shown
    for dialog_sel in (
        ".greet-boss-dialog a:has-text('继续沟通')",
        ".greet-boss-dialog button:has-text('继续沟通')",
        ".dialog-container a:has-text('继续沟通')",
        "a:has-text('继续沟通')",
        "button:has-text('继续沟通')",
    ):
        dloc = page.locator(dialog_sel).first
        if dloc.count() > 0 and dloc.is_visible():
            dloc.click()
            page.wait_for_timeout(1200)
            break

    risk_after = _inspect_boss_page_risk(page)
    if risk_after:
        raise BossWorkerPauseError(state=risk_after[0], target="boss", reason=risk_after[1])

    chat_box = None
    chat_selectors = (
        "div.chat-input[contenteditable='true']",
        "#chat-input[contenteditable='true']",
        ".chat-editor textarea",
        "textarea.input-area",
        "div[contenteditable='true'].input-area",
    )
    deadline = time.monotonic() + 6.0
    while time.monotonic() < deadline:
        for sel in chat_selectors:
            loc = page.locator(sel).first
            if loc.count() > 0 and loc.is_visible():
                chat_box = loc
                break
        if chat_box is not None:
            break
        page.wait_for_timeout(300)

    if chat_box is None:
        risk_chat = _inspect_boss_page_risk(page)
        if risk_chat:
            raise BossWorkerPauseError(state=risk_chat[0], target="boss", reason=risk_chat[1])
        return {"ok": False, "error": "点击沟通后未能打开聊天输入框，请检查 Boss 页面或确认是否达到每日沟通上限"}

    if greeting_text.strip():
        chat_box.click()
        tag_name = chat_box.evaluate("el => el.tagName")
        if tag_name in ("TEXTAREA", "INPUT"):
            chat_box.fill(greeting_text.strip())
        else:
            chat_box.evaluate(
                """(el, text) => {
                    el.focus();
                    el.textContent = text;
                    el.dispatchEvent(new Event('input', { bubbles: true }));
                }""",
                greeting_text.strip(),
            )
        page.wait_for_timeout(300)

        sent_clicked = False
        for send_sel in (
            "button.btn-send",
            ".chat-op .btn-send",
            "button[type='submit'].send-btn",
            "button:has-text('发送')",
            ".btn-send",
        ):
            sloc = page.locator(send_sel).first
            if sloc.count() > 0 and sloc.is_visible() and sloc.is_enabled():
                sloc.click()
                sent_clicked = True
                break
        if not sent_clicked:
            chat_box.press("Enter")
        page.wait_for_timeout(900)

        risk_post_send = _inspect_boss_page_risk(page)
        if risk_post_send:
            raise BossWorkerPauseError(state=risk_post_send[0], target="boss", reason=risk_post_send[1])

    image_status = "not_sent"
    if send_resume_image and resume_image_path is not None and resume_image_path.is_file():
        img_attached = False
        for img_sel in (
            "input[type='file'][accept*='image']",
            ".chat-tools input[type='file']",
            ".toolbar-box input[type='file']",
        ):
            iloc = page.locator(img_sel).first
            if iloc.count() > 0 and iloc.is_enabled():
                iloc.set_input_files(str(resume_image_path))
                page.wait_for_timeout(900)
                img_attached = True
                break
        image_status = "sent" if img_attached else "pending_hr_reply"

    return {"ok": True, "image_status": image_status, "detail": "已发送定制招呼语"}


def deliver_batch_with_browser_sync(
    deliverables: list[dict],
    params: dict,
    on_item_done: Callable[[dict, dict], None],
) -> None:
    """批量投递执行器：Dry-Run 模式下仅做快速本地演练回调，真实模式逐条打开页面并按配置区间随机延迟。"""
    profile_dir: Path = params["profile_dir"]
    headless: bool = bool(params.get("headless", True))
    dry_run: bool = bool(params.get("dry_run", True))
    send_resume_image: bool = bool(params.get("send_resume_image", True))
    resume_image_path: Path | None = params.get("resume_image_path")
    delay_min_sec: float = float(params.get("delay_min_sec", 18))
    delay_max_sec: float = float(params.get("delay_max_sec", 42))
    cancel_event: threading.Event = params["cancel_event"]
    delay_fn: Callable[[float, float], None] = params["delay_fn"]

    if dry_run:
        for idx, item in enumerate(deliverables):
            if cancel_event.is_set():
                break
            on_item_done(
                item,
                {"ok": True, "dry_run": True, "image_status": "not_sent", "detail": "Dry-Run 演练完成"},
            )
            if idx + 1 < len(deliverables):
                delay_fn(0.05, 0.1)
        return

    with sync_playwright() as p:
        ctx = _launch_persistent(p, profile_dir, headless=headless)
        try:
            page = ctx.pages[0] if ctx.pages else ctx.new_page()
            for idx, item in enumerate(deliverables):
                if cancel_event.is_set():
                    break
                res = _deliver_single_greeting_on_page(
                    page,
                    url=item["url"],
                    greeting_text=item["greeting_text"],
                    resume_image_path=resume_image_path,
                    send_resume_image=send_resume_image,
                )
                res["dry_run"] = False
                on_item_done(item, res)
                if idx + 1 < len(deliverables) and not cancel_event.is_set():
                    delay_fn(delay_min_sec, delay_max_sec)
        finally:
            ctx.close()


class BossWorkerManager:
    """后台 Boss 抓取、工商核查、批量投递与远程登录会话的线程安全协调器。

    核心状态机（`self._state`）：
    - `idle`（待命）-> `fetching`（抓取中）-> `enriching`（工商补查中）-> `completed` / `stopped`
    - 任意时刻若命中风控或未登录，则切入 `needs_login` / `risk_paused` 并挂起任务等待人工介入；
    - 批量投递状态流：`idle` -> `delivering` -> `completed` / `stopped` / `risk_paused` / `error`。
    """

    def __init__(
        self,
        *,
        settings: Settings,
        session_local: sessionmaker[Session],
        secret_box: SecretBox,
    ) -> None:
        self.settings = settings
        self.session_local = session_local
        self.secret_box = secret_box

        self._lock = threading.Lock()
        self._cancel_event = threading.Event()
        self._login_stop_event = threading.Event()
        self._worker_thread: threading.Thread | None = None
        self._login_thread: threading.Thread | None = None

        self._state: str = "idle"
        self._phase_message: str = "后台助手待命"
        self._current: int = 0
        self._total: int = 0
        self._active_batch_id: str = ""
        self._needs_login_target: str = ""
        self._company_lookup_warning: str = ""
        self._error_detail: str = ""
        self._login_window_open: bool = False
        self._login_target: str = ""
        self._login_current_url: str = ""
        self._login_screenshot_bytes: bytes | None = None
        self._login_detected_authenticated: bool = False
        self._login_viewport_width: int = 1280
        self._login_viewport_height: int = 760
        # 登录线程指令队列：元素为 (BossLoginActionRequest, 完成信号 Event, 异常信息收集列表)
        self._login_action_queue: queue.Queue = queue.Queue()
        self._events: list[WorkerEventOut] = []

        # 可注入测试钩子（生产环境为 None，默认调用真实 Playwright 同步执行器）
        self.boss_scraper: Callable[[dict, Callable[[dict], bool]], None] | None = None
        self.company_lookup_runner: Callable[
            [list[dict], str, bool, Path, threading.Event, Callable[[dict, CompanyLookupResult], None]], None
        ] | None = None
        self.boss_greeter: Callable[[list[dict], dict, Callable[[dict, dict], None]], None] | None = None
        self.cookie_injector: Callable[[Path, list[dict]], None] | None = None
        self.delay_fn: Callable[[float, float], None] | None = None

    @property
    def boss_profile_dir(self) -> Path:
        """Boss直聘专属持久化 Chromium Profile 目录。"""
        return self.settings.browser_profiles_dir / "boss"

    @property
    def company_profile_dir(self) -> Path:
        """企查查/爱企查专属持久化 Chromium Profile 目录（与 Boss 隔离）。"""
        return self.settings.browser_profiles_dir / "company_lookup"

    def _is_profile_ready(self, profile_dir: Path) -> bool:
        meta = _read_session_meta(profile_dir)
        return bool(meta and meta.get("authenticated"))

    def _push_event(self, level: Literal["info", "warn", "error", "ok"], message: str) -> None:
        """向环形事件缓冲区追加实时日志（最多保留最近 30 条）。"""
        with self._lock:
            self._events.append(WorkerEventOut(ts=_now_hhmmss(), level=level, message=message))
            if len(self._events) > 30:
                self._events = self._events[-30:]

    def _sleep_interruptible(self, lo: float, hi: float) -> None:
        """可中断随机休眠：按 0.4s 分片检查 `_cancel_event`，点击停止后能秒级响应退出。"""
        if self.delay_fn is not None:
            self.delay_fn(lo, hi)
            return
        total = random.uniform(max(0.05, lo), max(lo, hi))
        deadline = time.monotonic() + total
        while time.monotonic() < deadline:
            if self._cancel_event.is_set():
                return
            time.sleep(min(0.4, max(0.05, deadline - time.monotonic())))

    def _is_busy_locked(self) -> bool:
        """判断后台 Worker 线程是否处于活跃执行态（需在持有 `self._lock` 时调用）。"""
        return (
            self._worker_thread is not None
            and self._worker_thread.is_alive()
            and self._state in ("fetching", "enriching", "delivering")
        )

    def get_status(self) -> BossWorkerStatusOut:
        """线程安全地读取当前 Worker 完整状态快照。"""
        with self._lock:
            return BossWorkerStatusOut(
                state=self._state,  # type: ignore[arg-type]
                phase_message=self._phase_message,
                current=self._current,
                total=self._total,
                active_batch_id=self._active_batch_id,
                needs_login_target=self._needs_login_target,  # type: ignore[arg-type]
                company_lookup_warning=self._company_lookup_warning,
                error_detail=self._error_detail,
                login_window_open=self._login_window_open,
                login_target=self._login_target,  # type: ignore[arg-type]
                login_current_url=self._login_current_url,
                login_has_screenshot=bool(self._login_screenshot_bytes),
                login_viewport_width=self._login_viewport_width,
                login_viewport_height=self._login_viewport_height,
                login_detected_authenticated=self._login_detected_authenticated,
                boss_profile_ready=self._is_profile_ready(self.boss_profile_dir),
                company_profile_ready=self._is_profile_ready(self.company_profile_dir),
                events=list(self._events),
            )

    def get_login_screenshot(self) -> bytes | None:
        """获取登录交互窗口最新一帧 JPEG 截图字节。"""
        with self._lock:
            return self._login_screenshot_bytes

    def _check_authenticated_on_page(
        self,
        *,
        ctx,
        page,
        target: str,
        url: str,
        title: str,
        body_text: str,
    ) -> bool:
        """自动探测远程登录窗是否已成功登录（Boss 检查 `wt2` Cookie，爱企查/企查查检查登录态与 BDUSS）。"""
        if target == "boss":
            risk = detect_boss_risk(url=url, title=title, body_text=body_text)
            if risk is not None:
                return False
            try:
                cookies = ctx.cookies(["https://www.zhipin.com"])
                if any(c.get("name") == "wt2" and c.get("value") for c in cookies):
                    return True
            except Exception:  # noqa: BLE001
                pass
            return False

        risk = detect_lookup_risk(url, title, body_text, target)
        if risk is not None:
            return False
        head = body_text[:800]
        if any(tok in head for tok in ("个人中心", "我的关注", "退出登录", "企业套餐", "VIP会员")):
            return True
        if target == "aiqicha":
            try:
                cookies = ctx.cookies(["https://aiqicha.baidu.com"])
                if any(c.get("name") == "BDUSS" and c.get("value") for c in cookies):
                    return True
            except Exception:  # noqa: BLE001
                pass
        return False

    def dispatch_login_action(self, payload: BossLoginActionRequest) -> BossWorkerStatusOut:
        """向远程登录浏览器线程投递一次交互动作并等待执行完成（最长阻塞 3.5 秒）。"""
        with self._lock:
            if not self._login_window_open:
                raise HTTPException(status_code=400, detail="当前未打开登录/验证交互窗口，请先点击打开登录窗口")

        if payload.action == "goto" and not _is_allowed_login_url(payload.url):
            raise HTTPException(status_code=400, detail="禁止跳转到非 Boss直聘 / 企查查 / 爱企查 域名")

        done = threading.Event()
        err_holder: list[str] = []
        self._login_action_queue.put((payload, done, err_holder))
        done.wait(timeout=3.5)
        if err_holder:
            raise HTTPException(status_code=400, detail=f"浏览器交互失败：{err_holder[0]}")
        return self.get_status()

    def open_login_window(self, target: Literal["boss", "qichacha", "aiqicha"]) -> BossWorkerStatusOut:
        """开启指定站点的有头浏览器登录/滑块会话线程，并持续截图供前端远程操作。"""
        prev_thread = self._login_thread
        if prev_thread is not None and prev_thread.is_alive() and not self._login_window_open:
            prev_thread.join(timeout=2.0)

        with self._lock:
            if self._is_busy_locked():
                raise HTTPException(status_code=409, detail="后台正在执行抓取或投递任务，请先停止后再打开登录窗口")
            if self._login_window_open:
                raise HTTPException(status_code=409, detail="已有登录浏览窗口处于打开状态，请先完成或关闭当前窗口")
            prev_state = self._state
            self._login_window_open = True
            self._login_target = target
            self._login_current_url = ""
            self._login_screenshot_bytes = None
            self._login_detected_authenticated = False
            self._login_stop_event.clear()
            while not self._login_action_queue.empty():
                try:
                    self._login_action_queue.get_nowait()
                except queue.Empty:
                    break

        boss_start = (
            "https://www.zhipin.com/web/geek/jobs"
            if target == "boss" and prev_state == "risk_paused"
            else "https://www.zhipin.com/web/user/?ka=header-login"
        )
        url_map = {
            "boss": boss_start,
            "qichacha": "https://www.qcc.com/web/login",
            "aiqicha": "https://aiqicha.baidu.com/",
        }
        profile_dir = self.boss_profile_dir if target == "boss" else self.company_profile_dir
        target_label = {"boss": "Boss直聘", "qichacha": "企查查", "aiqicha": "爱企查"}[target]
        self._push_event("info", f"已开启 {target_label} 交互会话，可直接在下方实时画面扫码登录或拖动滑块")

        def _exec_page_action(pg, req: BossLoginActionRequest) -> None:
            vw, vh = self._login_viewport_width, self._login_viewport_height
            if req.action == "click" and req.x is not None and req.y is not None:
                cx = max(0, min(vw - 1, int(req.x)))
                cy = max(0, min(vh - 1, int(req.y)))
                pg.mouse.click(cx, cy)
                pg.wait_for_timeout(450)
            elif (
                req.action == "drag"
                and req.x is not None
                and req.y is not None
                and req.end_x is not None
                and req.end_y is not None
            ):
                sx = max(0, min(vw - 1, int(req.x)))
                sy = max(0, min(vh - 1, int(req.y)))
                ex = max(0, min(vw - 1, int(req.end_x)))
                ey = max(0, min(vh - 1, int(req.end_y)))
                pg.mouse.move(sx, sy)
                pg.mouse.down()
                pg.mouse.move(ex, ey, steps=18)
                pg.mouse.up()
                pg.wait_for_timeout(550)
            elif req.action == "type" and req.text:
                pg.keyboard.type(req.text, delay=25)
                pg.wait_for_timeout(300)
            elif req.action == "press" and req.key:
                pg.keyboard.press(req.key)
                pg.wait_for_timeout(300)
            elif req.action == "goto" and req.url:
                pg.goto(req.url, wait_until="domcontentloaded", timeout=25000)
                pg.wait_for_timeout(700)
            elif req.action == "reload":
                pg.reload(wait_until="domcontentloaded", timeout=25000)
                pg.wait_for_timeout(700)

        def _capture_snapshot(ctx, pg) -> None:
            url = pg.url or ""
            try:
                title = pg.title()
            except Exception:  # noqa: BLE001
                title = ""
            try:
                body_text = pg.inner_text("body")[:2500]
            except Exception:  # noqa: BLE001
                body_text = ""
            try:
                shot = pg.screenshot(type="jpeg", quality=80, timeout=5000)
            except Exception:  # noqa: BLE001
                shot = None

            authed = self._check_authenticated_on_page(
                ctx=ctx,
                page=pg,
                target=target,
                url=url,
                title=title,
                body_text=body_text,
            )
            if authed:
                _write_session_meta(profile_dir, authenticated=True, target=target, last_url=url)

            with self._lock:
                self._login_current_url = url
                if shot:
                    self._login_screenshot_bytes = shot
                if authed and not self._login_detected_authenticated:
                    self._login_detected_authenticated = True

        def _login_runner() -> None:
            announced_auth = False
            try:
                with sync_playwright() as p:
                    ctx = _launch_persistent(
                        p,
                        profile_dir,
                        headless=False,
                        viewport={"width": self._login_viewport_width, "height": self._login_viewport_height},
                    )
                    try:
                        page = ctx.pages[0] if ctx.pages else ctx.new_page()
                        try:
                            page.goto(url_map[target], wait_until="domcontentloaded", timeout=30000)
                        except Exception:  # noqa: BLE001
                            pass
                        page.wait_for_timeout(800)
                        last_capture = 0.0

                        while not self._login_stop_event.is_set():
                            live_pages = [pg for pg in ctx.pages if not pg.is_closed()]
                            if not live_pages:
                                break
                            active_page = live_pages[-1]

                            did_action = False
                            while True:
                                try:
                                    req, done, err_holder = self._login_action_queue.get_nowait()
                                except queue.Empty:
                                    break
                                try:
                                    _exec_page_action(active_page, req)
                                    did_action = True
                                except Exception as act_exc:  # noqa: BLE001
                                    err_holder.append(str(act_exc))
                                finally:
                                    done.set()

                            now = time.monotonic()
                            if did_action or (now - last_capture) >= 0.7:
                                _capture_snapshot(ctx, active_page)
                                last_capture = now
                                if self._login_detected_authenticated and not announced_auth:
                                    announced_auth = True
                                    self._push_event("ok", f"已检测到 {target_label} 登录会话生效，可关闭登录窗开始抓取")

                            time.sleep(0.15)
                    finally:
                        try:
                            ctx.close()
                        except Exception:  # noqa: BLE001
                            pass
            except Exception as exc:  # noqa: BLE001
                self._push_event("error", f"{target_label} 登录窗口异常：{exc}")
                with self._lock:
                    self._error_detail = str(exc)
            finally:
                with self._lock:
                    self._login_window_open = False
                    self._login_target = ""
                    self._login_screenshot_bytes = None
                    if self._state in ("needs_login", "risk_paused") and self._needs_login_target == target:
                        self._state = "idle"
                        self._needs_login_target = ""
                        self._phase_message = f"{target_label} 登录/验证窗已关闭，可继续拉取或补查"
                self._push_event("ok", f"{target_label} 登录窗口已关闭，会话已保存到本地 profile")

        self._login_thread = threading.Thread(target=_login_runner, daemon=True, name=f"login-{target}")
        self._login_thread.start()
        return self.get_status()

    def close_login_window(self, *, mark_authenticated: bool = True) -> BossWorkerStatusOut:
        """优雅关闭交互登录线程，按需保存已登录标记并将挂起状态复位为 `idle`。"""
        with self._lock:
            target = self._login_target
            last_url = self._login_current_url
        if mark_authenticated and target:
            profile_dir = self.boss_profile_dir if target == "boss" else self.company_profile_dir
            _write_session_meta(profile_dir, authenticated=True, target=target, last_url=last_url)
        self._login_stop_event.set()
        t = self._login_thread
        if t is not None and t.is_alive():
            t.join(timeout=4.0)
        with self._lock:
            self._login_window_open = False
            self._login_target = ""
            self._login_screenshot_bytes = None
            if target and self._state in ("needs_login", "risk_paused") and self._needs_login_target == target:
                self._state = "idle"
                self._needs_login_target = ""
                self._phase_message = "登录/验证会话已保存，可继续拉取"
        return self.get_status()

    def import_cookies(self, payload: BossImportCookiesRequest) -> BossImportCookiesOut:
        """解析并向持久化 Profile 注入外部导入的 Cookie，更新会话就绪状态。"""
        with self._lock:
            if self._is_busy_locked():
                raise HTTPException(status_code=409, detail="后台正在执行抓取或投递任务，请先停止后再导入 Cookie")
            if self._login_window_open:
                raise HTTPException(status_code=409, detail="请先关闭登录互动窗口后再导入 Cookie")

        normalized, has_auth_cookie = parse_cookies_for_target(
            payload.target,
            cookie_header=payload.cookie_header,
            cookies=payload.cookies,
        )
        if not normalized:
            raise HTTPException(
                status_code=400,
                detail="未解析到有效的 Cookie（请确认粘贴了完整的 Cookie 请求头或 JSON 数组，且包含目标站点域）",
            )

        profile_dir = self.boss_profile_dir if payload.target == "boss" else self.company_profile_dir
        injector = self.cookie_injector or inject_cookies_into_profile_sync
        try:
            injector(profile_dir, normalized)
        except Exception as exc:  # noqa: BLE001
            raise HTTPException(status_code=500, detail=f"注入浏览器会话失败：{exc}") from exc

        _write_session_meta(
            profile_dir,
            authenticated=True,
            target=payload.target,
            last_url="cookie_import",
        )
        target_label = {"boss": "Boss直聘", "qichacha": "企查查", "aiqicha": "爱企查"}[payload.target]
        with self._lock:
            if self._state in ("needs_login", "risk_paused") and (
                self._needs_login_target in ("", payload.target)
            ):
                self._state = "idle"
                self._needs_login_target = ""
                self._phase_message = f"已导入 {target_label} Cookie，可点击后台获取岗位"
            if payload.target in ("qichacha", "aiqicha"):
                self._company_lookup_warning = ""

        if payload.target == "boss" and not has_auth_cookie:
            msg = (
                f"已导入 {len(normalized)} 条 {target_label} Cookie，但未检测到核心登录凭据 wt2（可能误用了 document.cookie）；"
                "建议使用 Chrome 扩展「同步 Boss」按钮或从 F12 → Network 复制请求头 Cookie。"
            )
            self._push_event("warn", msg)
        elif not has_auth_cookie:
            msg = f"已同步 {len(normalized)} 条 {target_label} Cookie 到本地浏览器会话"
            self._push_event("ok", msg)
        else:
            msg = f"已成功导入 {len(normalized)} 条 {target_label} Cookie（含登录凭据），后台会话已就绪"
            self._push_event("ok", msg)

        return BossImportCookiesOut(
            ok=True,
            target=payload.target,
            imported_count=len(normalized),
            has_auth_cookie=has_auth_cookie,
            message=msg,
            worker_status=self.get_status(),
        )

    def stop(self) -> BossWorkerStatusOut:
        """触发取消信号 `_cancel_event`，通知后台抓取/补查/投递线程安全退出。"""
        self._cancel_event.set()
        with self._lock:
            if self._is_busy_locked():
                self._phase_message = "正在停止后台任务..."
        self._push_event("warn", "收到停止指令，将在当前条目结束后安全停止")
        return self.get_status()

    def shutdown(self) -> None:
        """应用关闭钩子：停止所有后台 Worker 与登录线程并等待回收。"""
        self._cancel_event.set()
        self._login_stop_event.set()
        for t in (self._worker_thread, self._login_thread):
            if t is not None and t.is_alive():
                t.join(timeout=3.0)

    def _enrich_candidates_internal(
        self,
        *,
        candidate_ids: list[int],
        provider: str,
        headless: bool,
        force_refresh: bool,
    ) -> None:
        """内部工商补查流水线：先过滤命中 30 天本地缓存的记录，再对剩余公司启动浏览器核查。"""
        db = self.session_local()
        try:
            candidates = (
                db.query(BossCandidate)
                .filter(BossCandidate.id.in_(candidate_ids))
                .order_by(BossCandidate.id.asc())
                .all()
            )
            pending_browser_items: list[dict] = []
            for cand in candidates:
                if self._cancel_event.is_set():
                    break
                search_names = [n for n in (cand.company_full_name, cand.company) if n and n.strip()]
                cached = get_cached_company_profile(db, search_names, force_refresh=force_refresh)
                if cached is not None:
                    cand.company_profile_id = cached.id
                    if cached.legal_name and not cand.company_full_name:
                        cand.company_full_name = cached.legal_name
                    db.commit()
                    with self._lock:
                        self._current += 1
                    self._push_event(
                        "info",
                        f"工商缓存命中：{cached.legal_name or cand.company}（参保：{cached.insured_count or '未公示'}）",
                    )
                else:
                    pending_browser_items.append(
                        {
                            "candidate_id": cand.id,
                            "company": cand.company,
                            "company_full_name": cand.company_full_name,
                            "city": cand.city,
                        }
                    )
        finally:
            db.close()

        if not pending_browser_items or self._cancel_event.is_set():
            return

        def _handle_lookup_result(item: dict, result: CompanyLookupResult) -> None:
            session = self.session_local()
            try:
                prof = upsert_company_profile(session, result)
                cand = session.get(BossCandidate, item["candidate_id"])
                if cand is not None:
                    cand.company_profile_id = prof.id
                    if prof.legal_name and prof.status == "ok":
                        cand.company_full_name = prof.legal_name
                    session.commit()
                with self._lock:
                    self._current += 1
                    if result.status in ("needs_login", "captcha_blocked"):
                        self._company_lookup_warning = result.raw_note
                if result.status == "ok":
                    _write_session_meta(
                        self.company_profile_dir,
                        authenticated=True,
                        target=provider,
                        last_url=result.company_url,
                    )
                    self._push_event(
                        "ok",
                        f"工商已核查：{prof.legal_name or item['company']} · 参保 {prof.insured_count or '未公示'} · 实缴 {prof.paid_in_capital or '未公示'}",
                    )
                elif result.status in ("needs_login", "captcha_blocked"):
                    if result.status == "needs_login":
                        _write_session_meta(self.company_profile_dir, authenticated=False, target=provider)
                    self._push_event("warn", result.raw_note)
                else:
                    self._push_event("warn", f"{item['company']} 工商查询未果：{result.raw_note or result.status}")
            finally:
                session.close()

        runner = self.company_lookup_runner
        if runner is not None:
            runner(
                pending_browser_items,
                provider,
                headless,
                self.company_profile_dir,
                self._cancel_event,
                _handle_lookup_result,
            )
        else:
            enrich_companies_with_browser_sync(
                pending_browser_items,
                provider=provider,
                headless=headless,
                profile_dir=self.company_profile_dir,
                cancel_event=self._cancel_event,
                delay_fn=self._sleep_interruptible,
                on_result=_handle_lookup_result,
            )

    def start_fetch_batch(self, payload: BossFetchCandidatesRequest) -> BossWorkerStatusOut:
        """启动后台抓取批次：搜集去重集合 -> 线程内抓取岗位并评估入池 -> 可选联动工商核查。"""
        with self._lock:
            if self._is_busy_locked():
                raise HTTPException(status_code=409, detail="后台任务正在运行中，请等待完成或先点击停止")
            if self._login_window_open:
                raise HTTPException(status_code=409, detail="请先关闭扫码登录窗口，再启动后台获取")
            batch_id = f"batch-{datetime.now().strftime('%Y%m%d-%H%M%S')}-{uuid.uuid4().hex[:6]}"
            self._cancel_event.clear()
            self._state = "fetching"
            self._current = 0
            self._active_batch_id = batch_id
            self._needs_login_target = ""
            self._company_lookup_warning = ""
            self._error_detail = ""
            self._events = []

        db = self.session_local()
        try:
            cfg = get_or_create_boss_config(db)
            batch_size = int(payload.batch_size or getattr(cfg, "batch_size", 10) or 10)
            target_cities = (
                list(payload.target_cities)
                if payload.target_cities is not None
                else _parse_str_list(getattr(cfg, "target_cities_json", "[]"), [])
            )
            include_keywords = (
                list(payload.include_keywords)
                if payload.include_keywords is not None
                else _parse_str_list(getattr(cfg, "include_keywords_json", "[]"), [])
            )
            blacklist = _parse_str_list(cfg.blacklist_keywords_json, [])
            lookup_enabled = (
                payload.company_lookup_enabled
                if payload.company_lookup_enabled is not None
                else bool(getattr(cfg, "company_lookup_enabled", True))
            )
            lookup_provider = payload.company_lookup_provider or getattr(cfg, "company_lookup_provider", "qichacha") or "qichacha"
            headless = bool(getattr(cfg, "headless_worker", True))

            existing_ext_rows = (
                db.query(JobPosting.external_job_id)
                .join(Application, Application.job_posting_id == JobPosting.id)
                .filter(Application.stage != "to_filter", JobPosting.external_job_id.isnot(None))
                .all()
            )
            staged_ext_rows = (
                db.query(BossCandidate.external_job_id)
                .filter(BossCandidate.status.in_(["pending", "greeted", "blacklisted"]))
                .all()
            )
            known_ids = {
                row[0].strip()
                for row in (existing_ext_rows + staged_ext_rows)
                if row[0] and row[0].strip()
            }
        finally:
            db.close()

        with self._lock:
            self._total = batch_size
            self._phase_message = f"正在后台搜索 Boss 岗位（目标 {batch_size} 家）..."
        self._push_event(
            "info",
            f"开始拉取批次 {batch_id}：城市={target_cities or ['全国']}，关键词={include_keywords or ['默认推荐']}，目标 {batch_size} 家",
        )

        def _fetch_worker() -> None:
            collected_ids: list[int] = []
            try:
                def _accept_scraped_job(job_dict: dict) -> bool:
                    session = self.session_local()
                    try:
                        cfg_inner = get_or_create_boss_config(session)
                        block_reason = check_job_rules(
                            cfg_inner,
                            company=job_dict["company"],
                            title=job_dict["title"],
                            city=job_dict.get("city") or "",
                            hr_active_text=job_dict.get("hr_active_text") or "",
                            jd_text=job_dict.get("jd_text") or "",
                        )
                        if block_reason:
                            self._push_event("info", f"跳过 {job_dict['company']}·{job_dict['title']}：{block_reason}")
                            return False

                        decoded_sal = decode_boss_pua_text(job_dict.get("salary_range") or "")
                        ai_svc = build_ai_service(session, self.secret_box)
                        eval_req = BossEvaluateRequest(
                            external_job_id=job_dict["external_job_id"],
                            company=job_dict["company"],
                            title=job_dict["title"],
                            salary_range=decoded_sal,
                            city=job_dict.get("city") or "",
                            hr_name=job_dict.get("hr_name") or "",
                            hr_active_text=job_dict.get("hr_active_text") or "",
                            jd_text=job_dict.get("jd_text") or "",
                            url=job_dict.get("url") or "",
                            persist=True,
                        )
                        eval_out = asyncio.run(evaluate_boss_job(session, ai_svc, eval_req))
                        if not eval_out.passed:
                            self._push_event(
                                "info",
                                f"过滤 {job_dict['company']}·{job_dict['title']}：{eval_out.blocked_reason}",
                            )
                            return False

                        cand = BossCandidate(
                            batch_id=batch_id,
                            job_posting_id=eval_out.job_posting_id,
                            application_id=eval_out.application_id,
                            external_job_id=job_dict["external_job_id"],
                            company=job_dict["company"],
                            company_full_name=job_dict.get("company_full_name") or "",
                            title=job_dict["title"],
                            salary_range=decoded_sal,
                            city=job_dict.get("city") or "",
                            hr_name=job_dict.get("hr_name") or "",
                            hr_active_text=job_dict.get("hr_active_text") or "",
                            jd_text=job_dict.get("jd_text") or "",
                            url=job_dict.get("url") or "",
                            match_score=None if eval_out.ai_skipped else eval_out.match_score,
                            missing_keywords_json=json.dumps(eval_out.missing_keywords, ensure_ascii=False),
                            greeting_text=eval_out.greeting,
                            evaluation_reason=eval_out.reason,
                            status="pending",
                        )
                        session.add(cand)
                        session.commit()
                        session.refresh(cand)
                        collected_ids.append(cand.id)
                        with self._lock:
                            self._current = len(collected_ids)
                        self._push_event(
                            "ok",
                            f"已入池 ({len(collected_ids)}/{batch_size})：{cand.company} · {cand.title}",
                        )
                        return True
                    finally:
                        session.close()

                scrape_params = {
                    "profile_dir": self.boss_profile_dir,
                    "headless": headless,
                    "target_cities": target_cities,
                    "include_keywords": include_keywords,
                    "known_external_ids": known_ids,
                    "blacklist_keywords": blacklist,
                    "batch_size": batch_size,
                    "cancel_event": self._cancel_event,
                }
                if self.boss_scraper is not None:
                    self.boss_scraper(scrape_params, _accept_scraped_job)
                else:
                    scrape_boss_jobs_sync(scrape_params, _accept_scraped_job)

                if collected_ids:
                    _write_session_meta(self.boss_profile_dir, authenticated=True, target="boss")

                if self._cancel_event.is_set():
                    with self._lock:
                        self._state = "stopped"
                        self._phase_message = f"已手动停止（已保留 {len(collected_ids)} 家候选）"
                    return

                if lookup_enabled and collected_ids:
                    with self._lock:
                        self._state = "enriching"
                        self._current = 0
                        self._total = len(collected_ids)
                        self._phase_message = f"正在通过{'爱企查' if lookup_provider == 'aiqicha' else '企查查'}核查 {len(collected_ids)} 家公司工商信息..."
                    self._enrich_candidates_internal(
                        candidate_ids=collected_ids,
                        provider=lookup_provider,
                        headless=headless,
                        force_refresh=False,
                    )

                with self._lock:
                    if self._cancel_event.is_set():
                        self._state = "stopped"
                        self._phase_message = f"已停止（已获取 {len(collected_ids)} 家候选）"
                    else:
                        self._state = "completed"
                        self._phase_message = (
                            f"已完成：共获取 {len(collected_ids)} 家候选岗位，请在下方勾选后批量投递"
                            if collected_ids
                            else "未找到新的符合条件岗位，请调整城市或关键词后重试"
                        )
            except BossWorkerPauseError as pause_exc:
                if pause_exc.state == "needs_login" and pause_exc.target == "boss":
                    _write_session_meta(self.boss_profile_dir, authenticated=False, target="boss")
                with self._lock:
                    self._state = pause_exc.state
                    self._needs_login_target = pause_exc.target
                    self._phase_message = pause_exc.reason
                    self._error_detail = pause_exc.reason
                self._push_event("warn", pause_exc.reason)
            except Exception as exc:  # noqa: BLE001
                with self._lock:
                    self._state = "error"
                    self._phase_message = f"后台拉取异常：{exc}"
                    self._error_detail = str(exc)
                self._push_event("error", f"后台拉取异常：{exc}")

        self._worker_thread = threading.Thread(target=_fetch_worker, daemon=True, name="boss-fetch")
        self._worker_thread.start()
        return self.get_status()

    def start_enrich_candidates(self, payload: BossEnrichCandidatesRequest) -> BossWorkerStatusOut:
        """启动独立工商信息补查线程（支持按批次或指定候选 ID 补查，可强制刷新缓存）。"""
        with self._lock:
            if self._is_busy_locked():
                raise HTTPException(status_code=409, detail="后台任务正在运行中，请等待完成或先点击停止")
            if self._login_window_open:
                raise HTTPException(status_code=409, detail="请先关闭扫码登录窗口，再补查工商信息")

        db = self.session_local()
        try:
            cfg = get_or_create_boss_config(db)
            provider = payload.provider or getattr(cfg, "company_lookup_provider", "qichacha") or "qichacha"
            headless = bool(getattr(cfg, "headless_worker", True))
            query = db.query(BossCandidate)
            if payload.candidate_ids:
                query = query.filter(BossCandidate.id.in_(payload.candidate_ids))
            elif payload.batch_id == "latest" or not payload.batch_id:
                latest_row = db.query(BossCandidate.batch_id).order_by(BossCandidate.id.desc()).first()
                if not latest_row:
                    raise HTTPException(status_code=404, detail="当前没有待核查的候选岗位")
                query = query.filter(BossCandidate.batch_id == latest_row[0], BossCandidate.status == "pending")
            else:
                query = query.filter(BossCandidate.batch_id == payload.batch_id)
            target_cands = query.order_by(BossCandidate.id.asc()).all()
            target_ids = [c.id for c in target_cands]
            if not target_ids:
                raise HTTPException(status_code=404, detail="未找到可补查工商信息的候选岗位")
            active_batch = target_cands[0].batch_id
        finally:
            db.close()

        with self._lock:
            self._cancel_event.clear()
            self._state = "enriching"
            self._current = 0
            self._total = len(target_ids)
            self._active_batch_id = active_batch
            self._needs_login_target = ""
            self._company_lookup_warning = ""
            self._error_detail = ""
            self._phase_message = f"正在补查 {len(target_ids)} 家公司工商信息..."

        def _enrich_worker() -> None:
            try:
                self._enrich_candidates_internal(
                    candidate_ids=target_ids,
                    provider=provider,
                    headless=headless,
                    force_refresh=payload.force_refresh,
                )
                with self._lock:
                    if self._cancel_event.is_set():
                        self._state = "stopped"
                        self._phase_message = "工商补查已手动停止"
                    else:
                        self._state = "completed"
                        self._phase_message = f"工商核查完成（共 {len(target_ids)} 家）"
            except Exception as exc:  # noqa: BLE001
                with self._lock:
                    self._state = "error"
                    self._phase_message = f"工商核查失败：{exc}"
                    self._error_detail = str(exc)
                self._push_event("error", f"工商核查失败：{exc}")

        self._worker_thread = threading.Thread(target=_enrich_worker, daemon=True, name="boss-enrich")
        self._worker_thread.start()
        return self.get_status()

    def start_batch_deliver(self, payload: BossBatchDeliverRequest) -> BossWorkerStatusOut:
        """启动后台批量投递线程。

        安全防线：
        - 自动跳过已投递（greeted）与已拉黑（blacklisted）的候选；
        - 若非 Dry-Run 演练，按今日剩余安全配额截断待投递队列（remaining_quota），严防超额；
        - 每完成一条立即通过 `record_boss_delivery_action` 写审计日志并推进看板阶段。
        """
        with self._lock:
            if self._is_busy_locked():
                raise HTTPException(status_code=409, detail="后台任务正在运行中，请等待完成或先点击停止")
            if self._login_window_open:
                raise HTTPException(status_code=409, detail="请先关闭扫码登录窗口，再执行批量投递")

        db = self.session_local()
        try:
            cfg = get_or_create_boss_config(db)
            dry_run = cfg.dry_run if payload.dry_run is None else bool(payload.dry_run)
            send_resume_image = (
                bool(getattr(cfg, "send_resume_image", True))
                if payload.send_resume_image is None
                else bool(payload.send_resume_image)
            )
            headless = bool(getattr(cfg, "headless_worker", True))
            delay_min = float(cfg.delay_min_sec)
            delay_max = float(cfg.delay_max_sec)
            version = _resolve_resume_version(db, None, cfg)
            vid = version.id if version else None
            resume_image_path = (
                Path(version.exported_image_path)
                if version and version.exported_image_path and Path(version.exported_image_path).is_file()
                else None
            )

            candidates = (
                db.query(BossCandidate)
                .filter(BossCandidate.id.in_(payload.candidate_ids))
                .order_by(BossCandidate.id.asc())
                .all()
            )
            if not candidates:
                raise HTTPException(status_code=404, detail="选中的候选岗位不存在")

            deliverables: list[dict] = []
            for cand in candidates:
                if cand.id in payload.greetings and payload.greetings[cand.id].strip():
                    cand.greeting_text = payload.greetings[cand.id].strip()
                if cand.status in ("greeted", "blacklisted"):
                    continue
                # Ensure valid JobPosting + Application even if user skipped evaluate step or deleted
                job_id = cand.job_posting_id
                app_id = cand.application_id
                if job_id is None or app_id is None:
                    job = upsert_job_posting(
                        db,
                        JobPostingCreate(
                            source="boss",
                            external_job_id=cand.external_job_id or None,
                            company=cand.company,
                            title=cand.title,
                            salary_range=cand.salary_range,
                            city=cand.city,
                            hr_name=cand.hr_name,
                            hr_active_text=cand.hr_active_text,
                            jd_text=cand.jd_text or f"{cand.company} · {cand.title}",
                            url=cand.url,
                        ),
                    )
                    app_row = _ensure_application(db, job.id, vid)
                    cand.job_posting_id = job.id
                    cand.application_id = app_row.id
                    job_id = job.id
                    app_id = app_row.id
                deliverables.append(
                    {
                        "candidate_id": cand.id,
                        "job_posting_id": job_id,
                        "application_id": app_id,
                        "external_job_id": cand.external_job_id,
                        "company": cand.company,
                        "title": cand.title,
                        "url": cand.url,
                        "greeting_text": cand.greeting_text,
                        "score": cand.match_score,
                    }
                )
            db.commit()
            if not deliverables:
                raise HTTPException(status_code=400, detail="所选岗位均已投递或已拉黑，无需重复投递")

            if not dry_run:
                remaining_quota = max(0, cfg.daily_limit - count_today_real_greetings(db))
                if remaining_quota <= 0:
                    raise HTTPException(
                        status_code=400,
                        detail=f"已达今日安全投递上限（{count_today_real_greetings(db)}/{cfg.daily_limit}），已拦截真实投递",
                    )
                deliverables = deliverables[:remaining_quota]
            active_batch = candidates[0].batch_id
        finally:
            db.close()

        with self._lock:
            self._cancel_event.clear()
            self._state = "delivering"
            self._current = 0
            self._total = len(deliverables)
            self._active_batch_id = active_batch
            self._needs_login_target = ""
            self._error_detail = ""
            mode_label = "Dry-Run 演练" if dry_run else "真实批量打招呼"
            self._phase_message = f"正在执行{mode_label}（共 {len(deliverables)} 家）..."
        self._push_event("info", f"开始{mode_label}：共选中 {len(deliverables)} 个岗位")

        def _deliver_worker() -> None:
            completed = 0
            try:
                def _on_item_done(item: dict, result: dict) -> None:
                    nonlocal completed
                    session = self.session_local()
                    try:
                        cand = session.get(BossCandidate, item["candidate_id"])
                        if not result.get("ok"):
                            err = str(result.get("error") or "投递失败")
                            if cand is not None:
                                cand.status = "failed"
                                cand.error_message = err
                                session.commit()
                            record_boss_delivery_action(
                                session,
                                BossRecordActionRequest(
                                    job_posting_id=item["job_posting_id"],
                                    application_id=item["application_id"],
                                    external_job_id=item["external_job_id"],
                                    company=item["company"],
                                    title=item["title"],
                                    resume_version_id=vid,
                                    action="error",
                                    score=item["score"],
                                    reason=err,
                                    dry_run=dry_run,
                                ),
                            )
                            self._push_event("error", f"{item['company']}·{item['title']} 失败：{err}")
                        else:
                            action_out = record_boss_delivery_action(
                                session,
                                BossRecordActionRequest(
                                    job_posting_id=item["job_posting_id"],
                                    application_id=item["application_id"],
                                    external_job_id=item["external_job_id"],
                                    company=item["company"],
                                    title=item["title"],
                                    resume_version_id=vid,
                                    action="greeted",
                                    score=item["score"],
                                    greeting_sent=item["greeting_text"],
                                    image_status=result.get("image_status") or "not_sent",
                                    reason=str(result.get("detail") or "批量打招呼成功"),
                                    dry_run=dry_run,
                                ),
                            )
                            if cand is not None:
                                cand.status = "dry_run" if dry_run else (
                                    "greeted" if action_out.action == "greeted" else "skipped"
                                )
                                cand.error_message = ""
                                session.commit()
                            self._push_event(
                                "ok",
                                f"{'[演练] ' if dry_run else ''}已完成：{item['company']}·{item['title']}",
                            )
                        completed += 1
                        with self._lock:
                            self._current = completed
                    finally:
                        session.close()

                deliver_params = {
                    "profile_dir": self.boss_profile_dir,
                    "headless": headless,
                    "dry_run": dry_run,
                    "send_resume_image": send_resume_image,
                    "resume_image_path": resume_image_path,
                    "delay_min_sec": delay_min,
                    "delay_max_sec": delay_max,
                    "cancel_event": self._cancel_event,
                    "delay_fn": self._sleep_interruptible,
                }
                if self.boss_greeter is not None:
                    self.boss_greeter(deliverables, deliver_params, _on_item_done)
                else:
                    deliver_batch_with_browser_sync(deliverables, deliver_params, _on_item_done)

                with self._lock:
                    if self._cancel_event.is_set():
                        self._state = "stopped"
                        self._phase_message = f"批量投递已停止（已处理 {completed}/{len(deliverables)}）"
                    else:
                        self._state = "completed"
                        self._phase_message = (
                            f"批量{'Dry-Run 演练' if dry_run else '投递'}完成：共处理 {completed}/{len(deliverables)} 个岗位"
                        )
            except BossWorkerPauseError as pause_exc:
                session = self.session_local()
                try:
                    next_idx = min(completed, len(deliverables) - 1)
                    if next_idx >= 0:
                        item = deliverables[next_idx]
                        record_boss_delivery_action(
                            session,
                            BossRecordActionRequest(
                                job_posting_id=item["job_posting_id"],
                                application_id=item["application_id"],
                                external_job_id=item["external_job_id"],
                                company=item["company"],
                                title=item["title"],
                                action="risk_paused",
                                reason=pause_exc.reason,
                                dry_run=dry_run,
                            ),
                        )
                finally:
                    session.close()
                with self._lock:
                    self._state = pause_exc.state
                    self._needs_login_target = pause_exc.target
                    self._phase_message = pause_exc.reason
                    self._error_detail = pause_exc.reason
                self._push_event("warn", pause_exc.reason)
            except Exception as exc:  # noqa: BLE001
                with self._lock:
                    self._state = "error"
                    self._phase_message = f"批量投递异常：{exc}"
                    self._error_detail = str(exc)
                self._push_event("error", f"批量投递异常：{exc}")

        self._worker_thread = threading.Thread(target=_deliver_worker, daemon=True, name="boss-deliver")
        self._worker_thread.start()
        return self.get_status()
