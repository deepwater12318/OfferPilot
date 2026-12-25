"""企业工商背调解析与缓存测试：覆盖参保人数与经营年限提取、企查查/爱企查风控识别、年报文本解析及 30 天 SQLite 缓存策略。

Mock/Fixture 策略：
- 构造企查查与爱企查典型页面文本样本进行纯函数单元测试，结合 db_session 测试本地数据库缓存的过期与风控降级保护。
"""

from datetime import date, datetime, timedelta, timezone

from app.boss.company_lookup import (
    CompanyLookupResult,
    compute_operating_years,
    detect_lookup_risk,
    get_cached_company_profile,
    normalize_company_name,
    parse_company_detail_text,
    parse_insured_count,
    upsert_company_profile,
)


# 验证参保人数（含“企业选择不公示”和“-”）、企业名全角括号归一化以及成立日期经营年限计算
def test_parse_insured_count_and_operating_years():
    assert parse_insured_count("48人") == ("48人", 48)
    assert parse_insured_count(" 0 人 ") == ("0人", 0)
    assert parse_insured_count("企业选择不公示") == ("未公示", None)
    assert parse_insured_count("-") == ("未公示", None)

    assert normalize_company_name("福州某科技（集团）  有限公司") == "福州某科技(集团) 有限公司"
    assert compute_operating_years("2020-05-10", today=date(2026, 5, 10)) == 6.0
    assert compute_operating_years("2024年11月25日", today=date(2026, 11, 25)) == 2.0
    assert compute_operating_years("invalid-date") is None


# 验证已登录正常工商详情页不会误报未登录，且能准确区分企查查登录跳转、滑块验证与爱企查百度风控页
def test_detect_lookup_risk_qichacha_and_aiqicha():
    # Logged-in page with detail markers should NOT trigger false login warning
    normal_body = "福州星耀科技有限公司\n统一社会信用代码：91350100MA1234567X\n法定代表人：张三\n登录/注册"
    assert detect_lookup_risk("https://www.qcc.com/firm/abc.html", "福州星耀科技有限公司 - 企查查", normal_body, "qichacha") is None

    # Login redirect
    risk_login = detect_lookup_risk("https://www.qcc.com/weblogin?back=1", "企查查登录", "微信扫码登录", "qichacha")
    assert risk_login is not None
    assert risk_login[0] == "needs_login"

    # Slider CAPTCHA
    risk_captcha = detect_lookup_risk("https://www.qcc.com/web/verify", "安全验证", "请拖动滑块完成安全验证", "qichacha")
    assert risk_captcha is not None
    assert risk_captcha[0] == "captcha_blocked"

    # Aiqicha Baidu passport
    risk_aqc = detect_lookup_risk("https://wappass.baidu.com/static/captcha", "安全验证", "点击完成验证", "aiqicha")
    assert risk_aqc is not None
    assert risk_aqc[0] == "captcha_blocked"


# 验证企查查与爱企查详情正文提取出法定名称、注册/实缴资本、参保人数，且对“不公示”字段如实标注不臆造
def test_parse_company_detail_text_qichacha_and_aiqicha_fixtures():
    qcc_text = """
    福州云端智能科技有限公司
    存续
    法定代表人
    李明
    成立日期
    2019-03-15
    注册资本
    1000万元人民币
    实缴资本
    350万元人民币
    参保人数
    64
    人员规模：50-99人
    统一社会信用代码：91350100MA32ABC123
    """
    parsed_qcc = parse_company_detail_text(
        body_text=qcc_text,
        page_title="福州云端智能科技有限公司工商信息 - 企查查",
        url="https://www.qcc.com/firm/12345.html",
        query_name="云端智能",
        provider="qichacha",
    )
    assert parsed_qcc.legal_name == "福州云端智能科技有限公司"
    assert parsed_qcc.operating_status == "存续"
    assert parsed_qcc.established_date == "2019-03-15"
    assert parsed_qcc.operating_years is not None and parsed_qcc.operating_years >= 7.0
    assert parsed_qcc.registered_capital == "1000万元人民币"
    assert parsed_qcc.paid_in_capital == "350万元人民币"
    assert parsed_qcc.insured_count == "64人"
    assert parsed_qcc.insured_count_num == 64

    # Undisclosed annual report fixture (should never fabricate)
    undisclosed_text = """
    某某皮包科技有限公司
    在业
    注册资本\t50万人民币
    实缴资本\t-
    成立日期\t2024年06月01日
    参保人数\t企业选择不公示
    人员规模\t少于50人
    """
    parsed_aqc = parse_company_detail_text(
        body_text=undisclosed_text,
        page_title="某某皮包科技有限公司 - 爱企查",
        url="https://aiqicha.baidu.com/company_detail_999",
        query_name="某某皮包",
        provider="aiqicha",
    )
    assert parsed_aqc.insured_count == "未公示"
    assert parsed_aqc.insured_count_num is None
    assert parsed_aqc.paid_in_capital == "未公示"
    assert "少于50人" in parsed_aqc.raw_note


# 验证企业画像缓存支持简称/全称别名命中、强制刷新跳过、重查遇滑块时保留历史有效数据及 30 天过期失效
def test_company_profile_sqlite_cache_ttl_and_preservation(db_session):
    row = upsert_company_profile(
        db_session,
        CompanyLookupResult(
            query_name="长亮科技",
            legal_name="深圳市长亮科技股份有限公司",
            source="qichacha",
            status="ok",
            insured_count="1280人",
            insured_count_num=1280,
            registered_capital="81000万元",
            paid_in_capital="81000万元",
            established_date="2002-04-28",
            operating_years=24.6,
            operating_status="存续",
            company_url="https://www.qcc.com/firm/changliang.html",
        ),
    )
    assert row.id > 0

    # Hit by alias (legal_name or query_name)
    hit = get_cached_company_profile(db_session, ["深圳市长亮科技股份有限公司"])
    assert hit is not None
    assert hit.insured_count_num == 1280

    # force_refresh bypasses cache
    assert get_cached_company_profile(db_session, ["长亮科技"], force_refresh=True) is None

    # Transient captcha block during re-check preserves valid cached metrics
    preserved = upsert_company_profile(
        db_session,
        CompanyLookupResult(
            query_name="长亮科技",
            source="qichacha",
            status="captcha_blocked",
            raw_note="企查查滑块验证",
        ),
    )
    assert preserved.status == "ok"
    assert preserved.insured_count_num == 1280
    assert "滑块" in preserved.raw_note

    # Expired (>30 days) misses cache
    preserved.fetched_at = datetime.now(timezone.utc) - timedelta(days=31)
    db_session.commit()
    assert get_cached_company_profile(db_session, ["长亮科技"]) is None
