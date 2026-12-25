"""Boss 后台 Worker 与候选岗位池测试：覆盖批量抓取入池、工商背调缓存复用、挑岗定向投递与看板同步、登录态拦截、风控暂停及 Cookie 导入验证。

Mock/Fixture 策略：
- 直接替换 app.state.boss_worker 的 boss_scraper、company_lookup_runner、boss_greeter、cookie_injector 与 delay_fn 回调，免启动真实 Chromium 浏览器。
"""

import asyncio
import time

from app.boss.company_lookup import CompanyLookupResult, upsert_company_profile
from app.boss.worker import BossWorkerPauseError


# 轮询等待异步 Boss Worker 退出运行中状态直至 settled 或超时
async def _wait_worker_settled(api_client, *, timeout_sec: float = 5.0) -> dict:
    deadline = time.monotonic() + timeout_sec
    last_status = {}
    while time.monotonic() < deadline:
        res = await api_client.get("/api/boss/worker/status")
        assert res.status_code == 200
        last_status = res.json()
        if last_status["state"] not in ("fetching", "enriching", "delivering"):
            return last_status
        await asyncio.sleep(0.05)
    raise AssertionError(f"Worker did not settle in time: {last_status}")


# 验证抓取 10 条岗位时复用 30 天工商缓存免重复查询、用户挑选部分企业并定制招呼语批量投递，以及配额和看板同步更新
async def test_fetch_10_candidates_enrich_select_deliver_and_kanban_sync(api_client, test_settings):
    from app.core.database import create_engine_and_sessionmaker, init_db

    app = api_client._transport.app
    worker = app.state.boss_worker

    # Pre-seed 1 company in 30-day SQLite cache to verify cache reuse
    engine, session_local = create_engine_and_sessionmaker(test_settings.db_path)
    init_db(engine)
    db = session_local()
    try:
        upsert_company_profile(
            db,
            CompanyLookupResult(
                query_name="福州云端智能科技有限公司",
                legal_name="福州云端智能科技有限公司",
                source="qichacha",
                status="ok",
                insured_count="55人",
                insured_count_num=55,
                registered_capital="1000万元",
                paid_in_capital="500万元",
                established_date="2020-01-10",
                operating_years=6.8,
                operating_status="存续",
                company_url="https://www.qcc.com/firm/cloud.html",
            ),
        )
    finally:
        db.close()
        engine.dispose()

    await api_client.put(
        "/api/boss/config",
        json={
            "ai_match_enabled": False,
            "dry_run": False,
            "target_cities": ["福州"],
            "include_keywords": ["Java", "AI"],
            "include_match_mode": "any",
            "batch_size": 10,
            "daily_limit": 10,
            "company_lookup_enabled": True,
            "company_lookup_provider": "qichacha",
            "greeting_template": "您好{hr_name}，想了解{company}的{title}。",
        },
    )

    looked_up_companies: list[str] = []
    delivered_calls: list[dict] = []

    def fake_scraper(params, accept_job_cb):
        jobs = [
            # Filtered by city mismatch
            {
                "external_job_id": "skip-city",
                "company": "上海外地公司",
                "title": "Java 工程师",
                "city": "上海·浦东",
                "hr_active_text": "刚刚活跃",
                "jd_text": "Java 微服务",
                "url": "https://www.zhipin.com/job_detail/skip-city.html",
            },
            # Filtered by blacklist
            {
                "external_job_id": "skip-bl",
                "company": "XX劳务外包",
                "title": "Java 驻场",
                "city": "福州",
                "hr_active_text": "刚刚活跃",
                "jd_text": "外包 Java 岗位",
                "url": "https://www.zhipin.com/job_detail/skip-bl.html",
            },
        ]
        for idx in range(1, 11):
            comp = "云端智能" if idx == 1 else f"榕城科技{idx}"
            full = "福州云端智能科技有限公司" if idx == 1 else ""
            jobs.append(
                {
                    "external_job_id": f"fz-job-{idx}",
                    "company": comp,
                    "company_full_name": full,
                    "title": f"Java + AI 开发 #{idx}",
                    "salary_range": "12-18K",
                    "city": "福州·鼓楼区",
                    "hr_name": f"HR{idx}",
                    "hr_active_text": "今日活跃",
                    "jd_text": "负责 Java Spring Boot 与 AI 应用开发",
                    "url": f"https://www.zhipin.com/job_detail/fz-job-{idx}.html",
                }
            )
        for job in jobs:
            accept_job_cb(job)

    def fake_lookup_runner(items, provider, headless, profile_dir, cancel_event, on_result):
        for i, item in enumerate(items):
            looked_up_companies.append(item["company"])
            ins = "0人" if i == 0 else f"{20 + i}人"
            ins_num = 0 if i == 0 else (20 + i)
            on_result(
                item,
                CompanyLookupResult(
                    query_name=item["company"],
                    legal_name=f"{item['company']}有限公司",
                    source=provider,
                    status="ok",
                    insured_count=ins,
                    insured_count_num=ins_num,
                    registered_capital="500万元",
                    paid_in_capital="200万元",
                    established_date="2018-06-01",
                    operating_years=8.5,
                    operating_status="存续",
                    company_url=f"https://www.qcc.com/firm/{item['candidate_id']}.html",
                ),
            )

    def fake_greeter(deliverables, params, on_item_done):
        for item in deliverables:
            delivered_calls.append(dict(item))
            on_item_done(
                item,
                {"ok": True, "dry_run": params["dry_run"], "image_status": "pending_hr_reply", "detail": "已发送定制招呼语"},
            )

    worker.boss_scraper = fake_scraper
    worker.company_lookup_runner = fake_lookup_runner
    worker.boss_greeter = fake_greeter
    worker.delay_fn = lambda _lo, _hi: None

    try:
        fetch_res = await api_client.post("/api/boss/candidates/fetch", json={})
        assert fetch_res.status_code == 200

        st = await _wait_worker_settled(api_client)
        assert st["state"] == "completed"

        cands_res = await api_client.get("/api/boss/candidates")
        assert cands_res.status_code == 200
        cands = cands_res.json()
        assert len(cands) == 10
        # First company hit 30-day cache -> only 9 went through browser lookup!
        assert "云端智能" not in looked_up_companies
        assert len(looked_up_companies) == 9
        assert cands[0]["company_profile"]["insured_count"] == "55人"
        assert cands[1]["company_profile"]["insured_count"] == "0人"
        assert cands[2]["company_profile"]["paid_in_capital"] == "200万元"

        # User selects candidate #0 (云端智能) and candidate #2 (榕城科技3), skips #1 (0 insured!), edits greeting for #0
        pick_ids = [cands[0]["id"], cands[2]["id"]]
        deliver_res = await api_client.post(
            "/api/boss/candidates/batch-deliver",
            json={
                "candidate_ids": pick_ids,
                "dry_run": False,
                "greetings": {str(pick_ids[0]): "定制化第一行招呼语"},
            },
        )
        assert deliver_res.status_code == 200
        st2 = await _wait_worker_settled(api_client)
        assert st2["state"] == "completed"
        assert len(delivered_calls) == 2
        assert delivered_calls[0]["greeting_text"] == "定制化第一行招呼语"

        # Verify daily quota & Kanban updated only for the 2 picked companies
        cfg_after = (await api_client.get("/api/boss/config")).json()
        assert cfg_after["daily_sent_count"] == 2

        kanban = (await api_client.get("/api/kanban/board")).json()
        assert kanban["funnel"]["greeted"] == 2
        assert kanban["funnel"]["to_filter"] == 8

        cands_after = (await api_client.get("/api/boss/candidates")).json()
        assert cands_after[0]["status"] == "greeted"
        assert cands_after[1]["status"] == "pending"
        assert cands_after[2]["status"] == "greeted"
    finally:
        worker.boss_scraper = None
        worker.company_lookup_runner = None
        worker.boss_greeter = None
        worker.delay_fn = None


# 验证企查查遇到登录拦截时保留已抓候选岗位并给出警告，支持一键拉黑同步配置与 Dry-Run 零配额演练
async def test_qichacha_login_gate_preserves_candidates_and_blacklist_syncs(api_client):
    app = api_client._transport.app
    worker = app.state.boss_worker

    await api_client.put(
        "/api/boss/config",
        json={"ai_match_enabled": False, "dry_run": True, "batch_size": 2},
    )

    lookup_attempts = 0

    def fake_scraper(params, accept_job_cb):
        for idx in range(1, 3):
            accept_job_cb(
                {
                    "external_job_id": f"qcc-gate-{idx}",
                    "company": f"测试企业{idx}",
                    "title": "Java 开发",
                    "city": "福州",
                    "hr_active_text": "刚刚活跃",
                    "jd_text": "Java",
                    "url": f"https://www.zhipin.com/job_detail/qcc-gate-{idx}.html",
                }
            )

    def fake_lookup_gate(items, provider, headless, profile_dir, cancel_event, on_result):
        nonlocal lookup_attempts
        for item in items:
            lookup_attempts += 1
            on_result(
                item,
                CompanyLookupResult(
                    query_name=item["company"],
                    legal_name=item["company"],
                    source=provider,
                    status="needs_login",
                    raw_note="企查查需要登录后查看企业年报数据",
                ),
            )
            # In real runner, stops querying remaining items on needs_login
            break

    worker.boss_scraper = fake_scraper
    worker.company_lookup_runner = fake_lookup_gate
    worker.delay_fn = lambda _lo, _hi: None

    try:
        res = await api_client.post("/api/boss/candidates/fetch", json={})
        assert res.status_code == 200
        st = await _wait_worker_settled(api_client)
        assert st["state"] == "completed"
        assert "企查查" in st["company_lookup_warning"]
        assert lookup_attempts == 1

        # Both Boss jobs were STILL preserved in staging panel!
        cands = (await api_client.get("/api/boss/candidates")).json()
        assert len(cands) == 2

        # 1-click blacklist appends company to BossConfig blacklist
        bl_res = await api_client.patch(
            f"/api/boss/candidates/{cands[0]['id']}",
            json={"add_company_to_blacklist": True, "status": "blacklisted"},
        )
        assert bl_res.status_code == 200
        assert bl_res.json()["status"] == "blacklisted"

        cfg = (await api_client.get("/api/boss/config")).json()
        assert "测试企业1" in cfg["blacklist_keywords"]

        # Dry-Run batch delivery on remaining candidate consumes 0 real quota
        dry_res = await api_client.post(
            "/api/boss/candidates/batch-deliver",
            json={"candidate_ids": [cands[1]["id"]], "dry_run": True},
        )
        assert dry_res.status_code == 200
        st2 = await _wait_worker_settled(api_client)
        assert st2["state"] == "completed"

        cfg_after = (await api_client.get("/api/boss/config")).json()
        assert cfg_after["daily_sent_count"] == 0
        cands_after = (await api_client.get("/api/boss/candidates")).json()
        assert cands_after[1]["status"] == "dry_run"
    finally:
        worker.boss_scraper = None
        worker.company_lookup_runner = None
        worker.delay_fn = None


# 验证批量打招呼途中触发 Boss 滑块验证（BossWorkerPauseError）时立即安全暂停队列，保留已完成条数并写入风控日志
async def test_batch_deliver_boss_risk_pause_and_daily_quota_guard(api_client):
    app = api_client._transport.app
    worker = app.state.boss_worker

    await api_client.put(
        "/api/boss/config",
        json={"ai_match_enabled": False, "dry_run": False, "daily_limit": 5, "batch_size": 2},
    )

    def fake_scraper(params, accept_job_cb):
        for idx in range(1, 3):
            accept_job_cb(
                {
                    "external_job_id": f"risk-job-{idx}",
                    "company": f"风控测试{idx}",
                    "title": "后端开发",
                    "city": "厦门",
                    "hr_active_text": "刚刚活跃",
                    "jd_text": "Java",
                    "url": f"https://www.zhipin.com/job_detail/risk-job-{idx}.html",
                }
            )

    def fake_greeter_risk(deliverables, params, on_item_done):
        # First succeeds, second hits Boss CAPTCHA slider
        on_item_done(
            deliverables[0],
            {"ok": True, "dry_run": False, "image_status": "sent", "detail": "成功"},
        )
        raise BossWorkerPauseError(
            state="risk_paused",
            target="boss",
            reason="检测到 Boss 滑块验证，队列已安全暂停",
        )

    worker.boss_scraper = fake_scraper
    worker.company_lookup_runner = lambda *args, **kwargs: None
    worker.boss_greeter = fake_greeter_risk
    worker.delay_fn = lambda _lo, _hi: None

    try:
        await api_client.post("/api/boss/candidates/fetch", json={"company_lookup_enabled": False})
        await _wait_worker_settled(api_client)
        cands = (await api_client.get("/api/boss/candidates")).json()
        assert len(cands) == 2

        await api_client.post(
            "/api/boss/candidates/batch-deliver",
            json={"candidate_ids": [c["id"] for c in cands], "dry_run": False},
        )
        st = await _wait_worker_settled(api_client)
        assert st["state"] == "risk_paused"
        assert "滑块验证" in st["phase_message"]

        cfg_after = (await api_client.get("/api/boss/config")).json()
        assert cfg_after["daily_sent_count"] == 1
        logs = (await api_client.get("/api/boss/logs?limit=5")).json()
        assert any(row["action"] == "risk_paused" for row in logs)
    finally:
        worker.boss_scraper = None
        worker.company_lookup_runner = None
        worker.boss_greeter = None
        worker.delay_fn = None


# 验证仅存在游客 Cookies 不误判已登录、需 session_meta 认证标记就绪，以及内嵌登录视图截图返回和非法域名跳转拦截
async def test_session_meta_readiness_and_login_viewer_endpoints(api_client):
    from app.boss.worker import _write_session_meta

    app = api_client._transport.app
    worker = app.state.boss_worker

    # 1. Guest Cookies file alone must NOT falsely mark profile ready
    cookie_file = worker.boss_profile_dir / "Default" / "Network" / "Cookies"
    cookie_file.parent.mkdir(parents=True, exist_ok=True)
    cookie_file.write_bytes(b"guest-cookie-only")
    st_init = (await api_client.get("/api/boss/worker/status")).json()
    assert st_init["boss_profile_ready"] is False
    assert st_init["company_profile_ready"] is False

    # 2. session_meta with authenticated=True marks profile ready
    _write_session_meta(worker.boss_profile_dir, authenticated=True, target="boss")
    st_authed = (await api_client.get("/api/boss/worker/status")).json()
    assert st_authed["boss_profile_ready"] is True

    # 3. Closed login viewer returns 404 for screen and 400 for login-action
    res_404 = await api_client.get("/api/boss/worker/login-screen")
    assert res_404.status_code == 404
    res_400 = await api_client.post(
        "/api/boss/worker/login-action",
        json={"action": "click", "x": 100, "y": 100},
    )
    assert res_400.status_code == 400

    # 4. Simulated open login viewer serves JPEG bytes and rejects disallowed goto domain
    with worker._lock:
        worker._login_window_open = True
        worker._login_target = "boss"
        worker._login_screenshot_bytes = b"\xff\xd8\xff\xe0MOCKJPEG"
        worker._login_current_url = "https://www.zhipin.com/web/user/"
    try:
        screen_res = await api_client.get("/api/boss/worker/login-screen")
        assert screen_res.status_code == 200
        assert screen_res.headers["content-type"].startswith("image/jpeg")
        assert screen_res.content.startswith(b"\xff\xd8\xff")

        bad_goto = await api_client.post(
            "/api/boss/worker/login-action",
            json={"action": "goto", "url": "https://evil.example.com/phish"},
        )
        assert bad_goto.status_code == 400
    finally:
        with worker._lock:
            worker._login_window_open = False
            worker._login_target = ""
            worker._login_screenshot_bytes = None
            worker._login_current_url = ""


# 验证导入 Cookie 字符串与 JSON 列表的格式解析、缺失关键凭据提示、空输入 400 及登录窗开启时的 409 冲突保护
async def test_parse_and_import_cookies_endpoint_validation(api_client):
    from app.boss.schemas import BossCookieItem
    from app.boss.worker import parse_cookies_for_target

    # 1. Raw Cookie header with '=' inside token value parses cleanly
    parsed_hdr, has_auth_hdr = parse_cookies_for_target(
        "boss",
        cookie_header="Cookie: wt2=abc==123; __zp_stoken__=tok%3D%3D; zp_at=xyz",
    )
    assert has_auth_hdr is True
    assert len(parsed_hdr) == 3
    wt2_item = next(c for c in parsed_hdr if c["name"] == "wt2")
    assert wt2_item["value"] == "abc==123"
    assert wt2_item["domain"] == ".zhipin.com"
    assert wt2_item["expires"] > 0

    # 2. Chrome sameSite="no_restriction" normalizes to "None" with secure=True; unrelated domains filtered out
    parsed_items, _ = parse_cookies_for_target(
        "qichacha",
        cookies=[
            BossCookieItem(
                name="QCCSESSID",
                value="qcc-sess",
                domain=".qcc.com",
                sameSite="no_restriction",
                secure=False,
                httpOnly=True,
            ),
            BossCookieItem(
                name="other",
                value="ignore",
                domain=".example.com",
            ),
        ],
    )
    assert len(parsed_items) == 1
    assert parsed_items[0]["sameSite"] == "None"
    assert parsed_items[0]["secure"] is True

    app = api_client._transport.app
    worker = app.state.boss_worker
    injected_calls: list[tuple] = []
    worker.cookie_injector = lambda pdir, items: injected_calls.append((pdir, items))

    try:
        # 3. Put worker in needs_login state and verify Cookie import clears it & marks profile ready
        with worker._lock:
            worker._state = "needs_login"
            worker._needs_login_target = "boss"

        res_ok = await api_client.post(
            "/api/boss/worker/import-cookies",
            json={"target": "boss", "cookie_header": "wt2=real-token; zp_at=456"},
        )
        assert res_ok.status_code == 200
        body = res_ok.json()
        assert body["imported_count"] == 2
        assert body["has_auth_cookie"] is True
        assert body["worker_status"]["boss_profile_ready"] is True
        assert body["worker_status"]["state"] == "idle"
        assert len(injected_calls) == 1

        # 4. Boss import without wt2 returns has_auth_cookie=False with warning message
        res_no_wt2 = await api_client.post(
            "/api/boss/worker/import-cookies",
            json={"target": "boss", "cookie_header": "zp_at=only_js_cookie"},
        )
        assert res_no_wt2.status_code == 200
        assert res_no_wt2.json()["has_auth_cookie"] is False
        assert "wt2" in res_no_wt2.json()["message"]

        # 5. Empty cookie input returns 400
        res_400 = await api_client.post(
            "/api/boss/worker/import-cookies",
            json={"target": "boss", "cookie_header": "   "},
        )
        assert res_400.status_code == 400

        # 6. Open login window blocks cookie import with 409
        with worker._lock:
            worker._login_window_open = True
        try:
            res_409 = await api_client.post(
                "/api/boss/worker/import-cookies",
                json={"target": "boss", "cookie_header": "wt2=abc"},
            )
            assert res_409.status_code == 409
        finally:
            with worker._lock:
                worker._login_window_open = False
    finally:
        worker.cookie_injector = None
