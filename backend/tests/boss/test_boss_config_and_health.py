"""Boss 自动投递配置与插件心跳健康检查测试：覆盖默认安全参数与延时范围校验、Chrome 扩展 CORS 心跳及 120 秒超时失联检测。

Mock/Fixture 策略：
- 使用 api_client 测试配置接口与 CORS 响应头，直接改写数据库中的 extension_last_seen_at 时间戳模拟扩展超时离线。
"""

from datetime import datetime, timedelta, timezone

from app.core.models import BossConfig


# 验证 Boss 投递默认安全阈值、最小/最大延时倒挂时的 422 校验，以及全量配置更新持久化
async def test_boss_config_defaults_and_update_validation(api_client):
    res = await api_client.get("/api/boss/config")
    assert res.status_code == 200
    body = res.json()
    assert body["mode"] == "confirm"
    assert body["dry_run"] is True
    assert body["score_threshold"] == 75
    assert body["delay_min_sec"] == 18
    assert body["delay_max_sec"] == 42
    assert body["daily_limit"] == 60
    assert "外包" in body["blacklist_keywords"]
    assert "半年前活跃" in body["inactive_hr_patterns"]

    invalid_delay = await api_client.put(
        "/api/boss/config",
        json={"delay_min_sec": 50, "delay_max_sec": 20},
    )
    assert invalid_delay.status_code == 422

    updated = await api_client.put(
        "/api/boss/config",
        json={
            "mode": "auto",
            "dry_run": False,
            "score_threshold": 82,
            "delay_min_sec": 20,
            "delay_max_sec": 45,
            "daily_limit": 50,
            "blacklist_keywords": ["外包", "驻场", "劳务派遣"],
            "inactive_hr_patterns": ["半年前活跃"],
            "greeting_template": "您好，我有高并发 Java 与 RAG 实战经验，希望沟通。",
        },
    )
    assert updated.status_code == 200
    up_body = updated.json()
    assert up_body["mode"] == "auto"
    assert up_body["dry_run"] is False
    assert up_body["score_threshold"] == 82
    assert up_body["blacklist_keywords"] == ["外包", "驻场", "劳务派遣"]


# 验证未连接时健康检查为 warn、扩展发心跳（带 chrome-extension Origin）后恢复 ok，且超过 120 秒无心跳自动降为断连
async def test_boss_heartbeat_updates_status_and_health_check(api_client, test_settings):
    from app.core.database import create_engine_and_sessionmaker, init_db

    # 1. Initially extension is disconnected -> health check returns warn
    h1 = await api_client.get("/api/core/health")
    assert h1.status_code == 200
    checks1 = {c["name"]: c for c in h1.json()["checks"]}
    assert checks1["boss_extension"]["status"] == "warn"
    assert "chrome-extension" in checks1["boss_extension"]["detail"]

    st1 = await api_client.get("/api/boss/status")
    assert st1.status_code == 200
    assert st1.json()["connected"] is False

    # 2. Send heartbeat from chrome-extension origin -> CORS allows it & health turns ok
    hb = await api_client.post(
        "/api/boss/heartbeat",
        headers={"Origin": "chrome-extension://abcdefghijklmnopabcdefghijklmnop"},
        json={
            "extension_version": "0.3.0",
            "active_url": "https://www.zhipin.com/web/geek/job?query=Java",
            "status": "ready",
        },
    )
    assert hb.status_code == 200
    assert (
        hb.headers.get("access-control-allow-origin")
        == "chrome-extension://abcdefghijklmnopabcdefghijklmnop"
    )
    hb_body = hb.json()
    assert hb_body["connected"] is True
    assert hb_body["extension_version"] == "0.3.0"

    h2 = await api_client.get("/api/core/health")
    checks2 = {c["name"]: c for c in h2.json()["checks"]}
    assert checks2["boss_extension"]["status"] == "ok"
    assert "0.3.0" in checks2["boss_extension"]["detail"]

    # 3. Expire last_seen_at > 120s -> returns disconnected / warn again
    engine, session_local = create_engine_and_sessionmaker(test_settings.db_path)
    init_db(engine)
    db = session_local()
    try:
        cfg = db.query(BossConfig).first()
        assert cfg is not None
        cfg.extension_last_seen_at = datetime.now(timezone.utc) - timedelta(minutes=5)
        db.commit()
    finally:
        db.close()
        engine.dispose()

    st2 = await api_client.get("/api/boss/status")
    assert st2.status_code == 200
    assert st2.json()["connected"] is False
