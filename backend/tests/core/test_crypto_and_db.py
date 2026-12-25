"""加密工具与数据库基础设施测试：覆盖 Fernet 密钥加解密与脱敏、SQLite WAL 模式、外键级联删除/置空及延迟应用初始化。

Mock/Fixture 策略：
- 直接使用 conftest.py 提供的 test_settings、db_session 与 api_client 在临时路径下操作真实 SQLite 文件与密钥文件。
"""

import pytest
from cryptography.fernet import InvalidToken
from sqlalchemy import delete, text
from sqlalchemy.exc import IntegrityError

from app.core.crypto import SecretBox, mask_api_key
from app.core.database import checkpoint_wal, create_engine_and_sessionmaker, init_db
from app.core.models import (
    AIProviderConfig,
    Application,
    JobPosting,
    Resume,
    ResumeSnapshot,
    ResumeVersion,
)


# 验证 SecretBox 加解密往返、密钥文件持久化、错密钥抛 InvalidToken 及 API Key 脱敏格式
def test_secret_box_roundtrip_and_key_persistence(test_settings):
    box1 = SecretBox(test_settings.secret_key_path)
    assert box1.encrypt("") == ""
    assert box1.decrypt("") == ""

    token = box1.encrypt("sk-deepseek-1234567890abcd")
    assert token != "sk-deepseek-1234567890abcd"
    assert test_settings.secret_key_path.exists()

    box2 = SecretBox(test_settings.secret_key_path)
    assert box2.decrypt(token) == "sk-deepseek-1234567890abcd"

    wrong_box = SecretBox(test_settings.data_dir / "wrong.key")
    with pytest.raises(InvalidToken):
        wrong_box.decrypt(token)

    assert mask_api_key("sk-deepseek-1234567890abcd") == "sk-••••••••abcd"
    assert mask_api_key("12345678") == "••••••••"
    assert mask_api_key("abc") == "•••"
    assert mask_api_key("") == ""


# 验证 SQLite WAL 与外键约束启用状态，以及核心 ORM 模型的增删查和 CASCADE/SET NULL 级联行为
def test_sqlite_wal_and_core_models_crud(db_session):
    mode = db_session.execute(text("PRAGMA journal_mode;")).scalar_one()
    assert str(mode).lower() == "wal"

    fk_enabled = db_session.execute(text("PRAGMA foreign_keys;")).scalar_one()
    assert fk_enabled == 1

    cfg = AIProviderConfig(
        preset_name="deepseek",
        base_url="https://api.deepseek.com/v1",
        api_key_encrypted="enc-dummy",
        primary_model="deepseek-chat",
        fast_model="deepseek-chat",
    )
    db_session.add(cfg)

    resume = Resume(title="我的主简历", track="java_backend", source_file_type="pdf")
    db_session.add(resume)
    db_session.flush()

    job = JobPosting(
        source="manual",
        company="字节跳动",
        title="Java后端工程师",
        jd_text="熟悉Java、Redis、Kafka",
        track="java_backend",
    )
    db_session.add(job)
    db_session.flush()

    version1 = ResumeVersion(
        resume_id=resume.id,
        version_name="Java后端开发_v1",
        render_mode="template",
        template_id="minimal_dev",
        bound_job_id=job.id,
        structured_json='{"profile":{"name":"林宇"}}',
    )
    version2 = ResumeVersion(
        resume_id=resume.id,
        version_name="Java后端开发_v2",
        render_mode="template",
        template_id="minimal_dev",
        bound_job_id=job.id,
        structured_json='{"profile":{"name":"林宇"}}',
    )
    db_session.add_all([version1, version2])
    db_session.flush()

    snapshot = ResumeSnapshot(
        version_id=version1.id,
        structured_json='{"profile":{"name":"林宇"}}',
        original_layout_json='{"pages":1}',
        change_summary="初始导入快照",
    )
    application = Application(
        job_posting_id=job.id,
        resume_version_id=version1.id,
        stage="greeted",
        greeting_sent="您好，我对贵司Java后端岗位很感兴趣",
        image_status="sent",
        interview_time="2026-11-25 14:00",
        review_notes="一面准备中",
    )
    db_session.add_all([snapshot, application])
    db_session.commit()

    assert db_session.query(ResumeVersion).count() == 2
    assert db_session.query(ResumeSnapshot).one().change_summary == "初始导入快照"
    saved_app = db_session.query(Application).one()
    assert saved_app.stage == "greeted"
    assert saved_app.resume_version_id == version1.id
    assert db_session.query(JobPosting).first().company == "字节跳动"

    # 验证外键约束拦截无效引用
    db_session.add(ResumeVersion(resume_id=999999, version_name="invalid"))
    with pytest.raises(IntegrityError):
        db_session.commit()
    db_session.rollback()

    # 验证删除 ResumeVersion：触发 ResumeSnapshot CASCADE，Application.resume_version_id SET NULL
    db_session.execute(delete(ResumeVersion).where(ResumeVersion.id == version1.id))
    db_session.commit()
    db_session.expire_all()
    assert db_session.query(ResumeSnapshot).count() == 0
    refreshed_app = db_session.query(Application).one()
    assert refreshed_app.resume_version_id is None

    # 验证删除 JobPosting：触发 Application CASCADE，ResumeVersion.bound_job_id SET NULL
    db_session.execute(delete(JobPosting).where(JobPosting.id == job.id))
    db_session.commit()
    db_session.expire_all()
    assert db_session.query(Application).count() == 0
    remaining_version = db_session.query(ResumeVersion).one()
    assert remaining_version.bound_job_id is None

    # 验证删除 Resume：触发 ResumeVersion CASCADE
    db_session.execute(delete(Resume).where(Resume.id == resume.id))
    db_session.commit()
    db_session.expire_all()
    assert db_session.query(ResumeVersion).count() == 0


# 验证轻量健康检查接口 /api/healthz 正常返回 ok
async def test_healthz_endpoint(api_client):
    resp = await api_client.get("/api/healthz")
    assert resp.status_code == 200
    assert resp.json()["status"] == "ok"


# 验证 app.main 采用延迟加载机制：导入模块时不产生数据库文件副作用，首次访问 app 属性才初始化
async def test_main_module_lazy_app_has_no_import_side_effects(tmp_path, monkeypatch):
    import app.main as main_mod

    with pytest.raises(AttributeError):
        _ = main_mod.nonexistent_attr

    lazy_dir = tmp_path / "lazy_data"
    monkeypatch.setenv("OFFERPILOT_DATA_DIR", str(lazy_dir))
    prev_app = main_mod._default_app
    main_mod._default_app = None
    try:
        lazy_app = main_mod.app
        assert main_mod.app is lazy_app
        assert (lazy_dir / "offerpilot.db").exists()
        async with lazy_app.router.lifespan_context(lazy_app):
            pass
    finally:
        if main_mod._default_app is not None:
            main_mod._default_app.state.engine.dispose()
        main_mod._default_app = prev_app


# 验证 checkpoint_wal 能正确合并并截断 SQLite WAL 日志文件
def test_checkpoint_wal_truncates_wal_file(tmp_path):
    db_file = tmp_path / "wal_check.db"
    wal_file = tmp_path / "wal_check.db-wal"
    engine, session_local = create_engine_and_sessionmaker(db_file)
    try:
        init_db(engine)
        with session_local() as db:
            db.add(JobPosting(source="manual", company="测试公司", title="后端", jd_text="Java " * 200))
            db.commit()
        assert wal_file.exists() and wal_file.stat().st_size > 0
        checkpoint_wal(engine)
        assert not wal_file.exists() or wal_file.stat().st_size == 0
    finally:
        engine.dispose()
