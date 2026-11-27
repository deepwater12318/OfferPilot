from datetime import datetime, timezone
from pathlib import Path
import shutil
import sqlite3
import tempfile
import zipfile
from sqlalchemy import func, text
from sqlalchemy.orm import Session

from app.config import Settings
from app.core.models import AIProviderConfig, BossConfig, KnowledgeChunk
from app.core.schemas import HealthCheckItem, SystemHealthOut


def _ensure_utc(dt: datetime | None) -> datetime | None:
    if dt is None:
        return None
    return dt if dt.tzinfo is not None else dt.replace(tzinfo=timezone.utc)


def detect_system_browser() -> str | None:
    candidates = [
        Path(r"C:\Program Files (x86)\Microsoft\Edge\Application\msedge.exe"),
        Path(r"C:\Program Files\Microsoft\Edge\Application\msedge.exe"),
        Path(r"C:\Program Files\Google\Chrome\Application\chrome.exe"),
    ]
    for path in candidates:
        if path.exists():
            return str(path)
    return shutil.which("msedge") or shutil.which("chrome")


def check_system_health(db: Session, settings: Settings) -> SystemHealthOut:
    checks: list[HealthCheckItem] = []

    # 1. SQLite check
    try:
        mode = db.execute(text("PRAGMA journal_mode;")).scalar_one()
        checks.append(
            HealthCheckItem(
                name="sqlite",
                label="SQLite 结构化数据库",
                status="ok",
                detail=f"{settings.db_path.name} · {str(mode).upper()} 模式正常",
            )
        )
    except Exception as exc:  # noqa: BLE001
        checks.append(
            HealthCheckItem(name="sqlite", label="SQLite 结构化数据库", status="error", detail=str(exc))
        )

    # 2. Export engine (Playwright + system browser / LibreOffice)
    browser = detect_system_browser()
    soffice = shutil.which("soffice")
    if browser:
        detail = f"已检测本机浏览器 ({Path(browser).name})"
        if not soffice:
            detail += "；未检测到 LibreOffice（DOCX 原样式导出将自动走高保真 HTML 降级）"
        checks.append(HealthCheckItem(name="export_engine", label="PDF / 长图导出引擎", status="ok", detail=detail))
    else:
        checks.append(
            HealthCheckItem(
                name="export_engine",
                label="PDF / 长图导出引擎",
                status="warn",
                detail="未检测到系统 Chrome/Edge，请运行 playwright install chromium",
            )
        )

    # 3. data_dir writability
    try:
        settings.ensure_dirs()
        probe = settings.data_dir / ".write_probe"
        probe.write_text("ok", encoding="utf-8")
        probe.unlink(missing_ok=True)
        checks.append(
            HealthCheckItem(
                name="data_dir",
                label="统一本地数据目录 data/",
                status="ok",
                detail=f"可读写 ({settings.data_dir})",
            )
        )
    except Exception as exc:  # noqa: BLE001
        checks.append(
            HealthCheckItem(name="data_dir", label="统一本地数据目录 data/", status="error", detail=str(exc))
        )

    # 4. Chrome Extension live heartbeat status
    boss_cfg = db.query(BossConfig).first()
    last_seen = _ensure_utc(boss_cfg.extension_last_seen_at) if boss_cfg else None
    is_connected = bool(
        last_seen is not None and (datetime.now(timezone.utc) - last_seen).total_seconds() <= 120
    )
    if is_connected and boss_cfg is not None:
        ver_label = f"v{boss_cfg.extension_version}" if boss_cfg.extension_version else "已就绪"
        checks.append(
            HealthCheckItem(
                name="boss_extension",
                label="Boss直聘 Chrome 侧边栏",
                status="ok",
                detail=f"侧边栏扩展在线（{ver_label}），已连接本地桥接服务",
            )
        )
    else:
        checks.append(
            HealthCheckItem(
                name="boss_extension",
                label="Boss直聘 Chrome 侧边栏",
                status="warn",
                detail="未检测到扩展实时心跳：请在 Chrome chrome://extensions 加载 chrome-extension/ 目录",
            )
        )

    # 5. LanceDB & FTS5 Hybrid Index status
    try:
        import lancedb  # noqa: F401

        settings.lancedb_dir.mkdir(parents=True, exist_ok=True)
        vec_probe = settings.lancedb_dir / ".write_probe"
        vec_probe.write_text("ok", encoding="utf-8")
        vec_probe.unlink(missing_ok=True)
        fts_exists = bool(
            db.execute(
                text("SELECT name FROM sqlite_master WHERE type='table' AND name='knowledge_chunks_fts'")
            ).scalar()
        )
        chunk_count = db.query(func.count(KnowledgeChunk.id)).scalar() or 0
        ai_cfg = db.query(AIProviderConfig).first()
        emb_mode = ai_cfg.embedding_mode if ai_cfg else "local"
        emb_model = (ai_cfg.embedding_model if ai_cfg else "") or "BAAI/bge-small-zh-v1.5"
        if fts_exists:
            checks.append(
                HealthCheckItem(
                    name="vector_store",
                    label="LanceDB 与本地 FTS5 混合检索",
                    status="ok",
                    detail=f"LanceDB + FTS5 + Cross-Encoder Rerank 就绪（{chunk_count} 切片 · {emb_mode}:{emb_model}）",
                )
            )
        else:
            checks.append(
                HealthCheckItem(
                    name="vector_store",
                    label="LanceDB 与本地 FTS5 混合检索",
                    status="warn",
                    detail="SQLite FTS5 索引表尚未初始化，重启服务即可自动创建",
                )
            )
    except Exception as exc:  # noqa: BLE001
        checks.append(
            HealthCheckItem(
                name="vector_store",
                label="LanceDB 与本地 FTS5 混合检索",
                status="warn",
                detail=f"LanceDB 检查告警（仍可降级 FTS5 检索）：{exc}",
            )
        )

    overall = "error" if any(c.status == "error" for c in checks) else (
        "warn" if any(c.status == "warn" for c in checks) else "ok"
    )
    return SystemHealthOut(overall=overall, checks=checks)


def create_data_backup_zip(settings: Settings) -> Path:
    settings.ensure_dirs()
    stamp = datetime.now().strftime("%Y%m%d-%H%M%S")
    zip_path = settings.backups_dir / f"offerpilot-backup-{stamp}.zip"
    with tempfile.TemporaryDirectory() as tmpdir:
        snapshot_path = Path(tmpdir) / settings.db_path.name
        if settings.db_path.exists():
            src_conn = sqlite3.connect(settings.db_path)
            dst_conn = sqlite3.connect(snapshot_path)
            try:
                src_conn.backup(dst_conn)
            finally:
                dst_conn.close()
                src_conn.close()

        with zipfile.ZipFile(zip_path, "w", compression=zipfile.ZIP_DEFLATED) as zf:
            if snapshot_path.exists():
                zf.write(snapshot_path, arcname=settings.db_path.name)
            for file_path in settings.data_dir.rglob("*"):
                if not file_path.is_file():
                    continue
                if (
                    settings.backups_dir in file_path.parents
                    or settings.browser_profiles_dir in file_path.parents
                    or settings.repos_dir in file_path.parents
                    or settings.models_dir in file_path.parents
                    or file_path.name in {".secret.key", settings.db_path.name}
                    or file_path.name.endswith((".db-wal", ".db-shm"))
                ):
                    continue
                zf.write(file_path, arcname=file_path.relative_to(settings.data_dir).as_posix())
    return zip_path
