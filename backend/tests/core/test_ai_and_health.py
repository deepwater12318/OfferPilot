"""核心设置、AI 客户端与系统运维测试：覆盖 API Key 脱敏保存与密钥轮换容错、LLM 重试/流式输出/模型拉取、健康检查及在线数据库备份。

Mock/Fixture 策略：
- 使用 httpx.MockTransport 拦截并模拟上游 OpenAI/Ollama HTTP 响应（如 429 限流、401 鉴权失败、SSE 流式块）。
- 使用 monkeypatch 替换路由层构建 AI 服务的工厂函数，配合 api_client 和 test_settings 验证配置保存与在线备份。
"""

import io
import sqlite3
import zipfile
import httpx
import pytest

from app.core.ai_service import (
    AIService,
    AIServiceError,
    RuntimeAIConfig,
    build_ai_service,
    build_ephemeral_ai_service,
    normalize_base_url,
)
from app.core.crypto import SecretBox
from app.main import create_app


# 验证保存 AI 配置时会对 API Key 脱敏返回，且后续仅更新模型字段时不会覆盖或丢失已加密保存的旧密钥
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


# 验证 AIService 遇到 HTTP 429 限流时自动重试，并能按 fast / primary 档位路由到对应的模型名称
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


# 验证流式 SSE 增量片段解析、401 鉴权失败抛出 AIServiceError，以及连通性测试接口返回状态与延迟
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


# 验证 AI 配置连通性测试接口正确调用后端服务并透传测试结果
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


# 验证系统健康检查返回数据库与目录状态，且导出的备份 ZIP 包含主库并剔除密钥与历史备份目录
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


# 验证开启 WAL 模式下执行备份会使用 SQLite 在线备份合并未落盘数据，并跳过 -wal/-shm 临时文件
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


# 验证本地密钥文件丢失或轮换后，系统能平滑降级清空无效密文且允许用户重新录入新 API Key 恢复可用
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


# 验证流式请求遇到 429 自动重试、安全跳过 delta 为 null 的片段，并在非法 URL 或畸形响应体时统一抛出 AIServiceError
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


# 验证仅配置单一模型时的 primary/fast 互相兜底策略，以及双模型均为空时明确报错提示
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


# 验证 Base URL 自动裁剪尾部多余路径（如 /chat/completions、/models），且报错摘要会截断长度并屏蔽明文密钥
async def test_normalize_base_url_and_upstream_error_detail():
    assert normalize_base_url("  http://127.0.0.1:3065/v1/  ") == "http://127.0.0.1:3065/v1"
    assert normalize_base_url("http://127.0.0.1:3065/v1/chat/completions") == "http://127.0.0.1:3065/v1"
    assert normalize_base_url("http://127.0.0.1:3065/v1/chat/completions/") == "http://127.0.0.1:3065/v1"
    assert normalize_base_url("http://127.0.0.1:3065/v1/models/") == "http://127.0.0.1:3065/v1"

    captured_urls: list[str] = []

    def handler(request: httpx.Request) -> httpx.Response:
        captured_urls.append(str(request.url))
        return httpx.Response(
            401,
            json={
                "error": {
                    "message": "Invalid API key provided: sk-relay-secret-abcdef1234"
                }
            },
        )

    svc = AIService(
        RuntimeAIConfig(
            base_url="  http://127.0.0.1:3065/v1/chat/completions/  ",
            api_key="sk-relay-secret-abcdef1234",
            primary_model="gpt-4o",
            fast_model="gpt-4o-mini",
        ),
        transport=httpx.MockTransport(handler),
        retry_base_delay=0.01,
    )
    assert svc._endpoint() == "http://127.0.0.1:3065/v1/chat/completions"
    assert svc._models_endpoint() == "http://127.0.0.1:3065/v1/models"

    with pytest.raises(AIServiceError) as exc_info:
        await svc.chat_completion([{"role": "user", "content": "hi"}])
    err_msg = str(exc_info.value)
    assert "HTTP 401" in err_msg
    assert "Invalid API key" in err_msg
    assert "sk-relay-secret-abcdef1234" not in err_msg
    assert captured_urls == ["http://127.0.0.1:3065/v1/chat/completions"]

    # 404 detail extraction and long message truncation (<= 200 chars)
    long_msg = "model not found: " + ("x" * 300)
    svc_404 = AIService(
        RuntimeAIConfig(
            base_url="http://127.0.0.1:3065/v1",
            api_key="custom-relay-token-9999",
            primary_model="nonexistent-model",
            fast_model="nonexistent-model",
        ),
        transport=httpx.MockTransport(
            lambda _req: httpx.Response(404, json={"detail": long_msg})
        ),
        retry_base_delay=0.01,
    )
    with pytest.raises(AIServiceError) as exc_404:
        await svc_404.chat_completion([{"role": "user", "content": "hi"}])
    msg_404 = str(exc_404.value)
    assert "HTTP 404" in msg_404
    assert "model not found:" in msg_404
    assert len(msg_404) < 240

    # Streaming HTTP error also includes upstream error detail without ResponseNotRead crash
    stream_404 = AIService(
        RuntimeAIConfig(
            base_url="http://127.0.0.1:3065/v1",
            api_key="custom-relay-token-9999",
            primary_model="missing-stream-model",
            fast_model="missing-stream-model",
        ),
        transport=httpx.MockTransport(
            lambda _req: httpx.Response(
                404,
                json={"error": {"message": "model not found for custom-relay-token-9999"}},
            )
        ),
        retry_base_delay=0.01,
    )
    with pytest.raises(AIServiceError) as exc_stream:
        _ = [c async for c in stream_404.stream_chat_completion([{"role": "user", "content": "hi"}])]
    stream_msg = str(exc_stream.value)
    assert "HTTP 404" in stream_msg
    assert "model not found" in stream_msg
    assert "custom-relay-token-9999" not in stream_msg


# 验证拉取模型列表兼容 OpenAI、Ollama 与纯数组格式并排序去重，401 失败时不泄露密钥
async def test_ai_service_list_models_supports_openai_ollama_list_and_errors():
    # 1. OpenAI format with duplicates
    seen_headers: list[dict[str, str]] = []

    def openai_handler(request: httpx.Request) -> httpx.Response:
        seen_headers.append(dict(request.headers))
        assert str(request.url) == "http://127.0.0.1:3065/v1/models"
        return httpx.Response(
            200,
            json={
                "object": "list",
                "data": [
                    {"id": "gpt-4o"},
                    {"id": "claude-3-7-sonnet"},
                    {"id": "gpt-4o"},
                ],
            },
        )

    openai_svc = AIService(
        RuntimeAIConfig(
            base_url="http://127.0.0.1:3065/v1/models",
            api_key="sk-relay-abc",
            primary_model="",
            fast_model="",
        ),
        transport=httpx.MockTransport(openai_handler),
    )
    ok, models, msg = await openai_svc.list_models()
    assert ok is True
    assert models == ["claude-3-7-sonnet", "gpt-4o"]
    assert msg == "成功获取 2 个可用模型"
    assert seen_headers[-1].get("authorization") == "Bearer sk-relay-abc"

    # 2. Ollama format without api_key (must not send Authorization header)
    def ollama_handler(request: httpx.Request) -> httpx.Response:
        assert "authorization" not in {k.lower() for k in request.headers.keys()}
        return httpx.Response(
            200,
            json={"models": [{"name": "qwen2.5:14b"}, {"id": "llama3:8b"}]},
        )

    ollama_svc = AIService(
        RuntimeAIConfig(
            base_url="http://127.0.0.1:11434/v1/",
            api_key="",
            primary_model="",
            fast_model="",
        ),
        transport=httpx.MockTransport(ollama_handler),
    )
    ok2, models2, msg2 = await ollama_svc.list_models()
    assert ok2 is True
    assert models2 == ["llama3:8b", "qwen2.5:14b"]
    assert msg2 == "成功获取 2 个可用模型"

    # 3. Plain list formats
    list_obj_svc = AIService(
        RuntimeAIConfig("http://mock.local/v1", "", "", ""),
        transport=httpx.MockTransport(
            lambda _req: httpx.Response(200, json=[{"id": "m-b"}, {"id": "m-a"}])
        ),
    )
    ok3, models3, _ = await list_obj_svc.list_models()
    assert ok3 is True
    assert models3 == ["m-a", "m-b"]

    list_str_svc = AIService(
        RuntimeAIConfig("http://mock.local/v1", "", "", ""),
        transport=httpx.MockTransport(
            lambda _req: httpx.Response(200, json=["z-model", "a-model"])
        ),
    )
    ok4, models4, _ = await list_str_svc.list_models()
    assert ok4 is True
    assert models4 == ["a-model", "z-model"]

    # 4. Upstream 401 failure (must include detail and never echo api key)
    fail_svc = AIService(
        RuntimeAIConfig("http://127.0.0.1:3065/v1", "sk-leak-999999", "", ""),
        transport=httpx.MockTransport(
            lambda _req: httpx.Response(
                401, json={"error": {"message": "Invalid token sk-leak-999999"}}
            )
        ),
    )
    ok5, models5, msg5 = await fail_svc.list_models()
    assert ok5 is False
    assert models5 == []
    assert "HTTP 401" in msg5
    assert "Invalid token" in msg5
    assert "sk-leak-999999" not in msg5


# 验证测试连通性接口优先使用前端未保存的表单参数，密钥留空时回退读取数据库已存密钥且不修改库中配置
async def test_ai_config_test_endpoint_uses_unsaved_payload_and_db_fallback(api_client, monkeypatch):
    # First save a DB config with DeepSeek
    save_resp = await api_client.put(
        "/api/core/ai-config",
        json={
            "preset_name": "deepseek",
            "base_url": "https://api.deepseek.com/v1",
            "api_key": "sk-saved-db-1111",
            "primary_model": "deepseek-chat",
            "fast_model": "deepseek-chat",
        },
    )
    assert save_resp.status_code == 200

    captured: list[RuntimeAIConfig] = []

    def fake_ephemeral(db, secret_box, *, base_url=None, api_key=None, primary_model=None, fast_model=None):
        svc = build_ephemeral_ai_service(
            db,
            secret_box,
            base_url=base_url,
            api_key=api_key,
            primary_model=primary_model,
            fast_model=fast_model,
        )
        captured.append(svc.config)

        def mock_handler(request: httpx.Request) -> httpx.Response:
            assert str(request.url) == f"{svc.config.base_url}/chat/completions"
            assert request.headers.get("authorization") == f"Bearer {svc.config.api_key}"
            return httpx.Response(200, json={"choices": [{"message": {"content": "OK"}}]})

        svc._transport = httpx.MockTransport(mock_handler)
        return svc

    monkeypatch.setattr("app.core.router.build_ephemeral_ai_service", fake_ephemeral)

    # Unsaved relay config with new key
    resp = await api_client.post(
        "/api/core/ai-config/test",
        json={
            "base_url": "http://127.0.0.1:3065/v1/chat/completions",
            "api_key": "sk-unsaved-relay-2222",
            "primary_model": "claude-3-7-sonnet",
            "fast_model": "claude-3-5-haiku",
        },
    )
    assert resp.status_code == 200
    body = resp.json()
    assert body["ok"] is True
    assert body["model"] == "claude-3-5-haiku"
    assert captured[-1] == RuntimeAIConfig(
        base_url="http://127.0.0.1:3065/v1",
        api_key="sk-unsaved-relay-2222",
        primary_model="claude-3-7-sonnet",
        fast_model="claude-3-5-haiku",
    )

    # Unsaved base_url/model with blank api_key must fall back to saved DB key
    resp2 = await api_client.post(
        "/api/core/ai-config/test",
        json={
            "base_url": "http://127.0.0.1:3065/v1",
            "api_key": "",
            "primary_model": "deepseek-v3",
            "fast_model": "deepseek-chat",
        },
    )
    assert resp2.status_code == 200
    assert resp2.json()["ok"] is True
    assert captured[-1].api_key == "sk-saved-db-1111"

    # Saved DB config must remain unchanged
    cfg_resp = await api_client.get("/api/core/ai-config")
    assert cfg_resp.status_code == 200
    assert cfg_resp.json()["base_url"] == "https://api.deepseek.com/v1"
    assert cfg_resp.json()["api_key_masked"] == "sk-••••••••1111"


# 验证获取模型列表接口在不同上游格式（OpenAI/Ollama）下的成功解析与鉴权失败降级返回
async def test_ai_config_models_endpoint_openai_ollama_and_failure(api_client, monkeypatch):
    mode = {"current": "openai"}

    def fake_ephemeral(db, secret_box, *, base_url=None, api_key=None, primary_model=None, fast_model=None):
        svc = build_ephemeral_ai_service(
            db,
            secret_box,
            base_url=base_url,
            api_key=api_key,
            primary_model=primary_model,
            fast_model=fast_model,
        )

        def mock_handler(request: httpx.Request) -> httpx.Response:
            if mode["current"] == "openai":
                assert request.headers.get("authorization") == "Bearer sk-relay-models"
                return httpx.Response(
                    200,
                    json={"data": [{"id": "gpt-4.1"}, {"id": "claude-3-7-sonnet"}]},
                )
            if mode["current"] == "ollama":
                return httpx.Response(
                    200,
                    json={"models": [{"name": "qwen2.5:14b"}, {"name": "qwen2.5:7b"}]},
                )
            return httpx.Response(
                401,
                json={"error": {"message": "unauthorized relay key"}},
            )

        svc._transport = httpx.MockTransport(mock_handler)
        return svc

    monkeypatch.setattr("app.core.router.build_ephemeral_ai_service", fake_ephemeral)

    resp_openai = await api_client.post(
        "/api/core/ai-config/models",
        json={"base_url": "http://127.0.0.1:3065/v1", "api_key": "sk-relay-models"},
    )
    assert resp_openai.status_code == 200
    assert resp_openai.json() == {
        "ok": True,
        "models": ["claude-3-7-sonnet", "gpt-4.1"],
        "message": "成功获取 2 个可用模型",
    }

    mode["current"] = "ollama"
    resp_ollama = await api_client.post(
        "/api/core/ai-config/models",
        json={"base_url": "http://127.0.0.1:11434/v1"},
    )
    assert resp_ollama.status_code == 200
    assert resp_ollama.json() == {
        "ok": True,
        "models": ["qwen2.5:14b", "qwen2.5:7b"],
        "message": "成功获取 2 个可用模型",
    }

    mode["current"] = "error"
    resp_err = await api_client.post("/api/core/ai-config/models")
    assert resp_err.status_code == 200
    err_body = resp_err.json()
    assert err_body["ok"] is False
    assert err_body["models"] == []
    assert "HTTP 401" in err_body["message"]
    assert "unauthorized relay key" in err_body["message"]
