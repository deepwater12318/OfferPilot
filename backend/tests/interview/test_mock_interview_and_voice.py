import json
from unittest.mock import patch

from app.core.models import KnowledgeItem


async def _seed_resume_job_and_knowledge(api_client, db_session):
    from app.core.models import JobPosting, Resume, ResumeVersion

    resume = Resume(title="默认简历", track="java_backend")
    db_session.add(resume)
    db_session.flush()

    rv = ResumeVersion(
        resume_id=resume.id,
        version_name="Java-AI后端校招版",
        structured_json=json.dumps(
            {
                "profile": {"name": "张同学", "title": "Java & AI 后端工程师", "summary": "熟悉高并发缓存与 RAG"},
                "skills": [{"id": "s1", "text": "Java / Spring Boot / Redis / MySQL / RAG"}],
                "projects": [
                    {
                        "id": "p1",
                        "organization": "企业知识库问答助手",
                        "role": "后端负责人",
                        "tech_stack": "FastAPI, LanceDB, Redis, MySQL",
                        "bullets": [{"id": "b1", "text": "实现 Parent-Child + RRF 混合检索，Top5 召回率提升至 92%"}],
                    }
                ],
                "experiences": [],
            },
            ensure_ascii=False,
        ),
    )
    job = JobPosting(
        title="后端开发工程师（AI 平台）",
        company="字节跳动",
        city="北京",
        salary_range="30-45K",
        jd_text="负责高并发微服务、Redis 分布式锁及 RAG 知识检索平台研发。",
    )
    db_session.add_all([rv, job])
    db_session.commit()
    db_session.refresh(rv)
    db_session.refresh(job)

    await api_client.post("/api/interview/knowledge/seed-starter")
    focus_kb = db_session.query(KnowledgeItem).filter(KnowledgeItem.track == "java_backend").first()
    return rv, job, focus_kb


async def _collect_sse(response) -> list[dict]:
    events = []
    async for raw_line in response.aiter_lines():
        if raw_line.startswith("data: "):
            events.append(json.loads(raw_line[6:]))
    return events


async def test_mock_interview_full_lifecycle_wrong_question_writeback_and_finish(api_client, db_session):
    rv, job, focus_kb = await _seed_resume_job_and_knowledge(api_client, db_session)
    assert focus_kb is not None
    focus_kb.mastery = "fuzzy"
    db_session.commit()

    start_resp = await api_client.post(
        "/api/interview/sessions",
        json={
            "resume_version_id": rv.id,
            "job_posting_id": job.id,
            "focus_knowledge_item_id": focus_kb.id,
            "track": "java_backend",
            "mode": "mixed",
            "style": "strict_bytedance",
        },
    )
    assert start_resp.status_code == 201
    session = start_resp.json()
    session_id = session["id"]
    assert session["current_stage"] == "fundamentals"
    assert session["status"] == "active"
    assert focus_kb.title in session["transcript"][0]["content"]

    async with api_client.stream(
        "POST",
        f"/api/interview/sessions/{session_id}/turn",
        json={"action": "hint"},
    ) as hint_stream:
        assert hint_stream.status_code == 200
        hint_events = await _collect_sse(hint_stream)
    hint_done = next(e for e in hint_events if e["type"] == "done")
    assert hint_done["is_hint"] is True

    async with api_client.stream(
        "POST",
        f"/api/interview/sessions/{session_id}/turn",
        json={"answer_text": "不太清楚，忘记了", "duration_sec": 8, "action": "answer"},
    ) as turn1_stream:
        assert turn1_stream.status_code == 200
        t1_events = await _collect_sse(turn1_stream)

    eval_evt = next(e for e in t1_events if e["type"] == "evaluation")
    assert eval_evt["turn"]["score"] < 70.0
    done_evt = next(e for e in t1_events if e["type"] == "done")
    updated_session = done_evt["session"]
    assert updated_session["current_stage"] == "fundamentals"
    assert len(updated_session["wrong_questions"]) >= 1

    refreshed_kb = (await api_client.get(f"/api/interview/knowledge/{focus_kb.id}")).json()
    assert refreshed_kb["mastery"] in ("unmastered", "fuzzy")

    wq_list = (await api_client.get("/api/interview/wrong-questions")).json()
    assert len(wq_list) >= 1
    dash_before_resolve = (await api_client.get("/api/core/dashboard/summary")).json()
    assert dash_before_resolve["knowledge_count"] == 200
    assert dash_before_resolve["wrong_question_count"] >= 1
    assert dash_before_resolve["interview_session_count"] >= 1

    wq_id = wq_list[0]["id"]
    wq_patch = await api_client.patch(
        f"/api/interview/wrong-questions/{wq_id}",
        json={"resolved": True, "increment_review": True},
    )
    assert wq_patch.status_code == 200
    assert wq_patch.json()["resolved"] is True
    assert wq_patch.json()["review_count"] == 1

    strong_answer = (
        "核心原理上我们采用多级并发保护：因为项目流量高并发写入容易冲突，"
        "所以我通过 Redis Lua 脚本加 Redisson WatchDog 原子执行，并且设置隔离边界和超时降级。"
        "比如 200 QPS 压测下耗时从 180ms 降低到 25ms，同时开启幂等防重和监控告警，避免内存溢出 OOM 与死锁。"
    )
    async with api_client.stream(
        "POST",
        f"/api/interview/sessions/{session_id}/turn",
        json={"answer_text": strong_answer, "duration_sec": 55, "action": "answer"},
    ) as turn2_stream:
        assert turn2_stream.status_code == 200
        t2_events = await _collect_sse(turn2_stream)
    t2_eval = next(e for e in t2_events if e["type"] == "evaluation")
    assert t2_eval["turn"]["score"] >= 70.0

    finish_resp = await api_client.post(f"/api/interview/sessions/{session_id}/finish")
    assert finish_resp.status_code == 200
    finished = finish_resp.json()
    assert finished["status"] == "completed"
    assert finished["current_stage"] == "wrap_up"
    assert finished["overall_score"] is not None
    assert "模拟面试复盘报告" in finished["summary_md"]

    sessions_list = (await api_client.get("/api/interview/sessions")).json()
    assert any(s["id"] == session_id for s in sessions_list)

    dash = (await api_client.get("/api/core/dashboard/summary")).json()
    assert dash["knowledge_count"] == 200
    assert dash["wrong_question_count"] == 0
    assert dash["interview_session_count"] >= 1


async def test_voice_tts_mocked_edge_tts_and_graceful_fallback(api_client):
    async def fake_synthesize(*_args, **_kwargs):
        return b"ID3-MOCK-MP3-BYTES", "audio/mpeg"

    with patch("app.interview.router.synthesize_tts_audio", side_effect=fake_synthesize):
        ok_resp = await api_client.post(
            "/api/interview/voice/tts",
            json={"text": "请讲讲 Redis 分布式锁的原理 [ref:12]"},
        )
    assert ok_resp.status_code == 200
    assert ok_resp.headers["content-type"].startswith("audio/mpeg")
    assert ok_resp.content == b"ID3-MOCK-MP3-BYTES"

    from app.interview.voice_service import VoiceServiceError

    with patch(
        "app.interview.router.synthesize_tts_audio",
        side_effect=VoiceServiceError("Edge-TTS 语音合成失败，已降级文字模式：offline"),
    ):
        err_resp = await api_client.post("/api/interview/voice/tts", json={"text": "测试降级"})
    assert err_resp.status_code == 503
    assert "已降级文字模式" in err_resp.json()["detail"]
