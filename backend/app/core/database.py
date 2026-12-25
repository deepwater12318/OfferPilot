"""SQLite 数据库引擎初始化、幂等增量迁移与 WAL 生命周期管理模块。

职责：
1. 定义所有 ORM 模型共享的 SQLAlchemy `Base` 基类。
2. 创建开启 WAL 日志模式与外键约束的 SQLite `Engine` 和 `sessionmaker`。
3. 在应用启动时建表并执行幂等轻量 Schema 迁移（增量字段 + FTS5 全文检索虚表）。
4. 在应用停机时提供 WAL 日志截断归并函数 `checkpoint_wal`。

上下游调用关系：
- 上游：`app.main.create_app` 调用 `create_engine_and_sessionmaker` 与 `init_db`，并在 `lifespan` 退出阶段调用 `checkpoint_wal`。
- 下游：`app.core.models` 及各业务模块模型继承 `Base`。
"""

from pathlib import Path
from sqlalchemy import Engine, create_engine, event, text
from sqlalchemy.orm import DeclarativeBase, Session, sessionmaker


class Base(DeclarativeBase):
    """全局 SQLAlchemy 2.0 ORM 模型声明基类。"""

    pass


# 轻量级增量迁移清单：针对早期版本已存在的 boss_configs 表补齐后续新增列，避免强依赖 Alembic
_BOSS_CONFIG_MIGRATION_COLUMNS: tuple[tuple[str, str], ...] = (
    ("ai_match_enabled", "BOOLEAN NOT NULL DEFAULT 1"),
    ("include_keywords_json", "TEXT NOT NULL DEFAULT '[]'"),
    ("include_match_mode", "VARCHAR(16) NOT NULL DEFAULT 'any'"),
    ("target_cities_json", "TEXT NOT NULL DEFAULT '[]'"),
    ("batch_size", "INTEGER NOT NULL DEFAULT 10"),
    ("company_lookup_enabled", "BOOLEAN NOT NULL DEFAULT 1"),
    ("company_lookup_provider", "VARCHAR(32) NOT NULL DEFAULT 'qichacha'"),
    ("send_resume_image", "BOOLEAN NOT NULL DEFAULT 1"),
    ("headless_worker", "BOOLEAN NOT NULL DEFAULT 1"),
)


def _migrate_sqlite_schema(engine: Engine) -> None:
    """幂等执行 SQLite 增量迁移：补齐 boss_configs 新增列并初始化知识库 FTS5 全文检索虚表。"""
    with engine.begin() as conn:
        cols = {
            row[1]
            for row in conn.execute(text("PRAGMA table_info(boss_configs)")).fetchall()
        }
        # 仅在 boss_configs 已存在（cols 非空）且缺失目标列时执行 ALTER TABLE，保证多次启动安全幂等
        if cols:
            for col_name, col_def in _BOSS_CONFIG_MIGRATION_COLUMNS:
                if col_name not in cols:
                    conn.execute(text(f"ALTER TABLE boss_configs ADD COLUMN {col_name} {col_def}"))

        # 创建基于 SQLite FTS5 的倒排全文索引虚表，与 LanceDB 向量检索配合构成混合检索底座
        conn.execute(
            text(
                """
                CREATE VIRTUAL TABLE IF NOT EXISTS knowledge_chunks_fts USING fts5(
                    chunk_id UNINDEXED,
                    knowledge_item_id UNINDEXED,
                    title,
                    heading_path,
                    child_text,
                    tokens
                )
                """
            )
        )


def create_engine_and_sessionmaker(db_path: Path) -> tuple[Engine, sessionmaker[Session]]:
    """创建 SQLite Engine 与 Session 工厂，并注册连接级 PRAGMA 钩子。

    参数：
        db_path: SQLite 数据库文件路径。
    返回：
        `(engine, session_local)` 二元组。
    """
    db_path.parent.mkdir(parents=True, exist_ok=True)
    engine = create_engine(
        f"sqlite:///{db_path.as_posix()}",
        # FastAPI 异步请求与后台线程池可能跨线程传递或使用连接，禁用同线程校验以适配连接池
        connect_args={"check_same_thread": False},
        future=True,
    )

    @event.listens_for(engine, "connect")
    def _set_sqlite_pragmas(dbapi_connection, _connection_record):
        """每次建立底层 SQLite 连接时自动开启 WAL 模式与外键约束。"""
        cursor = dbapi_connection.cursor()
        # 开启 WAL（Write-Ahead Logging）模式：允许读写并发，大幅降低后台 Worker 与 Web 请求并发写时的 database is locked 概率
        cursor.execute("PRAGMA journal_mode=WAL;")
        # SQLite 默认关闭外键级联检查，显式开启以保证 ON DELETE CASCADE / SET NULL 生效
        cursor.execute("PRAGMA foreign_keys=ON;")
        cursor.close()

    # expire_on_commit=False：避免 commit 后访问 ORM 对象属性时触发隐式延迟查询或 Detach 报错
    session_local = sessionmaker(bind=engine, autoflush=False, autocommit=False, expire_on_commit=False)
    return engine, session_local


def init_db(engine: Engine) -> None:
    """导入 ORM 模型完成元数据注册，创建缺失表并执行增量 Schema 迁移。"""
    # 延迟导入确保所有表模型都已挂载到 Base.metadata 上，同时避免循环导入
    import app.core.models  # noqa: F401
    Base.metadata.create_all(bind=engine)
    _migrate_sqlite_schema(engine)


def checkpoint_wal(engine: Engine) -> None:
    """在服务优雅停机时尽力将 SQLite WAL 日志归并回主库文件并截断 `-wal` 文件。

    参数：
        engine: 当前应用的 SQLAlchemy Engine。
    副作用：
        执行 `PRAGMA wal_checkpoint(TRUNCATE);`；停机阶段容错，任何异常均被吞掉以免阻断进程退出。
    """
    try:
        with engine.connect() as conn:
            conn.execute(text("PRAGMA wal_checkpoint(TRUNCATE);"))
    except Exception:
        pass
