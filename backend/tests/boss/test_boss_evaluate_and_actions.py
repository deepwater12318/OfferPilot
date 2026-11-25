from datetime import datetime, timezone
import json

from app.boss.router import get_ai_service_dep
from app.core.ai_service import AIServiceError
from app.core.models import Application, BossDeliveryLog, JobPosting, Resume, ResumeVersion


class MockFastEvaluateAI:
    def __init__(self, *, score: float = 86, greeting: str = "", should_fail: bool = False):
        self.score = score
        self.greeting = greeting or "您好，我有高并发 Java 与 RAG 落地经验，非常期待沟通！"
        self.should_fail = should_fail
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
        return json.dumps(
            {
                "match_score": self.score,
                "greeting": self.greeting,
                "reason": "Spring Boot 与 Redis 实战经验匹配",
            },
            ensure_ascii=False,
        )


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

    # 4. Dry-run action MUST NOT consume real quota or advance stage to greeted
    res_dry = await api_client.post(
        "/api/boss/record-action",
        json={
            "job_posting_id": ok_body["job_posting_id"],
            "application_id": ok_body["application_id"],
            "external_job_id": "boss-ok-1",
            "company": "字节跳动",
            "title": "Java + AI 应用开发",
            "resume_version_id": vid,
            "action": "dry_run",
            "score": 88,
            "greeting_sent": ok_body["greeting"],
            "reason": "Dry-Run 演练预览",
            "dry_run": True,
        },
    )
    assert res_dry.status_code == 200
    assert res_dry.json()["stage"] == "to_filter"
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
    assert res_greet.json()["stage"] == "greeted"
    assert res_greet.json()["image_status"] == "pending_hr_reply"
    assert res_greet.json()["daily_sent_count"] == 1

    # 6. Duplicate evaluation on already greeted external_job_id blocks without LLM call
    res_dup = await api_client.post(
        "/api/boss/evaluate",
        json={
            "external_job_id": "boss-ok-1",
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
