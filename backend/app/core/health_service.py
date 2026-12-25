"""系统健康自检与全量数据备份服务模块。

职责：
1. 检查本地基础设施就绪度：SQLite WAL 状态、本机浏览器/LibreOffice 导出环境、`data/` 读写权限、Chrome 侧边栏扩展心跳及 LanceDB/FTS5 混合检索状态。
2. 提供一键导出热备份 ZIP 能力，使用 SQLite 在线备份 API 生成一致性数据库快照并打包用户资产。

上下游调用关系：
- 上游：`app.core.router` 暴露 `/api/core/health` 和 `/api/core/backup` 接口调用本模块。
- 下游：读取 `Settings` 路径并查询 `AIProviderConfig`、`BossConfig`、`KnowledgeChunk` 表状态。
"""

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
    """将数据库取出的时间统一归一化为带 UTC 时区的 datetime，防止 naive 与 aware 时间相减报 TypeError。"""
    if dt is None:
        return None
    # SQLite 存储 datetime 时默认不保留 tzinfo，读出后往往是 naive datetime，这里补齐为 UTC
    return dt if dt.tzinfo is not None else dt.replace(tzinfo=timezone.utc)


def detect_system_browser() -> str | None:
    """探测本机可用的 Edge/Chrome 浏览器可执行文件路径（用于 Playwright 无头渲染导出 PDF/长图）。"""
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
    """执行五项核心基础设施健康检查并返回汇总诊断结果。

    参数：
        db: 当前请求的 SQLAlchemy Session。
        settings: 应用全局配置，提供本地目录与数据库路径。
    返回：
        `SystemHealthOut`，包含整体状态（ok/warn/error）与逐项检查明细。
    """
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
        # 通过真实写入并清理探针文件校验磁盘可写性，比仅检查权限位更可靠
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
    # 扩展最近一次心跳在 120 秒内视为在线连接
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

    # 整体状态按最严重等级聚合：任一 error -> error；否则任一 warn -> warn；全部 ok -> ok
    overall = "error" if any(c.status == "error" for c in checks) else (
        "warn" if any(c.status == "warn" for c in checks) else "ok"
    )
    return SystemHealthOut(overall=overall, checks=checks)


def create_data_backup_zip(settings: Settings) -> Path:
    """创建本地全量数据备份 ZIP 包并返回其路径。

    关键设计：
    - 使用 `sqlite3.Connection.backup()` 进行热备份快照，避免直接拷贝 WAL 模式下的 `.db` 导致事务不一致或缺失 `-wal` 增量数据。
    - 显式排除 `.secret.key`（安全隔离）、历史备份包、浏览器登录态目录以及大体积模型/代码仓库缓存目录。

    参数：
        settings: 应用全局配置对象。
    返回：
        生成的备份压缩包 `Path`。
    """
    settings.ensure_dirs()
    stamp = datetime.now().strftime("%Y%m%d-%H%M%S")
    zip_path = settings.backups_dir / f"offerpilot-backup-{stamp}.zip"
    with tempfile.TemporaryDirectory() as tmpdir:
        snapshot_path = Path(tmpdir) / settings.db_path.name
        if settings.db_path.exists():
            src_conn = sqlite3.connect(settings.db_path)
            dst_conn = sqlite3.connect(snapshot_path)
            try:
                # 在线热备会把主库与 WAL 中的已提交页完整合并写入临时快照文件，无需停服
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
                # 跳过：已有备份、浏览器 Cookie/缓存、仓库与模型缓存、密钥文件以及原始未合并的 db/wal/shm 文件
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
