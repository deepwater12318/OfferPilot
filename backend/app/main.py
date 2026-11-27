from collections.abc import AsyncGenerator, Generator
from contextlib import asynccontextmanager
from fastapi import FastAPI, Request
from fastapi.middleware.cors import CORSMiddleware
from sqlalchemy.orm import Session

from app.boss.router import boss_router, kanban_router
from app.boss.worker import BossWorkerManager
from app.config import Settings
from app.core.crypto import SecretBox
from app.core.database import checkpoint_wal, create_engine_and_sessionmaker, init_db
from app.core.router import router as core_router
from app.interview.embeddings import EMBEDDING_DIM
from app.interview.reranker import CrossEncoderReranker
from app.interview.router import interview_router
from app.interview.vector_store import HybridIndexManager
from app.resume.router import router as resume_router


def get_db(request: Request) -> Generator[Session, None, None]:
    session_local = request.app.state.session_local
    db = session_local()
    try:
        yield db
    finally:
        db.close()


def create_app(settings: Settings | None = None) -> FastAPI:
    cfg = settings or Settings()
    cfg.ensure_dirs()
    engine, session_local = create_engine_and_sessionmaker(cfg.db_path)
    init_db(engine)

    secret_box = SecretBox(cfg.secret_key_path)
    boss_worker = BossWorkerManager(settings=cfg, session_local=session_local, secret_box=secret_box)
    hybrid_index = HybridIndexManager(lancedb_dir=cfg.lancedb_dir, dim=EMBEDDING_DIM)
    reranker = CrossEncoderReranker(cache_dir=cfg.models_dir)

    @asynccontextmanager
    async def lifespan(_app: FastAPI) -> AsyncGenerator[None, None]:
        try:
            yield
        finally:
            boss_worker.shutdown()
            checkpoint_wal(engine)
            engine.dispose()

    app = FastAPI(title="OfferPilot Local Workbench", version="0.1.0", lifespan=lifespan)
    app.state.settings = cfg
    app.state.engine = engine
    app.state.session_local = session_local
    app.state.secret_box = secret_box
    app.state.boss_worker = boss_worker
    app.state.hybrid_index = hybrid_index
    app.state.reranker = reranker

    app.add_middleware(
        CORSMiddleware,
        allow_origins=["http://127.0.0.1:5173", "http://localhost:5173", "http://127.0.0.1:8000", "http://localhost:8000"],
        allow_origin_regex=r"^chrome-extension://.*$",
        allow_credentials=True,
        allow_methods=["*"],
        allow_headers=["*"],
    )

    app.include_router(core_router)
    app.include_router(resume_router)
    app.include_router(interview_router)
    app.include_router(boss_router)
    app.include_router(kanban_router)

    @app.get("/api/healthz")
    def healthz():
        return {"status": "ok", "data_dir": str(cfg.data_dir)}

    return app


_default_app: FastAPI | None = None


def __getattr__(name: str) -> FastAPI:
    global _default_app
    if name == "app":
        if _default_app is None:
            _default_app = create_app()
        return _default_app
    raise AttributeError(f"module {__name__!r} has no attribute {name!r}")
