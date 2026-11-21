from sqlalchemy import text

from app.core.crypto import SecretBox, mask_api_key
from app.core.models import AIProviderConfig, JobPosting, Resume, ResumeVersion


def test_secret_box_roundtrip_and_key_persistence(test_settings):
    box1 = SecretBox(test_settings.secret_key_path)
    token = box1.encrypt("sk-deepseek-1234567890abcd")
    assert token != "sk-deepseek-1234567890abcd"
    assert test_settings.secret_key_path.exists()

    box2 = SecretBox(test_settings.secret_key_path)
    assert box2.decrypt(token) == "sk-deepseek-1234567890abcd"
    assert mask_api_key("sk-deepseek-1234567890abcd") == "sk-••••••••abcd"
    assert mask_api_key("") == ""


def test_sqlite_wal_and_core_models_crud(db_session):
    mode = db_session.execute(text("PRAGMA journal_mode;")).scalar_one()
    assert str(mode).lower() == "wal"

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

    version = ResumeVersion(
        resume_id=resume.id,
        version_name="Java后端开发_v1",
        render_mode="template",
        template_id="minimal_dev",
        structured_json='{"profile":{"name":"林宇"}}',
    )
    db_session.add(version)

    job = JobPosting(
        source="manual",
        company="字节跳动",
        title="Java后端工程师",
        jd_text="熟悉Java、Redis、Kafka",
        track="java_backend",
    )
    db_session.add(job)
    db_session.commit()

    assert db_session.query(ResumeVersion).count() == 1
    assert db_session.query(JobPosting).first().company == "字节跳动"


async def test_healthz_endpoint(api_client):
    resp = await api_client.get("/api/healthz")
    assert resp.status_code == 200
    assert resp.json()["status"] == "ok"
