"""目标岗位（JD）管理与工作台汇总测试：覆盖岗位幂等去重更新、空外部 ID 归一化、技术方向过滤及仪表盘多表统计聚合。

Mock/Fixture 策略：
- 使用 api_client 发起真实 HTTP 请求，并在 test_settings 指向的隔离 SQLite 数据库中预置或查询测试数据。
"""

from datetime import datetime, timedelta, timezone

from app.core.models import Application, JobPosting, Resume, ResumeVersion


# 验证重复提交相同 external_job_id 会原位更新而非新建重复岗位，且删除不存在的岗位返回 404
async def test_job_crud_idempotent_dedup_and_dashboard_summary(api_client):
    r1 = await api_client.post(
        "/api/core/jobs",
        json={
            "source": "boss",
            "external_job_id": "boss-1001",
            "company": "字节跳动",
            "title": "Java 后端工程师",
            "salary_range": "28-45K",
            "city": "北京",
            "jd_text": "精通 Java、MySQL、Redis、Kafka 高并发系统设计",
            "track": "java_backend",
        },
    )
    assert r1.status_code == 201
    job1_id = r1.json()["id"]

    # Re-posting same external_job_id updates in place instead of creating duplicate
    r2 = await api_client.post(
        "/api/core/jobs",
        json={
            "source": "boss",
            "external_job_id": "boss-1001",
            "company": "字节跳动",
            "title": "Java 后端研发工程师",
            "salary_range": "30-48K",
            "city": "北京",
            "jd_text": "精通 Java、MySQL、Redis、Kafka、RAG 工程落地",
            "track": "java_backend",
        },
    )
    assert r2.status_code == 201
    assert r2.json()["id"] == job1_id
    assert r2.json()["salary_range"] == "30-48K"
    assert r2.json()["title"] == "Java 后端研发工程师"

    list_resp = await api_client.get("/api/core/jobs")
    assert list_resp.status_code == 200
    assert len(list_resp.json()) == 1

    summary = await api_client.get("/api/core/dashboard/summary")
    assert summary.status_code == 200
    data = summary.json()
    assert data["job_count"] == 1
    assert data["resume_version_count"] == 0
    assert data["application_count"] == 0
    assert data["stage_counts"] == {
        "to_filter": 0,
        "greeted": 0,
        "chatting": 0,
        "interviewing": 0,
        "offer": 0,
    }
    assert len(data["recent_jobs"]) == 1

    del_resp = await api_client.delete(f"/api/core/jobs/{job1_id}")
    assert del_resp.status_code == 204

    # Deleting again returns 404
    del_missing = await api_client.delete(f"/api/core/jobs/{job1_id}")
    assert del_missing.status_code == 404


# 验证手工录入空或空白 external_job_id 时会归一化为 None 避免唯一键冲突，并检验按创建时间倒序与按 track 过滤
async def test_manual_jobs_empty_external_id_normalized_and_track_filtering(api_client):
    # Multiple manual JDs with empty/whitespace external_job_id must NOT collide on UNIQUE constraint
    r1 = await api_client.post(
        "/api/core/jobs",
        json={
            "source": "manual",
            "external_job_id": "",
            "company": "阿里云",
            "title": "Java 资深开发",
            "jd_text": "Spring Cloud + MySQL",
            "track": "java_backend",
        },
    )
    assert r1.status_code == 201
    assert r1.json()["external_job_id"] is None

    r2 = await api_client.post(
        "/api/core/jobs",
        json={
            "source": "manual",
            "external_job_id": "   ",
            "company": "智谱 AI",
            "title": "AI 应用工程师",
            "jd_text": "RAG + Agent + Python",
            "track": "ai_app",
        },
    )
    assert r2.status_code == 201
    assert r2.json()["external_job_id"] is None
    assert r2.json()["id"] != r1.json()["id"]

    r3 = await api_client.post(
        "/api/core/jobs",
        json={
            "source": "manual",
            "company": "腾讯",
            "title": "后端开发工程师",
            "jd_text": "Go / Java 后端服务",
            "track": "java_backend",
        },
    )
    assert r3.status_code == 201

    # Ordering: newest created_at / id first
    all_jobs = (await api_client.get("/api/core/jobs")).json()
    assert [j["id"] for j in all_jobs] == [r3.json()["id"], r2.json()["id"], r1.json()["id"]]

    # track=all returns everything
    all_track = (await api_client.get("/api/core/jobs", params={"track": "all"})).json()
    assert len(all_track) == 3

    # Specific track filters cleanly and preserves order
    java_jobs = (await api_client.get("/api/core/jobs", params={"track": "java_backend"})).json()
    assert [j["id"] for j in java_jobs] == [r3.json()["id"], r1.json()["id"]]

    ai_jobs = (await api_client.get("/api/core/jobs", params={"track": "ai_app"})).json()
    assert [j["id"] for j in ai_jobs] == [r2.json()["id"]]


# 验证工作台汇总接口能准确统计各投递阶段数量、容错解析坏 JSON 缺失词，并按最近 6 条上限截断展示
async def test_dashboard_summary_aggregates_stages_and_recent_limits(api_client, test_settings):
    # Seed 7 jobs, 7 resume versions, and applications across stages via the app's DB session
    from app.core.database import create_engine_and_sessionmaker, init_db

    # First touch an endpoint or use the app's db directly via test_settings
    # api_client fixture already initialized app.state with test_settings.db_path
    engine, session_local = create_engine_and_sessionmaker(test_settings.db_path)
    init_db(engine)
    db = session_local()
    try:
        base_time = datetime(2026, 11, 20, 12, 0, tzinfo=timezone.utc)
        resume = Resume(title="主简历", track="java_backend")
        db.add(resume)
        db.flush()

        jobs = []
        for idx in range(7):
            job = JobPosting(
                source="manual",
                company=f"公司-{idx}",
                title=f"岗位-{idx}",
                jd_text=f"JD 内容 {idx}",
                track="java_backend",
                missing_keywords_json='["Kafka", "Redis"]' if idx == 6 else "invalid-json",
                created_at=base_time + timedelta(minutes=idx),
            )
            db.add(job)
            jobs.append(job)

        for idx in range(7):
            ver = ResumeVersion(
                resume_id=resume.id,
                version_name=f"版本-{idx}",
                render_mode="template",
                template_id="minimal_dev",
                exported_image_path="/tmp/a.png" if idx == 6 else "",
                exported_pdf_path="/tmp/a.pdf" if idx == 6 else "",
                updated_at=base_time + timedelta(minutes=idx),
            )
            db.add(ver)

        db.flush()

        stages = ["to_filter", "greeted", "greeted", "chatting", "interviewing", "offer"]
        for i, stage in enumerate(stages):
            db.add(Application(job_posting_id=jobs[i].id, stage=stage))

        db.commit()
    finally:
        db.close()
        engine.dispose()

    resp = await api_client.get("/api/core/dashboard/summary")
    assert resp.status_code == 200
    body = resp.json()
    assert body["job_count"] == 7
    assert body["resume_version_count"] == 7
    assert body["application_count"] == 6
    assert body["stage_counts"] == {
        "to_filter": 1,
        "greeted": 2,
        "chatting": 1,
        "interviewing": 1,
        "offer": 1,
    }
    assert len(body["recent_jobs"]) == 6
    assert body["recent_jobs"][0]["title"] == "岗位-6"
    assert body["recent_jobs"][0]["missing_keywords"] == ["Kafka", "Redis"]
    assert body["recent_jobs"][1]["missing_keywords"] == []

    assert len(body["recent_versions"]) == 6
    assert body["recent_versions"][0]["version_name"] == "版本-6"
    assert body["recent_versions"][0]["has_exported_image"] is True
    assert body["recent_versions"][0]["has_exported_pdf"] is True
    assert body["recent_versions"][1]["has_exported_image"] is False
    assert body["recent_versions"][1]["has_exported_pdf"] is False
