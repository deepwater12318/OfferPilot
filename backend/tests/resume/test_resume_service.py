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
    ResumeVersionMetaUpdate,
)
from app.resume.service import (
    fork_resume_version,
    get_resume_version,
    list_resume_snapshots,
    list_resume_versions,
    restore_resume_snapshot,
    update_resume_block,
    update_resume_version_meta,
    upload_and_parse_resume,
)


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

