import io
import sqlite3
import zipfile
import httpx
import pytest

from app.core.ai_service import AIService, AIServiceError, RuntimeAIConfig, build_ai_service
from app.core.crypto import SecretBox
from app.main import create_app


async def test_ai_config_save_masks_key_and_preserves_existing_key(api_client):
    initial = await api_client.get("/api/core/ai-config")
    assert initial.status_code == 200
    assert initial.json()["has_api_key"] is False
    assert initial.json()["api_key_masked"] == ""

    resp = await api_client.put(
        "/api/core/ai-config",
        json={
            "preset_name": "deepseek",
            "base_url": "https://api.deepseek.com/v1",
            "api_key": "sk-live-secret-9988",
            "primary_model": "deepseek-chat",
            "fast_model": "deepseek-chat",
            "embedding_mode": "local",
            "embedding_model": "BAAI/bge-small-zh-v1.5",
            "embedding_api_key": "sk-emb-secret-4321",
            "stt_provider": "web_speech",
            "tts_provider": "edge_tts",
            "tts_voice": "zh-CN-YunxiNeural",
        },
    )
    assert resp.status_code == 200
    body = resp.json()
    assert body["has_api_key"] is True
    assert body["has_embedding_api_key"] is True
    assert body["api_key_masked"] == "sk-••••••••9988"
    assert "sk-live-secret-9988" not in str(body)
    assert "sk-emb-secret-4321" not in str(body)

    # Updating models without passing api_key must preserve existing encrypted key
    resp2 = await api_client.put(
        "/api/core/ai-config",
        json={
            "preset_name": "deepseek",
            "base_url": "https://api.deepseek.com/v1",
            "primary_model": "deepseek-reasoner",
            "fast_model": "deepseek-chat",
        },
    )
    assert resp2.status_code == 200
    body2 = resp2.json()
    assert body2["has_api_key"] is True
    assert body2["has_embedding_api_key"] is True
    assert body2["api_key_masked"] == "sk-••••••••9988"
    assert body2["primary_model"] == "deepseek-reasoner"

    fetched = await api_client.get("/api/core/ai-config")
    assert fetched.status_code == 200
    assert fetched.json()["api_key_masked"] == "sk-••••••••9988"
    assert "sk-live-secret-9988" not in str(fetched.json())


async def test_ai_service_retries_on_429_and_routes_primary_vs_fast():
    attempts = {"count": 0, "models": []}

    def handler(request: httpx.Request) -> httpx.Response:
        attempts["count"] += 1
        payload = request.read().decode("utf-8")
        attempts["models"].append(payload)
        if attempts["count"] == 1:
            return httpx.Response(429, json={"error": "rate_limited"})
        return httpx.Response(
            200,
            json={"choices": [{"message": {"content": "改写成功"}}]},
        )

    transport = httpx.MockTransport(handler)
    cfg = RuntimeAIConfig(
        base_url="https://mock.local/v1",
        api_key="sk-test",
        primary_model="model-strong",
        fast_model="model-fast",
    )
    service = AIService(cfg, transport=transport, retry_base_delay=0.01)
    reply = await service.chat_completion(
        [{"role": "user", "content": "hi"}], tier="fast"
    )
    assert reply == "改写成功"
    assert attempts["count"] == 2
    assert '"model-fast"' in attempts["models"][-1]

    primary_reply = await service.chat_completion(
        [{"role": "user", "content": "hi"}], tier="primary"
    )
    assert primary_reply == "改写成功"
    assert '"model-strong"' in attempts["models"][-1]


async def test_ai_service_streaming_and_connection_test():
    sse_payload = (
        'data: {"choices":[{"delta":{"content":"你好"}}]}\n\n'
        'data: {"choices":[{"delta":{"content":"世界"}}]}\n\n'
        "data: [DONE]\n\n"
    )

    def stream_handler(request: httpx.Request) -> httpx.Response:
        if request.headers.get("authorization") != "Bearer sk-stream":
            return httpx.Response(401, json={"error": "unauthorized"})
        return httpx.Response(
            200,
            headers={"content-type": "text/event-stream"},
            content=sse_payload.encode("utf-8"),
        )

    service = AIService(
        RuntimeAIConfig(
            base_url="https://mock.local/v1/",
            api_key="sk-stream",
            primary_model="model-strong",
            fast_model="model-fast",
        ),
        transport=httpx.MockTransport(stream_handler),
        retry_base_delay=0.01,
    )
    chunks = [chunk async for chunk in service.stream_chat_completion([{"role": "user", "content": "hi"}])]
    assert chunks == ["你好", "世界"]

    def fail_handler(_request: httpx.Request) -> httpx.Response:
        return httpx.Response(401, json={"error": "invalid_api_key"})

    bad_service = AIService(
        RuntimeAIConfig(
            base_url="https://mock.local/v1",
            api_key="sk-bad",
            primary_model="model-strong",
            fast_model="model-fast",
        ),
        transport=httpx.MockTransport(fail_handler),
        retry_base_delay=0.01,
    )
    with pytest.raises(AIServiceError):
        await bad_service.chat_completion([{"role": "user", "content": "hi"}])

    ok, latency_ms, model, message = await bad_service.test_connection()
    assert ok is False
    assert latency_ms >= 0
    assert model == "model-fast"
    assert "LLM" in message


async def test_ai_config_test_endpoint(api_client, monkeypatch):
    class FakeService:
        async def test_connection(self):
            return True, 12, "deepseek-chat", "连接成功"

    monkeypatch.setattr("app.core.router.build_ai_service", lambda _db, _box: FakeService())
    resp = await api_client.post("/api/core/ai-config/test")
    assert resp.status_code == 200
    assert resp.json() == {
        "ok": True,
        "latency_ms": 12,
        "model": "deepseek-chat",
        "message": "连接成功",
    }


async def test_health_check_and_backup_zip(api_client):
    health = await api_client.get("/api/core/health")
    assert health.status_code == 200
    items = {item["name"]: item for item in health.json()["checks"]}
    assert items["sqlite"]["status"] == "ok"
    assert items["data_dir"]["status"] == "ok"
    assert "export_engine" in items
    assert "boss_extension" in items

    backup = await api_client.post("/api/core/backup")
    assert backup.status_code == 200
    assert backup.headers["content-type"] == "application/zip"
    zf = zipfile.ZipFile(io.BytesIO(backup.content))
    names = zf.namelist()
    assert any(name.endswith("offerpilot.db") for name in names)
    assert all(not name.endswith(".secret.key") for name in names)
    assert all(not name.startswith("backups/") for name in names)


async def test_backup_zip_uses_sqlite_online_backup_and_skips_wal_shm(test_settings, tmp_path):
    app = create_app(test_settings)
    transport = httpx.ASGITransport(app=app)
    try:
        async with httpx.AsyncClient(transport=transport, base_url="http://testserver") as client:
            put_resp = await client.put(
                "/api/core/ai-config",
                json={
                    "preset_name": "wal-test-preset",
                    "base_url": "https://api.deepseek.com/v1",
                    "primary_model": "deepseek-chat",
                    "fast_model": "deepseek-chat",
                },
            )
            assert put_resp.status_code == 200

            # Keep an open WAL write transaction/uncheckpointed frame on disk
            assert (test_settings.data_dir / "offerpilot.db-wal").exists()

            backup = await client.post("/api/core/backup")
            assert backup.status_code == 200
            zf = zipfile.ZipFile(io.BytesIO(backup.content))
            names = zf.namelist()
            assert "offerpilot.db" in names
            assert all(not name.endswith((".db-wal", ".db-shm", ".secret.key")) for name in names)
            assert all(not name.startswith("backups/") for name in names)

            extracted = tmp_path / "restored.db"
            extracted.write_bytes(zf.read("offerpilot.db"))
            conn = sqlite3.connect(extracted)
            try:
                row = conn.execute("SELECT preset_name FROM ai_provider_configs LIMIT 1").fetchone()
            finally:
                conn.close()
            assert row == ("wal-test-preset",)
    finally:
        app.state.engine.dispose()


async def test_ai_config_survives_secret_key_rotation(test_settings):
    app = create_app(test_settings)
    transport = httpx.ASGITransport(app=app)
    try:
        async with httpx.AsyncClient(transport=transport, base_url="http://testserver") as client:
            resp = await client.put(
                "/api/core/ai-config",
                json={
                    "preset_name": "deepseek",
                    "base_url": "https://api.deepseek.com/v1",
                    "api_key": "sk-rotate-secret-1234",
                    "embedding_api_key": "sk-emb-rotate-5678",
                    "primary_model": "deepseek-chat",
                    "fast_model": "deepseek-chat",
                },
            )
            assert resp.status_code == 200
            assert resp.json()["has_api_key"] is True

            # Simulate .secret.key loss/rotation (e.g. after restoring backup zip)
            test_settings.secret_key_path.unlink()
            rotated_box = SecretBox(test_settings.secret_key_path)
            app.state.secret_box = rotated_box

            get_resp = await client.get("/api/core/ai-config")
            assert get_resp.status_code == 200
            get_body = get_resp.json()
            assert get_body["has_api_key"] is False
            assert get_body["has_embedding_api_key"] is False
            assert get_body["api_key_masked"] == ""

            # build_ai_service must also tolerate InvalidToken without crashing
            db = app.state.session_local()
            try:
                svc = build_ai_service(db, rotated_box)
                assert svc.config.api_key == ""
            finally:
                db.close()

            # User can re-enter a new API key on settings page
            reenter = await client.put(
                "/api/core/ai-config",
                json={
                    "preset_name": "deepseek",
                    "base_url": "https://api.deepseek.com/v1",
                    "api_key": "sk-new-secret-9999",
                    "primary_model": "deepseek-chat",
                    "fast_model": "deepseek-chat",
                },
            )
            assert reenter.status_code == 200
            assert reenter.json()["has_api_key"] is True
            assert reenter.json()["api_key_masked"] == "sk-••••••••9999"
    finally:
        app.state.engine.dispose()


async def test_stream_chat_completion_retries_handles_null_delta_and_wraps_errors():
    attempts = {"count": 0}
    sse_payload = (
        'data: {"choices":[{"delta":null}]}\n\n'
        'data: {"choices":[{"delta":{"content":"片段"}}]}\n\n'
        "data: [DONE]\n\n"
    )

    def stream_handler(_request: httpx.Request) -> httpx.Response:
        attempts["count"] += 1
        if attempts["count"] == 1:
            return httpx.Response(429, json={"error": "rate_limited"})
        return httpx.Response(
            200,
            headers={"content-type": "text/event-stream"},
            content=sse_payload.encode("utf-8"),
        )

    svc = AIService(
        RuntimeAIConfig(
            base_url="https://mock.local/v1",
            api_key="sk-stream",
            primary_model="m-primary",
            fast_model="m-fast",
        ),
        transport=httpx.MockTransport(stream_handler),
        retry_base_delay=0.01,
    )
    chunks = [c async for c in svc.stream_chat_completion([{"role": "user", "content": "hi"}])]
    assert chunks == ["片段"]
    assert attempts["count"] == 2

    bad_stream_svc = AIService(
        RuntimeAIConfig(
            base_url="https://mock.local/v1",
            api_key="sk-bad",
            primary_model="m-primary",
            fast_model="m-fast",
        ),
        transport=httpx.MockTransport(lambda _req: httpx.Response(401, json={"error": "bad"})),
        retry_base_delay=0.01,
    )
    with pytest.raises(AIServiceError):
        _ = [c async for c in bad_stream_svc.stream_chat_completion([{"role": "user", "content": "hi"}])]

    invalid_url_svc = AIService(
        RuntimeAIConfig(
            base_url="http://[invalid-url",
            api_key="sk-bad",
            primary_model="m-primary",
            fast_model="m-fast",
        ),
        retry_base_delay=0.01,
    )
    with pytest.raises(AIServiceError):
        await invalid_url_svc.chat_completion([{"role": "user", "content": "hi"}])
    with pytest.raises(AIServiceError):
        _ = [c async for c in invalid_url_svc.stream_chat_completion([{"role": "user", "content": "hi"}])]

    for bad_resp in [
        httpx.Response(200, content=b"not-json"),
        httpx.Response(200, json={"choices": []}),
        httpx.Response(200, json={"choices": [{"message": {"content": None}}]}),
    ]:
        malformed_svc = AIService(
            RuntimeAIConfig(
                base_url="https://mock.local/v1",
                api_key="sk-ok",
                primary_model="m-primary",
                fast_model="m-fast",
            ),
            transport=httpx.MockTransport(lambda _req, r=bad_resp: r),
            retry_base_delay=0.01,
        )
        with pytest.raises(AIServiceError):
            await malformed_svc.chat_completion([{"role": "user", "content": "hi"}])


async def test_pick_model_fallback_and_empty_error():
    primary_only = AIService(
        RuntimeAIConfig(
            base_url="https://mock.local/v1",
            api_key="sk-test",
            primary_model="m-primary",
            fast_model="",
        ),
        transport=httpx.MockTransport(
            lambda _req: httpx.Response(200, json={"choices": [{"message": {"content": "OK"}}]})
        ),
        retry_base_delay=0.01,
    )
    assert primary_only._pick_model("fast") == "m-primary"
    ok, _ms, model, _msg = await primary_only.test_connection()
    assert ok is True
    assert model == "m-primary"

    fast_only = AIService(
        RuntimeAIConfig(
            base_url="https://mock.local/v1",
            api_key="sk-test",
            primary_model="",
            fast_model="m-fast",
        )
    )
    assert fast_only._pick_model("primary") == "m-fast"

    neither = AIService(
        RuntimeAIConfig(
            base_url="https://mock.local/v1",
            api_key="sk-test",
            primary_model="   ",
            fast_model="",
        )
    )
    with pytest.raises(AIServiceError):
        neither._pick_model("fast")
    with pytest.raises(AIServiceError):
        neither._pick_model("primary")
    ok2, _ms2, model2, msg2 = await neither.test_connection()
    assert ok2 is False
    assert model2 == ""
    assert "模型" in msg2
