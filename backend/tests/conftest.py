import os
from pathlib import Path
import pytest
from httpx import ASGITransport, AsyncClient

os.environ.setdefault("OFFERPILOT_FAST_TEST_EMBEDDINGS", "1")

from app.config import Settings
from app.core.database import create_engine_and_sessionmaker, init_db
from app.main import create_app


@pytest.fixture()
def test_settings(tmp_path: Path) -> Settings:
    data_dir = tmp_path / "data"
    settings = Settings(data_dir=data_dir)
    settings.ensure_dirs()
    return settings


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


@pytest.fixture()
async def api_client(test_settings: Settings):
    app = create_app(test_settings)
    transport = ASGITransport(app=app)
    try:
        async with AsyncClient(transport=transport, base_url="http://testserver") as client:
            yield client
    finally:
        app.state.engine.dispose()
