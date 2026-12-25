"""模拟面试全流程与语音合成（TTS）测试：覆盖面试会话开启、提示与答题 SSE 评估、低分错题自动入本、错题消解、复盘生成及 Edge-TTS 降级。

Mock/Fixture 策略：
- 预置简历、JD 与知识点后通过 api_client 驱动完整模拟面试回合。
- 使用 unittest.mock.patch 替换 synthesize_tts_audio，模拟正常返回 MP3 字节流与离线 503 降级文字模式。
"""

import json
from unittest.mock import patch

from app.core.models import KnowledgeItem


# 在隔离数据库中预置模拟面试所需的简历版本、目标岗位及 200 条初始知识点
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


# 解析 SSE 响应流中的所有 data 事件为字典列表
async def _collect_sse(response) -> list[dict]:
    events = []
    async for raw_line in response.aiter_lines():
        if raw_line.startswith("data: "):
            events.append(json.loads(raw_line[6:]))
    return events


# 验证模拟面试进行中不打断节奏（不即时打分）、结束面试时统一结合 RAG 打分沉淀错题、更新掌握度并生成复盘报告全链路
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

    # 面试进行中仅记录回答，不即时打分、不提前入错题本
    rec1_evt = next(e for e in t1_events if e["type"] == "answer_recorded")
    assert rec1_evt["turn"]["score"] is None
    done_evt = next(e for e in t1_events if e["type"] == "done")
    updated_session = done_evt["session"]
    assert updated_session["current_stage"] == "fundamentals"
    assert updated_session["overall_score"] is None
    assert len(updated_session["wrong_questions"]) == 0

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
    rec2_evt = next(e for e in t2_events if e["type"] == "answer_recorded")
    assert rec2_evt["turn"]["score"] is None

    # 整场结束时统一完成全部轮次评分、五维雷达计算、低分错题入本与复盘报告生成
    finish_resp = await api_client.post(f"/api/interview/sessions/{session_id}/finish")
    assert finish_resp.status_code == 200
    finished = finish_resp.json()
    assert finished["status"] == "completed"
    assert finished["current_stage"] == "wrap_up"
    assert finished["overall_score"] is not None
    assert "模拟面试复盘报告" in finished["summary_md"]
    cand_turns = [t for t in finished["transcript"] if t["role"] == "candidate"]
    assert len(cand_turns) == 2
    assert cand_turns[0]["score"] < 70.0
    assert cand_turns[1]["score"] >= 70.0
    assert len(finished["wrong_questions"]) >= 1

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

    sessions_list = (await api_client.get("/api/interview/sessions")).json()
    assert any(s["id"] == session_id for s in sessions_list)

    dash = (await api_client.get("/api/core/dashboard/summary")).json()
    assert dash["knowledge_count"] == 200
    assert dash["wrong_question_count"] == 0
    assert dash["interview_session_count"] >= 1


# 验证 TTS 接口成功合成 MP3 音频流，以及合成异常时返回 503 提示前端降级为文字模式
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


# 验证本地 WAV 解码与重采样（16kHz 单声道与 48kHz 双声道）以及非法音频报错
def test_decode_wav_pcm_bytes_and_invalid_input():
    import io
    import wave
    import numpy as np
    import pytest
    from app.interview.voice_service import VoiceServiceError, decode_wav_pcm_bytes

    def _make_wav(sr: int, ch: int, frames: int) -> bytes:
        buf = io.BytesIO()
        with wave.open(buf, "wb") as wf:
            wf.setnchannels(ch)
            wf.setsampwidth(2)
            wf.setframerate(sr)
            t = np.arange(frames, dtype=np.float32) / float(sr)
            tone = (np.sin(2.0 * np.pi * 440.0 * t) * 16000.0).astype(np.int16)
            data = np.column_stack([tone] * ch).reshape(-1) if ch > 1 else tone
            wf.writeframes(data.tobytes())
        return buf.getvalue()

    pcm16, sr16 = decode_wav_pcm_bytes(_make_wav(16000, 1, 1600))
    assert sr16 == 16000
    assert pcm16.shape == (1600,)
    assert pcm16.dtype == np.float32

    pcm48, sr48 = decode_wav_pcm_bytes(_make_wav(48000, 2, 4800))
    assert sr48 == 16000
    assert abs(pcm48.shape[0] - 1600) <= 2

    with pytest.raises(VoiceServiceError):
        decode_wav_pcm_bytes(b"not-a-valid-wav")


# 验证语音运行状态查询接口、英文技术词发音规范化/STT纠偏及本地引擎路由
async def test_voice_status_and_local_sherpa_stt_route(api_client):
    import wave
    import io
    import numpy as np
    from app.interview.voice_service import (
        _encode_float_pcm_to_wav_bytes,
        _normalize_tech_english_for_tts,
        _postprocess_tech_stt_text,
    )

    # 验证程序员英文技术词不会留给词表 OOV 跳过，且高频中文谐音会被纠偏为规范术语
    norm_tts = _normalize_tech_english_for_tts("说说 SpringBoot、Redis、MySQL、DB 和 JVM", {"java", "spring", "boot", "read", "is", "my"})
    assert "spring boot" in norm_tts
    assert "read is" in norm_tts
    assert "my s q l" in norm_tts
    assert "d b" in norm_tts
    assert "j v m" in norm_tts

    assert "Redis" in _postprocess_tech_stt_text("我用了瑞迪斯和麦塞克做缓存")
    assert "MySQL" in _postprocess_tech_stt_text("我用了瑞迪斯和麦塞克做缓存")
    assert "RAG" in _postprocess_tech_stt_text("项目里做了 rag 混合检索")

    wav_bytes = _encode_float_pcm_to_wav_bytes(np.zeros(2400, dtype=np.float32), 24000)
    with wave.open(io.BytesIO(wav_bytes), "rb") as wf:
        assert wf.getnchannels() == 1
        assert wf.getsampwidth() == 2
        assert wf.getframerate() == 24000
        assert wf.getnframes() == 2400

    status_resp = await api_client.get("/api/interview/voice/status")
    assert status_resp.status_code == 200
    st = status_resp.json()
    assert st["stt_provider"] == "local_whisper"
    assert st["tts_provider"] == "local_sherpa"
    assert "local_sherpa_installed" in st
    assert "local_sherpa_model_ready" in st
    assert "local_whisper_installed" in st
    assert "local_whisper_model_ready" in st
    assert "local_sherpa_tts_ready" in st
    assert "local_sherpa_tts_engine" in st

    with patch(
        "app.interview.voice_service.transcribe_wav_with_whisper_sync",
        return_value="我们在高并发场景下用了 Redis 分布式锁。",
    ), patch(
        "app.interview.voice_service.transcribe_wav_with_sherpa_sync",
        return_value="我们在高并发场景下用了 Redis 分布式锁。",
    ):
        stt_resp = await api_client.post(
            "/api/interview/voice/stt",
            files={"file": ("speech.wav", b"RIFF-FAKE-WAV-BYTES", "audio/wav")},
            data={"prompt_hint": "Java Redis MySQL"},
        )
    assert stt_resp.status_code == 200
    assert stt_resp.json()["text"] == "我们在高并发场景下用了 Redis 分布式锁。"

    with patch(
        "app.interview.voice_service.synthesize_wav_with_sherpa_sync",
        return_value=wav_bytes,
    ):
        tts_resp = await api_client.post(
            "/api/interview/voice/tts",
            json={"text": "你好，欢迎参加模拟面试。[1]"},
        )
    assert tts_resp.status_code == 200
    assert tts_resp.headers["content-type"].startswith("audio/wav")
    assert tts_resp.content == wav_bytes
