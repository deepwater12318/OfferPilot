import json
import pymupdf as fitz

from app.core.ai_service import AIServiceError
from app.resume.agent import QUICK_ACTION_PROMPTS, extract_diff_proposal
from app.resume.router import get_ai_service_dep


class MockStreamingAI:
    def __init__(self) -> None:
        self.last_stream_messages: list[dict[str, str]] = []

    async def chat_completion(self, messages, *, tier="primary", temperature=0.3, response_format=None):
        return json.dumps(
            {
                "profile": {"name": "林宇", "title": "Java 后端工程师"},
                "education": [],
                "skills": [{"block_id": "s1", "text": "Java / Redis / Kafka"}],
                "experiences": [],
                "projects": [
                    {
                        "block_id": "p1",
                        "organization": "秒杀系统",
                        "role": "后端",
                        "period": "2024",
                        "tech_stack": "Redis",
                        "bullets": [{"block_id": "p1_b1", "text": "负责秒杀开发，提升了性能。"}],
                    }
                ],
                "awards": [],
            },
            ensure_ascii=False,
        )

    async def stream_chat_completion(self, messages, *, tier="primary", temperature=0.3):
        self.last_stream_messages = messages
        chunks = [
            "建议补充并发 QPS 与防超卖机制。\n",
            "```diff_proposal\n",
            json.dumps(
                {
                    "proposed_text": "主导秒杀链路重构，基于 Redis Lua + Kafka 实现峰值 8500 QPS、0 超卖。",
                    "reason": "使用 STAR 法则量化并发收益",
                },
                ensure_ascii=False,
            ),
            "\n```",
        ]
        for ch in chunks:
            yield ch


class InterruptingStreamingAI(MockStreamingAI):
    async def stream_chat_completion(self, messages, *, tier="primary", temperature=0.3):
        yield "已完成部分诊断："
        yield "建议补充量化指标。"
        raise RuntimeError("secret internal trace: C:\\Users\\secret\\db.sqlite")


class AIServiceErrorStreamingAI(MockStreamingAI):
    async def stream_chat_completion(self, messages, *, tier="primary", temperature=0.3):
        yield "先保留这段分析："
        raise AIServiceError("LLM 流式请求失败: 上游超时 504")


def _sample_pdf_bytes() -> bytes:
    doc = fitz.open()
    p = doc.new_page()
    p.insert_text((50, 70), "林宇 Java 后端", fontsize=14, fontname="china-s")
    p.insert_text((50, 110), "负责秒杀开发，提升了性能。", fontsize=11, fontname="china-s")
    data = doc.tobytes()
    doc.close()
    return data


async def test_resume_upload_and_agent_sse_diff_proposal(api_client):
    app = api_client._transport.app
    mock_ai = MockStreamingAI()
    app.dependency_overrides[get_ai_service_dep] = lambda: mock_ai

    up = await api_client.post(
        "/api/resume/upload",
        files={"file": ("linyu.pdf", _sample_pdf_bytes(), "application/pdf")},
        data={"track": "java_backend"},
    )
    assert up.status_code == 201
    version_id = up.json()["id"]

    job_resp = await api_client.post(
        "/api/core/jobs",
        json={
            "company": "字节跳动",
            "title": "Java+AI 后端",
            "jd_text": "熟悉 Redis、Kafka、RAG、LangChain",
            "track": "java_backend",
        },
    )
    assert job_resp.status_code == 201
    job_id = job_resp.json()["id"]

    events = []
    async with api_client.stream(
        "POST",
        f"/api/resume/versions/{version_id}/agent/chat",
        json={
            "selected_block_id": "p1_b1",
            "selected_text": "负责秒杀开发，提升了性能。",
            "instruction": "按 STAR 法则量化改写",
            "quick_action": "star_quantify",
            "job_posting_id": job_id,
        },
    ) as resp:
        assert resp.status_code == 200
        assert "text/event-stream" in resp.headers.get("content-type", "")
        async for line in resp.aiter_lines():
            if line.startswith("data:"):
                events.append(json.loads(line[5:].strip()))

    event_types = [e["type"] for e in events]
    assert "delta" in event_types
    assert "diff_proposal" in event_types
    assert event_types[-1] == "done"

    proposal = next(e for e in events if e["type"] == "diff_proposal")["proposal"]
    assert proposal["block_id"] == "p1_b1"
    assert proposal["original_text"] == "负责秒杀开发，提升了性能。"
    assert "8500" in proposal["proposed_text"]
    assert proposal["reason"] == "使用 STAR 法则量化并发收益"

    done_event = events[-1]
    assert "diff_proposal" not in done_event["clean_reply"]
    assert "建议补充并发 QPS 与防超卖机制。" in done_event["clean_reply"]

    user_prompt = mock_ai.last_stream_messages[1]["content"]
    assert "RAG" in user_prompt
    assert "LangChain" in user_prompt
    assert QUICK_ACTION_PROMPTS["star_quantify"] in user_prompt
    assert "【简历完整结构摘要】" in user_prompt
    assert "林宇" in user_prompt
    assert "Java / Redis / Kafka" in user_prompt
    assert "p1_b1" in user_prompt


async def test_agent_chat_falls_back_to_bound_job_id_when_job_posting_id_omitted(api_client):
    app = api_client._transport.app
    mock_ai = MockStreamingAI()
    app.dependency_overrides[get_ai_service_dep] = lambda: mock_ai

    up = await api_client.post(
        "/api/resume/upload",
        files={"file": ("linyu.pdf", _sample_pdf_bytes(), "application/pdf")},
        data={"track": "java_backend"},
    )
    assert up.status_code == 201
    version_id = up.json()["id"]

    job_resp = await api_client.post(
        "/api/core/jobs",
        json={
            "company": "腾讯",
            "title": "AI 平台后端",
            "jd_text": "负责高可用 Milvus 向量检索与 vLLM 推理服务调度",
            "track": "ai_app",
        },
    )
    assert job_resp.status_code == 201
    job_id = job_resp.json()["id"]

    bind_resp = await api_client.patch(
        f"/api/resume/versions/{version_id}",
        json={"bound_job_id": job_id},
    )
    assert bind_resp.status_code == 200

    events = []
    async with api_client.stream(
        "POST",
        f"/api/resume/versions/{version_id}/agent/chat",
        json={
            "selected_block_id": "p1_b1",
            "selected_text": "负责秒杀开发，提升了性能。",
            "instruction": "贴合目标岗位",
            "quick_action": "match_jd",
        },
    ) as resp:
        assert resp.status_code == 200
        async for line in resp.aiter_lines():
            if line.startswith("data:"):
                events.append(json.loads(line[5:].strip()))

    assert events[-1]["type"] == "done"
    user_prompt = mock_ai.last_stream_messages[1]["content"]
    assert "Milvus" in user_prompt
    assert "vLLM" in user_prompt
    assert QUICK_ACTION_PROMPTS["match_jd"] in user_prompt


async def test_agent_sse_ai_service_error_preserves_partial_content_and_message(api_client):
    app = api_client._transport.app
    app.dependency_overrides[get_ai_service_dep] = lambda: MockStreamingAI()

    up = await api_client.post(
        "/api/resume/upload",
        files={"file": ("linyu.pdf", _sample_pdf_bytes(), "application/pdf")},
        data={"track": "java_backend"},
    )
    assert up.status_code == 201
    version_id = up.json()["id"]

    app.dependency_overrides[get_ai_service_dep] = lambda: AIServiceErrorStreamingAI()

    events = []
    async with api_client.stream(
        "POST",
        f"/api/resume/versions/{version_id}/agent/chat",
        json={
            "selected_block_id": "p1_b1",
            "selected_text": "负责秒杀开发，提升了性能。",
            "instruction": "精修一下",
        },
    ) as resp:
        assert resp.status_code == 200
        async for line in resp.aiter_lines():
            if line.startswith("data:"):
                events.append(json.loads(line[5:].strip()))

    assert [e["type"] for e in events] == ["delta", "error"]
    err = events[-1]
    assert err["partial_content"] == "先保留这段分析："
    assert err["message"] == "LLM 流式请求失败: 上游超时 504"


async def test_agent_sse_stream_interruption_preserves_partial_content_without_leaking_internals(api_client):
    app = api_client._transport.app
    mock_ai = MockStreamingAI()
    app.dependency_overrides[get_ai_service_dep] = lambda: mock_ai

    up = await api_client.post(
        "/api/resume/upload",
        files={"file": ("linyu.pdf", _sample_pdf_bytes(), "application/pdf")},
        data={"track": "java_backend"},
    )
    assert up.status_code == 201
    version_id = up.json()["id"]

    app.dependency_overrides[get_ai_service_dep] = lambda: InterruptingStreamingAI()

    events = []
    async with api_client.stream(
        "POST",
        f"/api/resume/versions/{version_id}/agent/chat",
        json={
            "selected_block_id": "p1_b1",
            "selected_text": "负责秒杀开发，提升了性能。",
            "instruction": "精修一下",
        },
    ) as resp:
        assert resp.status_code == 200
        async for line in resp.aiter_lines():
            if line.startswith("data:"):
                events.append(json.loads(line[5:].strip()))

    assert [e["type"] for e in events] == ["delta", "delta", "error"]
    err = events[-1]
    assert err["partial_content"] == "已完成部分诊断：建议补充量化指标。"
    assert err["message"]
    assert "db.sqlite" not in err["message"]
    assert "C:\\Users" not in err["message"]


async def test_resume_routes_lifecycle_and_page_bg_validation(api_client):
    app = api_client._transport.app
    app.dependency_overrides[get_ai_service_dep] = lambda: MockStreamingAI()

    up = await api_client.post(
        "/api/resume/upload",
        files={"file": ("linyu.pdf", _sample_pdf_bytes(), "application/pdf")},
        data={"track": "java_backend"},
    )
    assert up.status_code == 201
    v1_id = up.json()["id"]

    # List & get versions
    list_resp = await api_client.get("/api/resume/versions")
    assert list_resp.status_code == 200
    assert len(list_resp.json()) == 1

    get_resp = await api_client.get(f"/api/resume/versions/{v1_id}")
    assert get_resp.status_code == 200
    assert get_resp.json()["version_name"] == "linyu_v1"

    missing_resp = await api_client.get("/api/resume/versions/99999")
    assert missing_resp.status_code == 404

    # Fork version
    fork_resp = await api_client.post(
        f"/api/resume/versions/{v1_id}/fork",
        json={"version_name": "linyu_ai", "template_id": "dual_column_tech"},
    )
    assert fork_resp.status_code == 201
    v2_id = fork_resp.json()["id"]
    assert v2_id != v1_id
    assert fork_resp.json()["template_id"] == "dual_column_tech"

    # Bind JD & update meta
    job_resp = await api_client.post(
        "/api/core/jobs",
        json={
            "company": "阿里云",
            "title": "AI 工程",
            "jd_text": "要求熟悉 Java、Redis、RAG、LangGraph",
            "track": "ai_app",
        },
    )
    assert job_resp.status_code == 201
    job_id = job_resp.json()["id"]

    patch_meta = await api_client.patch(
        f"/api/resume/versions/{v1_id}",
        json={"version_name": "linyu_v1_renamed", "bound_job_id": job_id},
    )
    assert patch_meta.status_code == 200
    assert patch_meta.json()["version_name"] == "linyu_v1_renamed"
    assert "RAG" in patch_meta.json()["missing_keywords"]
    assert "LangGraph" in patch_meta.json()["missing_keywords"]

    # Block update with snapshot + list snapshots + restore
    patch_block = await api_client.patch(
        f"/api/resume/versions/{v1_id}/block",
        json={
            "block_id": "p1_b1",
            "new_text": "主导秒杀系统重构，峰值 8500 QPS。",
            "mode": "template",
            "create_snapshot": True,
            "change_summary": "采纳量化改写",
        },
    )
    assert patch_block.status_code == 200
    assert "8500" in patch_block.json()["structured_data"]["projects"][0]["bullets"][0]["text"]

    snaps_resp = await api_client.get(f"/api/resume/versions/{v1_id}/snapshots")
    assert snaps_resp.status_code == 200
    snaps = snaps_resp.json()
    assert len(snaps) == 1
    assert snaps[0]["change_summary"] == "采纳量化改写"

    restore_resp = await api_client.post(
        f"/api/resume/versions/{v1_id}/snapshots/{snaps[0]['id']}/restore"
    )
    assert restore_resp.status_code == 200
    assert (
        restore_resp.json()["structured_data"]["projects"][0]["bullets"][0]["text"]
        == "负责秒杀开发，提升了性能。"
    )

    # Page background image endpoint & negative index guard
    bg_ok = await api_client.get(f"/api/resume/versions/{v1_id}/page-bg/0")
    assert bg_ok.status_code == 200
    assert bg_ok.headers.get("content-type") == "image/png"
    assert bg_ok.content.startswith(b"\x89PNG")

    bg_neg = await api_client.get(f"/api/resume/versions/{v1_id}/page-bg/-1")
    assert bg_neg.status_code == 400

    bg_missing_page = await api_client.get(f"/api/resume/versions/{v1_id}/page-bg/99")
    assert bg_missing_page.status_code == 404

    bg_missing_ver = await api_client.get("/api/resume/versions/99999/page-bg/0")
    assert bg_missing_ver.status_code == 404

    # Agent chat on nonexistent version returns 404
    agent_missing = await api_client.post(
        "/api/resume/versions/99999/agent/chat",
        json={
            "selected_block_id": "p1_b1",
            "selected_text": "test",
            "instruction": "test",
        },
    )
    assert agent_missing.status_code == 404


def test_extract_diff_proposal_rejects_null_fields_and_preserves_valid_strings():
    null_proposed = '```diff_proposal\n{"proposed_text": null, "reason": null}\n```'
    assert extract_diff_proposal(null_proposed, "p1_b1", "原文") is None

    null_reason = '```diff_proposal\n{"proposed_text": "重构秒杀链路至 8500 QPS", "reason": null}\n```'
    proposal = extract_diff_proposal(null_reason, "p1_b1", "原文")
    assert proposal is not None
    assert proposal.proposed_text == "重构秒杀链路至 8500 QPS"
    assert proposal.reason == ""
