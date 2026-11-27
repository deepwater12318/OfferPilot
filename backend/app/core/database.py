from pathlib import Path
from sqlalchemy import Engine, create_engine, event, text
from sqlalchemy.orm import DeclarativeBase, Session, sessionmaker


class Base(DeclarativeBase):
    pass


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
    """Idempotently add Phase 3.5 columns and Phase 2 FTS5 virtual table."""
    with engine.begin() as conn:
        cols = {
            row[1]
            for row in conn.execute(text("PRAGMA table_info(boss_configs)")).fetchall()
        }
        if cols:
            for col_name, col_def in _BOSS_CONFIG_MIGRATION_COLUMNS:
                if col_name not in cols:
                    conn.execute(text(f"ALTER TABLE boss_configs ADD COLUMN {col_name} {col_def}"))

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
    db_path.parent.mkdir(parents=True, exist_ok=True)
    engine = create_engine(
        f"sqlite:///{db_path.as_posix()}",
        connect_args={"check_same_thread": False},
        future=True,
    )

    @event.listens_for(engine, "connect")
    def _set_sqlite_pragmas(dbapi_connection, _connection_record):
        cursor = dbapi_connection.cursor()
        cursor.execute("PRAGMA journal_mode=WAL;")
        cursor.execute("PRAGMA foreign_keys=ON;")
        cursor.close()

    session_local = sessionmaker(bind=engine, autoflush=False, autocommit=False, expire_on_commit=False)
    return engine, session_local


def init_db(engine: Engine) -> None:
    import app.core.models  # noqa: F401
    Base.metadata.create_all(bind=engine)
    _migrate_sqlite_schema(engine)


def checkpoint_wal(engine: Engine) -> None:
    """Best-effort SQLite WAL truncate checkpoint on clean shutdown."""
    try:
        with engine.connect() as conn:
            conn.execute(text("PRAGMA wal_checkpoint(TRUNCATE);"))
    except Exception:
        pass
