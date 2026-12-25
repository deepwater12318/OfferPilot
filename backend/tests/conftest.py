"""全局测试夹具配置：为所有后端测试提供隔离的临时数据目录、SQLite WAL 数据库会话及异步 API 客户端。

Fixture 策略：
- 强制开启 OFFERPILOT_FAST_TEST_EMBEDDINGS=1 以跳过重量级本地向量模型加载。
- 每个用例基于 pytest 的 tmp_path 创建独立数据库和目录，用例结束自动释放引擎连接。
"""

import os
from pathlib import Path
import pytest
from httpx import ASGITransport, AsyncClient

os.environ.setdefault("OFFERPILOT_FAST_TEST_EMBEDDINGS", "1")

from app.config import Settings
from app.core.database import create_engine_and_sessionmaker, init_db
from app.main import create_app


# 为每个测试创建隔离的临时 data 目录配置并初始化必需子目录
@pytest.fixture()
def test_settings(tmp_path: Path) -> Settings:
    data_dir = tmp_path / "data"
    settings = Settings(data_dir=data_dir)
    settings.ensure_dirs()
    return settings


# 初始化带建表逻辑的 SQLite 同步数据库会话，用于直接测试 ORM 与数据库操作
@pytest.fixture()
def db_session(test_settings: Settings):
    engine, session_local = create_engine_and_sessionmaker(test_settings.db_path)
    init_db(engine)
    session = session_local()
    try:
        yield session
    finally:
        session.close()
        engine.dispose()


# 构建基于 ASGITransport 的内存级 FastAPI 异步测试客户端，避免真实端口监听
@pytest.fixture()
async def api_client(test_settings: Settings):
    app = create_app(test_settings)
    transport = ASGITransport(app=app)
    try:
        async with AsyncClient(transport=transport, base_url="http://testserver") as client:
            yield client
    finally:
        app.state.engine.dispose()
