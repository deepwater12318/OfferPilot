"""Boss 扩展端到端桥接测试：覆盖候选岗位入池过滤、30 天企查查缓存复用、验证码风控识别、PUA 字体薪资解码、延时并发 AI 评估与同公司结果回填。

Mock/Fixture 策略：
- 结合 api_client 与隔离数据库测试候选池入池、背调回填与投递记账全链路。
- 批量评估用例使用 monkeypatch 替换 build_ai_service 模拟高/低匹配打分。
"""

from app.boss.company_lookup import CompanyLookupResult, upsert_company_profile


# 验证候选岗位入池时的目标城市与白名单关键词过滤、命中 30 天企业缓存自动补全及重复外部 ID 去重拦截
async def test_stage_boss_candidate_filters_cache_and_dedup(api_client, test_settings):
    from app.core.database import create_engine_and_sessionmaker, init_db

    # Seed 30-day cached company profile for 福州星耀科技有限公司
    engine, session_local = create_engine_and_sessionmaker(test_settings.db_path)
    init_db(engine)
    db = session_local()
    try:
        upsert_company_profile(
            db,
            CompanyLookupResult(
                query_name="福州星耀科技有限公司",
                legal_name="福州星耀科技有限公司",
                source="qichacha",
                status="ok",
                insured_count="48人",
                insured_count_num=48,
                registered_capital="1000万元",
                paid_in_capital="500万元",
                established_date="2019-01-15",
                operating_years=7.8,
                operating_status="存续",
                company_url="https://www.qcc.com/firm/star.html",
            ),
        )
    finally:
        db.close()
        engine.dispose()

    await api_client.put(
        "/api/boss/config",
        json={
            "ai_match_enabled": False,
            "target_cities": ["福州"],
            "include_keywords": ["Java", "AI"],
            "include_match_mode": "any",
            "company_lookup_provider": "qichacha",
        },
    )

    # 1. Wrong city rejected cleanly
    bad_city = await api_client.post(
        "/api/boss/candidates/stage",
        json={
            "batch_id": "batch-ext-1",
            "external_job_id": "ext-sh-1",
            "company": "上海测试",
            "title": "Java 开发",
            "city": "上海·浦东",
            "hr_active_text": "刚刚活跃",
            "jd_text": "Java 微服务",
        },
    )
    assert bad_city.status_code == 200
    assert bad_city.json()["accepted"] is False
    assert "目标城市" in bad_city.json()["blocked_reason"]

    # 2. Keyword miss rejected cleanly
    bad_kw = await api_client.post(
        "/api/boss/candidates/stage",
        json={
            "batch_id": "batch-ext-1",
            "external_job_id": "ext-fz-php",
            "company": "闽江软件",
            "title": "PHP 开发",
            "city": "福州",
            "hr_active_text": "刚刚活跃",
            "jd_text": "PHP MySQL 研发",
        },
    )
    assert bad_kw.status_code == 200
    assert bad_kw.json()["accepted"] is False
    assert "白名单关键词" in bad_kw.json()["blocked_reason"]

    # 3. Qualifying cached company hits 30-day cache automatically
    ok_cached = await api_client.post(
        "/api/boss/candidates/stage",
        json={
            "batch_id": "batch-ext-1",
            "external_job_id": "ext-fz-star",
            "company": "星耀科技",
            "company_full_name": "福州星耀科技有限公司",
            "title": "Java + AI 研发",
            "salary_range": "15-25K",
            "city": "福州·鼓楼区",
            "hr_name": "陈女士",
            "hr_active_text": "刚刚活跃",
            "jd_text": "Java Spring Boot + AI Agent",
            "url": "https://www.zhipin.com/job_detail/ext-fz-star.html",
        },
    )
    assert ok_cached.status_code == 200
    cached_body = ok_cached.json()
    assert cached_body["accepted"] is True
    assert cached_body["company_lookup_cached"] is True
    assert cached_body["candidate"]["company_profile"]["insured_count"] == "48人"

    # 4. Duplicate external_job_id in BossCandidate pool is blocked cleanly
    dup_res = await api_client.post(
        "/api/boss/candidates/stage",
        json={
            "batch_id": "batch-ext-1",
            "external_job_id": "ext-fz-star",
            "company": "星耀科技",
            "title": "Java + AI 研发",
            "city": "福州",
            "hr_active_text": "刚刚活跃",
            "jd_text": "Java",
        },
    )
    assert dup_res.status_code == 200
    assert dup_res.json()["accepted"] is False
    assert dup_res.json()["duplicate"] is True


# 验证扩展回传的企查查页面文本能提取参保人数与实缴资本，遇到滑块风控页面时识别为 captcha_blocked 状态
async def test_submit_candidate_company_raw_and_risk_detection(api_client):
    await api_client.put("/api/boss/config", json={"ai_match_enabled": False})

    s1 = (
        await api_client.post(
            "/api/boss/candidates/stage",
            json={
                "batch_id": "batch-ext-raw",
                "external_job_id": "ext-raw-1",
                "company": "云端智能",
                "title": "Java 工程师",
                "city": "福州",
                "hr_active_text": "刚刚活跃",
                "jd_text": "Java + Redis",
            },
        )
    ).json()
    assert s1["accepted"] is True
    assert s1["company_lookup_cached"] is False
    assert "qcc.com/web/search" in s1["company_search_url"]
    cid1 = s1["candidate"]["id"]

    # Submit realistic Qichacha page text
    raw_ok = await api_client.post(
        f"/api/boss/candidates/{cid1}/company-raw",
        json={
            "provider": "qichacha",
            "url": "https://www.qcc.com/firm/yunduan.html",
            "title": "福州云端智能科技有限公司 - 企查查",
            "picked_name": "福州云端智能科技有限公司",
            "body_text": "福州云端智能科技有限公司\n存续\n成立日期\n2018-06-10\n注册资本\n1000万元人民币\n实缴资本\n350万元人民币\n参保人数\n64",
            "not_found": False,
        },
    )
    assert raw_ok.status_code == 200
    cand1 = raw_ok.json()
    assert cand1["company_full_name"] == "福州云端智能科技有限公司"
    assert cand1["company_profile"]["status"] == "ok"
    assert cand1["company_profile"]["insured_count"] == "64人"
    assert cand1["company_profile"]["insured_count_num"] == 64
    assert cand1["company_profile"]["paid_in_capital"] == "350万元人民币"

    # Risk text detected even if extension passed not_found=True
    s2 = (
        await api_client.post(
            "/api/boss/candidates/stage",
            json={
                "batch_id": "batch-ext-raw",
                "external_job_id": "ext-raw-2",
                "company": "长亮科技",
                "title": "Java 开发",
                "city": "福州",
                "hr_active_text": "刚刚活跃",
                "jd_text": "Java",
            },
        )
    ).json()
    cid2 = s2["candidate"]["id"]
    raw_risk = await api_client.post(
        f"/api/boss/candidates/{cid2}/company-raw",
        json={
            "provider": "qichacha",
            "url": "https://www.qcc.com/web/verify",
            "title": "安全验证",
            "body_text": "请拖动滑块完成安全验证",
            "not_found": True,
        },
    )
    assert raw_risk.status_code == 200
    cand2 = raw_risk.json()
    assert cand2["company_profile"]["status"] == "captcha_blocked"
    assert "安全校验" in cand2["company_profile"]["raw_note"] or "验证" in cand2["company_profile"]["raw_note"]


# 验证候选池标记投递在 dry_run 与真实 greeted 下的状态流转、看板联动以及超出每日上限时的拦截降级
async def test_mark_candidate_delivered_dry_run_vs_real_and_quota(api_client):
    await api_client.put("/api/boss/config", json={"ai_match_enabled": False, "daily_limit": 1})

    c1 = (
        await api_client.post(
            "/api/boss/candidates/stage",
            json={
                "batch_id": "batch-ext-del",
                "external_job_id": "ext-del-1",
                "company": "A公司",
                "title": "Java 1",
                "city": "福州",
                "hr_active_text": "刚刚活跃",
                "jd_text": "Java",
            },
        )
    ).json()["candidate"]
    c2 = (
        await api_client.post(
            "/api/boss/candidates/stage",
            json={
                "batch_id": "batch-ext-del",
                "external_job_id": "ext-del-2",
                "company": "B公司",
                "title": "Java 2",
                "city": "福州",
                "hr_active_text": "刚刚活跃",
                "jd_text": "Java",
            },
        )
    ).json()["candidate"]

    # 1. Dry-run keeps daily_sent_count=0 and Kanban stage=to_filter
    dry_res = await api_client.post(
        f"/api/boss/candidates/{c1['id']}/mark-delivered",
        json={"action": "dry_run", "greeting_sent": "演练招呼", "dry_run": True},
    )
    assert dry_res.status_code == 200
    assert dry_res.json()["daily_sent_count"] == 0
    assert dry_res.json()["candidate"]["status"] == "dry_run"

    # 2. Real greeted advances Kanban & consumes daily_limit=1
    real_res = await api_client.post(
        f"/api/boss/candidates/{c1['id']}/mark-delivered",
        json={
            "action": "greeted",
            "greeting_sent": "真实定制招呼语",
            "image_status": "sent",
            "dry_run": False,
        },
    )
    assert real_res.status_code == 200
    assert real_res.json()["action"] == "greeted"
    assert real_res.json()["daily_sent_count"] == 1
    assert real_res.json()["candidate"]["status"] == "greeted"

    kanban = (await api_client.get("/api/kanban/board")).json()
    assert kanban["funnel"]["greeted"] == 1

    # 3. Second real greeted blocked by daily_limit=1
    quota_res = await api_client.post(
        f"/api/boss/candidates/{c2['id']}/mark-delivered",
        json={"action": "greeted", "greeting_sent": "超额测试", "dry_run": False},
    )
    assert quota_res.status_code == 200
    assert quota_res.json()["action"] == "skipped"
    assert quota_res.json()["daily_sent_count"] == 1
    assert quota_res.json()["candidate"]["status"] == "skipped"


# 验证 Boss 直聘私用区（PUA）加密数字薪资在候选池与看板中均正确解码为明文，且预检接口返回已知去重 ID 与黑名单
async def test_pua_salary_decoding_and_preflight_dedup(api_client):
    await api_client.put(
        "/api/boss/config",
        json={"ai_match_enabled": False, "blacklist_keywords": ["外包"]},
    )
    res = await api_client.post(
        "/api/boss/candidates/stage",
        json={
            "batch_id": "batch-sal-1",
            "external_job_id": "ext-sal-1",
            "company": "长亮科技",
            "title": "Java工程师",
            "salary_range": "\ue032\ue031-\ue032\ue034K·\ue032\ue034薪",
            "city": "福州",
            "hr_active_text": "刚刚活跃",
            "jd_text": "Java Spring Boot",
        },
    )
    assert res.status_code == 200
    body = res.json()
    assert body["accepted"] is True
    assert body["candidate"]["salary_range"] == "10-13K·13薪"

    # Candidate list & kanban board both decode Boss PUA digits cleanly
    cands = (await api_client.get("/api/boss/candidates?batch_id=batch-sal-1")).json()
    assert cands[0]["salary_range"] == "10-13K·13薪"

    await api_client.post(
        f"/api/boss/candidates/{cands[0]['id']}/mark-delivered",
        json={"action": "greeted", "greeting_sent": "您好", "dry_run": False},
    )
    board = (await api_client.get("/api/kanban/board")).json()
    assert board["items"][0]["salary_range"] == "10-13K·13薪"

    preflight = (await api_client.get("/api/boss/preflight")).json()
    assert "ext-sal-1" in preflight["known_external_job_ids"]
    assert "外包" in preflight["blacklist_keywords"]


# 验证延时 AI 评估（defer_ai）先快速入池，企业背调回填后同一批次同公司兄弟岗位自动共享画像并完成并发批量打分
async def test_defer_ai_batch_evaluate_concurrent_and_sibling_company_backfill(api_client, monkeypatch):
    class FakeAIService:
        config = type("Cfg", (), {"base_url": "https://mock-llm.local"})()

        async def chat_completion(self, messages, **_kwargs):
            prompt = messages[0]["content"]
            if "高匹配岗位" in prompt:
                return '{"match_score": 88, "greeting": "定制高匹配招呼", "reason": "Java 与 AI 契合"}'
            return '{"match_score": 45, "greeting": "普通招呼", "reason": "技术栈偏差较大"}'

    monkeypatch.setattr("app.boss.router.build_ai_service", lambda _db, _box: FakeAIService())
    await api_client.put(
        "/api/boss/config",
        json={"ai_match_enabled": True, "score_threshold": 75, "target_cities": ["福州"]},
    )

    c1 = (
        await api_client.post(
            "/api/boss/candidates/stage",
            json={
                "batch_id": "batch-defer-1",
                "external_job_id": "ext-defer-1",
                "company": "同一数科",
                "company_full_name": "福州同一数科有限公司",
                "title": "Java 高匹配岗位",
                "salary_range": "\ue039-\ue032\ue034K",
                "city": "福州",
                "hr_active_text": "在线",
                "jd_text": "Java + Agent",
                "defer_ai": True,
            },
        )
    ).json()
    c2 = (
        await api_client.post(
            "/api/boss/candidates/stage",
            json={
                "batch_id": "batch-defer-1",
                "external_job_id": "ext-defer-2",
                "company": "同一数科",
                "company_full_name": "福州同一数科有限公司",
                "title": "低匹配岗位",
                "salary_range": "6-8K",
                "city": "福州",
                "hr_active_text": "在线",
                "jd_text": "前端静态页面",
                "defer_ai": True,
            },
        )
    ).json()
    assert c1["ai_pending"] is True
    assert c1["candidate"]["match_score"] is None
    assert c1["candidate"]["salary_range"] == "8-13K"
    assert c2["ai_pending"] is True

    # Lookup on c1 must automatically backfill sibling c2 in the same batch
    await api_client.post(
        f"/api/boss/candidates/{c1['candidate']['id']}/company-raw",
        json={
            "provider": "qichacha",
            "url": "https://www.qcc.com/firm/same.html",
            "title": "福州同一数科有限公司 - 企查查",
            "picked_name": "福州同一数科有限公司",
            "body_text": "福州同一数科有限公司\n存续\n成立日期\n2020-03-01\n注册资本\n500万元人民币\n实缴资本\n200万元人民币\n参保人数\n32",
            "not_found": False,
        },
    )

    evaluated = (
        await api_client.post(
            "/api/boss/candidates/batch-evaluate",
            json={"candidate_ids": [c1["candidate"]["id"], c2["candidate"]["id"]]},
        )
    ).json()
    assert len(evaluated) == 2
    assert evaluated[0]["match_score"] == 88.0
    assert evaluated[0]["status"] == "pending"
    assert evaluated[0]["greeting_text"] == "定制高匹配招呼"
    assert evaluated[0]["company_profile"]["insured_count"] == "32人"
    assert evaluated[1]["match_score"] == 45.0
    assert evaluated[1]["status"] == "skipped"
    assert evaluated[1]["company_profile"]["insured_count"] == "32人"
