"""FastAPI 应用装配与生命周期管理入口模块。

职责：
1. 创建并配置 FastAPI 实例，初始化目录、SQLite 引擎、加解密容器、后台 Worker、混合向量索引与重排器，并统一挂载至 `app.state`。
2. 配置本地前端与 Chrome 扩展的 CORS 跨域规则，注册 core / resume / interview / boss / kanban 全部业务路由。
3. 通过 `lifespan` 上下文在停机时优雅关闭后台浏览器 Worker、执行 SQLite WAL 归并并释放连接池。

上下游调用关系：
- 上游：Uvicorn / 测试固件通过导入 `app.main:app` 或调用 `create_app(settings)` 启动服务。
- 下游：各业务路由通过 `request.app.state` 共享配置、会话工厂、密钥盒、Worker 及检索组件。
"""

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
    """FastAPI 依赖注入函数：为单次 HTTP 请求提供并自动回收 SQLAlchemy Session。

    参数：
        request: FastAPI 请求对象，用于从 `app.state.session_local` 获取会话工厂。
    返回：
        按生成器协议产出的数据库 `Session`，请求结束后在 `finally` 中确保关闭。
    """
    session_local = request.app.state.session_local
    db = session_local()
    try:
        yield db
    finally:
        db.close()


def create_app(settings: Settings | None = None) -> FastAPI:
    """应用工厂函数：完成依赖装配、中间件配置、路由挂载并返回 FastAPI 实例。

    参数：
        settings: 可选的自定义配置对象（常用于测试注入临时目录）；为 None 时使用默认 `Settings()`。
    返回：
        配置完成的 `FastAPI` 应用实例。
    """
    cfg = settings or Settings()
    cfg.ensure_dirs()
    engine, session_local = create_engine_and_sessionmaker(cfg.db_path)
    init_db(engine)

    # 初始化全局共享的单例级服务组件，避免在每个请求中重复加载模型或重建连接
    secret_box = SecretBox(cfg.secret_key_path)
    boss_worker = BossWorkerManager(settings=cfg, session_local=session_local, secret_box=secret_box)
    hybrid_index = HybridIndexManager(lancedb_dir=cfg.lancedb_dir, dim=EMBEDDING_DIM)
    reranker = CrossEncoderReranker(cache_dir=cfg.models_dir)

    @asynccontextmanager
    async def lifespan(_app: FastAPI) -> AsyncGenerator[None, None]:
        """管理应用启动与优雅停机：退出时关闭后台任务并把 WAL 日志归并回主库文件。"""
        try:
            yield
        finally:
            boss_worker.shutdown()
            # 停机前执行 WAL TRUNCATE checkpoint，避免残留 -wal 文件导致备份或下次启动异常
            checkpoint_wal(engine)
            engine.dispose()

    app = FastAPI(title="OfferPilot Local Workbench", version="0.1.0", lifespan=lifespan)
    # 通过 app.state 进行轻量级依赖共享，解耦路由层与全局模块状态，方便测试隔离多实例
    app.state.settings = cfg
    app.state.engine = engine
    app.state.session_local = session_local
    app.state.secret_box = secret_box
    app.state.boss_worker = boss_worker
    app.state.hybrid_index = hybrid_index
    app.state.reranker = reranker

    # 放行本地 Vite/后端端口及 Chrome 侧边栏扩展（chrome-extension://*）的跨域请求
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
        """轻量级存活探针接口，不查数据库，用于确认进程与数据目录就绪。"""
        return {"status": "ok", "data_dir": str(cfg.data_dir)}

    return app


_default_app: FastAPI | None = None


def __getattr__(name: str) -> FastAPI:
    """模块级懒加载钩子（PEP 562）：仅在真正访问 `app.main.app` 时才执行 `create_app()`。

    这样设计可以防止测试代码仅导入 `create_app` 时意外触发默认 `data/` 初始化与建表。
    """
    global _default_app
    if name == "app":
        if _default_app is None:
            _default_app = create_app()
        return _default_app
    raise AttributeError(f"module {__name__!r} has no attribute {name!r}")
