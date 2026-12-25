"""Phase 3 端到端闭环测试：覆盖 Boss 直聘扩展心跳、简历长图导出、投递配置、岗位评估打分、Dry Run 与真实打招呼记录、看板流转及仪表盘聚合。

Mock/Fixture 策略：
- 复用 api_client 提供隔离的数据库与文件导出环境。
- 通过 dependency_overrides 同时替换简历与 Boss 模块的 AI 依赖为 Phase3E2EMockAI，按 tier 返回简历解析或匹配打分 JSON。
"""

import io
import json
import docx

from app.boss.router import get_ai_service_dep as boss_get_ai_service_dep
from app.resume.router import get_ai_service_dep as resume_get_ai_service_dep


# 模拟 Phase 3 闭环所需 AI 服务：fast 档返回匹配打分与招呼语，primary 档返回简历结构化 JSON
class Phase3E2EMockAI:
    async def chat_completion(self, messages, *, tier="primary", temperature=0.3, response_format=None):
        if tier == "fast":
            return json.dumps(
                {
                    "match_score": 89.0,
                    "greeting": "您好，我有高并发秒杀与微服务调优实战，非常匹配贵司后端要求！",
                    "reason": "Java 与 Redis/Kafka 实战完全匹配",
                },
                ensure_ascii=False,
            )
        return json.dumps(
            {
                "profile": {"name": "林宇", "title": "Java 后端工程师"},
                "education": [],
                "skills": [{"block_id": "s1", "text": "Java / Spring Boot / Redis / MySQL"}],
                "experiences": [],
                "projects": [],
                "awards": [],
            },
            ensure_ascii=False,
        )


def _docx_bytes() -> bytes:
    buf = io.BytesIO()
    d = docx.Document()
    d.add_paragraph("林宇 · Java 后端开发")
    d.add_paragraph("精通 Java、Spring Boot、Redis、MySQL。")
    d.save(buf)
    return buf.getvalue()


# 验证插件心跳连通、简历长图就绪、Boss 评估与试运行/实投递计数、看板阶段推进及仪表盘统计同步的完整自动化求职闭环
async def test_phase3_full_closed_loop(api_client):
    app = api_client._transport.app
    mock_ai = Phase3E2EMockAI()
    app.dependency_overrides[resume_get_ai_service_dep] = lambda: mock_ai
    app.dependency_overrides[boss_get_ai_service_dep] = lambda: mock_ai

    try:
        # 1. Chrome extension heartbeat activates boss_extension health item
        hb = await api_client.post(
            "/api/boss/heartbeat",
            json={"extension_version": "0.3.0", "active_url": "https://www.zhipin.com/web/geek/job"},
        )
        assert hb.status_code == 200
        assert hb.json()["connected"] is True
        health = await api_client.get("/api/core/health")
        assert health.status_code == 200
        checks = {c["name"]: c for c in health.json()["checks"]}
        assert checks["boss_extension"]["status"] == "ok"

        # 2. Upload resume & export PNG long image
        up = await api_client.post(
            "/api/resume/upload",
            files={
                "file": (
                    "linyu.docx",
                    _docx_bytes(),
                    "application/vnd.openxmlformats-officedocument.wordprocessingml.document",
                )
            },
            data={"track": "java_backend"},
        )
        assert up.status_code == 201
        vid = up.json()["id"]
        exp_png = await api_client.post(f"/api/resume/versions/{vid}/export", json={"format": "png"})
        assert exp_png.status_code == 200
        dl_png = await api_client.get(f"/api/resume/versions/{vid}/download/png")
        assert dl_png.status_code == 200
        assert dl_png.content.startswith(b"\x89PNG")

        # 3. Configure Boss default resume & threshold
        cfg = await api_client.put(
            "/api/boss/config",
            json={"default_resume_version_id": vid, "score_threshold": 75, "dry_run": True},
        )
        assert cfg.status_code == 200

        # 4. Evaluate qualifying job -> dry_run does not consume quota -> real greet moves to greeted + pending_hr_reply
        ev = await api_client.post(
            "/api/boss/evaluate",
            json={
                "external_job_id": "boss-e2e-88",
                "company": "字节跳动",
                "title": "Java 高并发工程师",
                "salary_range": "30-50K",
                "city": "北京",
                "hr_name": "王女士",
                "hr_active_text": "刚刚活跃",
                "jd_text": "精通 Java、Spring Boot、Redis、Kafka",
            },
        )
        assert ev.status_code == 200
        ev_body = ev.json()
        assert ev_body["passed"] is True
        assert ev_body["resume_image_ready"] is True

        dry = await api_client.post(
            "/api/boss/record-action",
            json={
                "job_posting_id": ev_body["job_posting_id"],
                "application_id": ev_body["application_id"],
                "external_job_id": "boss-e2e-88",
                "company": "字节跳动",
                "title": "Java 高并发工程师",
                "action": "dry_run",
                "dry_run": True,
            },
        )
        assert dry.status_code == 200
        assert dry.json()["daily_sent_count"] == 0

        real = await api_client.post(
            "/api/boss/record-action",
            json={
                "job_posting_id": ev_body["job_posting_id"],
                "application_id": ev_body["application_id"],
                "external_job_id": "boss-e2e-88",
                "company": "字节跳动",
                "title": "Java 高并发工程师",
                "resume_version_id": vid,
                "action": "greeted",
                "score": ev_body["match_score"],
                "greeting_sent": ev_body["greeting"],
                "image_status": "pending_hr_reply",
                "dry_run": False,
            },
        )
        assert real.status_code == 200
        assert real.json()["stage"] == "greeted"
        assert real.json()["daily_sent_count"] == 1

        # 5. Kanban reflects record, supports advancing stage to interviewing, and Dashboard reflects interviewing count
        board1_res = await api_client.get("/api/kanban/board")
        assert board1_res.status_code == 200
        board1 = board1_res.json()
        assert board1["funnel"]["greeted"] == 1
        assert board1["items"][0]["image_status"] == "pending_hr_reply"
        app_id = board1["items"][0]["id"]

        patched = await api_client.patch(
            f"/api/kanban/applications/{app_id}",
            json={"stage": "interviewing", "image_status": "sent", "interview_time": "2026-11-30 14:00"},
        )
        assert patched.status_code == 200
        board2 = (await api_client.get("/api/kanban/board")).json()
        assert board2["funnel"]["interviewing"] == 1
        assert board2["funnel"]["reply_rate"] == 100.0
        assert board2["funnel"]["interview_rate"] == 100.0

        summary_res = await api_client.get("/api/core/dashboard/summary")
        assert summary_res.status_code == 200
        summary = summary_res.json()
        assert summary["stage_counts"]["interviewing"] == 1
    finally:
        app.dependency_overrides.pop(resume_get_ai_service_dep, None)
        app.dependency_overrides.pop(boss_get_ai_service_dep, None)
