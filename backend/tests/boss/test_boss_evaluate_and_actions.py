"""Boss 岗位评估与投递动作记账测试：覆盖黑名单/低活跃 HR/去重/日上限短路拦截、Dry-Run 隔离、重复打招呼防刷配额及 AI 异常兜底。

Mock/Fixture 策略：
- 通过 dependency_overrides 注入可配置的 MockFastEvaluateAI，分别模拟高分通过、低分拦截、异常报错、畸形 JSON 与空 base_url 场景。
"""

import json
from types import SimpleNamespace

from app.boss.router import get_ai_service_dep
from app.core.ai_service import AIServiceError
from app.core.models import Application, BossDeliveryLog, JobPosting, Resume, ResumeVersion


# 可配置的快速档评估 Mock AI，记录调用参数并支持模拟异常或自定义原始返回
class MockFastEvaluateAI:
    def __init__(
        self,
        *,
        score: float = 86,
        greeting: str = "",
        should_fail: bool = False,
        raw_response: object = ...,
        config: object = ...,
    ):
        self.score = score
        self.greeting = greeting or "您好，我有高并发 Java 与 RAG 落地经验，非常期待沟通！"
        self.should_fail = should_fail
        self.raw_response = raw_response
        if config is not ...:
            self.config = config
        self.calls: list[dict] = []

    async def chat_completion(
        self,
        messages,
        *,
        tier="primary",
        temperature=0.3,
        response_format=None,
    ):
        self.calls.append({"tier": tier, "messages": messages, "response_format": response_format})
        if self.should_fail:
            raise AIServiceError("upstream timeout")
        if self.raw_response is not ...:
            return self.raw_response
        return json.dumps(
            {
                "match_score": self.score,
                "greeting": self.greeting,
                "reason": "Spring Boot 与 Redis 实战经验匹配",
            },
            ensure_ascii=False,
        )


# 在测试库中预置一份结构化简历版本（可选绑定已导出的简历图片路径）
def _seed_resume_version(db, *, image_path: str = "") -> ResumeVersion:
    resume = Resume(title="后端主简历", track="java_backend")
    db.add(resume)
    db.flush()
    structured = {
        "profile": {"name": "林宇", "title": "Java + AI 应用工程师"},
        "skills": [{"block_id": "s1", "text": "Java / Spring Boot / MySQL / Redis / Kafka"}],
        "projects": [
            {
                "block_id": "p1",
                "organization": "秒杀系统",
                "role": "核心后端",
                "bullets": [{"block_id": "p1_b1", "text": "使用 Redis Lua + Kafka 实现 8500 QPS"}],
            }
        ],
    }
    ver = ResumeVersion(
        resume_id=resume.id,
        version_name="Java 高并发版",
        render_mode="original_style",
        structured_json=json.dumps(structured, ensure_ascii=False),
        exported_image_path=image_path,
    )
    db.add(ver)
    db.commit()
    db.refresh(ver)
    return ver


# 验证黑名单关键词与低活跃 HR 在调用 LLM 前即短路拦截、Dry-Run 不占配额、重复打招呼降级为跳过、同岗位去重及达日上限拦截
async def test_evaluate_blacklist_inactive_hr_duplicate_and_quota(api_client, test_settings, tmp_path):
    from app.core.database import create_engine_and_sessionmaker, init_db

    app = api_client._transport.app
    mock_ai = MockFastEvaluateAI(score=88)
    app.dependency_overrides[get_ai_service_dep] = lambda: mock_ai

    img_file = tmp_path / "resume.png"
    img_file.write_bytes(b"\x89PNG\r\n\x1a\n")

    engine, session_local = create_engine_and_sessionmaker(test_settings.db_path)
    init_db(engine)
    db = session_local()
    try:
        ver = _seed_resume_version(db, image_path=str(img_file))
        vid = ver.id
    finally:
        db.close()
        engine.dispose()

    await api_client.put("/api/boss/config", json={"default_resume_version_id": vid, "score_threshold": 75, "daily_limit": 2})

    # 1. Blacklist hit short-circuits BEFORE calling LLM
    res_black = await api_client.post(
        "/api/boss/evaluate",
        json={
            "external_job_id": "boss-black-1",
            "company": "XX信息技术外包",
            "title": "Java 驻场开发",
            "hr_active_text": "刚刚活跃",
            "jd_text": "长期外包驻场开发 Java",
        },
    )
    assert res_black.status_code == 200
    assert res_black.json()["passed"] is False
    assert "黑名单" in res_black.json()["blocked_reason"]
    assert len(mock_ai.calls) == 0

    # 2. Inactive HR short-circuits BEFORE calling LLM
    res_inactive = await api_client.post(
        "/api/boss/evaluate",
        json={
            "external_job_id": "boss-inactive-1",
            "company": "米哈游",
            "title": "Java 开发",
            "hr_active_text": "半年前活跃",
            "jd_text": "负责服务端开发",
        },
    )
    assert res_inactive.status_code == 200
    assert res_inactive.json()["passed"] is False
    assert "活跃" in res_inactive.json()["blocked_reason"]
    assert len(mock_ai.calls) == 0

    # 3. Qualifying job invokes fast tier, detects missing_keywords, and marks resume_image_ready
    res_ok = await api_client.post(
        "/api/boss/evaluate",
        json={
            "external_job_id": "boss-ok-1",
            "company": "字节跳动",
            "title": "Java + AI 应用开发",
            "salary_range": "30-50K",
            "city": "北京",
            "hr_name": "张女士",
            "hr_active_text": "刚刚活跃",
            "jd_text": "熟悉 Java、Spring Boot、Redis、RAG、MCP 协议研发。",
            "url": "https://www.zhipin.com/job_detail/boss-ok-1.html",
        },
    )
    assert res_ok.status_code == 200
    ok_body = res_ok.json()
    assert ok_body["passed"] is True
    assert ok_body["match_score"] == 88
    assert "RAG" in ok_body["missing_keywords"]
    assert "MCP" in ok_body["missing_keywords"]
    assert ok_body["resume_image_ready"] is True
    assert len(mock_ai.calls) == 1
    assert mock_ai.calls[0]["tier"] == "fast"

    # 4. Dry-run actions (greeted / image_sent / pending_hr_reply) normalize to dry_run and MUST NOT consume quota or advance stage
    for dry_action in ("greeted", "image_sent", "pending_hr_reply"):
        res_dry = await api_client.post(
            "/api/boss/record-action",
            json={
                "job_posting_id": ok_body["job_posting_id"],
                "application_id": ok_body["application_id"],
                "external_job_id": "boss-ok-1",
                "company": "字节跳动",
                "title": "Java + AI 应用开发",
                "resume_version_id": vid,
                "action": dry_action,
                "score": 88,
                "greeting_sent": ok_body["greeting"],
                "image_status": "sent",
                "reason": "Dry-Run 演练预览",
                "dry_run": True,
            },
        )
        assert res_dry.status_code == 200
        assert res_dry.json()["action"] == "dry_run"
        assert res_dry.json()["stage"] == "to_filter"
        assert res_dry.json()["image_status"] == "not_sent"
        assert res_dry.json()["daily_sent_count"] == 0

    # 5. Real greeted action advances stage & stores pending_hr_reply + increments daily count
    res_greet = await api_client.post(
        "/api/boss/record-action",
        json={
            "job_posting_id": ok_body["job_posting_id"],
            "application_id": ok_body["application_id"],
            "external_job_id": "boss-ok-1",
            "company": "字节跳动",
            "title": "Java + AI 应用开发",
            "resume_version_id": vid,
            "action": "greeted",
            "score": 88,
            "greeting_sent": ok_body["greeting"],
            "image_status": "pending_hr_reply",
            "dry_run": False,
        },
    )
    assert res_greet.status_code == 200
    assert res_greet.json()["action"] == "greeted"
    assert res_greet.json()["stage"] == "greeted"
    assert res_greet.json()["image_status"] == "pending_hr_reply"
    assert res_greet.json()["daily_sent_count"] == 1

    # 5b. Repeating greeted action on already-greeted app_row downgrades to skipped and MUST NOT inflate quota
    res_repeat_greet = await api_client.post(
        "/api/boss/record-action",
        json={
            "job_posting_id": ok_body["job_posting_id"],
            "application_id": ok_body["application_id"],
            "external_job_id": "boss-ok-1",
            "company": "字节跳动",
            "title": "Java + AI 应用开发",
            "resume_version_id": vid,
            "action": "greeted",
            "score": 88,
            "greeting_sent": ok_body["greeting"],
            "dry_run": False,
        },
    )
    assert res_repeat_greet.status_code == 200
    assert res_repeat_greet.json()["action"] == "skipped"
    assert res_repeat_greet.json()["daily_sent_count"] == 1
    logs_after_repeat = await api_client.get("/api/boss/logs", params={"limit": 5})
    assert logs_after_repeat.status_code == 200
    assert "该岗位已打过招呼，跳过重复计数" in logs_after_repeat.json()[0]["reason"]

    # 6. Duplicate evaluation on already greeted external_job_id blocks without LLM call & preserves historical JobPosting fields
    res_dup = await api_client.post(
        "/api/boss/evaluate",
        json={
            "external_job_id": "  boss-ok-1  ",
            "company": "字节跳动",
            "title": "Java + AI 应用开发",
            "hr_active_text": "刚刚活跃",
            "jd_text": "熟悉 Java、Spring Boot、Redis",
        },
    )
    assert res_dup.status_code == 200
    assert res_dup.json()["passed"] is False
    assert res_dup.json()["duplicate"] is True
    assert len(mock_ai.calls) == 1

    engine, session_local = create_engine_and_sessionmaker(test_settings.db_path)
    db = session_local()
    try:
        saved_job = db.get(JobPosting, ok_body["job_posting_id"])
        assert saved_job is not None
        assert saved_job.salary_range == "30-50K"
        assert saved_job.city == "北京"
        assert saved_job.hr_name == "张女士"
        assert saved_job.url == "https://www.zhipin.com/job_detail/boss-ok-1.html"
    finally:
        db.close()
        engine.dispose()

    # 7. Quota exhaustion blocks new job when daily_sent_count >= daily_limit (set limit=1)
    await api_client.put("/api/boss/config", json={"daily_limit": 1})
    res_quota = await api_client.post(
        "/api/boss/evaluate",
        json={
            "external_job_id": "boss-new-quota",
            "company": "小红书",
            "title": "AI 工程师",
            "hr_active_text": "今日活跃",
            "jd_text": "Python + RAG",
        },
    )
    assert res_quota.status_code == 200
    assert res_quota.json()["passed"] is False
    assert res_quota.json()["quota_exceeded"] is True

    # 8. Non-existent FK IDs in record-action must NOT raise IntegrityError / 500
    res_missing_fk = await api_client.post(
        "/api/boss/record-action",
        json={
            "job_posting_id": 999999,
            "application_id": 999999,
            "external_job_id": "boss-missing-fk",
            "company": "测试公司",
            "title": "测试岗位",
            "action": "skipped",
            "reason": "外键不存在保护验证",
            "dry_run": False,
        },
    )
    assert res_missing_fk.status_code == 200
    assert res_missing_fk.json()["ok"] is True
    assert res_missing_fk.json()["application_id"] is None


# 验证评估阶段遇到 AI 请求失败时自动降级为确定性规则打分和默认招呼语，并记录日志不中断流程
async def test_evaluate_ai_failure_uses_deterministic_fallback_and_logs(api_client):
    app = api_client._transport.app
    app.dependency_overrides[get_ai_service_dep] = lambda: MockFastEvaluateAI(should_fail=True)

    await api_client.put("/api/boss/config", json={"score_threshold": 40})
    res = await api_client.post(
        "/api/boss/evaluate",
        json={
            "external_job_id": "boss-fallback-1",
            "company": "腾讯",
            "title": "后端研发工程师",
            "hr_active_text": "刚刚活跃",
            "jd_text": "熟悉 Java、MySQL、Redis 服务端架构",
        },
    )
    assert res.status_code == 200
    body = res.json()
    assert body["used_fallback"] is True
    assert body["greeting"] != ""
    assert 0 <= body["match_score"] <= 100

    logs = await api_client.get("/api/boss/logs", params={"limit": 10})
    assert logs.status_code == 200
    assert len(logs.json()) >= 1


# 验证 LLM 返回畸形文本/NaN/null 字段、未配置 base_url 及匹配度低于阈值时的兜底与拦截行为
async def test_evaluate_ai_edge_responses_and_below_threshold(api_client):
    app = api_client._transport.app
    await api_client.put("/api/boss/config", json={"score_threshold": 75})

    # 1. Malformed / NaN / null / None AI responses fall back deterministically
    edge_payloads = [
        '{"greeting": null, "match_score": NaN, "reason": null}',
        "not json at all",
        None,
    ]
    for idx, raw_payload in enumerate(edge_payloads):
        app.dependency_overrides[get_ai_service_dep] = lambda p=raw_payload: MockFastEvaluateAI(raw_response=p)
        res = await api_client.post(
            "/api/boss/evaluate",
            json={
                "external_job_id": f"boss-edge-{idx}",
                "company": "阿里云",
                "title": "后端开发工程师",
                "hr_active_text": "刚刚活跃",
                "jd_text": "熟悉 Java、MySQL、Redis 架构设计",
            },
        )
        assert res.status_code == 200
        body = res.json()
        assert body["used_fallback"] is True
        assert body["greeting"] != ""
        assert body["greeting"] != "None"
        assert 0 <= body["match_score"] <= 100

    # 1b. Valid match_score with null greeting/reason keeps template/default instead of "None"
    app.dependency_overrides[get_ai_service_dep] = lambda: MockFastEvaluateAI(
        raw_response='{"match_score": 82, "greeting": null, "reason": null}'
    )
    res_null_text = await api_client.post(
        "/api/boss/evaluate",
        json={
            "external_job_id": "boss-null-text",
            "company": "阿里云",
            "title": "后端开发工程师",
            "hr_active_text": "刚刚活跃",
            "jd_text": "熟悉 Java、MySQL、Redis",
        },
    )
    assert res_null_text.status_code == 200
    null_text_body = res_null_text.json()
    assert null_text_body["match_score"] == 82
    assert null_text_body["greeting"] != "None"
    assert null_text_body["greeting"] != ""
    assert null_text_body["reason"] != "None"
    assert null_text_body["reason"] != ""

    # 2. Empty base_url in ai_service.config skips LLM call and falls back deterministically
    empty_cfg_ai = MockFastEvaluateAI(config=SimpleNamespace(base_url=""))
    app.dependency_overrides[get_ai_service_dep] = lambda: empty_cfg_ai
    res_no_base = await api_client.post(
        "/api/boss/evaluate",
        json={
            "external_job_id": "boss-empty-base",
            "company": "网易",
            "title": "后端开发",
            "hr_active_text": "今日活跃",
            "jd_text": "熟悉 Java、MySQL",
        },
    )
    assert res_no_base.status_code == 200
    assert res_no_base.json()["used_fallback"] is True
    assert len(empty_cfg_ai.calls) == 0

    # 3. Score below threshold returns passed=False, duplicate=False, quota_exceeded=False with clear blocked_reason
    app.dependency_overrides[get_ai_service_dep] = lambda: MockFastEvaluateAI(score=52)
    res_low = await api_client.post(
        "/api/boss/evaluate",
        json={
            "external_job_id": "boss-low-score",
            "company": "美团",
            "title": "前端开发工程师",
            "hr_active_text": "刚刚活跃",
            "jd_text": "React / TypeScript",
        },
    )
    assert res_low.status_code == 200
    low_body = res_low.json()
    assert low_body["passed"] is False
    assert low_body["duplicate"] is False
    assert low_body["quota_exceeded"] is False
    assert low_body["match_score"] == 52
    assert "低于设定阈值" in low_body["blocked_reason"]


# 验证模拟演练模式（persist=False）不会新建或篡改正式 JobPosting 与 Application 表，仅记录 dry_run 日志
async def test_evaluate_persist_false_isolates_job_posting_and_application(api_client, test_settings):
    from app.core.database import create_engine_and_sessionmaker, init_db

    app = api_client._transport.app
    app.dependency_overrides[get_ai_service_dep] = lambda: MockFastEvaluateAI(score=91)

    engine, session_local = create_engine_and_sessionmaker(test_settings.db_path)
    init_db(engine)
    db = session_local()
    try:
        ver = _seed_resume_version(db)
        vid = ver.id
        existing_job = JobPosting(
            source="boss",
            external_job_id="existing-real-job",
            company="华为",
            title="分布式存储工程师",
            jd_text="C++ / Raft",
            track="java_backend",
            match_score=77.5,
            missing_keywords_json=json.dumps(["Kafka"]),
        )
        db.add(existing_job)
        db.flush()
        existing_app = Application(
            job_posting_id=existing_job.id,
            resume_version_id=vid,
            stage="to_filter",
            image_status="not_sent",
        )
        db.add(existing_app)
        db.commit()
        existing_job_id = existing_job.id
    finally:
        db.close()
        engine.dispose()

    await api_client.put("/api/boss/config", json={"default_resume_version_id": vid, "score_threshold": 75})

    # 1. Dry-run simulator evaluation (persist=False) with new external_job_id
    res_sim = await api_client.post(
        "/api/boss/evaluate",
        json={
            "external_job_id": "sim-12345",
            "company": "美团",
            "title": "Java 高并发工程师",
            "hr_active_text": "刚刚活跃",
            "jd_text": "熟悉 Java、Spring Boot、Redis、Kafka",
            "persist": False,
        },
    )
    assert res_sim.status_code == 200
    sim_body = res_sim.json()
    assert sim_body["passed"] is True
    assert sim_body["match_score"] == 91
    assert sim_body["greeting"] != ""
    assert sim_body["job_posting_id"] is None
    assert sim_body["application_id"] is None

    # 2. Dry-run simulator evaluation (persist=False) targeting existing job MUST NOT mutate match_score/missing_keywords
    res_sim_existing = await api_client.post(
        "/api/boss/evaluate",
        json={
            "external_job_id": "existing-real-job",
            "company": "华为",
            "title": "分布式存储工程师",
            "hr_active_text": "刚刚活跃",
            "jd_text": "熟悉 Go、Kubernetes",
            "persist": False,
        },
    )
    assert res_sim_existing.status_code == 200
    assert res_sim_existing.json()["job_posting_id"] is None
    assert res_sim_existing.json()["application_id"] is None

    # 3. Blacklist block under persist=False also logs dry_run without creating JobPosting/Application
    res_sim_blocked = await api_client.post(
        "/api/boss/evaluate",
        json={
            "external_job_id": "sim-blocked-1",
            "company": "某外包公司",
            "title": "驻场 Java",
            "hr_active_text": "刚刚活跃",
            "jd_text": "外包驻场开发",
            "persist": False,
        },
    )
    assert res_sim_blocked.status_code == 200
    assert res_sim_blocked.json()["passed"] is False
    assert res_sim_blocked.json()["job_posting_id"] is None
    assert res_sim_blocked.json()["application_id"] is None

    engine, session_local = create_engine_and_sessionmaker(test_settings.db_path)
    db = session_local()
    try:
        assert db.query(JobPosting).count() == 1
        assert db.query(Application).count() == 1
        preserved = db.get(JobPosting, existing_job_id)
        assert preserved is not None
        assert preserved.match_score == 77.5
        assert json.loads(preserved.missing_keywords_json) == ["Kafka"]

        dry_logs = (
            db.query(BossDeliveryLog)
            .order_by(BossDeliveryLog.id.desc())
            .limit(3)
            .all()
        )
        assert len(dry_logs) == 3
        for log in dry_logs:
            assert log.action == "dry_run"
            assert log.job_posting_id is None
            assert log.application_id is None
        assert dry_logs[2].external_job_id == "sim-12345"
    finally:
        db.close()
        engine.dispose()


# 验证服务端强制校验每日真实打招呼上限与孤儿 application_id 防护：超额或无有效关联记录的 greeted 一律降级为 skipped
async def test_record_action_enforces_daily_quota_and_rejects_orphan_greeted(api_client, test_settings):
    from app.core.database import create_engine_and_sessionmaker, init_db

    app = api_client._transport.app
    app.dependency_overrides[get_ai_service_dep] = lambda: MockFastEvaluateAI(score=88)

    await api_client.put("/api/boss/config", json={"score_threshold": 70, "daily_limit": 1})

    # 1. Orphan greeted action (app_row is None) downgrades to skipped and consumes 0 quota
    res_orphan = await api_client.post(
        "/api/boss/record-action",
        json={
            "application_id": 999999,
            "external_job_id": "non-existent-ext",
            "company": "孤儿岗位公司",
            "title": "后端开发",
            "action": "greeted",
            "dry_run": False,
        },
    )
    assert res_orphan.status_code == 200
    assert res_orphan.json()["action"] == "skipped"
    assert res_orphan.json()["application_id"] is None
    assert res_orphan.json()["daily_sent_count"] == 0

    logs_orphan = (await api_client.get("/api/boss/logs", params={"limit": 1})).json()
    assert logs_orphan[0]["action"] == "skipped"
    assert "未关联有效投递记录，禁止计入真实打招呼配额" in logs_orphan[0]["reason"]

    # 2. Evaluate two qualifying jobs before quota is consumed
    ev1 = (
        await api_client.post(
            "/api/boss/evaluate",
            json={
                "external_job_id": "boss-q-1",
                "company": "腾讯",
                "title": "Java 工程师",
                "hr_active_text": "刚刚活跃",
                "jd_text": "Java + Redis",
            },
        )
    ).json()
    ev2 = (
        await api_client.post(
            "/api/boss/evaluate",
            json={
                "external_job_id": "boss-q-2",
                "company": "字节跳动",
                "title": "后端工程师",
                "hr_active_text": "刚刚活跃",
                "jd_text": "Java + Kafka",
            },
        )
    ).json()

    # 3. First real greeted succeeds and consumes daily_limit=1
    res_g1 = await api_client.post(
        "/api/boss/record-action",
        json={
            "job_posting_id": ev1["job_posting_id"],
            "application_id": ev1["application_id"],
            "external_job_id": "boss-q-1",
            "company": "腾讯",
            "title": "Java 工程师",
            "action": "greeted",
            "dry_run": False,
        },
    )
    assert res_g1.status_code == 200
    assert res_g1.json()["action"] == "greeted"
    assert res_g1.json()["stage"] == "greeted"
    assert res_g1.json()["daily_sent_count"] == 1

    # 4. Second real greeted MUST be blocked by server daily_limit guard: downgrades to skipped & keeps stage=to_filter
    res_g2 = await api_client.post(
        "/api/boss/record-action",
        json={
            "job_posting_id": ev2["job_posting_id"],
            "application_id": ev2["application_id"],
            "external_job_id": "boss-q-2",
            "company": "字节跳动",
            "title": "后端工程师",
            "action": "greeted",
            "dry_run": False,
        },
    )
    assert res_g2.status_code == 200
    g2_body = res_g2.json()
    assert g2_body["action"] == "skipped"
    assert g2_body["stage"] == "to_filter"
    assert g2_body["daily_sent_count"] == 1
    assert g2_body["daily_limit"] == 1

    logs_quota = (await api_client.get("/api/boss/logs", params={"limit": 1})).json()
    assert logs_quota[0]["action"] == "skipped"
    assert "已达今日安全投递上限，拦截超额打招呼" in logs_quota[0]["reason"]

    engine, session_local = create_engine_and_sessionmaker(test_settings.db_path)
    init_db(engine)
    db = session_local()
    try:
        app2 = db.get(Application, ev2["application_id"])
        assert app2 is not None
        assert app2.stage == "to_filter"
    finally:
        db.close()
        engine.dispose()
