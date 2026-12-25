"""简历路由与 AI 精修 Agent SSE 测试：覆盖流式改写建议提取、绑定 JD 上下文回退、流中断容错、版本生命周期、原图按需补全、框选合并、重解析、撤销与级联删除。

Mock/Fixture 策略：
- 通过 FastAPI dependency_overrides 分别注入 MockStreamingAI、InterruptingStreamingAI、AIServiceErrorStreamingAI 与 FailingParseAI 模拟正常、断流、上游报错及解析降级场景。
"""

import json
import pymupdf as fitz

from app.core.ai_service import AIServiceError
from app.resume.agent import QUICK_ACTION_PROMPTS, extract_diff_proposal
from app.resume.router import get_ai_service_dep


# 模拟流式 AI：记录收到的 Prompt 上下文，并分段输出分析文本与 diff_proposal 代码块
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


# 验证上传简历后发起 Agent 流式对话能正确拼装全简历摘要与 JD 缺失词上下文，并下发 delta、diff_proposal 与 clean_reply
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


# 验证 Agent 请求未显式传递 job_posting_id 时，自动回退读取当前简历版本已绑定的目标岗位 JD 上下文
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


# 验证流式输出中途遇到 AIServiceError 时，SSE error 事件会保留已输出的部分内容并透传上游错误提示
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


# 验证流式生成遇到未知内部异常中断时，保留已输出片段且向前端屏蔽本地文件路径等敏感堆栈信息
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


# 验证简历版本查询、Fork 派生、绑定 JD、块编辑与快照回滚，以及页底图接口的越界和不存在版本校验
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


# 验证 diff_proposal 解析器会拒绝 proposed_text 为 null 的无效建议，并对 reason 为 null 做空字符串兼容
def test_extract_diff_proposal_rejects_null_fields_and_preserves_valid_strings():
    null_proposed = '```diff_proposal\n{"proposed_text": null, "reason": null}\n```'
    assert extract_diff_proposal(null_proposed, "p1_b1", "原文") is None

    null_reason = '```diff_proposal\n{"proposed_text": "重构秒杀链路至 8500 QPS", "reason": null}\n```'
    proposal = extract_diff_proposal(null_reason, "p1_b1", "原文")
    assert proposal is not None
    assert proposal.proposed_text == "重构秒杀链路至 8500 QPS"
    assert proposal.reason == ""


class FailingParseAI(MockStreamingAI):
    async def chat_completion(self, messages, *, tier="primary", temperature=0.3, response_format=None):
        raise AIServiceError("LLM 请求失败: HTTP 401")


# 验证缺失原图文件时 orig-page 接口能从 source.pdf 按需补生成 PNG、多块区域合并以及 AI 修复后重解析清除警告
async def test_orig_page_on_demand_and_region_blocks_and_reparse_endpoints(api_client):
    app = api_client._transport.app
    app.dependency_overrides[get_ai_service_dep] = lambda: FailingParseAI()

    up = await api_client.post(
        "/api/resume/upload",
        files={"file": ("linyu_legacy.pdf", _sample_pdf_bytes(), "application/pdf")},
        data={"track": "java_backend"},
    )
    assert up.status_code == 201
    body = up.json()
    vid = body["id"]
    rid = body["resume_id"]
    assert "HTTP 401" in body["parse_warning"]
    assert "AI 重新解析" in body["parse_warning"]

    # Simulate legacy upload where orig_page_0.png did not exist yet on disk
    orig_img_path = app.state.settings.uploads_dir / f"resume_{rid}" / "pages" / "orig_page_0.png"
    assert orig_img_path.exists()
    orig_img_path.unlink()
    assert not orig_img_path.exists()

    # GET /orig-page/0 auto-generates from source.pdf on demand and serves valid PNG
    orig_resp = await api_client.get(f"/api/resume/versions/{vid}/orig-page/0")
    assert orig_resp.status_code == 200
    assert orig_resp.headers.get("content-type") == "image/png"
    assert orig_resp.content.startswith(b"\x89PNG")
    assert orig_img_path.exists()

    assert (await api_client.get(f"/api/resume/versions/{vid}/orig-page/-1")).status_code == 400
    assert (await api_client.get(f"/api/resume/versions/{vid}/orig-page/99")).status_code == 404

    # PATCH /blocks merges multi-block region in original_style mode
    blocks = body["original_layout"]["pages"][0]["blocks"]
    assert len(blocks) >= 2
    b0_id, b1_id = blocks[0]["block_id"], blocks[1]["block_id"]
    region_resp = await api_client.patch(
        f"/api/resume/versions/{vid}/blocks",
        json={
            "block_ids": [b0_id, b1_id],
            "new_text": "合并精修后的多行内容",
            "mode": "original_style",
            "create_snapshot": True,
            "change_summary": "框选区域合并",
        },
    )
    assert region_resp.status_code == 200
    updated_blocks = region_resp.json()["original_layout"]["pages"][0]["blocks"]
    u0 = next(b for b in updated_blocks if b["block_id"] == b0_id)
    u1 = next(b for b in updated_blocks if b["block_id"] == b1_id)
    assert u0["edited"] is True and u0["hidden"] is False and u0["text"] == "合并精修后的多行内容"
    assert u1["hidden"] is True and u1["edited"] is True

    # POST /reparse with working AI refreshes structured_data, resets layout, clears parse_warning
    app.dependency_overrides[get_ai_service_dep] = lambda: MockStreamingAI()
    reparse_resp = await api_client.post(f"/api/resume/versions/{vid}/reparse")
    assert reparse_resp.status_code == 200
    reparsed = reparse_resp.json()
    assert reparsed["parse_warning"] == ""
    assert reparsed["structured_data"]["profile"]["name"] == "林宇"
    assert all(not b["edited"] and not b["hidden"] for b in reparsed["original_layout"]["pages"][0]["blocks"])

    snaps = (await api_client.get(f"/api/resume/versions/{vid}/snapshots")).json()
    assert len(snaps) == 2
    assert any("AI 重新解析" in s["change_summary"] for s in snaps)


# 验证连续多次编辑后的逐步 undo、合并块单块还原 revert，以及删除非末版本保留源文件与删除末版本清理磁盘目录
async def test_delete_undo_and_revert_original_block_endpoints(api_client):
    app = api_client._transport.app
    app.dependency_overrides[get_ai_service_dep] = lambda: MockStreamingAI()

    up = await api_client.post(
        "/api/resume/upload",
        files={"file": ("undo_del.pdf", _sample_pdf_bytes(), "application/pdf")},
        data={"track": "java_backend"},
    )
    assert up.status_code == 201
    v1 = up.json()
    v1_id = v1["id"]
    rid = v1["resume_id"]
    upload_dir = app.state.settings.uploads_dir / f"resume_{rid}"
    assert (upload_dir / "source.pdf").exists()

    # Fork a second version
    fork = await api_client.post(
        f"/api/resume/versions/{v1_id}/fork",
        json={"version_name": "undo_del_v2"},
    )
    assert fork.status_code == 201
    v2_id = fork.json()["id"]

    # Switch v1 to original_style and make two sequential edits -> 2 snapshots
    await api_client.patch(f"/api/resume/versions/{v1_id}", json={"render_mode": "original_style"})
    b0 = v1["original_layout"]["pages"][0]["blocks"][0]
    b1 = v1["original_layout"]["pages"][0]["blocks"][1]

    e1 = await api_client.patch(
        f"/api/resume/versions/{v1_id}/block",
        json={
            "block_id": b0["block_id"],
            "new_text": "第一次修改内容",
            "mode": "original_style",
            "create_snapshot": True,
        },
    )
    assert e1.status_code == 200
    e2 = await api_client.patch(
        f"/api/resume/versions/{v1_id}/block",
        json={
            "block_id": b0["block_id"],
            "new_text": "第二次修改内容",
            "mode": "original_style",
            "create_snapshot": True,
        },
    )
    assert e2.status_code == 200
    assert len((await api_client.get(f"/api/resume/versions/{v1_id}/snapshots")).json()) == 2

    # Undo step 1 -> back to first edit, 1 snapshot remaining
    u1 = await api_client.post(f"/api/resume/versions/{v1_id}/undo")
    assert u1.status_code == 200
    u1_blk = next(b for b in u1.json()["original_layout"]["pages"][0]["blocks"] if b["block_id"] == b0["block_id"])
    assert u1_blk["text"] == "第一次修改内容"
    assert len((await api_client.get(f"/api/resume/versions/{v1_id}/snapshots")).json()) == 1

    # Undo step 2 -> back to pristine untouched block, 0 snapshots remaining
    u2 = await api_client.post(f"/api/resume/versions/{v1_id}/undo")
    assert u2.status_code == 200
    u2_blk = next(b for b in u2.json()["original_layout"]["pages"][0]["blocks"] if b["block_id"] == b0["block_id"])
    assert u2_blk["text"] == b0["text"] and u2_blk["edited"] is False
    assert len((await api_client.get(f"/api/resume/versions/{v1_id}/snapshots")).json()) == 0

    # Undo when empty -> 404
    u_empty = await api_client.post(f"/api/resume/versions/{v1_id}/undo")
    assert u_empty.status_code == 404

    # Marquee-merge two blocks then revert primary block -> restores both and creates undo snapshot
    merged = await api_client.patch(
        f"/api/resume/versions/{v1_id}/blocks",
        json={
            "block_ids": [b0["block_id"], b1["block_id"]],
            "new_text": "合并后的段落",
            "mode": "original_style",
            "create_snapshot": True,
        },
    )
    assert merged.status_code == 200
    reverted = await api_client.post(
        f"/api/resume/versions/{v1_id}/blocks/{b0['block_id']}/revert"
    )
    assert reverted.status_code == 200
    rev_blocks = reverted.json()["original_layout"]["pages"][0]["blocks"]
    r0 = next(b for b in rev_blocks if b["block_id"] == b0["block_id"])
    r1 = next(b for b in rev_blocks if b["block_id"] == b1["block_id"])
    assert r0["edited"] is False and r0["text"] == b0["text"] and r0["height"] == b0["height"]
    assert r1["edited"] is False and r1["hidden"] is False and r1["text"] == b1["text"]

    # Deleting v2 keeps v1 and source.pdf on disk
    del_v2 = await api_client.delete(f"/api/resume/versions/{v2_id}")
    assert del_v2.status_code == 204
    assert (upload_dir / "source.pdf").exists()
    assert (await api_client.get(f"/api/resume/versions/{v1_id}")).status_code == 200

    # Deleting last version v1 removes uploads/resume_{rid} directory too
    del_v1 = await api_client.delete(f"/api/resume/versions/{v1_id}")
    assert del_v1.status_code == 204
    assert not upload_dir.exists()
    assert (await api_client.delete(f"/api/resume/versions/{v1_id}")).status_code == 404
