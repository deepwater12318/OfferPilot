"""企业工商信息核查与缓存模块（支持企查查 / 爱企查）。

核心能力与防风控设计：
1. 30 天本地数据库缓存（`CACHE_TTL_DAYS = 30`）：同一家公司只查一次，大幅降低高频访问触发验证码的概率；
2. 验证码与登录态风控熔断（`detect_lookup_risk`）：识别滑块、人机校验、登录墙并立即中断，避免继续刷接口被封；
3. 文本结构化解析（`parse_company_detail_text`）：从详情页纯文本提取参保人数、实缴/注册资本、成立年限与经营状态；
4. 缓存防覆盖保护（`upsert_company_profile`）：若后续复查触发风控或报错，保留已有 `status == "ok"` 的有效工商快照。
"""

from dataclasses import dataclass
from datetime import date, datetime, timedelta, timezone
import re
from urllib.parse import quote_plus, urljoin
from sqlalchemy import or_
from sqlalchemy.orm import Session

from app.boss.city_codes import normalize_city_name
from app.core.models import CompanyProfile

# 工商档案本地缓存有效期（天）：企业工商/年报参保数据变化慢，30 天内命中缓存直接复用
CACHE_TTL_DAYS = 30

# 详情页特征字段：用于区分“真实工商详情页”与“未登录拦截页”
_DETAIL_MARKERS = ("统一社会信用代码", "法定代表人", "成立日期", "注册资本", "工商信息", "企业信用代码")
_OPERATING_STATUSES = ("存续", "在业", "开业", "正常", "注销", "吊销", "迁出", "停业", "撤销")
# 字段截断边界词：多列文本解析时遇到下一字段标题即停止前瞻，防止串行错取
_STOP_VALUE_TOKENS = (
    "统一社会信用代码",
    "法定代表人",
    "注册资本",
    "认缴资本",
    "实缴资本",
    "成立日期",
    "成立时间",
    "参保人数",
    "经营状态",
    "登记状态",
    "人员规模",
    "所属行业",
    "注册地址",
    "经营范围",
    "工商信息",
)


@dataclass
class CompanyLookupResult:
    """工商查询结果内存传输对象（DTO），用于解耦爬虫/扩展上报与数据库持久化。"""

    query_name: str
    legal_name: str = ""
    source: str = "qichacha"
    status: str = "ok"
    insured_count: str = ""
    insured_count_num: int | None = None
    registered_capital: str = ""
    paid_in_capital: str = ""
    established_date: str = ""
    operating_years: float | None = None
    operating_status: str = ""
    company_url: str = ""
    raw_note: str = ""


def _ensure_utc(dt: datetime | None) -> datetime | None:
    """将 SQLite 读出的 naive datetime 补齐为 UTC aware datetime，避免时区相减报错。"""
    if dt is None:
        return None
    return dt if dt.tzinfo is not None else dt.replace(tzinfo=timezone.utc)


def normalize_company_name(name: str) -> str:
    """标准化企业名称：全角括号转半角、折叠连续空白，便于缓存精确匹配。"""
    cleaned = (name or "").replace("（", "(").replace("）", ")")
    return re.sub(r"\s+", " ", cleaned).strip()


def build_lookup_search_url(provider: str, company_name: str) -> str:
    """按数据源（企查查 / 爱企查）构造企业检索 URL。"""
    encoded = quote_plus(normalize_company_name(company_name))
    if provider == "aiqicha":
        return f"https://aiqicha.baidu.com/s?q={encoded}"
    return f"https://www.qcc.com/web/search?key={encoded}"


def normalize_established_date(raw: str) -> str:
    """将中文或斜杠分隔的成立日期统一解析为 ISO 日期字符串（YYYY-MM-DD）。"""
    text = (raw or "").strip()
    if not text:
        return ""
    m = re.search(r"(\d{4})[-/.年](\d{1,2})[-/.月](\d{1,2})日?", text)
    if not m:
        return ""
    y, mo, d = int(m.group(1)), int(m.group(2)), int(m.group(3))
    try:
        parsed = date(y, mo, d)
        return parsed.isoformat()
    except ValueError:
        return ""


def compute_operating_years(established_date: str, today: date | None = None) -> float | None:
    """根据成立日期计算存续/经营年限（按 365.25 天折算并保留 1 位小数）。"""
    iso = normalize_established_date(established_date)
    if not iso:
        return None
    try:
        start = date.fromisoformat(iso)
    except ValueError:
        return None
    ref = today or date.today()
    days = (ref - start).days
    if days < 0:
        return 0.0
    return round(days / 365.25, 1)


def parse_insured_count(raw: str) -> tuple[str, int | None]:
    """解析年报参保人数，返回 `(展示文案, 数值或 None)`；不公示时统一归一化。"""
    cleaned = re.sub(r"\s+", "", (raw or ""))
    if not cleaned or any(tok in cleaned for tok in ("不公示", "未公示", "未披露", "暂无", "--")) or cleaned == "-":
        return "未公示", None
    m = re.search(r"(\d+)\s*人?", cleaned)
    if m:
        num = int(m.group(1))
        return f"{num}人", num
    return (raw or "").strip()[:64] or "未公示", None


def detect_lookup_risk(url: str, title: str, body_text: str, provider: str = "qichacha") -> tuple[str, str] | None:
    """风控与登录态熔断检测：判断当前页面是否触发验证码或强制登录拦截。

    设计要点：
    - 优先级高于正文解析：一旦命中滑块/人机校验立即返回 `("captcha_blocked", 提示语)`；
    - 仅在正文不含详情特征词（`_DETAIL_MARKERS`）时才把“登录后查看更多”判为 `needs_login`，
      避免已展示核心工商信息的页面因侧边栏推荐登录弹窗误报。
    """
    lower_url = (url or "").lower()
    head_text = f"{title}\n{body_text}"[:3000]
    provider_label = "爱企查" if provider == "aiqicha" else "企查查"

    # 1. URL 级验证码/风控跳转检测
    if (
        "/verify" in lower_url
        or "/captcha" in lower_url
        or "wappass.baidu.com" in lower_url
        or "geetest" in lower_url
    ):
        return (
            "captcha_blocked",
            f"{provider_label}触发安全校验页面，请点击打开{provider_label}窗口手动完成验证后重查",
        )

    # 2. 页面文本级验证码/限流提示检测
    captcha_keywords = ("拖动滑块", "请按顺序点击", "点击完成验证", "安全验证", "人机验证", "访问过于频繁", "操作过于频繁")
    for kw in captcha_keywords:
        if kw in head_text:
            return (
                "captcha_blocked",
                f"{provider_label}出现「{kw}」验证提示，请手动处理后再点击补查工商信息",
            )

    # 3. URL 级登录跳转检测
    if (
        "user/login" in lower_url
        or "user/home" in lower_url
        or "passport.baidu.com" in lower_url
        or "/weblogin" in lower_url
        or "/login?" in lower_url
    ):
        return (
            "needs_login",
            f"{provider_label}需要登录后查看企业年报数据，请先点击「打开{provider_label}登录窗」扫码登录",
        )

    # 4. 页面内容级登录墙检测（需结合详情页特征词防止误判）
    has_detail_marker = any(marker in body_text for marker in _DETAIL_MARKERS)
    login_keywords = ("请登录后查看", "登录后查看更多", "立即登录查看", "微信扫码登录", "百度账号登录", "扫码登录企查查")
    for kw in login_keywords:
        if kw in head_text and not has_detail_marker:
            return (
                "needs_login",
                f"{provider_label}弹出「{kw}」登录限制，请先打开{provider_label}窗口完成登录",
            )

    return None


def _clean_extracted_value(raw: str) -> str:
    """剔除网页提取文本中的按钮噪点词（如“查看年报”“复制”）并限制长度。"""
    text = re.sub(r"\s+", " ", (raw or "")).strip()
    for noise in ("查看年报", "年报详情", "展开更多", "展开", "复制", "企业图谱", "股权结构"):
        text = text.replace(noise, " ")
    text = re.sub(r"\s+", " ", text).strip(" ：:\t|")
    return text[:100]


def _extract_labeled_field(lines: list[str], labels: tuple[str, ...]) -> str:
    """按标签列表从按行切分的页面文本中提取字段值，兼容同行与跨行表格布局。"""
    for idx, line in enumerate(lines):
        stripped = line.strip()
        if not stripped:
            continue
        for label in labels:
            pattern = rf"^{re.escape(label)}\s*[:：]?\s*(.*)$"
            m = re.match(pattern, stripped)
            if not m:
                continue
            inline_val = _clean_extracted_value(m.group(1))
            if inline_val and not any(inline_val.startswith(stop) for stop in _STOP_VALUE_TOKENS):
                return inline_val
            # 表格单元格换行场景：向后最多前瞻 2 行，遇到其他字段标签则立即中止
            for lookahead in range(idx + 1, min(idx + 3, len(lines))):
                cand = _clean_extracted_value(lines[lookahead])
                if not cand:
                    continue
                if any(cand.startswith(stop) for stop in _STOP_VALUE_TOKENS):
                    break
                return cand
    return ""


def _infer_legal_name(page_title: str, lines: list[str], fallback_name: str) -> str:
    """优先从网页标题或前 35 行文本中的企业后缀特征推断工商注册全称。"""
    title_clean = (page_title or "").strip()
    if title_clean:
        base = re.split(r"[-_｜|]", title_clean)[0].strip()
        base = re.sub(r"工商信息.*$", "", base).strip()
        if base and not any(g in base for g in ("企查查", "爱企查", "企业查询", "登录", "搜索")):
            return normalize_company_name(base)

    for line in lines[:35]:
        s = line.strip()
        if 4 <= len(s) <= 64 and re.search(r"(?:有限公司|股份有限公司|有限责任公司|集团|研究院|中心|工作室)$", s):
            return normalize_company_name(s)

    return normalize_company_name(fallback_name)


def parse_company_detail_text(
    *,
    body_text: str,
    page_title: str,
    url: str,
    query_name: str,
    provider: str = "qichacha",
) -> CompanyLookupResult:
    """将工商详情页纯文本解析为结构化的 `CompanyLookupResult`。"""
    raw_lines: list[str] = []
    for raw_line in (body_text or "").splitlines():
        if "\t" in raw_line:
            raw_lines.extend(part.strip() for part in raw_line.split("\t") if part.strip())
        elif raw_line.strip():
            raw_lines.append(raw_line.strip())

    legal_name = _infer_legal_name(page_title, raw_lines, query_name)
    reg_cap = _extract_labeled_field(raw_lines, ("注册资本", "认缴资本", "认缴出资额"))
    paid_cap = _extract_labeled_field(raw_lines, ("实缴资本", "实缴出资额"))
    if paid_cap in ("-", "--"):
        paid_cap = "未公示"
    if reg_cap in ("-", "--"):
        reg_cap = ""

    raw_est = _extract_labeled_field(raw_lines, ("成立日期", "成立时间", "注册时间"))
    est_iso = normalize_established_date(raw_est)
    if not est_iso:
        m_date = re.search(r"(?:成立日期|成立时间|注册时间)\s*[:：]?\s*(\d{4}[-/.年]\d{1,2}[-/.月]\d{1,2}日?)", body_text or "")
        if m_date:
            est_iso = normalize_established_date(m_date.group(1))
    operating_years = compute_operating_years(est_iso) if est_iso else None

    raw_insured = _extract_labeled_field(raw_lines, ("参保人数", "社保人数"))
    if not raw_insured:
        m_ins = re.search(r"(?:参保人数|社保人数)\s*[:：]?\s*([^\n\r|]{1,30})", body_text or "")
        if m_ins:
            raw_insured = _clean_extracted_value(m_ins.group(1))
    insured_text, insured_num = parse_insured_count(raw_insured)

    op_status = _extract_labeled_field(raw_lines, ("经营状态", "登记状态"))
    if not op_status:
        for line in raw_lines[:35]:
            if line in _OPERATING_STATUSES:
                op_status = line
                break

    scale_note = _extract_labeled_field(raw_lines, ("人员规模",))
    note_parts: list[str] = []
    if scale_note and insured_num is None:
        note_parts.append(f"人员规模：{scale_note}")

    return CompanyLookupResult(
        query_name=normalize_company_name(query_name),
        legal_name=legal_name,
        source=provider,
        status="ok",
        insured_count=insured_text,
        insured_count_num=insured_num,
        registered_capital=reg_cap or "未知",
        paid_in_capital=paid_cap or "未公示",
        established_date=est_iso,
        operating_years=operating_years,
        operating_status=op_status or "",
        company_url=url,
        raw_note="；".join(note_parts),
    )


def get_cached_company_profile(
    db: Session,
    company_names: list[str],
    *,
    force_refresh: bool = False,
) -> CompanyProfile | None:
    """按简称或全称查询本地工商缓存，仅返回 `status == "ok"` 且在 30 天有效期内的记录。"""
    if force_refresh:
        return None
    cleaned = [normalize_company_name(name) for name in company_names if name and name.strip()]
    if not cleaned:
        return None

    rows = (
        db.query(CompanyProfile)
        .filter(
            or_(
                CompanyProfile.query_name.in_(cleaned),
                CompanyProfile.legal_name.in_(cleaned),
            )
        )
        .order_by(CompanyProfile.fetched_at.desc(), CompanyProfile.id.desc())
        .all()
    )
    now = datetime.now(timezone.utc)
    for row in rows:
        fetched = _ensure_utc(row.fetched_at)
        if row.status == "ok" and fetched is not None and (now - fetched) <= timedelta(days=CACHE_TTL_DAYS):
            return row
    return None


def upsert_company_profile(db: Session, result: CompanyLookupResult) -> CompanyProfile:
    """幂等写入或更新企业工商档案，同时保护历史有效缓存不被瞬时风控覆盖。"""
    q_name = normalize_company_name(result.query_name)
    existing = db.query(CompanyProfile).filter(CompanyProfile.query_name == q_name).first()
    if existing is not None:
        # 若库里已有成功快照而本次复查碰壁（需登录/验证码/异常），仅更新备注与链接，防止丢失有效数据
        if existing.status == "ok" and result.status in ("needs_login", "captcha_blocked", "error"):
            existing.raw_note = result.raw_note or existing.raw_note
            if result.company_url:
                existing.company_url = result.company_url
            db.commit()
            db.refresh(existing)
            return existing

        existing.legal_name = result.legal_name or existing.legal_name
        existing.source = result.source
        existing.status = result.status
        existing.insured_count = result.insured_count
        existing.insured_count_num = result.insured_count_num
        existing.registered_capital = result.registered_capital
        existing.paid_in_capital = result.paid_in_capital
        existing.established_date = result.established_date
        existing.operating_years = result.operating_years
        existing.operating_status = result.operating_status
        existing.company_url = result.company_url or existing.company_url
        existing.raw_note = result.raw_note
        existing.fetched_at = datetime.now(timezone.utc)
        db.commit()
        db.refresh(existing)
        return existing

    row = CompanyProfile(
        query_name=q_name,
        legal_name=result.legal_name or q_name,
        source=result.source,
        status=result.status,
        insured_count=result.insured_count,
        insured_count_num=result.insured_count_num,
        registered_capital=result.registered_capital,
        paid_in_capital=result.paid_in_capital,
        established_date=result.established_date,
        operating_years=result.operating_years,
        operating_status=result.operating_status,
        company_url=result.company_url,
        raw_note=result.raw_note,
        fetched_at=datetime.now(timezone.utc),
    )
    db.add(row)
    db.commit()
    db.refresh(row)
    return row


def _pick_best_search_candidate(
    links: list[dict[str, str]], query_name: str, city: str
) -> dict[str, str] | None:
    """对工商搜索结果列表打分选优：精准同名 > 包含目标名 > 城市匹配 > 存续/在业优先于注销/吊销。"""
    target = normalize_company_name(query_name)
    norm_city = normalize_city_name(city)
    best: dict[str, str] | None = None
    best_score = -999

    for item in links:
        href = (item.get("href") or "").strip()
        text = normalize_company_name(item.get("text") or "")
        row_text = normalize_company_name(item.get("rowText") or text)
        if not href or not text:
            continue
        score = 0
        if text == target:
            score += 100
        elif target and target in text:
            score += 45
        if norm_city and norm_city in row_text:
            score += 15
        if "存续" in row_text or "在业" in row_text:
            score += 5
        if "注销" in row_text or "吊销" in row_text:
            score -= 10
        if score > best_score:
            best_score = score
            best = item
    return best


def lookup_company_on_page(
    page,
    company_name: str,
    *,
    city: str = "",
    provider: str = "qichacha",
) -> CompanyLookupResult:
    """使用 Playwright 页面对象在线检索企业并抓取工商与年报参保详情。"""
    clean_query = normalize_company_name(company_name)
    search_url = build_lookup_search_url(provider, clean_query)

    try:
        # 1. 打开搜索页并检测是否直接触发登录/滑块风控
        page.goto(search_url, wait_until="domcontentloaded", timeout=25000)
        page.wait_for_timeout(1600)
        body_text = page.inner_text("body")
        risk = detect_lookup_risk(page.url, page.title(), body_text, provider)
        if risk:
            status_code, reason = risk
            return CompanyLookupResult(
                query_name=clean_query,
                legal_name=clean_query,
                source=provider,
                status=status_code,
                company_url=search_url,
                raw_note=reason,
            )

        # 2. 提取前 12 条企业详情链接并按名称、城市、经营状态择优
        link_selector = (
            "a[href*='/company_detail_'], a[href*='company_detail']"
            if provider == "aiqicha"
            else "a[href*='/firm/'], a[href*='qcc.com/firm/']"
        )
        raw_links = page.evaluate(
            """(sel) => {
                const anchors = Array.from(document.querySelectorAll(sel));
                const seen = new Set();
                const out = [];
                for (const a of anchors) {
                    const href = a.getAttribute('href') || '';
                    if (!href || seen.has(href)) continue;
                    seen.add(href);
                    const row = a.closest('tr, li, .search-item, .company-card, .card') || a.parentElement;
                    out.push({
                        href,
                        text: (a.innerText || a.textContent || '').trim(),
                        rowText: (row?.innerText || '').trim().slice(0, 300),
                    });
                    if (out.length >= 12) break;
                }
                return out;
            }""",
            link_selector,
        )
        picked = _pick_best_search_candidate(raw_links or [], clean_query, city)
        if not picked:
            return CompanyLookupResult(
                query_name=clean_query,
                legal_name=clean_query,
                source=provider,
                status="not_found",
                company_url=search_url,
                raw_note="未在搜索结果中匹配到企业条目，请点链接手动核查",
            )

        # 3. 跳转详情页后再次进行风控检测，确认安全后解析正文
        detail_url = urljoin(page.url, picked["href"])
        page.goto(detail_url, wait_until="domcontentloaded", timeout=25000)
        page.wait_for_timeout(1800)
        detail_body = page.inner_text("body")
        detail_title = page.title()
        risk_detail = detect_lookup_risk(page.url, detail_title, detail_body, provider)
        if risk_detail:
            status_code, reason = risk_detail
            return CompanyLookupResult(
                query_name=clean_query,
                legal_name=normalize_company_name(picked.get("text") or clean_query),
                source=provider,
                status=status_code,
                company_url=detail_url,
                raw_note=reason,
            )

        result = parse_company_detail_text(
            body_text=detail_body,
            page_title=detail_title,
            url=page.url or detail_url,
            query_name=clean_query,
            provider=provider,
        )
        if not result.legal_name or result.legal_name == clean_query:
            picked_name = normalize_company_name(picked.get("text") or "")
            if picked_name:
                result.legal_name = picked_name
        return result
    except Exception as exc:  # noqa: BLE001
        return CompanyLookupResult(
            query_name=clean_query,
            legal_name=clean_query,
            source=provider,
            status="error",
            company_url=search_url,
            raw_note=f"工商查询异常：{str(exc)[:180]}",
        )
