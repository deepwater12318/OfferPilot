"""Phase 0 ~ Phase 1 端到端全链路测试：覆盖 AI 配置、JD 录入、简历上传解析、Agent 流式改写、快照回滚、双模式导出、版本 Fork 与数据备份。

Mock/Fixture 策略：
- 复用 conftest.py 的 api_client 提供真实 SQLite 持久化与临时目录。
- 通过 FastAPI dependency_overrides 注入 FullLifecycleMockAI，模拟简历结构化解析及 SSE diff_proposal 输出。
"""

import io
import json
import zipfile
import docx
import pymupdf as fitz

from app.resume.router import get_ai_service_dep


# 模拟全生命周期 AI 响应：chat_completion 返回结构化简历 JSON，stream_chat_completion 输出 SSE 改写建议
class FullLifecycleMockAI:
    async def chat_completion(self, messages, *, tier="primary", temperature=0.3, response_format=None):
        return json.dumps(
            {
                "profile": {"name": "林宇", "title": "Java 后端 / AI 应用开发工程师", "location": "北京"},
                "education": [],
                "skills": [{"block_id": "s1", "text": "Java / Spring Boot / MySQL / Redis"}],
                "experiences": [],
                "projects": [
                    {
                        "block_id": "p1",
                        "organization": "高并发秒杀系统",
                        "role": "核心后端",
                        "period": "2024.03-2024.09",
                        "tech_stack": "Redis / Kafka",
                        "bullets": [{"block_id": "p1_b1", "text": "负责秒杀系统开发。"}],
                    }
                ],
                "awards": [],
            },
            ensure_ascii=False,
        )

    async def stream_chat_completion(self, messages, *, tier="primary", temperature=0.3):
        yield "建议量化并发指标。\n```diff_proposal\n"
        yield json.dumps({"proposed_text": "基于 Redis Lua + Kafka 实现 8500 QPS、0 超卖。", "reason": "STAR 量化"}, ensure_ascii=False)
        yield "\n```"


def _make_docx_bytes() -> bytes:
    buf = io.BytesIO()
    d = docx.Document()
    d.add_paragraph("林宇 · Java 后端工程师")
    d.add_paragraph("负责秒杀系统开发。")
    d.save(buf)
    return buf.getvalue()


# 验证从系统配置、岗位创建、DOCX 简历解析与 JD 缺失词分析，到 Agent 改写回滚、导出 PDF/PNG、派生版本及 ZIP 备份的完整闭环
async def test_phase0_phase1_full_lifecycle(api_client):
    app = api_client._transport.app
    app.dependency_overrides[get_ai_service_dep] = lambda: FullLifecycleMockAI()

    # 1. Save AI config & verify health
    cfg = await api_client.put(
        "/api/core/ai-config",
        json={"preset_name": "deepseek", "base_url": "https://api.deepseek.com/v1", "api_key": "sk-e2e-123456"},
    )
    assert cfg.status_code == 200
    assert (await api_client.get("/api/core/health")).status_code == 200

    # 2. Add target JD
    job = await api_client.post(
        "/api/core/jobs",
        json={"company": "字节跳动", "title": "Java+AI 后端", "jd_text": "需要 Java、Redis、Kafka、RAG、Agent"},
    )
    assert job.status_code == 201
    job_id = job.json()["id"]

    # 3. Upload DOCX -> bind JD -> check missing keywords
    up = await api_client.post(
        "/api/resume/upload",
        files={"file": ("linyu.docx", _make_docx_bytes(), "application/vnd.openxmlformats-officedocument.wordprocessingml.document")},
        data={"track": "java_backend"},
    )
    assert up.status_code == 201
    vid = up.json()["id"]

    bound = await api_client.patch(f"/api/resume/versions/{vid}", json={"bound_job_id": job_id})
    assert "RAG" in bound.json()["missing_keywords"]

    # 4. Stream Agent SSE diff proposal, accept diff & verify snapshot rollback
    chat_res = await api_client.post(
        f"/api/resume/versions/{vid}/agent/chat",
        json={
            "selected_block_id": "p1_b1",
            "selected_text": "负责秒杀系统开发。",
            "instruction": "请按 STAR 法则量化并发指标",
            "quick_action": "star_quantify",
            "job_posting_id": job_id,
        },
    )
    assert chat_res.status_code == 200
    sse_events = [
        json.loads(line[6:])
        for line in chat_res.text.splitlines()
        if line.startswith("data: ")
    ]
    diff_events = [e for e in sse_events if e.get("type") == "diff_proposal"]
    assert len(diff_events) == 1
    proposed_text = diff_events[0]["proposal"]["proposed_text"]
    assert "8500 QPS" in proposed_text

    edited = await api_client.patch(
        f"/api/resume/versions/{vid}/block",
        json={
            "block_id": "p1_b1",
            "new_text": proposed_text,
            "mode": "template",
            "create_snapshot": True,
            "change_summary": "采纳 STAR 量化",
        },
    )
    assert "8500" in edited.json()["structured_data"]["projects"][0]["bullets"][0]["text"]
    snaps = (await api_client.get(f"/api/resume/versions/{vid}/snapshots")).json()
    assert len(snaps) == 1
    sid = snaps[0]["id"]

    restored = await api_client.post(f"/api/resume/versions/{vid}/snapshots/{sid}/restore")
    assert restored.status_code == 200
    assert restored.json()["structured_data"]["projects"][0]["bullets"][0]["text"] == "负责秒杀系统开发。"

    re_applied = await api_client.patch(
        f"/api/resume/versions/{vid}/block",
        json={
            "block_id": "p1_b1",
            "new_text": proposed_text,
            "mode": "template",
            "create_snapshot": False,
        },
    )
    assert "8500" in re_applied.json()["structured_data"]["projects"][0]["bullets"][0]["text"]

    # 5. Switch to original_style mode on DOCX, edit original block, export PDF (fallback graceful) & PNG
    await api_client.patch(f"/api/resume/versions/{vid}", json={"render_mode": "original_style"})
    orig_edit = await api_client.patch(
        f"/api/resume/versions/{vid}/block",
        json={"block_id": "docx_p1", "new_text": "主导高并发秒杀重构，峰值 QPS 8500。", "mode": "original_style"},
    )
    assert orig_edit.status_code == 200

    pdf_res = await api_client.post(f"/api/resume/versions/{vid}/export", json={"format": "pdf"})
    assert pdf_res.status_code == 200
    pdf_dl = await api_client.get(f"/api/resume/versions/{vid}/download/pdf")
    assert pdf_dl.status_code == 200
    assert pdf_dl.content.startswith(b"%PDF")
    with fitz.open(stream=pdf_dl.content, filetype="pdf") as pdf_doc:
        assert len(pdf_doc) >= 1

    png_res = await api_client.post(f"/api/resume/versions/{vid}/export", json={"format": "png"})
    assert png_res.status_code == 200
    png_dl = await api_client.get(f"/api/resume/versions/{vid}/download/png")
    assert png_dl.status_code == 200
    assert png_dl.content.startswith(b"\x89PNG")

    # 6. Dashboard summary & backup zip
    summary = (await api_client.get("/api/core/dashboard/summary")).json()
    assert summary["resume_version_count"] == 1
    assert summary["job_count"] == 1
    assert summary["recent_versions"][0]["has_exported_image"] is True

    # 7. Fork version & verify independent version count
    fork_res = await api_client.post(
        f"/api/resume/versions/{vid}/fork",
        json={"version_name": "字节跳动_高并发定制版", "template_id": "compact_single"},
    )
    assert fork_res.status_code == 201
    assert fork_res.json()["version_name"] == "字节跳动_高并发定制版"
    assert fork_res.json()["template_id"] == "compact_single"

    summary_after_fork = (await api_client.get("/api/core/dashboard/summary")).json()
    assert summary_after_fork["resume_version_count"] == 2

    backup = await api_client.post("/api/core/backup")
    assert backup.status_code == 200
    zf = zipfile.ZipFile(io.BytesIO(backup.content))
    assert any(n.endswith("offerpilot.db") for n in zf.namelist())
