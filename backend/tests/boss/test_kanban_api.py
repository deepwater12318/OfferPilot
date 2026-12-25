"""投递进展看板（Kanban）API 测试：覆盖漏斗转化率统计、多来源卡片创建、条件搜索、阶段与长图状态流转、关联简历解绑及删除校验。

Mock/Fixture 策略：
- 结合 api_client 与隔离 SQLite 库预置简历与 JD 数据，验证看板聚合查询与增删改接口行为。
"""

import json
from app.core.models import JobPosting, Resume, ResumeVersion


# 验证看板漏斗统计（回复率/面试率/Offer 率）、按来源与关键词筛选、卡片阶段/长图状态更新及删除后 404 检查
async def test_kanban_board_funnel_manual_create_stage_transition_and_delete(api_client, test_settings):
    from app.core.database import create_engine_and_sessionmaker, init_db

    engine, session_local = create_engine_and_sessionmaker(test_settings.db_path)
    init_db(engine)
    db = session_local()
    try:
        r = Resume(title="默认简历", track="java_backend")
        db.add(r)
        db.flush()
        v = ResumeVersion(resume_id=r.id, version_name="Java 社招版", render_mode="original_style")
        db.add(v)
        j = JobPosting(
            source="boss",
            external_job_id="boss-k-1",
            company="美团",
            title="后端工程师",
            salary_range="25-40K",
            city="北京",
            jd_text="Java + MySQL",
            track="java_backend",
            match_score=84.0,
            missing_keywords_json=json.dumps(["Kafka"]),
        )
        db.add(j)
        db.commit()
        vid, existing_jid = v.id, j.id
    finally:
        db.close()
        engine.dispose()

    # 1. Create application bound to existing Boss job
    c1 = await api_client.post(
        "/api/kanban/applications",
        json={
            "job_posting_id": existing_jid,
            "resume_version_id": vid,
            "stage": "greeted",
            "greeting_sent": "您好，希望沟通后端岗位",
            "image_status": "pending_hr_reply",
        },
    )
    assert c1.status_code == 201
    app1_id = c1.json()["id"]
    assert c1.json()["resume_version_name"] == "Java 社招版"
    assert c1.json()["missing_keywords"] == ["Kafka"]

    # 2. Manual create official-site referral job + application in one call
    c2 = await api_client.post(
        "/api/kanban/applications",
        json={
            "source": "referral",
            "company": "阿里巴巴",
            "title": "AI 应用研发工程师",
            "salary_range": "35-55K",
            "city": "杭州",
            "jd_text": "Python + RAG + Agent + LangGraph",
            "track": "ai_app",
            "stage": "interviewing",
            "image_status": "sent",
            "interview_time": "2026-11-28 14:30",
            "review_notes": "一面准备 RAG 召回优化细节",
        },
    )
    assert c2.status_code == 201
    app2_id = c2.json()["id"]
    assert c2.json()["source"] == "referral"

    # 3. Board returns accurate funnel rates & filter works
    board = await api_client.get("/api/kanban/board")
    assert board.status_code == 200
    b_data = board.json()
    funnel = b_data["funnel"]
    assert funnel["total"] == 2
    assert funnel["greeted"] == 1
    assert funnel["interviewing"] == 1
    # Replied+ (chatting + interviewing + offer) out of active delivered (greeted + chatting + interviewing + offer) = 1/2 = 50.0%
    assert funnel["reply_rate"] == 50.0
    assert funnel["interview_rate"] == 50.0
    assert funnel["offer_rate"] == 0.0

    filtered = await api_client.get("/api/kanban/board", params={"source": "referral", "q": "阿里"})
    assert filtered.status_code == 200
    assert len(filtered.json()["items"]) == 1
    assert filtered.json()["items"][0]["id"] == app2_id

    # 4. Patch card stage, image_status, interview_time & review_notes
    patched = await api_client.patch(
        f"/api/kanban/applications/{app1_id}",
        json={
            "stage": "offer",
            "image_status": "sent",
            "interview_time": "2026-12-01 10:00",
            "review_notes": "已口头 Offer",
        },
    )
    assert patched.status_code == 200
    assert patched.json()["stage"] == "offer"
    assert patched.json()["image_status"] == "sent"

    # 5. Delete & 404 check
    del_res = await api_client.delete(f"/api/kanban/applications/{app1_id}")
    assert del_res.status_code == 204
    missing_patch = await api_client.patch(f"/api/kanban/applications/{app1_id}", json={"stage": "offer"})
    assert missing_patch.status_code == 404


# 验证空看板返回全零漏斗、关联不存在的岗位/简历版本返回 404，以及编辑时一键清空关联简历版本功能
async def test_kanban_edge_cases_and_clear_resume_version(api_client, test_settings):
    from app.core.database import create_engine_and_sessionmaker, init_db

    # Empty board funnel returns zeroes
    empty_board = await api_client.get("/api/kanban/board")
    assert empty_board.status_code == 200
    assert empty_board.json()["funnel"] == {
        "total": 0,
        "to_filter": 0,
        "greeted": 0,
        "chatting": 0,
        "interviewing": 0,
        "offer": 0,
        "reply_rate": 0.0,
        "interview_rate": 0.0,
        "offer_rate": 0.0,
    }

    engine, session_local = create_engine_and_sessionmaker(test_settings.db_path)
    init_db(engine)
    db = session_local()
    try:
        r = Resume(title="默认简历", track="ai_app")
        db.add(r)
        db.flush()
        v = ResumeVersion(resume_id=r.id, version_name="AI 校招版", render_mode="original_style")
        db.add(v)
        db.commit()
        vid = v.id
    finally:
        db.close()
        engine.dispose()

    # Create with non-existent job_posting_id or resume_version_id -> 404
    bad_job = await api_client.post(
        "/api/kanban/applications",
        json={"job_posting_id": 99999, "stage": "to_filter"},
    )
    assert bad_job.status_code == 404

    bad_rv = await api_client.post(
        "/api/kanban/applications",
        json={"company": "字节跳动", "title": "LLM 工程师", "resume_version_id": 99999},
    )
    assert bad_rv.status_code == 404

    # Create manual official application with resume version, then clear it
    created = await api_client.post(
        "/api/kanban/applications",
        json={
            "source": "official",
            "company": "字节跳动",
            "title": "LLM 应用工程师",
            "city": "上海",
            "resume_version_id": vid,
            "stage": "to_filter",
        },
    )
    assert created.status_code == 201
    app_id = created.json()["id"]
    assert created.json()["resume_version_id"] == vid
    assert created.json()["resume_version_name"] == "AI 校招版"

    cleared = await api_client.patch(
        f"/api/kanban/applications/{app_id}",
        json={"clear_resume_version": True, "stage": "chatting"},
    )
    assert cleared.status_code == 200
    assert cleared.json()["resume_version_id"] is None
    assert cleared.json()["resume_version_name"] == ""
    assert cleared.json()["stage"] == "chatting"

    # Delete non-existent application -> 404
    missing_del = await api_client.delete("/api/kanban/applications/99999")
    assert missing_del.status_code == 404
