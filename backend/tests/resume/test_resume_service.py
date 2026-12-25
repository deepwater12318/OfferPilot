"""简历核心服务层测试：覆盖上传解析、JD 关键词差距分析、模板/原样式块更新、框选多块合并、DOCX 物理回写隔离、AI 异常降级与重解析。

Mock/Fixture 策略：
- 直接调用 app.resume.service 层函数，配合 db_session 与 test_settings 操作真实 SQLite 与本地存储目录。
- 构造 FakeAIService、BrokenAIService 与 EmptyObjectAIService 模拟解析成功、超时异常及返回空/错构 JSON 场景。
"""

from pathlib import Path
import json
import docx
from docx.shared import Pt, RGBColor
import pytest
import pymupdf as fitz
from fastapi import HTTPException

from app.core.job_service import upsert_job_posting
from app.core.models import ResumeSnapshot
from app.core.schemas import JobPostingCreate
from app.resume.schemas import (
    ResumeBlockUpdate,
    ResumeForkRequest,
    ResumeRegionUpdate,
    ResumeVersionMetaUpdate,
)
from app.resume.service import (
    fork_resume_version,
    get_resume_version,
    list_resume_snapshots,
    list_resume_versions,
    reparse_resume_version,
    restore_resume_snapshot,
    update_resume_block,
    update_resume_blocks,
    update_resume_version_meta,
    upload_and_parse_resume,
)


# 模拟正常返回完整结构化简历 JSON 的 AI 服务
class FakeAIService:
    async def chat_completion(self, messages, *, tier="primary", temperature=0.3, response_format=None):
        return json.dumps(
            {
                "profile": {"name": "林宇", "title": "Java 后端工程师", "phone": "13800000000"},
                "education": [
                    {"block_id": "edu_1", "school": "某某大学", "degree": "本科", "major": "计算机", "period": "2020-2024"}
                ],
                "skills": [{"block_id": "skill_1", "text": "Java / Spring Boot / MySQL / Redis"}],
                "experiences": [],
                "projects": [
                    {
                        "block_id": "proj_1",
                        "organization": "高并发秒杀系统",
                        "role": "核心后端",
                        "period": "2024.03-2024.08",
                        "tech_stack": "Redis / Kafka",
                        "bullets": [{"block_id": "proj_1_b1", "text": "负责秒杀系统开发，提升了性能。"}],
                    }
                ],
                "awards": [],
            },
            ensure_ascii=False,
        )


class BrokenAIService:
    async def chat_completion(self, messages, *, tier="primary", temperature=0.3, response_format=None):
        raise RuntimeError("LLM unavailable")


def _create_pdf() -> bytes:
    doc = fitz.open()
    page = doc.new_page()
    page.insert_text((50, 70), "林宇 Java 后端工程师", fontsize=14, fontname="china-s")
    page.insert_text((50, 110), "负责秒杀系统开发，提升了性能。", fontsize=11, fontname="china-s")
    data = doc.tobytes()
    doc.close()
    return data


def _create_docx_bytes() -> bytes:
    from io import BytesIO

    d = docx.Document()
    p1 = d.add_paragraph()
    r1 = p1.add_run("林宇 · Java 后端工程师")
    r1.bold = True
    r1.font.size = Pt(15)
    r1.font.color.rgb = RGBColor(0x1E, 0x29, 0x3B)

    p2 = d.add_paragraph("负责高并发秒杀系统后端开发，提升了性能。")
    buf = BytesIO()
    d.save(buf)
    return buf.getvalue()


# 验证简历上传解析、绑定/解绑目标 JD 识别缺失关键词、块编辑快照回滚及多赛道版本 Fork 完整服务链路
async def test_upload_fork_block_edit_snapshot_restore_and_jd_gap(db_session, test_settings):
    job = upsert_job_posting(
        db_session,
        JobPostingCreate(
            company="字节跳动",
            title="Java+AI 后端",
            jd_text="要求熟悉 Java、Redis、Kafka、RAG、LangChain、MySQL",
            track="java_backend",
        ),
    )

    version = await upload_and_parse_resume(
        db=db_session,
        settings=test_settings,
        ai_service=FakeAIService(),
        filename="linyu.pdf",
        content=_create_pdf(),
        track="java_backend",
    )
    assert version.structured_data.profile.name == "林宇"
    assert version.original_layout is not None
    assert version.original_layout.source_type == "pdf"
    assert any("林宇" in blk.text for blk in version.original_layout.pages[0].blocks)
    bg_path = (
        test_settings.uploads_dir
        / f"resume_{version.resume_id}"
        / "pages"
        / version.original_layout.pages[0].background_image
    )
    assert bg_path.exists()

    # Bind JD -> should detect missing RAG / LangChain keywords
    bound = update_resume_version_meta(
        db_session, version.id, ResumeVersionMetaUpdate(bound_job_id=job.id)
    )
    assert "RAG" in bound.missing_keywords
    assert "LangChain" in bound.missing_keywords
    assert "Redis" not in bound.missing_keywords

    # Update structured block with snapshot
    updated = update_resume_block(
        db_session,
        version.id,
        ResumeBlockUpdate(
            block_id="proj_1_b1",
            new_text="基于 Redis Lua + Kafka 重构秒杀链路，峰值 QPS 8500。",
            mode="template",
            create_snapshot=True,
            change_summary="采纳 STAR 改写",
        ),
    )
    assert "8500" in updated.structured_data.projects[0].bullets[0].text

    # Restore previous snapshot rolls text back
    snaps = list_resume_snapshots(db_session, version.id)
    assert len(snaps) == 1
    assert snaps[0].change_summary == "采纳 STAR 改写"
    restored = restore_resume_snapshot(db_session, version.id, snaps[0].id)
    assert restored.structured_data.projects[0].bullets[0].text == "负责秒杀系统开发，提升了性能。"

    # Fork version for AI track
    forked = fork_resume_version(
        db_session, version.id, ResumeForkRequest(version_name="AI 应用开发_v1", template_id="dual_column_tech")
    )
    assert forked.id != version.id
    assert forked.template_id == "dual_column_tech"

    versions = list_resume_versions(db_session)
    assert len(versions) == 2
    assert get_resume_version(db_session, forked.id).version_name == "AI 应用开发_v1"

    # Clear bound job
    cleared = update_resume_version_meta(
        db_session, version.id, ResumeVersionMetaUpdate(clear_bound_job=True)
    )
    assert cleared.bound_job_id is None
    assert cleared.missing_keywords == []


# 验证 DOCX 原样式模式下修改文字和字号会同步回写到工作副本 .docx，且恢复快照时一并回滚物理文档内容
async def test_docx_original_style_block_update_and_snapshot_restore_writeback(db_session, test_settings):
    version = await upload_and_parse_resume(
        db=db_session,
        settings=test_settings,
        ai_service=FakeAIService(),
        filename="linyu.docx",
        content=_create_docx_bytes(),
        track="java_backend",
    )
    assert version.original_layout is not None
    assert version.original_layout.source_type == "docx"

    target_block = version.original_layout.pages[0].blocks[1]
    assert target_block.block_id == "docx_p1"
    original_text = target_block.text

    updated = update_resume_block(
        db_session,
        version.id,
        ResumeBlockUpdate(
            block_id=target_block.block_id,
            new_text="主导秒杀系统重构，峰值 QPS 8500。",
            mode="original_style",
            font_size=12.0,
            create_snapshot=True,
            change_summary="原样式正文精修",
        ),
    )
    updated_blk = next(
        b for b in updated.original_layout.pages[0].blocks if b.block_id == target_block.block_id
    )
    assert updated_blk.text == "主导秒杀系统重构，峰值 QPS 8500。"
    assert updated_blk.font_size == 12.0

    from app.core.models import ResumeVersion

    db_ver = db_session.get(ResumeVersion, version.id)
    assert db_ver is not None and db_ver.working_docx_path
    working_doc = docx.Document(db_ver.working_docx_path)
    assert working_doc.paragraphs[1].text == "主导秒杀系统重构，峰值 QPS 8500。"

    snap = db_session.query(ResumeSnapshot).filter_by(version_id=version.id).first()
    assert snap is not None

    restored = restore_resume_snapshot(db_session, version.id, snap.id)
    restored_blk = next(
        b for b in restored.original_layout.pages[0].blocks if b.block_id == target_block.block_id
    )
    assert restored_blk.text == original_text

    db_session.refresh(db_ver)
    reloaded_doc = docx.Document(db_ver.working_docx_path)
    assert reloaded_doc.paragraphs[1].text == original_text


# 验证不支持的文件后缀报 400、AI 报错时自动降级为按行切分结构化数据，以及编辑不存在的块报 404 且不生成空快照
async def test_parser_fallback_and_validation_errors(db_session, test_settings):
    with pytest.raises(HTTPException) as exc_info:
        await upload_and_parse_resume(
            db=db_session,
            settings=test_settings,
            ai_service=FakeAIService(),
            filename="resume.txt",
            content=b"hello",
        )
    assert exc_info.value.status_code == 400

    version = await upload_and_parse_resume(
        db=db_session,
        settings=test_settings,
        ai_service=BrokenAIService(),
        filename="fallback.docx",
        content=_create_docx_bytes(),
    )
    assert "林宇" in version.structured_data.profile.name
    assert len(version.structured_data.projects) == 1
    assert version.structured_data.projects[0].bullets[0].block_id == "raw_b1"

    with pytest.raises(HTTPException) as not_found_exc:
        update_resume_block(
            db_session,
            version.id,
            ResumeBlockUpdate(
                block_id="nonexistent_block",
                new_text="test",
                mode="template",
                create_snapshot=True,
            ),
        )
    assert not_found_exc.value.status_code == 404
    assert list_resume_snapshots(db_session, version.id) == []


# 验证 Fork DOCX 简历版本会复制独立的工作副本文件，修改源版本不会污染派生版本的物理 docx 内容
async def test_fork_docx_version_isolates_working_docx_file(db_session, test_settings):
    src = await upload_and_parse_resume(
        db=db_session,
        settings=test_settings,
        ai_service=FakeAIService(),
        filename="linyu.docx",
        content=_create_docx_bytes(),
    )
    forked = fork_resume_version(
        db_session, src.id, ResumeForkRequest(version_name="linyu_fork")
    )

    from app.core.models import ResumeVersion

    src_row = db_session.get(ResumeVersion, src.id)
    forked_row = db_session.get(ResumeVersion, forked.id)
    assert src_row is not None and forked_row is not None
    assert forked_row.working_docx_path
    assert forked_row.working_docx_path != src_row.working_docx_path
    assert Path(forked_row.working_docx_path).exists()

    # Editing src must not mutate forked's physical .docx file
    update_resume_block(
        db_session,
        src.id,
        ResumeBlockUpdate(
            block_id="docx_p1",
            new_text="源版本已被修改",
            mode="original_style",
        ),
    )
    db_session.refresh(src_row)
    db_session.refresh(forked_row)
    assert docx.Document(src_row.working_docx_path).paragraphs[1].text == "源版本已被修改"
    assert docx.Document(forked_row.working_docx_path).paragraphs[1].text == "负责高并发秒杀系统后端开发，提升了性能。"


class EmptyObjectAIService:
    def __init__(self, payload: dict):
        self.payload = payload

    async def chat_completion(self, messages, *, tier="primary", temperature=0.3, response_format=None):
        return json.dumps(self.payload, ensure_ascii=False)


# 验证 LLM 返回空对象或错误结构键名时，解析服务自动降级为原始文本提取而不丢失简历内容
async def test_parser_falls_back_when_llm_returns_empty_or_wrong_keys(db_session, test_settings):
    for bad_payload in ({}, {"resume": {"name": "林宇"}}):
        version = await upload_and_parse_resume(
            db=db_session,
            settings=test_settings,
            ai_service=EmptyObjectAIService(bad_payload),
            filename="empty_json.docx",
            content=_create_docx_bytes(),
        )
        assert "林宇" in version.structured_data.profile.name
        assert len(version.structured_data.projects) == 1
        assert version.structured_data.projects[0].bullets[0].block_id == "raw_b1"


# 验证尝试通过 block_id="profile.model_dump" 等非法内部属性路径修改简历时会被拒绝并返回 404
async def test_profile_internal_attr_edit_rejected_with_404(db_session, test_settings):
    version = await upload_and_parse_resume(
        db=db_session,
        settings=test_settings,
        ai_service=FakeAIService(),
        filename="linyu.pdf",
        content=_create_pdf(),
    )
    with pytest.raises(HTTPException) as exc_info:
        update_resume_block(
            db_session,
            version.id,
            ResumeBlockUpdate(
                block_id="profile.model_dump",
                new_text="corrupted",
                mode="template",
            ),
        )
    assert exc_info.value.status_code == 404


# 验证上传损坏的 PDF/DOCX 文件返回 400 并彻底清理已创建的上传目录和数据库记录，不留孤儿数据
async def test_corrupt_pdf_or_docx_returns_400_and_cleans_up_files(db_session, test_settings):
    from app.core.models import Resume

    for filename in ("bad.pdf", "bad.docx"):
        with pytest.raises(HTTPException) as exc_info:
            await upload_and_parse_resume(
                db=db_session,
                settings=test_settings,
                ai_service=FakeAIService(),
                filename=filename,
                content=b"not a valid document",
            )
        assert exc_info.value.status_code == 400
    assert list(test_settings.uploads_dir.iterdir()) == []
    assert db_session.query(Resume).count() == 0


# 验证 PDF 原样式框选合并多个文字块会计算最小外接矩形并隐藏副块，恢复快照可还原所有块到未编辑状态
async def test_update_resume_blocks_pdf_union_merge_and_snapshot_restore(db_session, test_settings):
    version = await upload_and_parse_resume(
        db=db_session,
        settings=test_settings,
        ai_service=FakeAIService(),
        filename="linyu_region.pdf",
        content=_create_pdf(),
    )
    assert version.original_layout is not None
    blocks = version.original_layout.pages[0].blocks
    assert len(blocks) >= 2
    b0, b1 = blocks[0], blocks[1]
    assert b0.edited is False and b1.edited is False

    expected_min_x = round(min(b0.x, b1.x), 2)
    expected_min_y = round(min(b0.y, b1.y), 2)
    expected_w = round(max(b0.x + b0.width, b1.x + b1.width) - expected_min_x, 2)
    expected_h = round(max(b0.y + b0.height, b1.y + b1.height) - expected_min_y, 2)

    merged = update_resume_blocks(
        db_session,
        version.id,
        ResumeRegionUpdate(
            block_ids=[b0.block_id, b1.block_id],
            new_text="林宇 · 资深 Java/AI 研发\n主导高并发秒杀系统，峰值 QPS 9000。",
            mode="original_style",
            create_snapshot=True,
            change_summary="自由框选两行合并精修",
        ),
    )
    assert merged.original_layout is not None
    m_b0 = next(b for b in merged.original_layout.pages[0].blocks if b.block_id == b0.block_id)
    m_b1 = next(b for b in merged.original_layout.pages[0].blocks if b.block_id == b1.block_id)

    assert m_b0.edited is True
    assert m_b0.hidden is False
    assert m_b0.single_line is False
    assert m_b0.x == expected_min_x
    assert m_b0.y == expected_min_y
    assert m_b0.width == expected_w
    assert m_b0.height == expected_h
    assert "9000" in m_b0.text

    assert m_b1.hidden is True
    assert m_b1.edited is True

    # Rollback snapshot must restore both blocks to pristine unedited state
    snaps = list_resume_snapshots(db_session, version.id)
    assert len(snaps) == 1
    assert snaps[0].change_summary == "自由框选两行合并精修"
    restored = restore_resume_snapshot(db_session, version.id, snaps[0].id)
    assert restored.original_layout is not None
    r_b0 = next(b for b in restored.original_layout.pages[0].blocks if b.block_id == b0.block_id)
    r_b1 = next(b for b in restored.original_layout.pages[0].blocks if b.block_id == b1.block_id)
    assert r_b0.edited is False and r_b0.text == b0.text and r_b0.height == b0.height
    assert r_b1.hidden is False and r_b1.edited is False and r_b1.text == b1.text


# 验证多块区域更新在模板模式下将多余行合并到末尾块，在 DOCX 原样式模式下按行分配并同步写回物理文档
async def test_update_resume_blocks_template_and_docx_multiline_distribution(db_session, test_settings):
    version = await upload_and_parse_resume(
        db=db_session,
        settings=test_settings,
        ai_service=FakeAIService(),
        filename="linyu_multi.docx",
        content=_create_docx_bytes(),
    )

    # Template mode: 3 lines mapped into 2 blocks -> extra lines merged into last block
    tpl_updated = update_resume_blocks(
        db_session,
        version.id,
        ResumeRegionUpdate(
            block_ids=["skill_1", "proj_1_b1"],
            new_text="Java / Spring Cloud / Redis / RAG\n主导秒杀架构升级\n峰值 QPS 10000",
            mode="template",
            create_snapshot=True,
        ),
    )
    assert tpl_updated.structured_data.skills[0].text == "Java / Spring Cloud / Redis / RAG"
    assert tpl_updated.structured_data.projects[0].bullets[0].text == "主导秒杀架构升级\n峰值 QPS 10000"

    # DOCX original_style mode: 2 lines mapped across 2 paragraphs + written back to physical docx
    docx_updated = update_resume_blocks(
        db_session,
        version.id,
        ResumeRegionUpdate(
            block_ids=["docx_p0", "docx_p1"],
            new_text="林宇 · 资深后端架构师\n重构核心链路，吞吐提升 4 倍。",
            mode="original_style",
            create_snapshot=True,
        ),
    )
    assert docx_updated.original_layout is not None
    d_blocks = docx_updated.original_layout.pages[0].blocks
    assert d_blocks[0].text == "林宇 · 资深后端架构师" and d_blocks[0].edited is True
    assert d_blocks[1].text == "重构核心链路，吞吐提升 4 倍。" and d_blocks[1].edited is True

    from app.core.models import ResumeVersion

    db_ver = db_session.get(ResumeVersion, version.id)
    assert db_ver is not None and db_ver.working_docx_path
    reloaded = docx.Document(db_ver.working_docx_path)
    assert reloaded.paragraphs[0].text == "林宇 · 资深后端架构师"
    assert reloaded.paragraphs[1].text == "重构核心链路，吞吐提升 4 倍。"


# 验证初次解析失败时记录清晰的 parse_warning 提示，AI 恢复后调用重解析可清除警告并保存快照
async def test_parse_warning_and_reparse_resume_version(db_session, test_settings):
    # First upload with broken AI -> degrades gracefully AND exposes clear parse_warning
    degraded = await upload_and_parse_resume(
        db=db_session,
        settings=test_settings,
        ai_service=BrokenAIService(),
        filename="linyu_broken.pdf",
        content=_create_pdf(),
    )
    assert degraded.parse_warning
    assert "LLM unavailable" in degraded.parse_warning
    assert "AI 重新解析" in degraded.parse_warning
    assert degraded.structured_data.projects[0].bullets[0].block_id == "raw_b1"

    # Now reparse after AI config is fixed -> warning clears, structured data upgrades, snapshot saved
    reparsed = await reparse_resume_version(
        db=db_session,
        settings=test_settings,
        ai_service=FakeAIService(),
        version_id=degraded.id,
    )
    assert reparsed.parse_warning == ""
    assert reparsed.structured_data.profile.name == "林宇"
    assert reparsed.structured_data.projects[0].bullets[0].block_id == "proj_1_b1"
    assert reparsed.original_layout is not None
    assert reparsed.original_layout.pages[0].original_image == "orig_page_0.png"
    snaps = list_resume_snapshots(db_session, degraded.id)
    assert len(snaps) == 1
    assert "AI 重新解析" in snaps[0].change_summary


# 验证混合字号多行框选合并时，优先采用正文字数占比最高的主导字体样式及真实行距而非被短标题带偏
async def test_marquee_merge_picks_dominant_style_and_real_line_height(db_session, test_settings):
    doc = fitz.open()
    page = doc.new_page(width=595, height=842)
    # Row 0: short bold heading in Courier 14pt
    page.insert_text((50, 80), "Work", fontname="cobo", fontsize=14, color=(0.1, 0.1, 0.1))
    # Rows 1 & 2: much longer body lines in Times-Italic 10pt separated by dy=16pt (line_height=1.6)
    page.insert_text(
        (50, 110),
        "Led core microservices architecture and distributed caching across ten high-traffic services",
        fontname="tiit",
        fontsize=10,
        color=(0.2, 0.3, 0.4),
    )
    page.insert_text(
        (50, 126),
        "Reduced p99 latency from 420ms to 55ms by redesigning Redis pipeline and SQL indexes",
        fontname="tiit",
        fontsize=10,
        color=(0.2, 0.3, 0.4),
    )
    pdf_bytes = doc.tobytes()
    doc.close()

    version = await upload_and_parse_resume(
        db=db_session,
        settings=test_settings,
        ai_service=FakeAIService(),
        filename="dominant_style.pdf",
        content=pdf_bytes,
    )
    blocks = version.original_layout.pages[0].blocks
    assert len(blocks) == 3

    merged = update_resume_blocks(
        db_session,
        version.id,
        ResumeRegionUpdate(
            block_ids=[blocks[0].block_id, blocks[1].block_id, blocks[2].block_id],
            new_text="Line A merged\nLine B merged",
            mode="original_style",
            create_snapshot=True,
        ),
    )
    primary = merged.original_layout.pages[0].blocks[0]
    assert "Times New Roman" in primary.font_family
    assert primary.font_size == 10.0
    assert primary.italic is True
    assert primary.bold is False
    assert primary.line_height >= 1.5
    assert set(primary.merged_block_ids) == {blocks[1].block_id, blocks[2].block_id}

