"""Boss v2 筛选规则与 SQLite 迁移测试：覆盖旧版表结构向后兼容迁移、备份排除浏览器 Cookie 目录、免 AI 模板渲染及城市/白名单过滤。

Mock/Fixture 策略：
- 用原生 sqlite3 手工创建 Phase 3 v1 遗留表验证 init_db 幂等迁移能力。
- 注入 RaisingMockAI 断言关闭 AI 匹配时绝不会触发 LLM 调用。
"""

from datetime import datetime, timezone
import json
import sqlite3
from types import SimpleNamespace
import zipfile

from app.boss.router import get_ai_service_dep
from app.core.database import create_engine_and_sessionmaker, init_db
from app.core.health_service import create_data_backup_zip
from app.core.models import BossConfig


# 断言兜底型 Mock AI：只要关闭 AI 匹配开关仍尝试调用就会直接失败
class RaisingMockAI:
    def __init__(self) -> None:
        self.calls = 0

    async def chat_completion(self, *args, **kwargs):
        self.calls += 1
        raise AssertionError("LLM should not be called when ai_match_enabled is False")


# 验证旧版 boss_configs 表执行 init_db 后自动幂等补齐新列，且备份压缩包会跳过含登录 Cookie 的 browser_profiles 目录
def test_legacy_boss_config_sqlite_migration_and_backup_excludes_browser_profiles(test_settings):
    # Simulate an existing Phase 3 v1 database before Phase 3.5 columns existed
    conn = sqlite3.connect(test_settings.db_path)
    try:
        conn.execute(
            """
            CREATE TABLE boss_configs (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                default_resume_version_id INTEGER,
                mode VARCHAR(16) NOT NULL DEFAULT 'confirm',
                dry_run BOOLEAN NOT NULL DEFAULT 1,
                score_threshold INTEGER NOT NULL DEFAULT 75,
                delay_min_sec INTEGER NOT NULL DEFAULT 18,
                delay_max_sec INTEGER NOT NULL DEFAULT 42,
                daily_limit INTEGER NOT NULL DEFAULT 60,
                blacklist_keywords_json TEXT NOT NULL DEFAULT '["外包"]',
                inactive_hr_patterns_json TEXT NOT NULL DEFAULT '["半年前活跃"]',
                greeting_template TEXT NOT NULL DEFAULT '你好',
                extension_last_seen_at DATETIME,
                extension_version VARCHAR(32) NOT NULL DEFAULT '',
                extension_active_url TEXT NOT NULL DEFAULT '',
                updated_at DATETIME NOT NULL
            )
            """
        )
        conn.execute(
            "INSERT INTO boss_configs (mode, dry_run, updated_at) VALUES (?, ?, ?)",
            ("confirm", 1, datetime.now(timezone.utc).isoformat()),
        )
        conn.commit()
    finally:
        conn.close()

    engine, session_local = create_engine_and_sessionmaker(test_settings.db_path)
    init_db(engine)
    # Run twice to confirm idempotency
    init_db(engine)

    db = session_local()
    try:
        cfg = db.query(BossConfig).first()
        assert cfg is not None
        assert cfg.ai_match_enabled is True
        assert cfg.include_match_mode == "any"
        assert cfg.batch_size == 10
        assert cfg.company_lookup_provider == "qichacha"
        assert cfg.send_resume_image is True
        assert cfg.headless_worker is True
    finally:
        db.close()
        engine.dispose()

    # Backup ZIP must skip data/browser_profiles/*
    cookie_file = test_settings.browser_profiles_dir / "boss" / "Default" / "Network" / "Cookies"
    cookie_file.parent.mkdir(parents=True, exist_ok=True)
    cookie_file.write_bytes(b"secret-session-cookie")

    zip_path = create_data_backup_zip(test_settings)
    with zipfile.ZipFile(zip_path, "r") as zf:
        names = zf.namelist()
    assert test_settings.db_path.name in names
    assert all("browser_profiles" not in name for name in names)


# 验证关闭 ai_match_enabled 时完全跳过 LLM 调用，并用安全模板渲染招呼语（保留未识别占位符不报错）
async def test_ai_match_toggle_skips_llm_and_renders_template_safely(api_client):
    app = api_client._transport.app
    raising_ai = RaisingMockAI()
    app.dependency_overrides[get_ai_service_dep] = lambda: raising_ai

    try:
        put_res = await api_client.put(
            "/api/boss/config",
            json={
                "ai_match_enabled": False,
                "score_threshold": 95,
                "greeting_template": "你好{hr_name}，我是Java工程师，想应聘{company}的{title}（{city}）{stray_tag}",
            },
        )
        assert put_res.status_code == 200
        assert put_res.json()["ai_match_enabled"] is False

        ev_res = await api_client.post(
            "/api/boss/evaluate",
            json={
                "external_job_id": "boss-no-ai-1",
                "company": "星辰科技",
                "title": "Java + AI 开发工程师",
                "city": "福州·鼓楼区",
                "hr_name": "陈女士",
                "hr_active_text": "刚刚活跃",
                "jd_text": "负责 Java Spring Boot 后端与大模型应用开发",
            },
        )
        assert ev_res.status_code == 200
        body = ev_res.json()
        assert body["passed"] is True
        assert body["ai_skipped"] is True
        assert raising_ai.calls == 0
        assert body["greeting"] == "你好陈女士，我是Java工程师，想应聘星辰科技的Java + AI 开发工程师（福州·鼓楼区）{stray_tag}"
    finally:
        app.dependency_overrides.pop(get_ai_service_dep, None)


# 验证目标城市归一化匹配（如“福州·鼓楼区”命中“福州市”）以及白名单关键词 any（任一命中）与 all（全部命中）模式过滤
async def test_include_keywords_any_all_and_target_city_filtering(api_client):
    await api_client.put(
        "/api/boss/config",
        json={
            "ai_match_enabled": False,
            "target_cities": ["福州市", "杭州"],
            "include_keywords": ["Java", "AI"],
            "include_match_mode": "any",
        },
    )

    # 1. Wrong city rejected even if keywords match
    bad_city = await api_client.post(
        "/api/boss/evaluate",
        json={
            "external_job_id": "city-miss-1",
            "company": "魔都科技",
            "title": "Java 高级工程师",
            "city": "上海·浦东新区",
            "hr_active_text": "刚刚活跃",
            "jd_text": "熟悉 Java 和 Spring Boot",
            "persist": False,
        },
    )
    assert bad_city.status_code == 200
    assert bad_city.json()["passed"] is False
    assert "目标城市范围" in bad_city.json()["blocked_reason"]

    # 2. Matching normalized city ("福州·鼓楼区" matches "福州市" -> "福州") + 1 keyword ("Java") passes under "any"
    ok_any = await api_client.post(
        "/api/boss/evaluate",
        json={
            "external_job_id": "city-hit-any",
            "company": "闽江智能",
            "title": "后端工程师",
            "city": "福州·鼓楼区",
            "hr_active_text": "刚刚活跃",
            "jd_text": "熟练掌握 Java 与 MySQL",
            "persist": False,
        },
    )
    assert ok_any.status_code == 200
    assert ok_any.json()["passed"] is True

    # 3. Switching to include_match_mode="all" blocks JD that only has Java without AI
    await api_client.put("/api/boss/config", json={"include_match_mode": "all"})
    miss_all = await api_client.post(
        "/api/boss/evaluate",
        json={
            "external_job_id": "kw-miss-all",
            "company": "闽江智能",
            "title": "Java 工程师",
            "city": "福州",
            "hr_active_text": "刚刚活跃",
            "jd_text": "熟悉 Java Spring Boot 微服务",
            "persist": False,
        },
    )
    assert miss_all.status_code == 200
    assert miss_all.json()["passed"] is False
    assert "AI" in miss_all.json()["blocked_reason"]

    # 4. JD containing both Java and AI passes in "all" mode
    ok_all = await api_client.post(
        "/api/boss/evaluate",
        json={
            "external_job_id": "kw-hit-all",
            "company": "钱塘数智",
            "title": "Java + AI 平台研发",
            "city": "杭州·余杭区",
            "hr_active_text": "今日活跃",
            "jd_text": "负责 Java 服务与 AI Agent 编排",
            "persist": False,
        },
    )
    assert ok_all.status_code == 200
    assert ok_all.json()["passed"] is True
