# OfferPilot Phase 0 & Phase 1 实现计划

> **面向 AI 代理的工作者：** 必需子技能：使用 `subagent-driven-development`（推荐）或 `executing-plans` 逐任务实现此计划。步骤使用复选框（`- [ ]`）语法来跟踪进度。

**目标：** 交付可在本机 Windows 一键启动并立即投入实际求职使用的 **OfferPilot 统一求职工作台底座（Phase 0）** 与 **智能简历精修台（Phase 1）**，实现 PDF/DOCX 上传解析、多版本简历管理、预设模板与原样式双模式实时编辑、左预览 + 右上 Diff + 右下流式 Agent 三栏工作流、JD 关键词诊断、历史快照回滚，以及无损导出高清 PDF 与长图 PNG。

**架构：** 前后端分离的本地 Web 应用：`frontend/`（React 19 + Vite + TypeScript + Tailwind CSS）经由开发代理或生产静态托管访问本地 `backend/`（Python 3.12 + FastAPI，仅监听 `127.0.0.1:8000`）。后端严格按 `core/` 与 `resume/` 垂直模块隔离，使用 SQLite（WAL 模式，SQLAlchemy 2.0 + Pydantic v2）持久化数据，Fernet 本地对称加密保存 API Key，PyMuPDF + `python-docx` 负责解析与 XML 原样式回写，Playwright（优先复用本机 Chrome/Edge）负责 A4 矢量 PDF 与 2x 高清长图导出。

**技术栈：** Python 3.12 (`py -3.12`)、FastAPI、SQLAlchemy 2.0、Pydantic v2、cryptography (Fernet)、httpx、PyMuPDF (`fitz`)、`python-docx`、Playwright、pytest；Node v24 (`pnpm`)、React、TypeScript、Vite、Tailwind CSS、React Router、Vitest、Testing Library。

**规格：** [2026-11-21-offerpilot-design.md](file:///e:/AI工作站/get-a-job/docs/superpowers/specs/2026-11-21-offerpilot-design.md)

## 全局约束

- 运行平台：Windows 本地运行；本机 Python 通过 `py -3.12` 创建独立虚拟环境 `backend/.venv`（禁止直接调用可能命中 WindowsApps 存根的裸 `python`），前端统一使用 `pnpm`。
- 网络与安全边界：FastAPI 默认仅监听 `127.0.0.1:8000`；API Key 必须使用 Fernet 对称加密存入 SQLite，本地密钥文件固定位于 `./data/.secret.key` 并写入 `.gitignore`；任何配置查询接口禁止明文返回完整 API Key。
- 数据收敛：所有持久化文件（`offerpilot.db`、`.secret.key`、`uploads/`、`exports/`、`backups/`）统一位于可配置的 `DATA_DIR`（默认 `./data`）。
- 模块隔离：`resume` 模块仅通过 `core` 暴露的 Service / Session 接口访问共享能力（`AIService`、`JobPostingService`），禁止循环依赖。
- 导出与降级规则：`.docx` 原样式导出若本机未检测到 LibreOffice (`soffice`)，不得返回 500，必须自动降级为保真 HTML + Playwright 渲染导出并返回 `fallback_used: true` 与明确说明；Playwright 启动优先使用本机已安装的 `msedge` / `chrome` channel，避免强制下载大体积浏览器二进制。
- 严格 TDD：每个任务均先写失败测试 → 验证失败 → 编写最少可通过代码 → 运行测试验证通过 → 提交独立 commit。

---

## 文件结构与职责锁定

### 根目录与脚本
- `.gitignore` — 忽略 `data/`、`.venv/`、`node_modules/`、`dist/`、`.superpowers/`、`__pycache__/`。
- `scripts/start.ps1` / `scripts/start.bat` — Windows 一键启动本地后端与前端并自动打开浏览器。
- `README.md` — 环境准备、一键启动与阶段状态说明。

### 后端 (`backend/`)
- `backend/pyproject.toml` — 依赖清单与 `pytest` 配置。
- `backend/app/config.py` — `Settings`（`DATA_DIR`、`HOST`、`PORT`、子目录自动创建）。
- `backend/app/main.py` — FastAPI 应用装配、CORS、生命周期初始化与路由挂载。
- `backend/app/core/crypto.py` — Fernet 密钥生成/加载、API Key 加解密与脱敏掩码。
- `backend/app/core/database.py` — SQLAlchemy 2.0 引擎（SQLite WAL + foreign_keys）、Session 工厂与依赖注入。
- `backend/app/core/models.py` — 共享 ORM 模型：`AIProviderConfig`、`Resume`、`ResumeVersion`、`ResumeSnapshot`、`JobPosting`、`Application`。
- `backend/app/core/schemas.py` — `core` 请求/响应 Pydantic v2 模型（含双模型路由、体检结果、JD 与看板摘要）。
- `backend/app/core/ai_service.py` — OpenAI 兼容统一客户端（主力/轻量双模型路由、429/超时指数退避重试 2 次、流式 SSE 生成器、连通性检测）。
- `backend/app/core/health_service.py` — SQLite、Playwright/Edge/Chrome、LibreOffice、`data/` 目录可写性体检与 `./data/` ZIP 打包备份。
- `backend/app/core/job_service.py` — 目标 JD 池 CRUD、按 `external_job_id` 幂等去重、仪表盘 KPI 汇总。
- `backend/app/core/router.py` — `/api/core/ai-config`、`/api/core/ai-config/test`、`/api/core/health`、`/api/core/backup`、`/api/core/jobs`、`/api/core/dashboard/summary`。
- `backend/app/resume/schemas.py` — `ResumeStructuredData`、`OriginalLayoutDocument`、`DiffProposal` 与各接口模型。
- `backend/app/resume/extractor.py` — PDF（PyMuPDF 文本/坐标/字号/配色/去字底图）与 DOCX（`python-docx` 段落/表格 `block_id` 映射与保真 HTML 抽取）。
- `backend/app/resume/docx_writer.py` — `.docx` XML 级保留 `<w:rPr>` 原样式的文本原地回写器。
- `backend/app/resume/parser.py` — LLM 严格 JSON Schema 简历结构化解析器 + 无 AI/失败时的规则兜底解析器。
- `backend/app/resume/service.py` — 上传、版本列表/详情/派生、版本元信息更新、双模式块级文本编辑、历史快照创建与回滚、JD 缺失关键词计算。
- `backend/app/resume/agent.py` — 简历精修 Agent（4 快捷预设指令、上下文拼装、SSE 流式输出与结构化 `diff_proposal` 解析）。
- `backend/app/resume/templates.py` — 3 套研发简历 A4 HTML/CSS 模板（`minimal_dev`、`compact_single`、`dual_column_tech`）及 `original_style` 导出 HTML 组装器。
- `backend/app/resume/exporter.py` — Playwright 渲染矢量 PDF 与 2x 高清长图 PNG、`.docx` 原样式 LibreOffice 探测与优雅降级、文件路径落库。
- `backend/app/resume/router.py` — 挂载全部 `/api/resume/*` 接口与导出文件下载接口。

### 前端 (`frontend/`)
- `frontend/package.json`、`frontend/vite.config.ts`、`frontend/tsconfig.json`、`frontend/tailwind.config.js`、`frontend/index.html`、`frontend/src/index.css` — React + Vite + TS + Tailwind + Vitest 基础配置。
- `frontend/src/shared/api.ts` — 统一 Fetch / SSE 封装与错误类型。
- `frontend/src/shared/types.ts` — 跨模块共享 TS 类型（AI 配置、健康状态、JD、Dashboard 摘要）。
- `frontend/src/app/Layout.tsx` — OfferPilot 固定左侧导航栏 + 顶部状态栏壳子。
- `frontend/src/app/App.tsx` — 路由配置（工作台总览、简历精修台、AI 设置体检、以及 Phase 2/3 路线图占位页）。
- `frontend/src/features/dashboard/DashboardPage.tsx` — 工作台总览（4 KPI、目标 JD 跨模块联动中心、多版本简历列表、手动粘贴导入 JD 弹窗）。
- `frontend/src/features/settings/SettingsPage.tsx` — AI 双模型路由配置（DeepSeek/Qwen/GLM/OpenAI/Ollama 预设）、Embedding/语音配置、一键体检与备份。
- `frontend/src/features/resume/types.ts` & `frontend/src/features/resume/api.ts` — 模块 1 类型与接口调用（含 SSE 流式读取）。
- `frontend/src/features/resume/ResumeTemplates.tsx` — 3 套实时渲染 React 简历模板（支持块点击 + 文本拉框选中 + A4 超页检测）。
- `frontend/src/features/resume/OriginalStyleCanvas.tsx` — 原样式保真编辑画布（PDF 坐标覆盖层 + 实时溢出检测与 `-0.5pt` 字号微调 + 一键切预设模板；DOCX 保真块视图）。
- `frontend/src/features/resume/SelectedBlockDiffPanel.tsx` — 右上黄框：实时手动编辑 + 行内红绿 Diff 对比 + 一键采纳/微调/回退。
- `frontend/src/features/resume/AgentChatPanel.tsx` — 右下蓝框：4 个快捷改写芯片 + SSE 流式对话 + 断流保留 + Diff 提案推送。
- `frontend/src/features/resume/ResumeStudioPage.tsx` — 智能简历精修台完整三栏容器（顶部版本/模式/JD/上传/快照/导出栏 + 左红/右上黄/右下蓝布局）。

---

### 任务 1：后端脚手架、配置、Fernet 加密与 SQLite (WAL) 核心数据底座

**文件：**
- 创建：`.gitignore`
- 创建：`backend/pyproject.toml`
- 创建：`backend/app/__init__.py`
- 创建：`backend/app/config.py`
- 创建：`backend/app/core/__init__.py`
- 创建：`backend/app/core/crypto.py`
- 创建：`backend/app/core/database.py`
- 创建：`backend/app/core/models.py`
- 创建：`backend/app/main.py`
- 测试：`backend/tests/conftest.py`
- 测试：`backend/tests/core/test_crypto_and_db.py`

- [ ] **步骤 1：创建 `.gitignore` 与 `backend/pyproject.toml`，初始化 Python 3.12 虚拟环境**

写入 `.gitignore`：
```gitignore
data/
.superpowers/
backend/.venv/
backend/__pycache__/
**/__pycache__/
*.pyc
.pytest_cache/
frontend/node_modules/
frontend/dist/
.env
```

写入 `backend/pyproject.toml`：
```toml
[project]
name = "offerpilot-backend"
version = "0.1.0"
description = "OfferPilot local job-hunting workbench backend"
requires-python = ">=3.12"
dependencies = [
    "fastapi>=0.115.0",
    "uvicorn[standard]>=0.32.0",
    "sqlalchemy>=2.0.36",
    "pydantic>=2.9.0",
    "pydantic-settings>=2.6.0",
    "cryptography>=43.0.0",
    "httpx>=0.27.2",
    "python-multipart>=0.0.17",
    "pymupdf>=1.24.13",
    "python-docx>=1.1.2",
    "playwright>=1.48.0",
]

[project.optional-dependencies]
dev = [
    "pytest>=8.3.3",
    "pytest-asyncio>=0.24.0",
    "anyio>=4.6.0",
]

[tool.pytest.ini_options]
testpaths = ["tests"]
asyncio_mode = "auto"
```

在工作区根目录执行环境创建与依赖安装：
```powershell
py -3.12 -m venv backend\.venv
backend\.venv\Scripts\python.exe -m pip install -e "backend[dev]"
```

- [ ] **步骤 2：编写失败的测试 `backend/tests/conftest.py` 与 `backend/tests/core/test_crypto_and_db.py`**

```python
# backend/tests/conftest.py
from pathlib import Path
import pytest
from httpx import ASGITransport, AsyncClient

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
    async with AsyncClient(transport=transport, base_url="http://testserver") as client:
        yield client
```

```python
# backend/tests/core/test_crypto_and_db.py
from sqlalchemy import text

from app.core.crypto import SecretBox, mask_api_key
from app.core.models import AIProviderConfig, JobPosting, Resume, ResumeVersion


def test_secret_box_roundtrip_and_key_persistence(test_settings):
    box1 = SecretBox(test_settings.secret_key_path)
    token = box1.encrypt("sk-deepseek-1234567890abcd")
    assert token != "sk-deepseek-1234567890abcd"
    assert test_settings.secret_key_path.exists()

    box2 = SecretBox(test_settings.secret_key_path)
    assert box2.decrypt(token) == "sk-deepseek-1234567890abcd"
    assert mask_api_key("sk-deepseek-1234567890abcd") == "sk-••••••••abcd"
    assert mask_api_key("") == ""


def test_sqlite_wal_and_core_models_crud(db_session):
    mode = db_session.execute(text("PRAGMA journal_mode;")).scalar_one()
    assert str(mode).lower() == "wal"

    cfg = AIProviderConfig(
        preset_name="deepseek",
        base_url="https://api.deepseek.com/v1",
        api_key_encrypted="enc-dummy",
        primary_model="deepseek-chat",
        fast_model="deepseek-chat",
    )
    db_session.add(cfg)

    resume = Resume(title="我的主简历", track="java_backend", source_file_type="pdf")
    db_session.add(resume)
    db_session.flush()

    version = ResumeVersion(
        resume_id=resume.id,
        version_name="Java后端开发_v1",
        render_mode="template",
        template_id="minimal_dev",
        structured_json='{"profile":{"name":"林宇"}}',
    )
    db_session.add(version)

    job = JobPosting(
        source="manual",
        company="字节跳动",
        title="Java后端工程师",
        jd_text="熟悉Java、Redis、Kafka",
        track="java_backend",
    )
    db_session.add(job)
    db_session.commit()

    assert db_session.query(ResumeVersion).count() == 1
    assert db_session.query(JobPosting).first().company == "字节跳动"


async def test_healthz_endpoint(api_client):
    resp = await api_client.get("/api/healthz")
    assert resp.status_code == 200
    assert resp.json()["status"] == "ok"
```

- [ ] **步骤 3：运行测试验证失败**

运行：
```powershell
backend\.venv\Scripts\pytest.exe backend\tests\core\test_crypto_and_db.py -v
```
预期：FAIL，报错 `ModuleNotFoundError: No module named 'app'`。

- [ ] **步骤 4：编写最少实现代码（`config.py`、`crypto.py`、`database.py`、`models.py`、`main.py`）**

```python
# backend/app/__init__.py
```

```python
# backend/app/core/__init__.py
```

```python
# backend/app/config.py
from pathlib import Path
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_prefix="OFFERPILOT_", extra="ignore")

    host: str = "127.0.0.1"
    port: int = 8000
    data_dir: Path = Path(__file__).resolve().parents[2] / "data"

    @property
    def db_path(self) -> Path:
        return self.data_dir / "offerpilot.db"

    @property
    def secret_key_path(self) -> Path:
        return self.data_dir / ".secret.key"

    @property
    def uploads_dir(self) -> Path:
        return self.data_dir / "uploads"

    @property
    def exports_dir(self) -> Path:
        return self.data_dir / "exports"

    @property
    def backups_dir(self) -> Path:
        return self.data_dir / "backups"

    def ensure_dirs(self) -> None:
        for path in (self.data_dir, self.uploads_dir, self.exports_dir, self.backups_dir):
            path.mkdir(parents=True, exist_ok=True)
```

```python
# backend/app/core/crypto.py
from pathlib import Path
from cryptography.fernet import Fernet


class SecretBox:
    def __init__(self, key_path: Path) -> None:
        self.key_path = key_path
        self._fernet = Fernet(self._load_or_create_key())

    def _load_or_create_key(self) -> bytes:
        self.key_path.parent.mkdir(parents=True, exist_ok=True)
        if self.key_path.exists():
            return self.key_path.read_bytes().strip()
        key = Fernet.generate_key()
        self.key_path.write_bytes(key)
        return key

    def encrypt(self, plaintext: str) -> str:
        if not plaintext:
            return ""
        return self._fernet.encrypt(plaintext.encode("utf-8")).decode("utf-8")

    def decrypt(self, ciphertext: str) -> str:
        if not ciphertext:
            return ""
        return self._fernet.decrypt(ciphertext.encode("utf-8")).decode("utf-8")


def mask_api_key(plaintext: str) -> str:
    if not plaintext:
        return ""
    if len(plaintext) <= 8:
        return "•" * len(plaintext)
    prefix = plaintext[:3]
    suffix = plaintext[-4:]
    return f"{prefix}••••••••{suffix}"
```

```python
# backend/app/core/database.py
from pathlib import Path
from sqlalchemy import Engine, create_engine, event
from sqlalchemy.orm import DeclarativeBase, Session, sessionmaker


class Base(DeclarativeBase):
    pass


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
```

```python
# backend/app/core/models.py
from datetime import datetime, timezone
from sqlalchemy import Boolean, DateTime, Float, ForeignKey, Integer, String, Text
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.core.database import Base


def _utcnow() -> datetime:
    return datetime.now(timezone.utc)


class AIProviderConfig(Base):
    __tablename__ = "ai_provider_configs"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    preset_name: Mapped[str] = mapped_column(String(64), default="deepseek")
    base_url: Mapped[str] = mapped_column(String(512), default="https://api.deepseek.com/v1")
    api_key_encrypted: Mapped[str] = mapped_column(Text, default="")
    primary_model: Mapped[str] = mapped_column(String(128), default="deepseek-chat")
    fast_model: Mapped[str] = mapped_column(String(128), default="deepseek-chat")
    embedding_mode: Mapped[str] = mapped_column(String(32), default="local")
    embedding_model: Mapped[str] = mapped_column(String(128), default="BAAI/bge-small-zh-v1.5")
    embedding_base_url: Mapped[str] = mapped_column(String(512), default="")
    embedding_api_key_encrypted: Mapped[str] = mapped_column(Text, default="")
    stt_provider: Mapped[str] = mapped_column(String(32), default="web_speech")
    tts_provider: Mapped[str] = mapped_column(String(32), default="edge_tts")
    tts_voice: Mapped[str] = mapped_column(String(64), default="zh-CN-YunxiNeural")
    is_active: Mapped[bool] = mapped_column(Boolean, default=True)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_utcnow, onupdate=_utcnow)


class Resume(Base):
    __tablename__ = "resumes"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    title: Mapped[str] = mapped_column(String(200), nullable=False)
    track: Mapped[str] = mapped_column(String(64), default="java_backend")
    source_file_path: Mapped[str] = mapped_column(Text, default="")
    source_file_type: Mapped[str] = mapped_column(String(16), default="pdf")
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_utcnow)

    versions: Mapped[list["ResumeVersion"]] = relationship(
        back_populates="resume", cascade="all, delete-orphan"
    )


class ResumeVersion(Base):
    __tablename__ = "resume_versions"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    resume_id: Mapped[int] = mapped_column(ForeignKey("resumes.id", ondelete="CASCADE"), nullable=False)
    version_name: Mapped[str] = mapped_column(String(200), nullable=False)
    render_mode: Mapped[str] = mapped_column(String(32), default="template")
    template_id: Mapped[str] = mapped_column(String(64), default="minimal_dev")
    bound_job_id: Mapped[int | None] = mapped_column(ForeignKey("job_postings.id", ondelete="SET NULL"), nullable=True)
    structured_json: Mapped[str] = mapped_column(Text, default="{}")
    original_layout_json: Mapped[str] = mapped_column(Text, default="{}")
    working_docx_path: Mapped[str] = mapped_column(Text, default="")
    exported_pdf_path: Mapped[str] = mapped_column(Text, default="")
    exported_image_path: Mapped[str] = mapped_column(Text, default="")
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_utcnow, onupdate=_utcnow)

    resume: Mapped["Resume"] = relationship(back_populates="versions")
    snapshots: Mapped[list["ResumeSnapshot"]] = relationship(
        back_populates="version", cascade="all, delete-orphan"
    )


class ResumeSnapshot(Base):
    __tablename__ = "resume_snapshots"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    version_id: Mapped[int] = mapped_column(ForeignKey("resume_versions.id", ondelete="CASCADE"), nullable=False)
    structured_json: Mapped[str] = mapped_column(Text, default="{}")
    original_layout_json: Mapped[str] = mapped_column(Text, default="{}")
    change_summary: Mapped[str] = mapped_column(String(300), default="")
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_utcnow)

    version: Mapped["ResumeVersion"] = relationship(back_populates="snapshots")


class JobPosting(Base):
    __tablename__ = "job_postings"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    source: Mapped[str] = mapped_column(String(32), default="manual")
    external_job_id: Mapped[str | None] = mapped_column(String(128), unique=True, nullable=True)
    company: Mapped[str] = mapped_column(String(200), nullable=False)
    title: Mapped[str] = mapped_column(String(200), nullable=False)
    salary_range: Mapped[str] = mapped_column(String(64), default="")
    city: Mapped[str] = mapped_column(String(64), default="")
    hr_name: Mapped[str] = mapped_column(String(64), default="")
    hr_active_text: Mapped[str] = mapped_column(String(64), default="")
    jd_text: Mapped[str] = mapped_column(Text, nullable=False)
    track: Mapped[str] = mapped_column(String(64), default="java_backend")
    match_score: Mapped[float | None] = mapped_column(Float, nullable=True)
    missing_keywords_json: Mapped[str] = mapped_column(Text, default="[]")
    url: Mapped[str] = mapped_column(Text, default="")
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_utcnow)


class Application(Base):
    __tablename__ = "applications"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    job_posting_id: Mapped[int] = mapped_column(ForeignKey("job_postings.id", ondelete="CASCADE"), nullable=False)
    resume_version_id: Mapped[int | None] = mapped_column(ForeignKey("resume_versions.id", ondelete="SET NULL"), nullable=True)
    stage: Mapped[str] = mapped_column(String(32), default="to_filter")
    greeting_sent: Mapped[str] = mapped_column(Text, default="")
    image_status: Mapped[str] = mapped_column(String(32), default="not_sent")
    interview_time: Mapped[str] = mapped_column(String(64), default="")
    review_notes: Mapped[str] = mapped_column(Text, default="")
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_utcnow, onupdate=_utcnow)
```

```python
# backend/app/main.py
from collections.abc import Generator
from fastapi import FastAPI, Request
from fastapi.middleware.cors import CORSMiddleware
from sqlalchemy.orm import Session

from app.config import Settings
from app.core.crypto import SecretBox
from app.core.database import create_engine_and_sessionmaker, init_db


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

    app = FastAPI(title="OfferPilot Local Workbench", version="0.1.0")
    app.state.settings = cfg
    app.state.engine = engine
    app.state.session_local = session_local
    app.state.secret_box = SecretBox(cfg.secret_key_path)

    app.add_middleware(
        CORSMiddleware,
        allow_origins=["http://127.0.0.1:5173", "http://localhost:5173", "http://127.0.0.1:8000", "http://localhost:8000"],
        allow_credentials=True,
        allow_methods=["*"],
        allow_headers=["*"],
    )

    @app.get("/api/healthz")
    def healthz():
        return {"status": "ok", "data_dir": str(cfg.data_dir)}

    return app


app = create_app()
```

- [ ] **步骤 5：运行测试验证通过并提交**

运行：
```powershell
backend\.venv\Scripts\pytest.exe backend\tests\core\test_crypto_and_db.py -v
```
预期：3 passed。

提交：
```powershell
git add .gitignore backend/pyproject.toml backend/app backend/tests
git commit -m "feat(core): scaffold FastAPI backend, Fernet secret box, and SQLite WAL models"
```

---

### 任务 2：OpenAI 兼容双模型 AI 路由、系统体检与一键备份 (`core`)

**文件：**
- 创建：`backend/app/core/schemas.py`
- 创建：`backend/app/core/ai_service.py`
- 创建：`backend/app/core/health_service.py`
- 创建：`backend/app/core/router.py`
- 修改：`backend/app/main.py`（挂载 `core_router` 与 `ai_service` 工厂）
- 测试：`backend/tests/core/test_ai_and_health.py`

- [ ] **步骤 1：编写失败的测试 `backend/tests/core/test_ai_and_health.py`**

```python
# backend/tests/core/test_ai_and_health.py
import io
import zipfile
import httpx
import pytest

from app.core.ai_service import AIService, RuntimeAIConfig


async def test_ai_config_save_masks_key_and_preserves_existing_key(api_client):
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
            "stt_provider": "web_speech",
            "tts_provider": "edge_tts",
            "tts_voice": "zh-CN-YunxiNeural",
        },
    )
    assert resp.status_code == 200
    body = resp.json()
    assert body["has_api_key"] is True
    assert body["api_key_masked"] == "sk-••••••••9988"
    assert "sk-live-secret-9988" not in str(body)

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
    assert resp2.json()["has_api_key"] is True
    assert resp2.json()["primary_model"] == "deepseek-reasoner"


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


async def test_health_check_and_backup_zip(api_client):
    health = await api_client.get("/api/core/health")
    assert health.status_code == 200
    items = {item["name"]: item for item in health.json()["checks"]}
    assert items["sqlite"]["status"] == "ok"
    assert items["data_dir"]["status"] == "ok"

    backup = await api_client.post("/api/core/backup")
    assert backup.status_code == 200
    assert backup.headers["content-type"] == "application/zip"
    zf = zipfile.ZipFile(io.BytesIO(backup.content))
    names = zf.namelist()
    assert any(name.endswith("offerpilot.db") for name in names)
```

- [ ] **步骤 2：运行测试验证失败**

运行：
```powershell
backend\.venv\Scripts\pytest.exe backend\tests\core\test_ai_and_health.py -v
```
预期：FAIL，报错 `ModuleNotFoundError: No module named 'app.core.ai_service'`。

- [ ] **步骤 3：实现 `schemas.py`、`ai_service.py`、`health_service.py`、`router.py` 并挂载到 `main.py`**

```python
# backend/app/core/schemas.py
from datetime import datetime
from typing import Literal
from pydantic import BaseModel, Field


class AIConfigUpdate(BaseModel):
    preset_name: str = "deepseek"
    base_url: str = "https://api.deepseek.com/v1"
    api_key: str | None = None
    primary_model: str = "deepseek-chat"
    fast_model: str = "deepseek-chat"
    embedding_mode: Literal["local", "api"] = "local"
    embedding_model: str = "BAAI/bge-small-zh-v1.5"
    embedding_base_url: str = ""
    embedding_api_key: str | None = None
    stt_provider: Literal["web_speech", "whisper_api"] = "web_speech"
    tts_provider: Literal["edge_tts", "openai_tts"] = "edge_tts"
    tts_voice: str = "zh-CN-YunxiNeural"


class AIConfigOut(BaseModel):
    preset_name: str
    base_url: str
    has_api_key: bool
    api_key_masked: str
    primary_model: str
    fast_model: str
    embedding_mode: str
    embedding_model: str
    embedding_base_url: str
    has_embedding_api_key: bool
    stt_provider: str
    tts_provider: str
    tts_voice: str


class AITestResult(BaseModel):
    ok: bool
    latency_ms: int
    model: str
    message: str


class HealthCheckItem(BaseModel):
    name: str
    label: str
    status: Literal["ok", "warn", "error"]
    detail: str


class SystemHealthOut(BaseModel):
    overall: Literal["ok", "warn", "error"]
    checks: list[HealthCheckItem]


class JobPostingCreate(BaseModel):
    source: Literal["boss", "manual"] = "manual"
    external_job_id: str | None = None
    company: str = Field(..., min_length=1)
    title: str = Field(..., min_length=1)
    salary_range: str = ""
    city: str = ""
    hr_name: str = ""
    hr_active_text: str = ""
    jd_text: str = Field(..., min_length=1)
    track: Literal["java_backend", "ai_app", "general"] = "java_backend"
    url: str = ""


class JobPostingOut(BaseModel):
    id: int
    source: str
    external_job_id: str | None
    company: str
    title: str
    salary_range: str
    city: str
    hr_name: str
    hr_active_text: str
    jd_text: str
    track: str
    match_score: float | None
    missing_keywords: list[str]
    url: str
    created_at: datetime


class DashboardSummaryOut(BaseModel):
    resume_version_count: int
    job_count: int
    application_count: int
    stage_counts: dict[str, int]
    recent_jobs: list[JobPostingOut]
    recent_versions: list[dict]
```

```python
# backend/app/core/ai_service.py
from collections.abc import AsyncIterator
from dataclasses import dataclass
import asyncio
import json
import time
from typing import Literal
import httpx
from sqlalchemy.orm import Session

from app.core.crypto import SecretBox
from app.core.models import AIProviderConfig


@dataclass
class RuntimeAIConfig:
    base_url: str
    api_key: str
    primary_model: str
    fast_model: str


class AIServiceError(RuntimeError):
    pass


class AIService:
    def __init__(
        self,
        config: RuntimeAIConfig,
        transport: httpx.AsyncBaseTransport | None = None,
        retry_base_delay: float = 0.6,
        timeout_seconds: float = 30.0,
    ) -> None:
        self.config = config
        self._transport = transport
        self._retry_base_delay = retry_base_delay
        self._timeout = httpx.Timeout(timeout_seconds, read=120.0)

    def _endpoint(self) -> str:
        return f"{self.config.base_url.rstrip('/')}/chat/completions"

    def _headers(self) -> dict[str, str]:
        headers = {"Content-Type": "application/json"}
        if self.config.api_key:
            headers["Authorization"] = f"Bearer {self.config.api_key}"
        return headers

    def _pick_model(self, tier: Literal["primary", "fast"]) -> str:
        return self.config.primary_model if tier == "primary" else self.config.fast_model

    async def chat_completion(
        self,
        messages: list[dict[str, str]],
        *,
        tier: Literal["primary", "fast"] = "primary",
        temperature: float = 0.3,
        response_format: dict | None = None,
    ) -> str:
        model = self._pick_model(tier)
        body: dict = {"model": model, "messages": messages, "temperature": temperature}
        if response_format is not None:
            body["response_format"] = response_format

        last_err: Exception | None = None
        async with httpx.AsyncClient(transport=self._transport, timeout=self._timeout) as client:
            for attempt in range(3):
                try:
                    resp = await client.post(self._endpoint(), headers=self._headers(), json=body)
                    if resp.status_code in (429, 502, 503, 504) and attempt < 2:
                        await asyncio.sleep(self._retry_base_delay * (2**attempt))
                        continue
                    resp.raise_for_status()
                    data = resp.json()
                    return data["choices"][0]["message"]["content"]
                except (httpx.TimeoutException, httpx.HTTPStatusError, httpx.RequestError) as exc:
                    last_err = exc
                    if attempt < 2:
                        await asyncio.sleep(self._retry_base_delay * (2**attempt))
                        continue
                    raise AIServiceError(f"LLM 请求失败: {exc}") from exc
        raise AIServiceError(f"LLM 请求失败: {last_err}")

    async def stream_chat_completion(
        self,
        messages: list[dict[str, str]],
        *,
        tier: Literal["primary", "fast"] = "primary",
        temperature: float = 0.3,
    ) -> AsyncIterator[str]:
        model = self._pick_model(tier)
        body = {"model": model, "messages": messages, "temperature": temperature, "stream": True}
        async with httpx.AsyncClient(transport=self._transport, timeout=self._timeout) as client:
            async with client.stream("POST", self._endpoint(), headers=self._headers(), json=body) as resp:
                resp.raise_for_status()
                async for line in resp.aiter_lines():
                    if not line or not line.startswith("data:"):
                        continue
                    raw = line[5:].strip()
                    if raw == "[DONE]":
                        break
                    try:
                        chunk = json.loads(raw)
                        delta = chunk["choices"][0].get("delta", {}).get("content", "")
                        if delta:
                            yield delta
                    except (json.JSONDecodeError, KeyError, IndexError):
                        continue

    async def test_connection(self) -> tuple[bool, int, str, str]:
        start = time.perf_counter()
        model = self.config.fast_model or self.config.primary_model
        try:
            await self.chat_completion(
                [{"role": "user", "content": "请回复 OK"}],
                tier="fast",
                temperature=0.0,
            )
            ms = int((time.perf_counter() - start) * 1000)
            return True, ms, model, "连接成功"
        except Exception as exc:  # noqa: BLE001
            ms = int((time.perf_counter() - start) * 1000)
            return False, ms, model, str(exc)


def get_or_create_ai_config(db: Session) -> AIProviderConfig:
    cfg = db.query(AIProviderConfig).filter(AIProviderConfig.is_active.is_(True)).first()
    if cfg is None:
        cfg = AIProviderConfig(is_active=True)
        db.add(cfg)
        db.commit()
        db.refresh(cfg)
    return cfg


def build_ai_service(db: Session, secret_box: SecretBox) -> AIService:
    cfg = get_or_create_ai_config(db)
    runtime = RuntimeAIConfig(
        base_url=cfg.base_url,
        api_key=secret_box.decrypt(cfg.api_key_encrypted),
        primary_model=cfg.primary_model,
        fast_model=cfg.fast_model,
    )
    return AIService(runtime)
```

```python
# backend/app/core/health_service.py
from datetime import datetime
from pathlib import Path
import shutil
import zipfile
from sqlalchemy import text
from sqlalchemy.orm import Session

from app.config import Settings
from app.core.schemas import HealthCheckItem, SystemHealthOut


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

    # 4. Chrome Extension status (Phase 3 placeholder check)
    checks.append(
        HealthCheckItem(
            name="boss_extension",
            label="Boss直聘 Chrome 侧边栏",
            status="warn",
            detail="Phase 3 启用（本地桥接端口 127.0.0.1:8000 已就绪）",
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
    with zipfile.ZipFile(zip_path, "w", compression=zipfile.ZIP_DEFLATED) as zf:
        for file_path in settings.data_dir.rglob("*"):
            if not file_path.is_file():
                continue
            if settings.backups_dir in file_path.parents or file_path.name == ".secret.key":
                continue
            zf.write(file_path, arcname=file_path.relative_to(settings.data_dir).as_posix())
    return zip_path
```

```python
# backend/app/core/router.py
from fastapi import APIRouter, Depends, Request
from fastapi.responses import FileResponse
from sqlalchemy.orm import Session

from app.core.ai_service import build_ai_service, get_or_create_ai_config
from app.core.crypto import mask_api_key
from app.core.health_service import check_system_health, create_data_backup_zip
from app.core.schemas import AIConfigOut, AIConfigUpdate, AITestResult, SystemHealthOut


def _get_db(request: Request):
    session_local = request.app.state.session_local
    db = session_local()
    try:
        yield db
    finally:
        db.close()


router = APIRouter(prefix="/api/core", tags=["core"])


def _to_ai_config_out(cfg, secret_box) -> AIConfigOut:
    raw_key = secret_box.decrypt(cfg.api_key_encrypted)
    raw_emb_key = secret_box.decrypt(cfg.embedding_api_key_encrypted)
    return AIConfigOut(
        preset_name=cfg.preset_name,
        base_url=cfg.base_url,
        has_api_key=bool(raw_key),
        api_key_masked=mask_api_key(raw_key),
        primary_model=cfg.primary_model,
        fast_model=cfg.fast_model,
        embedding_mode=cfg.embedding_mode,
        embedding_model=cfg.embedding_model,
        embedding_base_url=cfg.embedding_base_url,
        has_embedding_api_key=bool(raw_emb_key),
        stt_provider=cfg.stt_provider,
        tts_provider=cfg.tts_provider,
        tts_voice=cfg.tts_voice,
    )


@router.get("/ai-config", response_model=AIConfigOut)
def get_ai_config(request: Request, db: Session = Depends(_get_db)):
    cfg = get_or_create_ai_config(db)
    return _to_ai_config_out(cfg, request.app.state.secret_box)


@router.put("/ai-config", response_model=AIConfigOut)
def update_ai_config(payload: AIConfigUpdate, request: Request, db: Session = Depends(_get_db)):
    cfg = get_or_create_ai_config(db)
    secret_box = request.app.state.secret_box
    cfg.preset_name = payload.preset_name
    cfg.base_url = payload.base_url
    if payload.api_key is not None and payload.api_key.strip() != "":
        cfg.api_key_encrypted = secret_box.encrypt(payload.api_key.strip())
    cfg.primary_model = payload.primary_model
    cfg.fast_model = payload.fast_model
    cfg.embedding_mode = payload.embedding_mode
    cfg.embedding_model = payload.embedding_model
    cfg.embedding_base_url = payload.embedding_base_url
    if payload.embedding_api_key is not None and payload.embedding_api_key.strip() != "":
        cfg.embedding_api_key_encrypted = secret_box.encrypt(payload.embedding_api_key.strip())
    cfg.stt_provider = payload.stt_provider
    cfg.tts_provider = payload.tts_provider
    cfg.tts_voice = payload.tts_voice
    db.commit()
    db.refresh(cfg)
    return _to_ai_config_out(cfg, secret_box)


@router.post("/ai-config/test", response_model=AITestResult)
async def test_ai_config(request: Request, db: Session = Depends(_get_db)):
    service = build_ai_service(db, request.app.state.secret_box)
    ok, latency_ms, model, message = await service.test_connection()
    return AITestResult(ok=ok, latency_ms=latency_ms, model=model, message=message)


@router.get("/health", response_model=SystemHealthOut)
def get_health(request: Request, db: Session = Depends(_get_db)):
    return check_system_health(db, request.app.state.settings)


@router.post("/backup")
def download_backup(request: Request):
    zip_path = create_data_backup_zip(request.app.state.settings)
    return FileResponse(path=zip_path, media_type="application/zip", filename=zip_path.name)
```

在 `backend/app/main.py` 中挂载 `core.router`：
```python
from app.core.router import router as core_router
# 在 create_app 内 return app 前加入：
app.include_router(core_router)
```

- [ ] **步骤 4：运行测试验证通过并提交**

运行：
```powershell
backend\.venv\Scripts\pytest.exe backend\tests\core\ -v
```
预期：全部 PASS。

提交：
```powershell
git add backend/app/core backend/app/main.py backend/tests/core
git commit -m "feat(core): add dual-model OpenAI router, health diagnostics, and backup zip"
```

---

### 任务 3：统一目标 JD 池与工作台总览 KPI 服务 (`core`)

**文件：**
- 创建：`backend/app/core/job_service.py`
- 修改：`backend/app/core/router.py`（新增 `/api/core/jobs` 与 `/api/core/dashboard/summary`）
- 测试：`backend/tests/core/test_jobs.py`

- [ ] **步骤 1：编写失败的测试 `backend/tests/core/test_jobs.py`**

```python
# backend/tests/core/test_jobs.py
async def test_job_crud_idempotent_dedup_and_dashboard_summary(api_client):
    r1 = await api_client.post(
        "/api/core/jobs",
        json={
            "source": "boss",
            "external_job_id": "boss-1001",
            "company": "字节跳动",
            "title": "Java 后端工程师",
            "salary_range": "28-45K",
            "city": "北京",
            "jd_text": "精通 Java、MySQL、Redis、Kafka 高并发系统设计",
            "track": "java_backend",
        },
    )
    assert r1.status_code == 201
    job1_id = r1.json()["id"]

    # Re-posting same external_job_id updates in place instead of creating duplicate
    r2 = await api_client.post(
        "/api/core/jobs",
        json={
            "source": "boss",
            "external_job_id": "boss-1001",
            "company": "字节跳动",
            "title": "Java 后端研发工程师",
            "salary_range": "30-48K",
            "city": "北京",
            "jd_text": "精通 Java、MySQL、Redis、Kafka、RAG 工程落地",
            "track": "java_backend",
        },
    )
    assert r2.status_code == 201
    assert r2.json()["id"] == job1_id
    assert r2.json()["salary_range"] == "30-48K"

    list_resp = await api_client.get("/api/core/jobs")
    assert list_resp.status_code == 200
    assert len(list_resp.json()) == 1

    summary = await api_client.get("/api/core/dashboard/summary")
    assert summary.status_code == 200
    data = summary.json()
    assert data["job_count"] == 1
    assert data["resume_version_count"] == 0
    assert len(data["recent_jobs"]) == 1

    del_resp = await api_client.delete(f"/api/core/jobs/{job1_id}")
    assert del_resp.status_code == 204
```

- [ ] **步骤 2：运行测试验证失败**

运行：
```powershell
backend\.venv\Scripts\pytest.exe backend\tests\core\test_jobs.py -v
```
预期：FAIL，404 Not Found。

- [ ] **步骤 3：实现 `job_service.py` 并在 `core/router.py` 注册路由**

```python
# backend/app/core/job_service.py
import json
from sqlalchemy import func
from sqlalchemy.orm import Session

from app.core.models import Application, JobPosting, ResumeVersion
from app.core.schemas import DashboardSummaryOut, JobPostingCreate, JobPostingOut


def to_job_out(job: JobPosting) -> JobPostingOut:
    try:
        missing = json.loads(job.missing_keywords_json or "[]")
    except json.JSONDecodeError:
        missing = []
    return JobPostingOut(
        id=job.id,
        source=job.source,
        external_job_id=job.external_job_id,
        company=job.company,
        title=job.title,
        salary_range=job.salary_range,
        city=job.city,
        hr_name=job.hr_name,
        hr_active_text=job.hr_active_text,
        jd_text=job.jd_text,
        track=job.track,
        match_score=job.match_score,
        missing_keywords=missing,
        url=job.url,
        created_at=job.created_at,
    )


def upsert_job_posting(db: Session, payload: JobPostingCreate) -> JobPosting:
    existing = None
    if payload.external_job_id:
        existing = (
            db.query(JobPosting)
            .filter(JobPosting.external_job_id == payload.external_job_id)
            .first()
        )
    if existing is not None:
        for field in (
            "company",
            "title",
            "salary_range",
            "city",
            "hr_name",
            "hr_active_text",
            "jd_text",
            "track",
            "url",
        ):
            setattr(existing, field, getattr(payload, field))
        db.commit()
        db.refresh(existing)
        return existing

    job = JobPosting(**payload.model_dump())
    db.add(job)
    db.commit()
    db.refresh(job)
    return job


def list_job_postings(db: Session, track: str | None = None) -> list[JobPosting]:
    query = db.query(JobPosting)
    if track and track != "all":
        query = query.filter(JobPosting.track == track)
    return query.order_by(JobPosting.created_at.desc(), JobPosting.id.desc()).all()


def delete_job_posting(db: Session, job_id: int) -> bool:
    job = db.get(JobPosting, job_id)
    if job is None:
        return False
    db.delete(job)
    db.commit()
    return True


def build_dashboard_summary(db: Session) -> DashboardSummaryOut:
    resume_version_count = db.query(func.count(ResumeVersion.id)).scalar() or 0
    job_count = db.query(func.count(JobPosting.id)).scalar() or 0
    application_count = db.query(func.count(Application.id)).scalar() or 0

    stage_rows = (
        db.query(Application.stage, func.count(Application.id))
        .group_by(Application.stage)
        .all()
    )
    stage_counts = {"to_filter": 0, "greeted": 0, "chatting": 0, "interviewing": 0, "offer": 0}
    for stage, cnt in stage_rows:
        stage_counts[stage] = cnt

    recent_jobs = [
        to_job_out(j)
        for j in db.query(JobPosting).order_by(JobPosting.created_at.desc()).limit(6).all()
    ]
    recent_versions = [
        {
            "id": v.id,
            "resume_id": v.resume_id,
            "version_name": v.version_name,
            "render_mode": v.render_mode,
            "template_id": v.template_id,
            "has_exported_image": bool(v.exported_image_path),
            "has_exported_pdf": bool(v.exported_pdf_path),
            "updated_at": v.updated_at.isoformat(),
        }
        for v in db.query(ResumeVersion).order_by(ResumeVersion.updated_at.desc()).limit(6).all()
    ]
    return DashboardSummaryOut(
        resume_version_count=resume_version_count,
        job_count=job_count,
        application_count=application_count,
        stage_counts=stage_counts,
        recent_jobs=recent_jobs,
        recent_versions=recent_versions,
    )
```

在 `backend/app/core/router.py` 末尾追加路由：
```python
from fastapi import HTTPException, Response, status
from app.core.job_service import (
    build_dashboard_summary,
    delete_job_posting,
    list_job_postings,
    to_job_out,
    upsert_job_posting,
)
from app.core.schemas import DashboardSummaryOut, JobPostingCreate, JobPostingOut


@router.get("/jobs", response_model=list[JobPostingOut])
def api_list_jobs(track: str | None = None, db: Session = Depends(_get_db)):
    return [to_job_out(j) for j in list_job_postings(db, track=track)]


@router.post("/jobs", response_model=JobPostingOut, status_code=status.HTTP_201_CREATED)
def api_upsert_job(payload: JobPostingCreate, db: Session = Depends(_get_db)):
    return to_job_out(upsert_job_posting(db, payload))


@router.delete("/jobs/{job_id}", status_code=status.HTTP_204_NO_CONTENT)
def api_delete_job(job_id: int, db: Session = Depends(_get_db)):
    if not delete_job_posting(db, job_id):
        raise HTTPException(status_code=404, detail="JD 不存在")
    return Response(status_code=status.HTTP_204_NO_CONTENT)


@router.get("/dashboard/summary", response_model=DashboardSummaryOut)
def api_dashboard_summary(db: Session = Depends(_get_db)):
    return build_dashboard_summary(db)
```

- [ ] **步骤 4：运行测试验证通过并提交**

运行：
```powershell
backend\.venv\Scripts\pytest.exe backend\tests\core\ -v
```
预期：全部 PASS。

提交：
```powershell
git add backend/app/core backend/tests/core/test_jobs.py
git commit -m "feat(core): add unified JD pool API with idempotent dedup and dashboard summary"
```

---

### 任务 4：PDF / DOCX 文档提取、原样式坐标映射与 `.docx` XML 保真回写 (`resume`)

**文件：**
- 创建：`backend/app/resume/__init__.py`
- 创建：`backend/app/resume/schemas.py`
- 创建：`backend/app/resume/extractor.py`
- 创建：`backend/app/resume/docx_writer.py`
- 测试：`backend/tests/resume/test_extractor_and_writer.py`

- [ ] **步骤 1：编写失败的测试 `backend/tests/resume/test_extractor_and_writer.py`**

```python
# backend/tests/resume/test_extractor_and_writer.py
from pathlib import Path
import docx
from docx.shared import Pt, RGBColor
import fitz

from app.resume.docx_writer import write_docx_block_updates
from app.resume.extractor import extract_docx_document, extract_pdf_document


def _make_sample_pdf(path: Path) -> Path:
    doc = fitz.open()
    page = doc.new_page(width=595, height=842)
    page.insert_text((50, 70), "Lin Yu - Java Backend Engineer", fontsize=16)
    page.insert_text((50, 120), "Built Redis Lua + Kafka flash sale service", fontsize=11)
    doc.save(path)
    doc.close()
    return path


def _make_sample_docx(path: Path) -> Path:
    d = docx.Document()
    p1 = d.add_paragraph()
    r1 = p1.add_run("林宇 · Java后端开发工程师")
    r1.bold = True
    r1.font.size = Pt(16)
    r1.font.color.rgb = RGBColor(0x1E, 0x29, 0x3B)

    p2 = d.add_paragraph("负责高并发秒杀系统后端开发，使用 Redis 和 Kafka。")

    table = d.add_table(rows=1, cols=2)
    table.cell(0, 0).text = "技术栈"
    table.cell(0, 1).text = "Java / Spring Boot / MySQL / RAG"
    d.save(path)
    return path


def test_extract_pdf_produces_blocks_bboxes_and_clean_bg(tmp_path: Path):
    pdf_path = _make_sample_pdf(tmp_path / "sample.pdf")
    assets_dir = tmp_path / "assets"
    plain_text, layout = extract_pdf_document(pdf_path, assets_dir)

    assert "Lin Yu" in plain_text
    assert "Redis Lua" in plain_text
    assert layout.source_type == "pdf"
    assert len(layout.pages) == 1
    assert len(layout.pages[0].blocks) >= 2
    first = layout.pages[0].blocks[0]
    assert first.block_id.startswith("pdf_p0_b")
    assert first.width > 0 and first.height > 0
    assert (assets_dir / layout.pages[0].background_image).exists()


def test_extract_docx_and_preserve_run_style_on_writeback(tmp_path: Path):
    src = _make_sample_docx(tmp_path / "sample.docx")
    plain_text, layout = extract_docx_document(src)

    assert "林宇" in plain_text
    assert "RAG" in plain_text
    assert layout.source_type == "docx"
    title_block = layout.pages[0].blocks[0]
    body_block = layout.pages[0].blocks[1]

    out_docx = tmp_path / "edited.docx"
    write_docx_block_updates(
        src,
        out_docx,
        {
            title_block.block_id: "林宇 · Java 后端 / AI 应用开发工程师",
            body_block.block_id: "主导秒杀链路重构，QPS 从 1200 提升至 8500。",
        },
    )

    reloaded = docx.Document(out_docx)
    assert reloaded.paragraphs[0].text == "林宇 · Java 后端 / AI 应用开发工程师"
    assert reloaded.paragraphs[0].runs[0].bold is True
    assert reloaded.paragraphs[0].runs[0].font.size == Pt(16)
    assert reloaded.paragraphs[1].text == "主导秒杀链路重构，QPS 从 1200 提升至 8500。"
```

- [ ] **步骤 2：运行测试验证失败**

运行：
```powershell
backend\.venv\Scripts\pytest.exe backend\tests\resume\test_extractor_and_writer.py -v
```
预期：FAIL，报错 `ModuleNotFoundError: No module named 'app.resume'`。

- [ ] **步骤 3：实现 `resume/schemas.py`、`resume/extractor.py`、`resume/docx_writer.py`**

```python
# backend/app/resume/__init__.py
```

```python
# backend/app/resume/schemas.py
from datetime import datetime
from typing import Literal
from pydantic import BaseModel, Field


class ResumeBullet(BaseModel):
    block_id: str
    text: str


class ResumeProfile(BaseModel):
    name: str = ""
    title: str = ""
    phone: str = ""
    email: str = ""
    location: str = ""
    github: str = ""
    summary: str = ""


class EducationItem(BaseModel):
    block_id: str
    school: str = ""
    degree: str = ""
    major: str = ""
    period: str = ""
    highlights: str = ""


class ExperienceItem(BaseModel):
    block_id: str
    organization: str = ""
    role: str = ""
    period: str = ""
    tech_stack: str = ""
    bullets: list[ResumeBullet] = Field(default_factory=list)


class ResumeStructuredData(BaseModel):
    profile: ResumeProfile = Field(default_factory=ResumeProfile)
    education: list[EducationItem] = Field(default_factory=list)
    skills: list[ResumeBullet] = Field(default_factory=list)
    experiences: list[ExperienceItem] = Field(default_factory=list)
    projects: list[ExperienceItem] = Field(default_factory=list)
    awards: list[ResumeBullet] = Field(default_factory=list)


class OriginalBlock(BaseModel):
    block_id: str
    text: str
    x: float = 0.0
    y: float = 0.0
    width: float = 0.0
    height: float = 0.0
    font_size: float = 11.0
    color: str = "#0f172a"
    bold: bool = False
    docx_locator: str = ""  # e.g. "p:0" or "t:0:0:1:0"


class OriginalPage(BaseModel):
    page_index: int
    width: float = 595.0
    height: float = 842.0
    background_image: str = ""
    blocks: list[OriginalBlock] = Field(default_factory=list)


class OriginalLayoutDocument(BaseModel):
    source_type: Literal["pdf", "docx"]
    pages: list[OriginalPage] = Field(default_factory=list)


class DiffProposal(BaseModel):
    block_id: str
    original_text: str
    proposed_text: str
    reason: str = ""


class ResumeVersionOut(BaseModel):
    id: int
    resume_id: int
    title: str
    track: str
    source_file_type: str
    version_name: str
    render_mode: Literal["template", "original_style"]
    template_id: str
    bound_job_id: int | None
    structured_data: ResumeStructuredData
    original_layout: OriginalLayoutDocument | None
    missing_keywords: list[str]
    exported_pdf_url: str | None
    exported_image_url: str | None
    updated_at: datetime


class ResumeVersionMetaUpdate(BaseModel):
    version_name: str | None = None
    render_mode: Literal["template", "original_style"] | None = None
    template_id: Literal["minimal_dev", "compact_single", "dual_column_tech"] | None = None
    bound_job_id: int | None = None
    clear_bound_job: bool = False


class ResumeBlockUpdate(BaseModel):
    block_id: str
    new_text: str
    mode: Literal["template", "original_style"] = "template"
    font_size: float | None = None
    create_snapshot: bool = False
    change_summary: str = ""


class ResumeForkRequest(BaseModel):
    version_name: str = Field(..., min_length=1)
    template_id: str | None = None


class ResumeSnapshotOut(BaseModel):
    id: int
    version_id: int
    change_summary: str
    created_at: datetime


class ResumeAgentChatRequest(BaseModel):
    selected_block_id: str
    selected_text: str
    instruction: str
    quick_action: Literal["star_quantify", "match_jd", "concise_one_page", "interviewer_critique"] | None = None
    job_posting_id: int | None = None


class ResumeExportRequest(BaseModel):
    format: Literal["pdf", "png"] = "pdf"


class ResumeExportOut(BaseModel):
    format: str
    download_url: str
    file_path: str
    engine_used: str
    fallback_used: bool = False
    notice: str = ""
```

```python
# backend/app/resume/extractor.py
from pathlib import Path
import docx
import fitz

from app.resume.schemas import OriginalBlock, OriginalLayoutDocument, OriginalPage


def _int_color_to_hex(color_int: int) -> str:
    r = (color_int >> 16) & 0xFF
    g = (color_int >> 8) & 0xFF
    b = color_int & 0xFF
    return f"#{r:02x}{g:02x}{b:02x}"


def extract_pdf_document(pdf_path: Path, assets_dir: Path) -> tuple[str, OriginalLayoutDocument]:
    assets_dir.mkdir(parents=True, exist_ok=True)
    doc = fitz.open(pdf_path)
    pages_out: list[OriginalPage] = []
    all_lines: list[str] = []

    try:
        for p_idx, page in enumerate(doc):
            raw_dict = page.get_text("dict")
            blocks_out: list[OriginalBlock] = []

            # Render clean background by redacting text bboxes with white fill on an in-memory clone
            clean_doc = fitz.open()
            clean_doc.insert_pdf(doc, from_page=p_idx, to_page=p_idx)
            clean_page = clean_doc[0]

            b_seq = 0
            for blk in raw_dict.get("blocks", []):
                if blk.get("type") != 0:
                    continue
                lines_text: list[str] = []
                first_size = 11.0
                first_color = "#0f172a"
                is_bold = False
                seen_span = False
                for line in blk.get("lines", []):
                    span_texts = []
                    for span in line.get("spans", []):
                        txt = span.get("text", "")
                        if txt.strip() and not seen_span:
                            first_size = float(span.get("size", 11.0))
                            first_color = _int_color_to_hex(int(span.get("color", 0)))
                            flags = int(span.get("flags", 0))
                            font_name = str(span.get("font", "")).lower()
                            is_bold = bool(flags & 16) or ("bold" in font_name)
                            seen_span = True
                        span_texts.append(txt)
                    joined = "".join(span_texts).strip()
                    if joined:
                        lines_text.append(joined)
                block_text = "\n".join(lines_text).strip()
                if not block_text:
                    continue

                x0, y0, x1, y1 = blk["bbox"]
                rect = fitz.Rect(x0, y0, x1, y1)
                clean_page.add_redact_annot(rect, fill=(1, 1, 1))
                blocks_out.append(
                    OriginalBlock(
                        block_id=f"pdf_p{p_idx}_b{b_seq}",
                        text=block_text,
                        x=round(float(x0), 2),
                        y=round(float(y0), 2),
                        width=round(float(x1 - x0), 2),
                        height=round(float(y1 - y0), 2),
                        font_size=round(first_size, 1),
                        color=first_color,
                        bold=is_bold,
                    )
                )
                all_lines.append(block_text)
                b_seq += 1

            clean_page.apply_redactions()
            bg_name = f"page_{p_idx}.png"
            pix = clean_page.get_pixmap(matrix=fitz.Matrix(2, 2))
            pix.save(assets_dir / bg_name)
            clean_doc.close()

            pages_out.append(
                OriginalPage(
                    page_index=p_idx,
                    width=round(float(page.rect.width), 2),
                    height=round(float(page.rect.height), 2),
                    background_image=bg_name,
                    blocks=blocks_out,
                )
            )
    finally:
        doc.close()

    return "\n".join(all_lines), OriginalLayoutDocument(source_type="pdf", pages=pages_out)


def extract_docx_document(docx_path: Path) -> tuple[str, OriginalLayoutDocument]:
    document = docx.Document(docx_path)
    blocks: list[OriginalBlock] = []
    all_lines: list[str] = []

    for idx, para in enumerate(document.paragraphs):
        text = para.text.strip()
        if not text:
            continue
        font_size = 11.0
        bold = False
        color = "#0f172a"
        if para.runs:
            r0 = para.runs[0]
            if r0.font.size is not None:
                font_size = round(float(r0.font.size.pt), 1)
            bold = bool(r0.bold)
            if r0.font.color and r0.font.color.rgb:
                color = f"#{r0.font.color.rgb}"
        blocks.append(
            OriginalBlock(
                block_id=f"docx_p{idx}",
                text=text,
                font_size=font_size,
                bold=bold,
                color=color,
                docx_locator=f"p:{idx}",
            )
        )
        all_lines.append(text)

    for t_idx, table in enumerate(document.tables):
        for r_idx, row in enumerate(table.rows):
            for c_idx, cell in enumerate(row.cells):
                for p_idx, para in enumerate(cell.paragraphs):
                    text = para.text.strip()
                    if not text:
                        continue
                    blocks.append(
                        OriginalBlock(
                            block_id=f"docx_t{t_idx}_r{r_idx}_c{c_idx}_p{p_idx}",
                            text=text,
                            font_size=10.5,
                            docx_locator=f"t:{t_idx}:{r_idx}:{c_idx}:{p_idx}",
                        )
                    )
                    all_lines.append(text)

    page = OriginalPage(page_index=0, blocks=blocks)
    return "\n".join(all_lines), OriginalLayoutDocument(source_type="docx", pages=[page])
```

```python
# backend/app/resume/docx_writer.py
from pathlib import Path
import docx


def _replace_paragraph_preserving_style(paragraph, new_text: str) -> None:
    if not paragraph.runs:
        paragraph.text = new_text
        return
    paragraph.runs[0].text = new_text
    for extra_run in paragraph.runs[1:]:
        extra_run.text = ""


def write_docx_block_updates(
    source_docx: Path,
    target_docx: Path,
    updates: dict[str, str],
) -> None:
    """Apply text replacements by block_id while preserving run formatting."""
    document = docx.Document(source_docx)

    for idx, para in enumerate(document.paragraphs):
        bid = f"docx_p{idx}"
        if bid in updates:
            _replace_paragraph_preserving_style(para, updates[bid])

    for t_idx, table in enumerate(document.tables):
        for r_idx, row in enumerate(table.rows):
            for c_idx, cell in enumerate(row.cells):
                for p_idx, para in enumerate(cell.paragraphs):
                    bid = f"docx_t{t_idx}_r{r_idx}_c{c_idx}_p{p_idx}"
                    if bid in updates:
                        _replace_paragraph_preserving_style(para, updates[bid])

    target_docx.parent.mkdir(parents=True, exist_ok=True)
    document.save(target_docx)
```

- [ ] **步骤 4：运行测试验证通过并提交**

运行：
```powershell
backend\.venv\Scripts\pytest.exe backend\tests\resume\test_extractor_and_writer.py -v
```
预期：2 passed。

提交：
```powershell
git add backend/app/resume backend/tests/resume/test_extractor_and_writer.py
git commit -m "feat(resume): add PDF/DOCX extraction, layout bboxes, and style-preserving DOCX writer"
```

---

### 任务 5：结构化简历解析器、多版本管理、双模式块更新与快照回滚 (`resume`)

**文件：**
- 创建：`backend/app/resume/parser.py`
- 创建：`backend/app/resume/service.py`
- 测试：`backend/tests/resume/test_resume_service.py`

- [ ] **步骤 1：编写失败的测试 `backend/tests/resume/test_resume_service.py`**

```python
# backend/tests/resume/test_resume_service.py
from pathlib import Path
import json
import fitz

from app.core.job_service import upsert_job_posting
from app.core.schemas import JobPostingCreate
from app.resume.schemas import (
    ResumeBlockUpdate,
    ResumeForkRequest,
    ResumeVersionMetaUpdate,
)
from app.resume.service import (
    fork_resume_version,
    restore_resume_snapshot,
    update_resume_block,
    update_resume_version_meta,
    upload_and_parse_resume,
)


class FakeAIService:
    async def chat_completion(self, messages, *, tier="primary", temperature=0.3, response_format=None):
        return json.dumps(
            {
                "profile": {"name": "林宇", "title": "Java 后端工程师", "phone": "13800000000"},
                "education": [
                    {"block_id": "edu_1", "school": "某某大学", "degree": "本科", "major": "计算机", "period": "2020-2024"}
                ],
                "skills": [{"block_id": "skill_1", "text": "Java / Spring Boot / MySQL / Redis"}],
                "experiences": [],
                "projects": [
                    {
                        "block_id": "proj_1",
                        "organization": "高并发秒杀系统",
                        "role": "核心后端",
                        "period": "2024.03-2024.08",
                        "tech_stack": "Redis / Kafka",
                        "bullets": [{"block_id": "proj_1_b1", "text": "负责秒杀系统开发，提升了性能。"}],
                    }
                ],
                "awards": [],
            },
            ensure_ascii=False,
        )


def _create_pdf(path: Path) -> bytes:
    doc = fitz.open()
    page = doc.new_page()
    page.insert_text((50, 70), "林宇 Java 后端工程师", fontsize=14)
    page.insert_text((50, 110), "负责秒杀系统开发，提升了性能。", fontsize=11)
    data = doc.tobytes()
    doc.close()
    return data


async def test_upload_fork_block_edit_snapshot_restore_and_jd_gap(db_session, test_settings):
    job = upsert_job_posting(
        db_session,
        JobPostingCreate(
            company="字节跳动",
            title="Java+AI 后端",
            jd_text="要求熟悉 Java、Redis、Kafka、RAG、LangChain、MySQL",
            track="java_backend",
        ),
    )

    version = await upload_and_parse_resume(
        db=db_session,
        settings=test_settings,
        ai_service=FakeAIService(),
        filename="linyu.pdf",
        content=_create_pdf(test_settings.uploads_dir / "tmp.pdf"),
        track="java_backend",
    )
    assert version.structured_data.profile.name == "林宇"
    assert version.original_layout is not None

    # Bind JD -> should detect missing RAG / LangChain keywords
    bound = update_resume_version_meta(
        db_session, version.id, ResumeVersionMetaUpdate(bound_job_id=job.id)
    )
    assert "RAG" in bound.missing_keywords
    assert "LangChain" in bound.missing_keywords
    assert "Redis" not in bound.missing_keywords

    # Update structured block with snapshot
    updated = update_resume_block(
        db_session,
        version.id,
        ResumeBlockUpdate(
            block_id="proj_1_b1",
            new_text="基于 Redis Lua + Kafka 重构秒杀链路，峰值 QPS 8500。",
            mode="template",
            create_snapshot=True,
            change_summary="采纳 STAR 改写",
        ),
    )
    assert "8500" in updated.structured_data.projects[0].bullets[0].text

    # Restore previous snapshot rolls text back
    from app.core.models import ResumeSnapshot

    snap = db_session.query(ResumeSnapshot).filter_by(version_id=version.id).first()
    assert snap is not None
    restored = restore_resume_snapshot(db_session, version.id, snap.id)
    assert restored.structured_data.projects[0].bullets[0].text == "负责秒杀系统开发，提升了性能。"

    # Fork version for AI track
    forked = fork_resume_version(
        db_session, version.id, ResumeForkRequest(version_name="AI 应用开发_v1", template_id="dual_column_tech")
    )
    assert forked.id != version.id
    assert forked.template_id == "dual_column_tech"
```

- [ ] **步骤 2：运行测试验证失败**

运行：
```powershell
backend\.venv\Scripts\pytest.exe backend\tests\resume\test_resume_service.py -v
```
预期：FAIL，报错 `ModuleNotFoundError: No module named 'app.resume.service'`。

- [ ] **步骤 3：实现 `resume/parser.py` 与 `resume/service.py`**

```python
# backend/app/resume/parser.py
import json
import re

from app.resume.schemas import (
    ExperienceItem,
    ResumeBullet,
    ResumeProfile,
    ResumeStructuredData,
)

PARSE_SYSTEM_PROMPT = """你是专业的中文研发简历结构化解析器。
将用户提供的简历纯文本解析为严格 JSON，必须包含以下顶层键：
profile(name,title,phone,email,location,github,summary),
education([{block_id,school,degree,major,period,highlights}]),
skills([{block_id,text}]),
experiences([{block_id,organization,role,period,tech_stack,bullets:[{block_id,text}]}]),
projects([{block_id,organization,role,period,tech_stack,bullets:[{block_id,text}]}]),
awards([{block_id,text}]).
禁止输出 Markdown 代码块之外的任何解释。每个 block_id 必须全局唯一。"""


def fallback_parse_plain_text(plain_text: str) -> ResumeStructuredData:
    lines = [ln.strip() for ln in plain_text.splitlines() if ln.strip()]
    name = lines[0][:30] if lines else "未命名候选人"
    bullets = [
        ResumeBullet(block_id=f"raw_b{idx}", text=ln)
        for idx, ln in enumerate(lines[1:], start=1)
    ]
    return ResumeStructuredData(
        profile=ResumeProfile(name=name, title="软件研发工程师"),
        projects=[
            ExperienceItem(
                block_id="raw_proj_1",
                organization="简历正文（点击或框选任意条目精修）",
                role="",
                period="",
                bullets=bullets,
            )
        ]
        if bullets
        else [],
    )


def _extract_json_object(raw: str) -> str:
    cleaned = raw.strip()
    fence = re.search(r"```(?:json)?\s*(\{.*\})\s*```", cleaned, re.DOTALL)
    if fence:
        return fence.group(1)
    start = cleaned.find("{")
    end = cleaned.rfind("}")
    if start != -1 and end > start:
        return cleaned[start : end + 1]
    return cleaned


async def parse_resume_to_structured(ai_service, plain_text: str) -> ResumeStructuredData:
    if not plain_text.strip():
        return fallback_parse_plain_text(plain_text)
    try:
        raw = await ai_service.chat_completion(
            [
                {"role": "system", "content": PARSE_SYSTEM_PROMPT},
                {"role": "user", "content": plain_text[:12000]},
            ],
            tier="primary",
            temperature=0.1,
        )
        data = json.loads(_extract_json_object(raw))
        return ResumeStructuredData.model_validate(data)
    except Exception:  # noqa: BLE001
        return fallback_parse_plain_text(plain_text)
```

```python
# backend/app/resume/service.py
from pathlib import Path
import json
import re
import shutil
from fastapi import HTTPException
from sqlalchemy.orm import Session

from app.config import Settings
from app.core.models import JobPosting, Resume, ResumeSnapshot, ResumeVersion
from app.resume.docx_writer import write_docx_block_updates
from app.resume.extractor import extract_docx_document, extract_pdf_document
from app.resume.parser import parse_resume_to_structured
from app.resume.schemas import (
    OriginalLayoutDocument,
    ResumeBlockUpdate,
    ResumeForkRequest,
    ResumeSnapshotOut,
    ResumeStructuredData,
    ResumeVersionMetaUpdate,
    ResumeVersionOut,
)

TECH_KEYWORDS = [
    "Java", "JVM", "Spring Boot", "Spring Cloud", "MySQL", "Redis", "Kafka", "RocketMQ",
    "RabbitMQ", "Netty", "Dubbo", "Elasticsearch", "Docker", "Kubernetes", "K8s", "Linux",
    "Python", "FastAPI", "RAG", "Agent", "LangChain", "LangGraph", "MCP", "LLM", "Prompt",
    "Milvus", "LanceDB", "Vector", "Embedding", "Rerank", "PyTorch", "vLLM", "高并发", "分布式事务",
]


def compute_missing_keywords(structured: ResumeStructuredData, jd_text: str | None) -> list[str]:
    if not jd_text:
        return []
    resume_blob = structured.model_dump_json().lower()
    jd_lower = jd_text.lower()
    missing: list[str] = []
    for kw in TECH_KEYWORDS:
        if kw.lower() in jd_lower and kw.lower() not in resume_blob:
            missing.append(kw)
    return missing


def _load_structured(version: ResumeVersion) -> ResumeStructuredData:
    raw = json.loads(version.structured_json or "{}")
    return ResumeStructuredData.model_validate(raw) if raw else ResumeStructuredData()


def _load_original(version: ResumeVersion) -> OriginalLayoutDocument | None:
    raw = json.loads(version.original_layout_json or "{}")
    if not raw or "source_type" not in raw:
        return None
    return OriginalLayoutDocument.model_validate(raw)


def to_version_out(db: Session, version: ResumeVersion) -> ResumeVersionOut:
    structured = _load_structured(version)
    original = _load_original(version)
    jd_text = None
    if version.bound_job_id:
        job = db.get(JobPosting, version.bound_job_id)
        if job is not None:
            jd_text = job.jd_text
    missing = compute_missing_keywords(structured, jd_text)
    return ResumeVersionOut(
        id=version.id,
        resume_id=version.resume_id,
        title=version.resume.title,
        track=version.resume.track,
        source_file_type=version.resume.source_file_type,
        version_name=version.version_name,
        render_mode=version.render_mode,  # type: ignore[arg-type]
        template_id=version.template_id,
        bound_job_id=version.bound_job_id,
        structured_data=structured,
        original_layout=original,
        missing_keywords=missing,
        exported_pdf_url=f"/api/resume/versions/{version.id}/download/pdf" if version.exported_pdf_path else None,
        exported_image_url=f"/api/resume/versions/{version.id}/download/png" if version.exported_image_path else None,
        updated_at=version.updated_at,
    )


async def upload_and_parse_resume(
    *,
    db: Session,
    settings: Settings,
    ai_service,
    filename: str,
    content: bytes,
    track: str = "java_backend",
) -> ResumeVersionOut:
    ext = Path(filename).suffix.lower().lstrip(".")
    if ext not in ("pdf", "docx"):
        raise HTTPException(status_code=400, detail="仅支持上传 .pdf 或 .docx 格式简历")

    title = Path(filename).stem
    resume = Resume(title=title, track=track, source_file_type=ext)
    db.add(resume)
    db.flush()

    upload_dir = settings.uploads_dir / f"resume_{resume.id}"
    upload_dir.mkdir(parents=True, exist_ok=True)
    saved_path = upload_dir / f"source.{ext}"
    saved_path.write_bytes(content)
    resume.source_file_path = str(saved_path)

    if ext == "pdf":
        plain_text, orig_layout = extract_pdf_document(saved_path, upload_dir / "pages")
    else:
        plain_text, orig_layout = extract_docx_document(saved_path)

    structured = await parse_resume_to_structured(ai_service, plain_text)
    version = ResumeVersion(
        resume_id=resume.id,
        version_name=f"{title}_v1",
        render_mode="template",
        template_id="minimal_dev",
        structured_json=structured.model_dump_json(),
        original_layout_json=orig_layout.model_dump_json(),
        working_docx_path=str(saved_path) if ext == "docx" else "",
    )
    db.add(version)
    db.commit()
    db.refresh(version)
    return to_version_out(db, version)


def list_resume_versions(db: Session) -> list[ResumeVersionOut]:
    versions = db.query(ResumeVersion).order_by(ResumeVersion.updated_at.desc()).all()
    return [to_version_out(db, v) for v in versions]


def get_resume_version(db: Session, version_id: int) -> ResumeVersionOut:
    version = db.get(ResumeVersion, version_id)
    if version is None:
        raise HTTPException(status_code=404, detail="简历版本不存在")
    return to_version_out(db, version)


def fork_resume_version(db: Session, version_id: int, payload: ResumeForkRequest) -> ResumeVersionOut:
    src = db.get(ResumeVersion, version_id)
    if src is None:
        raise HTTPException(status_code=404, detail="源简历版本不存在")
    forked = ResumeVersion(
        resume_id=src.resume_id,
        version_name=payload.version_name,
        render_mode=src.render_mode,
        template_id=payload.template_id or src.template_id,
        bound_job_id=src.bound_job_id,
        structured_json=src.structured_json,
        original_layout_json=src.original_layout_json,
        working_docx_path=src.working_docx_path,
    )
    db.add(forked)
    db.commit()
    db.refresh(forked)
    return to_version_out(db, forked)


def update_resume_version_meta(
    db: Session, version_id: int, payload: ResumeVersionMetaUpdate
) -> ResumeVersionOut:
    version = db.get(ResumeVersion, version_id)
    if version is None:
        raise HTTPException(status_code=404, detail="简历版本不存在")
    if payload.version_name is not None:
        version.version_name = payload.version_name
    if payload.render_mode is not None:
        version.render_mode = payload.render_mode
    if payload.template_id is not None:
        version.template_id = payload.template_id
    if payload.clear_bound_job:
        version.bound_job_id = None
    elif payload.bound_job_id is not None:
        if db.get(JobPosting, payload.bound_job_id) is None:
            raise HTTPException(status_code=404, detail="关联的目标 JD 不存在")
        version.bound_job_id = payload.bound_job_id
    db.commit()
    db.refresh(version)
    return to_version_out(db, version)


def _apply_structured_block_edit(data: ResumeStructuredData, block_id: str, new_text: str) -> bool:
    if block_id.startswith("profile."):
        field = block_id.split(".", 1)[1]
        if hasattr(data.profile, field):
            setattr(data.profile, field, new_text)
            return True
    for item in data.skills + data.awards:
        if item.block_id == block_id:
            item.text = new_text
            return True
    for edu in data.education:
        if edu.block_id == block_id:
            edu.highlights = new_text
            return True
    for section in (data.experiences, data.projects):
        for exp in section:
            if exp.block_id == block_id:
                exp.organization = new_text
                return True
            for b in exp.bullets:
                if b.block_id == block_id:
                    b.text = new_text
                    return True
    return False


def update_resume_block(
    db: Session, version_id: int, payload: ResumeBlockUpdate
) -> ResumeVersionOut:
    version = db.get(ResumeVersion, version_id)
    if version is None:
        raise HTTPException(status_code=404, detail="简历版本不存在")

    if payload.create_snapshot:
        snap = ResumeSnapshot(
            version_id=version.id,
            structured_json=version.structured_json,
            original_layout_json=version.original_layout_json,
            change_summary=payload.change_summary or f"编辑 {payload.block_id}",
        )
        db.add(snap)

    if payload.mode == "template":
        structured = _load_structured(version)
        if not _apply_structured_block_edit(structured, payload.block_id, payload.new_text):
            raise HTTPException(status_code=404, detail=f"未找到结构化块 {payload.block_id}")
        version.structured_json = structured.model_dump_json()
    else:
        orig = _load_original(version)
        if orig is None:
            raise HTTPException(status_code=400, detail="当前版本无原样式布局数据")
        matched = False
        for page in orig.pages:
            for blk in page.blocks:
                if blk.block_id == payload.block_id:
                    blk.text = payload.new_text
                    if payload.font_size is not None:
                        blk.font_size = payload.font_size
                    matched = True
        if not matched:
            raise HTTPException(status_code=404, detail=f"未找到原样式块 {payload.block_id}")
        version.original_layout_json = orig.model_dump_json()

        # Sync writeback to working .docx if source is docx
        if orig.source_type == "docx" and version.resume.source_file_path:
            src_path = Path(version.resume.source_file_path)
            working_path = src_path.parent / f"version_{version.id}.docx"
            updates = {b.block_id: b.text for p in orig.pages for b in p.blocks}
            write_docx_block_updates(src_path, working_path, updates)
            version.working_docx_path = str(working_path)

    db.commit()
    db.refresh(version)
    return to_version_out(db, version)


def list_resume_snapshots(db: Session, version_id: int) -> list[ResumeSnapshotOut]:
    snaps = (
        db.query(ResumeSnapshot)
        .filter(ResumeSnapshot.version_id == version_id)
        .order_by(ResumeSnapshot.created_at.desc(), ResumeSnapshot.id.desc())
        .all()
    )
    return [
        ResumeSnapshotOut(
            id=s.id,
            version_id=s.version_id,
            change_summary=s.change_summary,
            created_at=s.created_at,
        )
        for s in snaps
    ]


def restore_resume_snapshot(db: Session, version_id: int, snapshot_id: int) -> ResumeVersionOut:
    version = db.get(ResumeVersion, version_id)
    snap = db.get(ResumeSnapshot, snapshot_id)
    if version is None or snap is None or snap.version_id != version.id:
        raise HTTPException(status_code=404, detail="快照不存在")
    version.structured_json = snap.structured_json
    version.original_layout_json = snap.original_layout_json
    db.commit()
    db.refresh(version)
    return to_version_out(db, version)
```

- [ ] **步骤 4：运行测试验证通过并提交**

运行：
```powershell
backend\.venv\Scripts\pytest.exe backend\tests\resume\test_resume_service.py -v
```
预期：1 passed。

提交：
```powershell
git add backend/app/resume/parser.py backend/app/resume/service.py backend/tests/resume/test_resume_service.py
git commit -m "feat(resume): add structured LLM parser, multi-versioning, block edits, and snapshots"
```

---

### 任务 6：简历精修 Agent 流式 SSE 对话、结构化 Diff 提案与 `/api/resume` 路由 (`resume`)

**文件：**
- 创建：`backend/app/resume/agent.py`
- 创建：`backend/app/resume/router.py`
- 修改：`backend/app/main.py`（挂载 `resume_router`）
- 测试：`backend/tests/resume/test_resume_router_and_agent.py`

- [ ] **步骤 1：编写失败的测试 `backend/tests/resume/test_resume_router_and_agent.py`**

```python
# backend/tests/resume/test_resume_router_and_agent.py
import json
import fitz

from app.resume.router import get_ai_service_dep


class MockStreamingAI:
    async def chat_completion(self, messages, *, tier="primary", temperature=0.3, response_format=None):
        return json.dumps(
            {
                "profile": {"name": "林宇", "title": "Java 后端工程师"},
                "education": [],
                "skills": [{"block_id": "s1", "text": "Java / Redis / Kafka"}],
                "experiences": [],
                "projects": [
                    {
                        "block_id": "p1",
                        "organization": "秒杀系统",
                        "role": "后端",
                        "period": "2024",
                        "tech_stack": "Redis",
                        "bullets": [{"block_id": "p1_b1", "text": "负责秒杀开发，提升了性能。"}],
                    }
                ],
                "awards": [],
            },
            ensure_ascii=False,
        )

    async def stream_chat_completion(self, messages, *, tier="primary", temperature=0.3):
        chunks = [
            "建议补充并发 QPS 与防超卖机制。\n",
            "```diff_proposal\n",
            json.dumps(
                {
                    "proposed_text": "主导秒杀链路重构，基于 Redis Lua + Kafka 实现峰值 8500 QPS、0 超卖。",
                    "reason": "使用 STAR 法则量化并发收益",
                },
                ensure_ascii=False,
            ),
            "\n```",
        ]
        for ch in chunks:
            yield ch


def _sample_pdf_bytes() -> bytes:
    doc = fitz.open()
    p = doc.new_page()
    p.insert_text((50, 70), "林宇 Java 后端", fontsize=14)
    p.insert_text((50, 110), "负责秒杀开发，提升了性能。", fontsize=11)
    data = doc.tobytes()
    doc.close()
    return data


async def test_resume_upload_and_agent_sse_diff_proposal(api_client):
    app = api_client._transport.app
    app.dependency_overrides[get_ai_service_dep] = lambda: MockStreamingAI()

    up = await api_client.post(
        "/api/resume/upload",
        files={"file": ("linyu.pdf", _sample_pdf_bytes(), "application/pdf")},
        data={"track": "java_backend"},
    )
    assert up.status_code == 201
    version_id = up.json()["id"]

    # Stream Agent chat and collect SSE events
    events = []
    async with api_client.stream(
        "POST",
        f"/api/resume/versions/{version_id}/agent/chat",
        json={
            "selected_block_id": "p1_b1",
            "selected_text": "负责秒杀开发，提升了性能。",
            "instruction": "按 STAR 法则量化改写",
            "quick_action": "star_quantify",
        },
    ) as resp:
        assert resp.status_code == 200
        async for line in resp.aiter_lines():
            if line.startswith("data:"):
                events.append(json.loads(line[5:].strip()))

    event_types = [e["type"] for e in events]
    assert "delta" in event_types
    assert "diff_proposal" in event_types
    proposal = next(e for e in events if e["type"] == "diff_proposal")["proposal"]
    assert proposal["block_id"] == "p1_b1"
    assert "8500" in proposal["proposed_text"]
```

- [ ] **步骤 2：运行测试验证失败**

运行：
```powershell
backend\.venv\Scripts\pytest.exe backend\tests\resume\test_resume_router_and_agent.py -v
```
预期：FAIL，报错 `ModuleNotFoundError: No module named 'app.resume.router'`。

- [ ] **步骤 3：实现 `resume/agent.py`、`resume/router.py` 并挂载到 `main.py`**

```python
# backend/app/resume/agent.py
from collections.abc import AsyncIterator
import json
import re

from app.resume.schemas import DiffProposal, ResumeAgentChatRequest, ResumeStructuredData

QUICK_ACTION_PROMPTS = {
    "star_quantify": "请按 STAR 法则（情境-任务-行动-量化结果）重写选中内容，补充关键技术手段与可信的工程量化维度（若原文无具体数字，请保留占位提示如 [X%] 或结合技术指标明确亮点）。",
    "match_jd": "请对照关联的目标岗位 JD，自然融入缺失的核心技术关键词，突出与该岗位的直接匹配度，严禁凭空编造未做过的经历。",
    "concise_one_page": "请在不丢失技术深度与量化成果的前提下，将选中内容压缩 25%~35%，使其更加紧凑凝练，帮助整份简历控制在单页以内。",
    "interviewer_critique": "请以大厂资深技术面试官视角指出选中内容的薄弱点与容易被追问的坑，并给出更具工程说服力的改写版本。",
}

AGENT_SYSTEM_PROMPT = """你是 OfferPilot 资深研发简历精修专家（专注 Java 后端与 AI 应用/大模型工程方向）。
请先用 2~4 句清晰中文给出诊断建议，然后在回复末尾**必须**输出一个如下格式的 Markdown 代码块，供前端自动生成红绿 Diff：
```diff_proposal
{"proposed_text": "改写后的完整替换文本（不要包含多余解释）", "reason": "一句话总结修改亮点"}
```
严禁虚构不存在的工作经历或编造虚假公司名。"""


def extract_diff_proposal(full_text: str, block_id: str, original_text: str) -> DiffProposal | None:
    match = re.search(r"```diff_proposal\s*(\{.*?\})\s*```", full_text, re.DOTALL)
    if not match:
        return None
    try:
        parsed = json.loads(match.group(1))
        proposed = str(parsed.get("proposed_text", "")).strip()
        if not proposed:
            return None
        return DiffProposal(
            block_id=block_id,
            original_text=original_text,
            proposed_text=proposed,
            reason=str(parsed.get("reason", "")).strip(),
        )
    except json.JSONDecodeError:
        return None


def strip_diff_block(full_text: str) -> str:
    return re.sub(r"```diff_proposal\s*\{.*?\}\s*```", "", full_text, flags=re.DOTALL).strip()


async def stream_resume_agent_sse(
    *,
    ai_service,
    req: ResumeAgentChatRequest,
    structured: ResumeStructuredData,
    jd_text: str | None,
) -> AsyncIterator[str]:
    preset_hint = QUICK_ACTION_PROMPTS.get(req.quick_action or "", "")
    user_parts = [
        f"【当前选中块 ID】：{req.selected_block_id}",
        f"【当前选中原文】：\n{req.selected_text}",
        f"【简历完整结构摘要】：\n{structured.model_dump_json()[:4000]}",
    ]
    if jd_text:
        user_parts.append(f"【关联目标岗位 JD】：\n{jd_text[:2500]}")
    if preset_hint:
        user_parts.append(f"【快捷精修目标】：{preset_hint}")
    user_parts.append(f"【用户补充指令】：{req.instruction}")

    messages = [
        {"role": "system", "content": AGENT_SYSTEM_PROMPT},
        {"role": "user", "content": "\n\n".join(user_parts)},
    ]

    accumulated = ""
    try:
        async for delta in ai_service.stream_chat_completion(messages, tier="primary", temperature=0.35):
            accumulated += delta
            yield f"data: {json.dumps({'type': 'delta', 'content': delta}, ensure_ascii=False)}\n\n"

        proposal = extract_diff_proposal(accumulated, req.selected_block_id, req.selected_text)
        if proposal is not None:
            yield f"data: {json.dumps({'type': 'diff_proposal', 'proposal': proposal.model_dump()}, ensure_ascii=False)}\n\n"
        yield f"data: {json.dumps({'type': 'done', 'clean_reply': strip_diff_block(accumulated)}, ensure_ascii=False)}\n\n"
    except Exception as exc:  # noqa: BLE001
        yield f"data: {json.dumps({'type': 'error', 'message': str(exc), 'partial_content': accumulated}, ensure_ascii=False)}\n\n"
```

```python
# backend/app/resume/router.py
from pathlib import Path
from fastapi import APIRouter, Depends, File, Form, HTTPException, Request, UploadFile, status
from fastapi.responses import FileResponse, StreamingResponse
from sqlalchemy.orm import Session

from app.core.ai_service import build_ai_service
from app.core.models import JobPosting, ResumeVersion
from app.resume.agent import stream_resume_agent_sse
from app.resume.schemas import (
    ResumeAgentChatRequest,
    ResumeBlockUpdate,
    ResumeForkRequest,
    ResumeSnapshotOut,
    ResumeVersionMetaUpdate,
    ResumeVersionOut,
)
from app.resume.service import (
    _load_structured,
    fork_resume_version,
    get_resume_version,
    list_resume_snapshots,
    list_resume_versions,
    restore_resume_snapshot,
    update_resume_block,
    update_resume_version_meta,
    upload_and_parse_resume,
)

router = APIRouter(prefix="/api/resume", tags=["resume"])


def _get_db(request: Request):
    session_local = request.app.state.session_local
    db = session_local()
    try:
        yield db
    finally:
        db.close()


def get_ai_service_dep(request: Request, db: Session = Depends(_get_db)):
    return build_ai_service(db, request.app.state.secret_box)


@router.post("/upload", response_model=ResumeVersionOut, status_code=status.HTTP_201_CREATED)
async def api_upload_resume(
    request: Request,
    file: UploadFile = File(...),
    track: str = Form("java_backend"),
    db: Session = Depends(_get_db),
    ai_service=Depends(get_ai_service_dep),
):
    content = await file.read()
    return await upload_and_parse_resume(
        db=db,
        settings=request.app.state.settings,
        ai_service=ai_service,
        filename=file.filename or "resume.pdf",
        content=content,
        track=track,
    )


@router.get("/versions", response_model=list[ResumeVersionOut])
def api_list_versions(db: Session = Depends(_get_db)):
    return list_resume_versions(db)


@router.get("/versions/{version_id}", response_model=ResumeVersionOut)
def api_get_version(version_id: int, db: Session = Depends(_get_db)):
    return get_resume_version(db, version_id)


@router.post("/versions/{version_id}/fork", response_model=ResumeVersionOut, status_code=status.HTTP_201_CREATED)
def api_fork_version(version_id: int, payload: ResumeForkRequest, db: Session = Depends(_get_db)):
    return fork_resume_version(db, version_id, payload)


@router.patch("/versions/{version_id}", response_model=ResumeVersionOut)
def api_update_version_meta(
    version_id: int, payload: ResumeVersionMetaUpdate, db: Session = Depends(_get_db)
):
    return update_resume_version_meta(db, version_id, payload)


@router.patch("/versions/{version_id}/block", response_model=ResumeVersionOut)
def api_update_block(
    version_id: int, payload: ResumeBlockUpdate, db: Session = Depends(_get_db)
):
    return update_resume_block(db, version_id, payload)


@router.get("/versions/{version_id}/snapshots", response_model=list[ResumeSnapshotOut])
def api_list_snapshots(version_id: int, db: Session = Depends(_get_db)):
    return list_resume_snapshots(db, version_id)


@router.post("/versions/{version_id}/snapshots/{snapshot_id}/restore", response_model=ResumeVersionOut)
def api_restore_snapshot(version_id: int, snapshot_id: int, db: Session = Depends(_get_db)):
    return restore_resume_snapshot(db, version_id, snapshot_id)


@router.get("/versions/{version_id}/page-bg/{page_index}")
def api_get_pdf_page_bg(version_id: int, page_index: int, request: Request, db: Session = Depends(_get_db)):
    version = db.get(ResumeVersion, version_id)
    if version is None:
        raise HTTPException(status_code=404, detail="简历版本不存在")
    bg_path = request.app.state.settings.uploads_dir / f"resume_{version.resume_id}" / "pages" / f"page_{page_index}.png"
    if not bg_path.exists():
        raise HTTPException(status_code=404, detail="页面底图不存在")
    return FileResponse(bg_path, media_type="image/png")


@router.post("/versions/{version_id}/agent/chat")
async def api_agent_chat(
    version_id: int,
    payload: ResumeAgentChatRequest,
    db: Session = Depends(_get_db),
    ai_service=Depends(get_ai_service_dep),
):
    version = db.get(ResumeVersion, version_id)
    if version is None:
        raise HTTPException(status_code=404, detail="简历版本不存在")
    structured = _load_structured(version)
    jd_id = payload.job_posting_id or version.bound_job_id
    jd_text = None
    if jd_id:
        job = db.get(JobPosting, jd_id)
        if job is not None:
            jd_text = job.jd_text

    return StreamingResponse(
        stream_resume_agent_sse(
            ai_service=ai_service, req=payload, structured=structured, jd_text=jd_text
        ),
        media_type="text/event-stream",
    )
```

在 `backend/app/main.py` 挂载 `resume_router`：
```python
from app.resume.router import router as resume_router
# 在 create_app 内追加：
app.include_router(resume_router)
```

- [ ] **步骤 4：运行测试验证通过并提交**

运行：
```powershell
backend\.venv\Scripts\pytest.exe backend\tests\resume\ -v
```
预期：全部 PASS。

提交：
```powershell
git add backend/app/resume/agent.py backend/app/resume/router.py backend/app/main.py backend/tests/resume/test_resume_router_and_agent.py
git commit -m "feat(resume): add SSE streaming agent diff proposals and resume API routes"
```

---

### 任务 7：3 套研发简历 HTML/CSS 模板与 Playwright 无损导出 PDF / 高清长图 PNG (`resume`)

**文件：**
- 创建：`backend/app/resume/templates.py`
- 创建：`backend/app/resume/exporter.py`
- 修改：`backend/app/resume/router.py`（新增 `POST /versions/{id}/export` 与 `GET /versions/{id}/download/{fmt}`）
- 测试：`backend/tests/resume/test_exporter.py`

- [ ] **步骤 1：编写失败的测试 `backend/tests/resume/test_exporter.py`**

```python
# backend/tests/resume/test_exporter.py
from pathlib import Path
import json
import fitz

from app.resume.router import get_ai_service_dep


class StaticAI:
    async def chat_completion(self, messages, *, tier="primary", temperature=0.3, response_format=None):
        return json.dumps(
            {
                "profile": {
                    "name": "林宇",
                    "title": "Java 后端 / AI 应用开发工程师",
                    "phone": "138-0000-0000",
                    "email": "linyu@example.com",
                    "location": "北京",
                },
                "education": [
                    {
                        "block_id": "edu_1",
                        "school": "华东理工大学",
                        "degree": "本科",
                        "major": "计算机科学与技术",
                        "period": "2020.09 - 2024.06",
                        "highlights": "GPA 3.8 / 4.0",
                    }
                ],
                "skills": [
                    {"block_id": "s1", "text": "Java / JVM / Spring Boot / MySQL / Redis / Kafka"},
                    {"block_id": "s2", "text": "Python / FastAPI / RAG / Agent / LangGraph"},
                ],
                "experiences": [],
                "projects": [
                    {
                        "block_id": "p1",
                        "organization": "高并发秒杀系统",
                        "role": "后端核心研发",
                        "period": "2024.03 - 2024.09",
                        "tech_stack": "Java / Redis Lua / Kafka",
                        "bullets": [
                            {"block_id": "p1_b1", "text": "基于 Redis Lua 原子扣减 + Kafka 削峰，峰值 QPS 达 8500，超卖率为 0%。"}
                        ],
                    }
                ],
                "awards": [],
            },
            ensure_ascii=False,
        )


def _sample_pdf() -> bytes:
    doc = fitz.open()
    page = doc.new_page()
    page.insert_text((50, 70), "Lin Yu Java Engineer", fontsize=14)
    data = doc.tobytes()
    doc.close()
    return data


async def test_export_pdf_and_high_res_png_and_download(api_client):
    app = api_client._transport.app
    app.dependency_overrides[get_ai_service_dep] = lambda: StaticAI()

    up = await api_client.post(
        "/api/resume/upload",
        files={"file": ("linyu.pdf", _sample_pdf(), "application/pdf")},
        data={"track": "java_backend"},
    )
    assert up.status_code == 201
    vid = up.json()["id"]

    pdf_exp = await api_client.post(f"/api/resume/versions/{vid}/export", json={"format": "pdf"})
    assert pdf_exp.status_code == 200
    assert pdf_exp.json()["download_url"].endswith("/download/pdf")

    pdf_dl = await api_client.get(f"/api/resume/versions/{vid}/download/pdf")
    assert pdf_dl.status_code == 200
    assert pdf_dl.content.startswith(b"%PDF")

    png_exp = await api_client.post(f"/api/resume/versions/{vid}/export", json={"format": "png"})
    assert png_exp.status_code == 200
    assert png_exp.json()["download_url"].endswith("/download/png")

    png_dl = await api_client.get(f"/api/resume/versions/{vid}/download/png")
    assert png_dl.status_code == 200
    assert png_dl.content.startswith(b"\x89PNG")
```

- [ ] **步骤 2：运行测试验证失败**

运行：
```powershell
backend\.venv\Scripts\pytest.exe backend\tests\resume\test_exporter.py -v
```
预期：FAIL，404 Not Found。

- [ ] **步骤 3：实现 `resume/templates.py`、`resume/exporter.py` 并在 `resume/router.py` 注册导出与下载接口**

```python
# backend/app/resume/templates.py
from html import escape
from pathlib import Path
import base64

from app.resume.schemas import OriginalLayoutDocument, ResumeStructuredData


def _render_bullets(bullets) -> str:
    return "".join(f"<li>{escape(b.text)}</li>" for b in bullets if b.text.strip())


def _render_exp_section(title: str, items) -> str:
    if not items:
        return ""
    blocks = []
    for item in items:
        tech = f"<div class='tech'>技术栈：{escape(item.tech_stack)}</div>" if item.tech_stack else ""
        blocks.append(
            f"<div class='exp-item'>"
            f"<div class='exp-head'><strong>{escape(item.organization)}</strong>"
            f"<span class='role'>{escape(item.role)}</span>"
            f"<span class='period'>{escape(item.period)}</span></div>"
            f"{tech}<ul>{_render_bullets(item.bullets)}</ul></div>"
        )
    return f"<section><h2>{escape(title)}</h2>{''.join(blocks)}</section>"


def render_template_html(data: ResumeStructuredData, template_id: str = "minimal_dev") -> str:
    p = data.profile
    contact_parts = [x for x in (p.phone, p.email, p.location, p.github) if x]
    contact_html = " · ".join(escape(x) for x in contact_parts)

    edu_html = ""
    if data.education:
        rows = "".join(
            f"<div class='edu-row'><strong>{escape(e.school)}</strong> · {escape(e.major)} ({escape(e.degree)})"
            f"<span class='period'>{escape(e.period)}</span>"
            f"<div class='sub'>{escape(e.highlights)}</div></div>"
            for e in data.education
        )
        edu_html = f"<section><h2>教育背景</h2>{rows}</section>"

    skills_html = ""
    if data.skills:
        skills_html = f"<section><h2>专业技能</h2><ul>{_render_bullets(data.skills)}</ul></section>"

    awards_html = ""
    if data.awards:
        awards_html = f"<section><h2>荣誉奖项</h2><ul>{_render_bullets(data.awards)}</ul></section>"

    exp_html = _render_exp_section("实习 / 工作经历", data.experiences)
    proj_html = _render_exp_section("核心项目经历", data.projects)

    accent = "#1d4ed8" if template_id == "dual_column_tech" else ("#0f766e" if template_id == "compact_single" else "#1e293b")
    pad = "22px 26px" if template_id == "compact_single" else "30px 34px"
    font_sz = "12.5px" if template_id == "compact_single" else "13.5px"

    body_layout = (
        f"<div class='dual'><aside>{skills_html}{edu_html}{awards_html}</aside><main>{exp_html}{proj_html}</main></div>"
        if template_id == "dual_column_tech"
        else f"{edu_html}{skills_html}{exp_html}{proj_html}{awards_html}"
    )

    return f"""<!DOCTYPE html>
<html lang="zh-CN">
<head>
<meta charset="UTF-8">
<style>
  @page {{ size: A4; margin: 0; }}
  * {{ box-sizing: border-box; margin: 0; padding: 0; }}
  body {{
    width: 794px; min-height: 1123px; background: #fff; color: #0f172a;
    font-family: "Microsoft YaHei", "PingFang SC", -apple-system, sans-serif;
    padding: {pad}; font-size: {font_sz}; line-height: 1.55;
  }}
  header {{ border-bottom: 2px solid {accent}; padding-bottom: 12px; margin-bottom: 14px; }}
  header h1 {{ font-size: 24px; color: #0f172a; }}
  .title {{ font-size: 14px; color: {accent}; font-weight: 700; margin-top: 2px; }}
  .contact {{ font-size: 12px; color: #475569; margin-top: 6px; }}
  section {{ margin-bottom: 14px; }}
  h2 {{
    font-size: 14.5px; color: {accent}; border-bottom: 1px solid #cbd5e1;
    padding-bottom: 4px; margin-bottom: 8px;
  }}
  .exp-item {{ margin-bottom: 10px; }}
  .exp-head {{ display: flex; gap: 10px; align-items: baseline; }}
  .role {{ color: #334155; font-weight: 600; }}
  .period {{ margin-left: auto; color: #64748b; font-size: 12px; }}
  .tech {{ font-size: 12px; color: #475569; margin: 2px 0 4px; }}
  ul {{ padding-left: 18px; }}
  li {{ margin-bottom: 4px; }}
  .edu-row {{ margin-bottom: 6px; }}
  .sub {{ font-size: 12px; color: #475569; }}
  .dual {{ display: grid; grid-template-columns: 230px 1fr; gap: 20px; }}
</style>
</head>
<body>
  <header>
    <h1>{escape(p.name or '候选人简历')}</h1>
    <div class="title">{escape(p.title)}</div>
    <div class="contact">{contact_html}</div>
  </header>
  {body_layout}
</body>
</html>"""


def render_original_layout_html(layout: OriginalLayoutDocument, assets_dir: Path | None = None) -> str:
    if layout.source_type == "pdf":
        pages_html = []
        for page in layout.pages:
            bg_css = ""
            if assets_dir and page.background_image:
                bg_file = assets_dir / page.background_image
                if bg_file.exists():
                    b64 = base64.b64encode(bg_file.read_bytes()).decode("ascii")
                    bg_css = f"background-image:url('data:image/png;base64,{b64}');background-size:100% 100%;"
            blocks_html = []
            for b in page.blocks:
                fw = "700" if b.bold else "400"
                blocks_html.append(
                    f"<div style='position:absolute;left:{b.x}pt;top:{b.y}pt;width:{b.width}pt;"
                    f"min-height:{b.height}pt;font-size:{b.font_size}pt;color:{escape(b.color)};"
                    f"font-weight:{fw};line-height:1.25;white-space:pre-wrap;'>{escape(b.text)}</div>"
                )
            pages_html.append(
                f"<div style='position:relative;width:{page.width}pt;height:{page.height}pt;"
                f"background-color:#fff;{bg_css}page-break-after:always;'>{''.join(blocks_html)}</div>"
            )
        return (
            "<!DOCTYPE html><html lang='zh-CN'><head><meta charset='UTF-8'>"
            "<style>@page{size:A4;margin:0;}body{margin:0;padding:0;font-family:'Microsoft YaHei',sans-serif;}</style>"
            f"</head><body>{''.join(pages_html)}</body></html>"
        )

    # Faithful DOCX block flow fallback HTML
    blocks_html = []
    for p in layout.pages:
        for b in p.blocks:
            fw = "700" if b.bold else "400"
            blocks_html.append(
                f"<p style='font-size:{b.font_size}pt;color:{escape(b.color)};font-weight:{fw};margin-bottom:8px;'>"
                f"{escape(b.text)}</p>"
            )
    return (
        "<!DOCTYPE html><html lang='zh-CN'><head><meta charset='UTF-8'>"
        "<style>@page{size:A4;margin:16mm;}body{width:794px;padding:34px;font-family:'Microsoft YaHei',sans-serif;line-height:1.6;}</style>"
        f"</head><body>{''.join(blocks_html)}</body></html>"
    )
```

```python
# backend/app/resume/exporter.py
from pathlib import Path
import shutil
import subprocess
from fastapi import HTTPException
from playwright.async_api import async_playwright
from sqlalchemy.orm import Session

from app.config import Settings
from app.core.health_service import detect_system_browser
from app.core.models import ResumeVersion
from app.resume.schemas import ResumeExportOut
from app.resume.service import _load_original, _load_structured
from app.resume.templates import render_original_layout_html, render_template_html


async def _render_html_with_playwright(html: str, out_path: Path, fmt: str) -> str:
    out_path.parent.mkdir(parents=True, exist_ok=True)
    browser_exe = detect_system_browser()
    async with async_playwright() as p:
        launch_kwargs = {"headless": True}
        if browser_exe:
            launch_kwargs["executable_path"] = browser_exe
        browser = await p.chromium.launch(**launch_kwargs)
        try:
            page = await browser.new_page(viewport={"width": 794, "height": 1123}, device_scale_factor=2)
            await page.set_content(html, wait_until="load")
            if fmt == "pdf":
                await page.pdf(path=str(out_path), format="A4", print_background=True)
            else:
                await page.screenshot(path=str(out_path), full_page=True, type="png")
        finally:
            await browser.close()
    return f"playwright ({Path(browser_exe).name if browser_exe else 'chromium'})"


async def export_resume_version(
    *, db: Session, settings: Settings, version_id: int, fmt: str
) -> ResumeExportOut:
    version = db.get(ResumeVersion, version_id)
    if version is None:
        raise HTTPException(status_code=404, detail="简历版本不存在")

    out_dir = settings.exports_dir / f"version_{version.id}"
    out_dir.mkdir(parents=True, exist_ok=True)
    out_path = out_dir / f"resume.{fmt}"

    fallback_used = False
    notice = ""
    engine_used = ""

    if version.render_mode == "original_style":
        orig = _load_original(version)
        if orig is None:
            raise HTTPException(status_code=400, detail="当前版本无原样式布局数据")

        if orig.source_type == "docx" and fmt == "pdf" and version.working_docx_path:
            soffice = shutil.which("soffice")
            if soffice and Path(version.working_docx_path).exists():
                subprocess.run(
                    [soffice, "--headless", "--convert-to", "pdf", "--outdir", str(out_dir), version.working_docx_path],
                    check=True,
                    timeout=60,
                )
                generated = out_dir / f"{Path(version.working_docx_path).stem}.pdf"
                if generated.exists():
                    shutil.move(str(generated), str(out_path))
                    engine_used = "libreoffice"
            if not engine_used:
                fallback_used = True
                notice = "本机未检测到 LibreOffice，已自动降级为保真 HTML + Playwright 渲染导出。"
                html = render_original_layout_html(orig)
                engine_used = await _render_html_with_playwright(html, out_path, fmt)
        else:
            assets_dir = settings.uploads_dir / f"resume_{version.resume_id}" / "pages"
            html = render_original_layout_html(orig, assets_dir=assets_dir)
            engine_used = await _render_html_with_playwright(html, out_path, fmt)
    else:
        structured = _load_structured(version)
        html = render_template_html(structured, template_id=version.template_id)
        engine_used = await _render_html_with_playwright(html, out_path, fmt)

    if fmt == "pdf":
        version.exported_pdf_path = str(out_path)
    else:
        version.exported_image_path = str(out_path)
    db.commit()

    return ResumeExportOut(
        format=fmt,
        download_url=f"/api/resume/versions/{version.id}/download/{fmt}",
        file_path=str(out_path),
        engine_used=engine_used,
        fallback_used=fallback_used,
        notice=notice,
    )
```

在 `backend/app/resume/router.py` 末尾追加导出与下载路由：
```python
from app.resume.exporter import export_resume_version
from app.resume.schemas import ResumeExportOut, ResumeExportRequest


@router.post("/versions/{version_id}/export", response_model=ResumeExportOut)
async def api_export_resume(
    version_id: int,
    payload: ResumeExportRequest,
    request: Request,
    db: Session = Depends(_get_db),
):
    return await export_resume_version(
        db=db, settings=request.app.state.settings, version_id=version_id, fmt=payload.format
    )


@router.get("/versions/{version_id}/download/{fmt}")
def api_download_export(version_id: int, fmt: str, db: Session = Depends(_get_db)):
    version = db.get(ResumeVersion, version_id)
    if version is None:
        raise HTTPException(status_code=404, detail="简历版本不存在")
    path_str = version.exported_pdf_path if fmt == "pdf" else version.exported_image_path
    if not path_str or not Path(path_str).exists():
        raise HTTPException(status_code=404, detail="尚未导出对应文件")
    media = "application/pdf" if fmt == "pdf" else "image/png"
    return FileResponse(path_str, media_type=media, filename=f"{version.version_name}.{fmt}")
```

- [ ] **步骤 4：运行测试验证通过并提交**

运行：
```powershell
backend\.venv\Scripts\pytest.exe backend\tests\resume\test_exporter.py -v
```
预期：1 passed（生成真实 `%PDF` 与 `\x89PNG` 文件）。

提交：
```powershell
git add backend/app/resume/templates.py backend/app/resume/exporter.py backend/app/resume/router.py backend/tests/resume/test_exporter.py
git commit -m "feat(resume): add 3 developer HTML templates and Playwright PDF/PNG exporter"
```

---

### 任务 8：前端工程脚手架、工作台导航壳、总览页与 AI 设置体检页 (`frontend`)

**文件：**
- 创建：`frontend/package.json`、`frontend/tsconfig.json`、`frontend/vite.config.ts`、`frontend/tailwind.config.js`、`frontend/postcss.config.js`、`frontend/index.html`、`frontend/src/index.css`、`frontend/src/main.tsx`
- 创建：`frontend/src/shared/types.ts`、`frontend/src/shared/api.ts`
- 创建：`frontend/src/app/Layout.tsx`、`frontend/src/app/App.tsx`
- 创建：`frontend/src/features/dashboard/DashboardPage.tsx`
- 创建：`frontend/src/features/settings/SettingsPage.tsx`
- 测试：`frontend/src/test/setup.ts`、`frontend/src/features/settings/SettingsPage.test.tsx`

- [ ] **步骤 1：初始化 `frontend/` 配置文件并安装依赖 (`pnpm`)**

写入 `frontend/package.json`：
```json
{
  "name": "offerpilot-frontend",
  "private": true,
  "version": "0.1.0",
  "type": "module",
  "scripts": {
    "dev": "vite",
    "build": "tsc -b && vite build",
    "test": "vitest run"
  },
  "dependencies": {
    "lucide-react": "^0.460.0",
    "react": "^18.3.1",
    "react-dom": "^18.3.1",
    "react-router-dom": "^6.28.0"
  },
  "devDependencies": {
    "@testing-library/jest-dom": "^6.6.3",
    "@testing-library/react": "^16.0.1",
    "@testing-library/user-event": "^14.5.2",
    "@types/react": "^18.3.12",
    "@types/react-dom": "^18.3.1",
    "@vitejs/plugin-react": "^4.3.3",
    "autoprefixer": "^10.4.20",
    "jsdom": "^25.0.1",
    "postcss": "^8.4.49",
    "tailwindcss": "^3.4.15",
    "typescript": "^5.6.3",
    "vite": "^5.4.11",
    "vitest": "^2.1.6"
  }
}
```

写入 `frontend/vite.config.ts`：
```ts
import { defineConfig } from "vitest/config";
import react from "@vitejs/plugin-react";

export default defineConfig({
  plugins: [react()],
  server: {
    host: "127.0.0.1",
    port: 5173,
    proxy: {
      "/api": "http://127.0.0.1:8000",
    },
  },
  test: {
    environment: "jsdom",
    globals: true,
    setupFiles: "./src/test/setup.ts",
  },
});
```

写入其余前端基础配置文件：

```json
// frontend/tsconfig.json
{
  "compilerOptions": {
    "target": "ES2020",
    "useDefineForClassFields": true,
    "lib": ["ES2020", "DOM", "DOM.Iterable"],
    "module": "ESNext",
    "skipLibCheck": true,
    "moduleResolution": "bundler",
    "allowImportingTsExtensions": true,
    "isolatedModules": true,
    "moduleDetection": "force",
    "noEmit": true,
    "jsx": "react-jsx",
    "strict": true,
    "types": ["vitest/globals", "@testing-library/jest-dom"]
  },
  "include": ["src"]
}
```

```js
// frontend/tailwind.config.js
export default {
  content: ["./index.html", "./src/**/*.{ts,tsx}"],
  theme: { extend: {} },
  plugins: [],
};
```

```js
// frontend/postcss.config.js
export default {
  plugins: {
    tailwindcss: {},
    autoprefixer: {},
  },
};
```

```html
<!-- frontend/index.html -->
<!DOCTYPE html>
<html lang="zh-CN">
  <head>
    <meta charset="UTF-8" />
    <meta name="viewport" content="width=device-width, initial-scale=1.0" />
    <title>OfferPilot · 个人求职工作台</title>
  </head>
  <body>
    <div id="root"></div>
    <script type="module" src="/src/main.tsx"></script>
  </body>
</html>
```

```css
/* frontend/src/index.css */
@tailwind base;
@tailwind components;
@tailwind utilities;

body {
  font-family: "Microsoft YaHei", "PingFang SC", -apple-system, BlinkMacSystemFont, "Segoe UI", sans-serif;
}
```

```ts
// frontend/src/test/setup.ts
import "@testing-library/jest-dom/vitest";
```

```tsx
// frontend/src/main.tsx
import { StrictMode } from "react";
import { createRoot } from "react-dom/client";
import { App } from "./app/App";
import "./index.css";

createRoot(document.getElementById("root")!).render(
  <StrictMode>
    <App />
  </StrictMode>
);
```

然后安装依赖：
```powershell
pnpm --dir frontend install
```

- [ ] **步骤 2：编写失败的测试 `frontend/src/features/settings/SettingsPage.test.tsx`**

```tsx
import { render, screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { MemoryRouter } from "react-router-dom";
import { describe, expect, it, vi } from "vitest";
import { SettingsPage } from "./SettingsPage";

describe("SettingsPage", () => {
  it("loads AI config, switches preset to Ollama, and runs health display", async () => {
    const fetchMock = vi.fn(async (input: RequestInfo | URL, init?: RequestInit) => {
      const url = String(input);
      if (url.endsWith("/api/core/ai-config") && (!init || init.method === "GET")) {
        return new Response(
          JSON.stringify({
            preset_name: "deepseek",
            base_url: "https://api.deepseek.com/v1",
            has_api_key: true,
            api_key_masked: "sk-••••••••9988",
            primary_model: "deepseek-chat",
            fast_model: "deepseek-chat",
            embedding_mode: "local",
            embedding_model: "BAAI/bge-small-zh-v1.5",
            embedding_base_url: "",
            has_embedding_api_key: false,
            stt_provider: "web_speech",
            tts_provider: "edge_tts",
            tts_voice: "zh-CN-YunxiNeural",
          }),
          { status: 200 }
        );
      }
      if (url.endsWith("/api/core/health")) {
        return new Response(
          JSON.stringify({
            overall: "ok",
            checks: [
              { name: "sqlite", label: "SQLite 结构化数据库", status: "ok", detail: "WAL 模式正常" },
            ],
          }),
          { status: 200 }
        );
      }
      if (url.endsWith("/api/core/ai-config") && init?.method === "PUT") {
        return new Response(init.body as string, { status: 200 });
      }
      return new Response("{}", { status: 200 });
    });
    vi.stubGlobal("fetch", fetchMock);

    render(
      <MemoryRouter>
        <SettingsPage />
      </MemoryRouter>
    );

    await waitFor(() => expect(screen.getByDisplayValue("https://api.deepseek.com/v1")).toBeInTheDocument());
    expect(screen.getByText("SQLite 结构化数据库")).toBeInTheDocument();

    await userEvent.click(screen.getByRole("button", { name: /Ollama 本地离线/ }));
    expect(screen.getByDisplayValue("http://127.0.0.1:11434/v1")).toBeInTheDocument();
  });
});
```

- [ ] **步骤 3：运行测试验证失败**

运行：
```powershell
pnpm --dir frontend test
```
预期：FAIL，找不到 `./SettingsPage`。

- [ ] **步骤 4：实现 `shared/types.ts`、`shared/api.ts`、`app/Layout.tsx`、`features/settings/SettingsPage.tsx`、`features/dashboard/DashboardPage.tsx`、`app/App.tsx`、`main.tsx`**

```ts
// frontend/src/shared/types.ts
export interface AIConfig {
  preset_name: string;
  base_url: string;
  has_api_key: boolean;
  api_key_masked: string;
  primary_model: string;
  fast_model: string;
  embedding_mode: "local" | "api";
  embedding_model: string;
  embedding_base_url: string;
  has_embedding_api_key: boolean;
  stt_provider: "web_speech" | "whisper_api";
  tts_provider: "edge_tts" | "openai_tts";
  tts_voice: string;
}

export interface HealthCheckItem {
  name: string;
  label: string;
  status: "ok" | "warn" | "error";
  detail: string;
}

export interface SystemHealth {
  overall: "ok" | "warn" | "error";
  checks: HealthCheckItem[];
}

export interface JobPosting {
  id: number;
  source: string;
  external_job_id: string | null;
  company: string;
  title: string;
  salary_range: string;
  city: string;
  hr_name: string;
  hr_active_text: string;
  jd_text: string;
  track: string;
  match_score: number | null;
  missing_keywords: string[];
  url: string;
  created_at: string;
}

export interface DashboardSummary {
  resume_version_count: number;
  job_count: number;
  application_count: number;
  stage_counts: Record<string, number>;
  recent_jobs: JobPosting[];
  recent_versions: Array<{
    id: number;
    resume_id: number;
    version_name: string;
    render_mode: string;
    template_id: string;
    has_exported_image: boolean;
    has_exported_pdf: boolean;
    updated_at: string;
  }>;
}
```

```ts
// frontend/src/shared/api.ts
export async function apiJson<T>(url: string, init?: RequestInit): Promise<T> {
  const resp = await fetch(url, {
    headers: { "Content-Type": "application/json", ...(init?.headers ?? {}) },
    ...init,
  });
  if (!resp.ok) {
    const text = await resp.text();
    throw new Error(text || `HTTP ${resp.status}`);
  }
  if (resp.status === 204) {
    return undefined as T;
  }
  return (await resp.json()) as T;
}
```

```tsx
// frontend/src/app/Layout.tsx
import { NavLink, Outlet } from "react-router-dom";
import {
  LayoutDashboard,
  FileEdit,
  BookOpen,
  Mic,
  Send,
  Kanban,
  Settings,
} from "lucide-react";

const NAV_ITEMS = [
  { to: "/", label: "工作台总览", icon: LayoutDashboard },
  { to: "/resume", label: "简历精修台", icon: FileEdit },
  { to: "/knowledge", label: "面试星级知识库", icon: BookOpen, badge: "Phase 2" },
  { to: "/interview", label: "语音模拟面试", icon: Mic, badge: "Phase 2" },
  { to: "/boss", label: "Boss直聘投递", icon: Send, badge: "Phase 3" },
  { to: "/kanban", label: "投递进度看板", icon: Kanban, badge: "Phase 3" },
];

export function Layout() {
  return (
    <div className="flex h-screen w-screen overflow-hidden bg-slate-50 text-slate-900">
      <aside className="flex w-56 shrink-0 flex-col border-r border-slate-200 bg-white px-3 py-5">
        <div className="mb-3 flex items-center gap-2.5 px-2">
          <div className="flex h-9 w-9 items-center justify-center rounded-lg bg-indigo-600 text-sm font-extrabold text-white">
            OP
          </div>
          <div>
            <div className="text-sm font-bold leading-tight">OfferPilot</div>
            <div className="text-[11px] text-slate-500">个人求职工作台</div>
          </div>
        </div>
        <div className="mx-2 mb-4 inline-flex w-fit items-center gap-1.5 rounded-full bg-emerald-50 px-2.5 py-1 text-[11px] font-semibold text-emerald-700">
          <span className="h-2 w-2 rounded-full bg-emerald-500" />
          本地服务运行中
        </div>
        <nav className="flex flex-1 flex-col gap-1">
          {NAV_ITEMS.map(({ to, label, icon: Icon, badge }) => (
            <NavLink
              key={to}
              to={to}
              end={to === "/"}
              className={({ isActive }) =>
                `flex items-center justify-between rounded-lg px-3 py-2.5 text-sm font-medium transition ${
                  isActive
                    ? "bg-indigo-50 font-semibold text-indigo-700"
                    : "text-slate-600 hover:bg-slate-100"
                }`
              }
            >
              <span className="flex items-center gap-2.5">
                <Icon className="h-4 w-4" />
                {label}
              </span>
              {badge && (
                <span className="rounded bg-slate-100 px-1.5 py-0.5 text-[10px] text-slate-500">
                  {badge}
                </span>
              )}
            </NavLink>
          ))}
        </nav>
        <div className="border-t border-slate-100 pt-3">
          <NavLink
            to="/settings"
            className={({ isActive }) =>
              `flex items-center gap-2.5 rounded-lg px-3 py-2.5 text-sm font-medium ${
                isActive ? "bg-indigo-50 font-semibold text-indigo-700" : "text-slate-600 hover:bg-slate-100"
              }`
            }
          >
            <Settings className="h-4 w-4" />
            AI 模型与向量设置
          </NavLink>
        </div>
      </aside>
      <main className="flex min-w-0 flex-1 flex-col overflow-auto">
        <Outlet />
      </main>
    </div>
  );
}
```

```tsx
// frontend/src/features/settings/SettingsPage.tsx
import { useEffect, useState } from "react";
import { apiJson } from "../../shared/api";
import type { AIConfig, SystemHealth } from "../../shared/types";

const PRESETS = [
  { id: "deepseek", label: "DeepSeek", base_url: "https://api.deepseek.com/v1", primary: "deepseek-chat", fast: "deepseek-chat" },
  { id: "qwen", label: "阿里云百炼 Qwen", base_url: "https://dashscope.aliyuncs.com/compatible-mode/v1", primary: "qwen-max", fast: "qwen-turbo" },
  { id: "zhipu", label: "智谱 GLM", base_url: "https://open.bigmodel.cn/api/paas/v4", primary: "glm-4-plus", fast: "glm-4-flash" },
  { id: "openai", label: "OpenAI / 中转站", base_url: "https://api.openai.com/v1", primary: "gpt-4o", fast: "gpt-4o-mini" },
  { id: "ollama", label: "Ollama 本地离线", base_url: "http://127.0.0.1:11434/v1", primary: "qwen2.5:14b", fast: "qwen2.5:7b" },
];

export function SettingsPage() {
  const [cfg, setCfg] = useState<AIConfig | null>(null);
  const [apiKeyInput, setApiKeyInput] = useState("");
  const [health, setHealth] = useState<SystemHealth | null>(null);
  const [testMsg, setTestMsg] = useState("");
  const [saving, setSaving] = useState(false);

  useEffect(() => {
    void apiJson<AIConfig>("/api/core/ai-config").then(setCfg);
    void apiJson<SystemHealth>("/api/core/health").then(setHealth);
  }, []);

  if (!cfg) return <div className="p-8 text-sm text-slate-500">正在加载本地配置...</div>;

  async function handleSave() {
    if (!cfg) return;
    setSaving(true);
    try {
      const updated = await apiJson<AIConfig>("/api/core/ai-config", {
        method: "PUT",
        body: JSON.stringify({ ...cfg, api_key: apiKeyInput || undefined }),
      });
      setCfg(updated);
      setApiKeyInput("");
      setTestMsg("配置已保存到本地加密库");
    } finally {
      setSaving(false);
    }
  }

  async function handleTest() {
    setTestMsg("正在测试连通性...");
    const res = await apiJson<{ ok: boolean; latency_ms: number; message: string }>("/api/core/ai-config/test", {
      method: "POST",
    });
    setTestMsg(res.ok ? `✓ 连接成功（延迟 ${res.latency_ms}ms）` : `✕ 连接失败：${res.message}`);
  }

  return (
    <div className="p-6 space-y-6">
      <div className="flex items-center justify-between">
        <h1 className="text-xl font-bold">AI 模型路由、本地向量库与系统体检</h1>
        <div className="flex gap-3">
          <a
            href="/api/core/backup"
            onClick={(e) => {
              e.preventDefault();
              void fetch("/api/core/backup", { method: "POST" })
                .then((r) => r.blob())
                .then((blob) => {
                  const url = URL.createObjectURL(blob);
                  const a = document.createElement("a");
                  a.href = url;
                  a.download = "offerpilot-data-backup.zip";
                  a.click();
                  URL.revokeObjectURL(url);
                });
            }}
            className="rounded-lg border border-slate-300 bg-white px-4 py-2 text-sm font-medium text-slate-700 hover:bg-slate-50"
          >
            一键备份 data/
          </a>
          <button
            type="button"
            onClick={handleSave}
            disabled={saving}
            className="rounded-lg bg-indigo-600 px-4 py-2 text-sm font-semibold text-white hover:bg-indigo-700"
          >
            {saving ? "保存中..." : "保存配置"}
          </button>
        </div>
      </div>

      <div className="grid grid-cols-1 gap-5 lg:grid-cols-2">
        <section className="rounded-xl border border-slate-200 bg-white p-5 space-y-4">
          <div className="flex items-center justify-between">
            <h2 className="text-base font-bold">1. 大语言模型（OpenAI 兼容双模型分流）</h2>
            <button
              type="button"
              onClick={handleTest}
              className="rounded-lg border border-indigo-200 bg-indigo-50 px-3 py-1 text-xs font-semibold text-indigo-700"
            >
              测试连通性
            </button>
          </div>
          <div className="flex flex-wrap gap-2">
            {PRESETS.map((p) => (
              <button
                key={p.id}
                type="button"
                onClick={() =>
                  setCfg({ ...cfg, preset_name: p.id, base_url: p.base_url, primary_model: p.primary, fast_model: p.fast })
                }
                className={`rounded-lg border px-3 py-1.5 text-xs font-semibold ${
                  cfg.preset_name === p.id
                    ? "border-indigo-500 bg-indigo-50 text-indigo-700"
                    : "border-slate-200 bg-slate-50 text-slate-600"
                }`}
              >
                {p.label}
              </button>
            ))}
          </div>
          <div className="space-y-3">
            <label className="block text-xs font-semibold text-slate-600">
              Base URL
              <input
                className="mt-1 w-full rounded-lg border border-slate-300 px-3 py-2 text-sm"
                value={cfg.base_url}
                onChange={(e) => setCfg({ ...cfg, base_url: e.target.value })}
              />
            </label>
            <label className="block text-xs font-semibold text-slate-600">
              API Key（当前：{cfg.has_api_key ? cfg.api_key_masked : "未配置"}）
              <input
                type="password"
                placeholder="输入新的 API Key（留空则保留现有密钥）"
                className="mt-1 w-full rounded-lg border border-slate-300 px-3 py-2 text-sm"
                value={apiKeyInput}
                onChange={(e) => setApiKeyInput(e.target.value)}
              />
            </label>
            <div className="grid grid-cols-2 gap-3">
              <label className="block text-xs font-semibold text-slate-600">
                主力强模型（精修 / 面试深挖）
                <input
                  className="mt-1 w-full rounded-lg border border-slate-300 px-3 py-2 text-sm"
                  value={cfg.primary_model}
                  onChange={(e) => setCfg({ ...cfg, primary_model: e.target.value })}
                />
              </label>
              <label className="block text-xs font-semibold text-slate-600">
                轻量快模型（JD 打分 / 招呼语）
                <input
                  className="mt-1 w-full rounded-lg border border-slate-300 px-3 py-2 text-sm"
                  value={cfg.fast_model}
                  onChange={(e) => setCfg({ ...cfg, fast_model: e.target.value })}
                />
              </label>
            </div>
            {testMsg && <div className="text-xs font-semibold text-indigo-700">{testMsg}</div>}
          </div>
        </section>

        <section className="rounded-xl border border-slate-200 bg-white p-5 space-y-4">
          <h2 className="text-base font-bold">2. 本地依赖与数据目录健康检查</h2>
          <div className="space-y-2.5">
            {(health?.checks ?? []).map((item) => (
              <div key={item.name} className="flex items-center justify-between rounded-lg border border-slate-200 bg-slate-50 px-3.5 py-2.5">
                <div>
                  <div className="text-sm font-semibold">{item.label}</div>
                  <div className="text-xs text-slate-500">{item.detail}</div>
                </div>
                <span
                  className={`rounded-full px-2.5 py-0.5 text-xs font-bold ${
                    item.status === "ok"
                      ? "bg-emerald-100 text-emerald-700"
                      : item.status === "warn"
                        ? "bg-amber-100 text-amber-700"
                        : "bg-red-100 text-red-700"
                  }`}
                >
                  {item.status === "ok" ? "正常" : item.status === "warn" ? "提示" : "异常"}
                </span>
              </div>
            ))}
          </div>
        </section>
      </div>
    </div>
  );
}
```

```tsx
// frontend/src/features/dashboard/DashboardPage.tsx
import { useEffect, useState } from "react";
import { Link } from "react-router-dom";
import { apiJson } from "../../shared/api";
import type { DashboardSummary } from "../../shared/types";

export function DashboardPage() {
  const [summary, setSummary] = useState<DashboardSummary | null>(null);
  const [showModal, setShowModal] = useState(false);
  const [company, setCompany] = useState("");
  const [title, setTitle] = useState("");
  const [salary, setSalary] = useState("");
  const [jdText, setJdText] = useState("");

  const reload = () => {
    void apiJson<DashboardSummary>("/api/core/dashboard/summary").then(setSummary);
  };

  useEffect(() => {
    reload();
  }, []);

  async function handleCreateJob(e: React.FormEvent) {
    e.preventDefault();
    await apiJson("/api/core/jobs", {
      method: "POST",
      body: JSON.stringify({
        source: "manual",
        company,
        title,
        salary_range: salary,
        jd_text: jdText,
        track: "java_backend",
      }),
    });
    setShowModal(false);
    setCompany("");
    setTitle("");
    setSalary("");
    setJdText("");
    reload();
  }

  return (
    <div className="p-6 space-y-6">
      <div className="flex items-center justify-between">
        <h1 className="text-xl font-bold">求职工作台总览</h1>
        <div className="flex gap-3">
          <button
            type="button"
            onClick={() => setShowModal(true)}
            className="rounded-lg border border-indigo-200 bg-indigo-50 px-4 py-2 text-sm font-semibold text-indigo-700"
          >
            + 粘贴导入目标 JD
          </button>
          <Link
            to="/resume"
            className="rounded-lg bg-indigo-600 px-4 py-2 text-sm font-semibold text-white hover:bg-indigo-700"
          >
            进入智能简历精修台 →
          </Link>
        </div>
      </div>

      <div className="grid grid-cols-2 gap-4 lg:grid-cols-4">
        <div className="rounded-xl border border-slate-200 bg-white p-4">
          <div className="text-xs font-semibold text-slate-500">简历版本</div>
          <div className="mt-1 text-2xl font-extrabold">{summary?.resume_version_count ?? 0} 份</div>
        </div>
        <div className="rounded-xl border border-slate-200 bg-white p-4">
          <div className="text-xs font-semibold text-slate-500">统一 JD 池</div>
          <div className="mt-1 text-2xl font-extrabold">{summary?.job_count ?? 0} 个</div>
        </div>
        <div className="rounded-xl border border-slate-200 bg-white p-4">
          <div className="text-xs font-semibold text-slate-500">投递记录</div>
          <div className="mt-1 text-2xl font-extrabold">{summary?.application_count ?? 0} 条</div>
        </div>
        <div className="rounded-xl border border-slate-200 bg-white p-4">
          <div className="text-xs font-semibold text-slate-500">已约面试</div>
          <div className="mt-1 text-2xl font-extrabold">{summary?.stage_counts?.interviewing ?? 0} 场</div>
        </div>
      </div>

      <div className="grid grid-cols-1 gap-5 lg:grid-cols-3">
        <section className="rounded-xl border border-slate-200 bg-white p-5 lg:col-span-2">
          <h2 className="mb-3 text-base font-bold">目标 JD 跨模块联动中心</h2>
          {(summary?.recent_jobs ?? []).length === 0 ? (
            <div className="rounded-lg border border-dashed border-slate-200 p-6 text-center text-sm text-slate-500">
              还没有录入目标 JD，点击右上角「+ 粘贴导入目标 JD」即可绑定到简历精修台做关键词诊断。
            </div>
          ) : (
            <div className="divide-y divide-slate-100">
              {summary?.recent_jobs.map((job) => (
                <div key={job.id} className="flex items-center justify-between py-3">
                  <div>
                    <div className="text-sm font-bold">
                      {job.title} · {job.company}
                    </div>
                    <div className="text-xs text-slate-500">{job.salary_range || "薪资面议"}</div>
                  </div>
                  <Link
                    to={`/resume?jobId=${job.id}`}
                    className="rounded-lg border border-indigo-200 bg-indigo-50 px-3 py-1.5 text-xs font-semibold text-indigo-700"
                  >
                    定向改简历
                  </Link>
                </div>
              ))}
            </div>
          )}
        </section>

        <section className="rounded-xl border border-slate-200 bg-white p-5">
          <h2 className="mb-3 text-base font-bold">我的多版本简历</h2>
          {(summary?.recent_versions ?? []).length === 0 ? (
            <div className="rounded-lg border border-dashed border-slate-200 p-6 text-center text-sm text-slate-500">
              前往「简历精修台」上传你的 PDF / Word 简历开始精修。
            </div>
          ) : (
            <div className="space-y-2.5">
              {summary?.recent_versions.map((v) => (
                <Link
                  key={v.id}
                  to={`/resume?versionId=${v.id}`}
                  className="block rounded-lg border border-slate-200 p-3 hover:border-indigo-400"
                >
                  <div className="text-sm font-bold">{v.version_name}</div>
                  <div className="mt-1 flex gap-2 text-[11px] text-slate-500">
                    <span>{v.render_mode === "template" ? `模板：${v.template_id}` : "原样式模式"}</span>
                    {v.has_exported_image && <span className="text-emerald-600 font-semibold">· 已导出高清长图</span>}
                  </div>
                </Link>
              ))}
            </div>
          )}
        </section>
      </div>

      {showModal && (
        <div className="fixed inset-0 z-50 flex items-center justify-center bg-slate-900/40 p-4">
          <form onSubmit={handleCreateJob} className="w-full max-w-lg rounded-xl bg-white p-6 space-y-4 shadow-xl">
            <h3 className="text-base font-bold">粘贴导入目标岗位 JD</h3>
            <div className="grid grid-cols-2 gap-3">
              <input
                required
                placeholder="公司名称（如 字节跳动）"
                className="rounded-lg border border-slate-300 px-3 py-2 text-sm"
                value={company}
                onChange={(e) => setCompany(e.target.value)}
              />
              <input
                required
                placeholder="岗位名称（如 Java 后端）"
                className="rounded-lg border border-slate-300 px-3 py-2 text-sm"
                value={title}
                onChange={(e) => setTitle(e.target.value)}
              />
            </div>
            <input
              placeholder="薪资范围（可选，如 28-45K）"
              className="w-full rounded-lg border border-slate-300 px-3 py-2 text-sm"
              value={salary}
              onChange={(e) => setSalary(e.target.value)}
            />
            <textarea
              required
              rows={5}
              placeholder="粘贴完整职位描述 JD 正文..."
              className="w-full rounded-lg border border-slate-300 px-3 py-2 text-sm"
              value={jdText}
              onChange={(e) => setJdText(e.target.value)}
            />
            <div className="flex justify-end gap-2">
              <button type="button" onClick={() => setShowModal(false)} className="rounded-lg border px-4 py-2 text-sm">
                取消
              </button>
              <button type="submit" className="rounded-lg bg-indigo-600 px-4 py-2 text-sm font-semibold text-white">
                保存到 JD 池
              </button>
            </div>
          </form>
        </div>
      )}
    </div>
  );
}
```

```tsx
// frontend/src/app/App.tsx
import { BrowserRouter, Route, Routes } from "react-router-dom";
import { Layout } from "./Layout";
import { DashboardPage } from "../features/dashboard/DashboardPage";
import { SettingsPage } from "../features/settings/SettingsPage";

function UpcomingPhase({ title, phase }: { title: string; phase: string }) {
  return (
    <div className="flex h-full items-center justify-center p-8">
      <div className="max-w-md rounded-xl border border-slate-200 bg-white p-6 text-center space-y-2">
        <span className="rounded-full bg-indigo-50 px-3 py-1 text-xs font-bold text-indigo-700">{phase}</span>
        <h2 className="text-lg font-bold">{title}</h2>
        <p className="text-sm text-slate-500">该模块将在下一实施周期按蓝图规格独立交付。</p>
      </div>
    </div>
  );
}

export function App() {
  return (
    <BrowserRouter>
      <Routes>
        <Route element={<Layout />}>
          <Route index element={<DashboardPage />} />
          <Route path="resume" element={<UpcomingPhase title="智能简历精修台" phase="任务 9-10 接入" />} />
          <Route path="knowledge" element={<UpcomingPhase title="面试星级知识库 & RAG 问答" phase="Phase 2" />} />
          <Route path="interview" element={<UpcomingPhase title="语音模拟面试与复盘" phase="Phase 2" />} />
          <Route path="boss" element={<UpcomingPhase title="Boss直聘官网侧边栏助手" phase="Phase 3" />} />
          <Route path="kanban" element={<UpcomingPhase title="求职投递进度看板" phase="Phase 3" />} />
          <Route path="settings" element={<SettingsPage />} />
        </Route>
      </Routes>
    </BrowserRouter>
  );
}
```

- [ ] **步骤 5：运行前端测试与构建验证通过并提交**

运行：
```powershell
pnpm --dir frontend test
pnpm --dir frontend build
```
预期：Vitest 测试 PASS，Vite 生产构建 0 错误。

提交：
```powershell
git add frontend
git commit -m "feat(frontend): scaffold OfferPilot workbench shell, dashboard, and AI settings UI"
```

---

### 任务 9：前端模块 1 — 智能简历双模式预览画布（3 套预设模板 + 原样式溢出检测与框选）

**文件：**
- 创建：`frontend/src/features/resume/types.ts`
- 创建：`frontend/src/features/resume/api.ts`
- 创建：`frontend/src/features/resume/ResumeTemplates.tsx`
- 创建：`frontend/src/features/resume/OriginalStyleCanvas.tsx`
- 测试：`frontend/src/features/resume/ResumeCanvas.test.tsx`

- [ ] **步骤 1：编写失败的测试 `frontend/src/features/resume/ResumeCanvas.test.tsx`**

```tsx
import { render, screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { describe, expect, it, vi } from "vitest";
import { ResumeTemplates } from "./ResumeTemplates";
import { OriginalStyleCanvas } from "./OriginalStyleCanvas";
import type { OriginalLayoutDocument, ResumeStructuredData } from "./types";

const SAMPLE_DATA: ResumeStructuredData = {
  profile: { name: "林宇", title: "Java 后端工程师", phone: "13800000000", email: "a@b.com", location: "北京", github: "", summary: "" },
  education: [],
  skills: [{ block_id: "s1", text: "Java / Redis / Kafka" }],
  experiences: [],
  projects: [
    {
      block_id: "p1",
      organization: "高并发秒杀系统",
      role: "后端开发",
      period: "2024",
      tech_stack: "Redis",
      bullets: [{ block_id: "p1_b1", text: "负责高并发秒杀系统后端开发，提升了系统性能。" }],
    },
  ],
  awards: [],
};

describe("ResumeTemplates & OriginalStyleCanvas", () => {
  it("selects clicked bullet block and emits blockId + text", async () => {
    const onSelect = vi.fn();
    render(
      <ResumeTemplates
        data={SAMPLE_DATA}
        templateId="minimal_dev"
        selectedBlockId={null}
        onSelectBlock={onSelect}
      />
    );
    await userEvent.click(screen.getByText("负责高并发秒杀系统后端开发，提升了系统性能。"));
    expect(onSelect).toHaveBeenCalledWith("p1_b1", "负责高并发秒杀系统后端开发，提升了系统性能。");
  });

  it("renders original PDF blocks and exposes font-size step-down & template switch", async () => {
    const onSelect = vi.fn();
    const onAdjustFont = vi.fn();
    const onSwitchTemplate = vi.fn();
    const layout: OriginalLayoutDocument = {
      source_type: "pdf",
      pages: [
        {
          page_index: 0,
          width: 595,
          height: 842,
          background_image: "page_0.png",
          blocks: [
            {
              block_id: "pdf_p0_b0",
              text: "原始 PDF 段落内容",
              x: 40,
              y: 60,
              width: 300,
              height: 20,
              font_size: 12,
              color: "#0f172a",
              bold: false,
              docx_locator: "",
            },
          ],
        },
      ],
    };

    render(
      <OriginalStyleCanvas
        versionId={1}
        layout={layout}
        selectedBlockId="pdf_p0_b0"
        onSelectBlock={onSelect}
        onAdjustFontSize={onAdjustFont}
        onSwitchToTemplate={onSwitchTemplate}
      />
    );

    await userEvent.click(screen.getByText("原始 PDF 段落内容"));
    expect(onSelect).toHaveBeenCalledWith("pdf_p0_b0", "原始 PDF 段落内容");
    await userEvent.click(screen.getByRole("button", { name: /微调字号 -0\.5pt/ }));
    expect(onAdjustFont).toHaveBeenCalledWith("pdf_p0_b0", 11.5);
  });
});
```

- [ ] **步骤 2：运行测试验证失败**

运行：
```powershell
pnpm --dir frontend test -- ResumeCanvas
```
预期：FAIL，模块未找到。

- [ ] **步骤 3：实现 `resume/types.ts`、`resume/api.ts`、`resume/ResumeTemplates.tsx`、`resume/OriginalStyleCanvas.tsx`**

```ts
// frontend/src/features/resume/types.ts
export interface ResumeBullet {
  block_id: string;
  text: string;
}

export interface ResumeProfile {
  name: string;
  title: string;
  phone: string;
  email: string;
  location: string;
  github: string;
  summary: string;
}

export interface EducationItem {
  block_id: string;
  school: string;
  degree: string;
  major: string;
  period: string;
  highlights: string;
}

export interface ExperienceItem {
  block_id: string;
  organization: string;
  role: string;
  period: string;
  tech_stack: string;
  bullets: ResumeBullet[];
}

export interface ResumeStructuredData {
  profile: ResumeProfile;
  education: EducationItem[];
  skills: ResumeBullet[];
  experiences: ExperienceItem[];
  projects: ExperienceItem[];
  awards: ResumeBullet[];
}

export interface OriginalBlock {
  block_id: string;
  text: string;
  x: number;
  y: number;
  width: number;
  height: number;
  font_size: number;
  color: string;
  bold: boolean;
  docx_locator: string;
}

export interface OriginalPage {
  page_index: number;
  width: number;
  height: number;
  background_image: string;
  blocks: OriginalBlock[];
}

export interface OriginalLayoutDocument {
  source_type: "pdf" | "docx";
  pages: OriginalPage[];
}

export interface DiffProposal {
  block_id: string;
  original_text: string;
  proposed_text: string;
  reason: string;
}

export interface ResumeVersion {
  id: number;
  resume_id: number;
  title: string;
  track: string;
  source_file_type: string;
  version_name: string;
  render_mode: "template" | "original_style";
  template_id: "minimal_dev" | "compact_single" | "dual_column_tech";
  bound_job_id: number | null;
  structured_data: ResumeStructuredData;
  original_layout: OriginalLayoutDocument | null;
  missing_keywords: string[];
  exported_pdf_url: string | null;
  exported_image_url: string | null;
  updated_at: string;
}

export interface ResumeSnapshot {
  id: number;
  version_id: number;
  change_summary: string;
  created_at: string;
}

export interface ResumeExportResult {
  format: "pdf" | "png";
  download_url: string;
  file_path: string;
  engine_used: string;
  fallback_used: boolean;
  notice: string;
}
```

```ts
// frontend/src/features/resume/api.ts
import { apiJson } from "../../shared/api";
import type { DiffProposal, ResumeExportResult, ResumeSnapshot, ResumeVersion } from "./types";

export const listResumeVersions = () => apiJson<ResumeVersion[]>("/api/resume/versions");

export const getResumeVersion = (id: number) => apiJson<ResumeVersion>(`/api/resume/versions/${id}`);

export async function uploadResumeFile(file: File, track = "java_backend"): Promise<ResumeVersion> {
  const form = new FormData();
  form.append("file", file);
  form.append("track", track);
  const resp = await fetch("/api/resume/upload", { method: "POST", body: form });
  if (!resp.ok) throw new Error(await resp.text());
  return (await resp.json()) as ResumeVersion;
}

export const forkResumeVersion = (id: number, version_name: string, template_id?: string) =>
  apiJson<ResumeVersion>(`/api/resume/versions/${id}/fork`, {
    method: "POST",
    body: JSON.stringify({ version_name, template_id }),
  });

export const updateResumeMeta = (
  id: number,
  body: Partial<{
    version_name: string;
    render_mode: "template" | "original_style";
    template_id: "minimal_dev" | "compact_single" | "dual_column_tech";
    bound_job_id: number;
    clear_bound_job: boolean;
  }>
) =>
  apiJson<ResumeVersion>(`/api/resume/versions/${id}`, {
    method: "PATCH",
    body: JSON.stringify(body),
  });

export const updateResumeBlock = (
  id: number,
  body: {
    block_id: string;
    new_text: string;
    mode: "template" | "original_style";
    font_size?: number;
    create_snapshot?: boolean;
    change_summary?: string;
  }
) =>
  apiJson<ResumeVersion>(`/api/resume/versions/${id}/block`, {
    method: "PATCH",
    body: JSON.stringify(body),
  });

export const listSnapshots = (id: number) => apiJson<ResumeSnapshot[]>(`/api/resume/versions/${id}/snapshots`);

export const restoreSnapshot = (versionId: number, snapshotId: number) =>
  apiJson<ResumeVersion>(`/api/resume/versions/${versionId}/snapshots/${snapshotId}/restore`, {
    method: "POST",
  });

export const exportResume = (versionId: number, format: "pdf" | "png") =>
  apiJson<ResumeExportResult>(`/api/resume/versions/${versionId}/export`, {
    method: "POST",
    body: JSON.stringify({ format }),
  });

export async function streamResumeAgentChat(
  versionId: number,
  payload: {
    selected_block_id: string;
    selected_text: string;
    instruction: string;
    quick_action?: "star_quantify" | "match_jd" | "concise_one_page" | "interviewer_critique";
    job_posting_id?: number | null;
  },
  callbacks: {
    onDelta: (chunk: string) => void;
    onProposal: (proposal: DiffProposal) => void;
    onDone: (cleanReply: string) => void;
    onError: (message: string, partialContent?: string) => void;
  }
): Promise<void> {
  const resp = await fetch(`/api/resume/versions/${versionId}/agent/chat`, {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify(payload),
  });
  if (!resp.ok || !resp.body) {
    callbacks.onError(`请求失败: HTTP ${resp.status}`);
    return;
  }
  const reader = resp.body.getReader();
  const decoder = new TextDecoder("utf-8");
  let buffer = "";

  while (true) {
    const { done, value } = await reader.read();
    if (done) break;
    buffer += decoder.decode(value, { stream: true });
    const lines = buffer.split("\n");
    buffer = lines.pop() ?? "";
    for (const line of lines) {
      if (!line.startsWith("data:")) continue;
      const evt = JSON.parse(line.slice(5).trim());
      if (evt.type === "delta") callbacks.onDelta(evt.content);
      else if (evt.type === "diff_proposal") callbacks.onProposal(evt.proposal);
      else if (evt.type === "done") callbacks.onDone(evt.clean_reply);
      else if (evt.type === "error") callbacks.onError(evt.message, evt.partial_content);
    }
  }
}
```

```tsx
// frontend/src/features/resume/ResumeTemplates.tsx
import { useEffect, useRef, useState } from "react";
import type { ExperienceItem, ResumeStructuredData } from "./types";

interface Props {
  data: ResumeStructuredData;
  templateId: "minimal_dev" | "compact_single" | "dual_column_tech";
  selectedBlockId: string | null;
  onSelectBlock: (blockId: string, text: string) => void;
}

export function ResumeTemplates({ data, templateId, selectedBlockId, onSelectBlock }: Props) {
  const sheetRef = useRef<HTMLDivElement | null>(null);
  const [pageCount, setPageCount] = useState(1);

  useEffect(() => {
    if (!sheetRef.current) return;
    const h = sheetRef.current.scrollHeight;
    setPageCount(Math.max(1, Math.ceil(h / 1123)));
  }, [data, templateId]);

  const accent =
    templateId === "dual_column_tech"
      ? "text-blue-700 border-blue-700"
      : templateId === "compact_single"
        ? "text-teal-700 border-teal-700"
        : "text-slate-900 border-slate-900";

  const pad = templateId === "compact_single" ? "p-6 text-[12.5px]" : "p-8 text-[13.5px]";

  const blockCls = (bid: string) =>
    `cursor-pointer rounded px-1.5 py-0.5 transition ${
      selectedBlockId === bid
        ? "bg-amber-50 ring-2 ring-rose-400 shadow-sm"
        : "hover:bg-rose-50/60"
    }`;

  function handleBlockSelect(blockId: string, fullText: string) {
    onSelectBlock(blockId, fullText);
  }

  const renderExperiences = (sectionTitle: string, items: ExperienceItem[]) =>
    items.length > 0 && (
      <section className="mb-4">
        <h2 className={`mb-2 border-b pb-1 text-sm font-bold ${accent}`}>{sectionTitle}</h2>
        <div className="space-y-3">
          {items.map((item) => (
            <div key={item.block_id}>
              <div className="flex items-baseline gap-2">
                <strong
                  className={blockCls(item.block_id)}
                  onClick={() => handleBlockSelect(item.block_id, item.organization)}
                >
                  {item.organization}
                </strong>
                <span className="text-slate-600 font-medium">{item.role}</span>
                <span className="ml-auto text-xs text-slate-500">{item.period}</span>
              </div>
              {item.tech_stack && <div className="text-xs text-slate-500 mt-0.5">技术栈：{item.tech_stack}</div>}
              <ul className="mt-1 list-disc space-y-1 pl-5">
                {item.bullets.map((b) => (
                  <li
                    key={b.block_id}
                    className={blockCls(b.block_id)}
                    onClick={() => handleBlockSelect(b.block_id, b.text)}
                  >
                    {b.text}
                  </li>
                ))}
              </ul>
            </div>
          ))}
        </div>
      </section>
    );

  const skillsSection = data.skills.length > 0 && (
    <section className="mb-4">
      <h2 className={`mb-2 border-b pb-1 text-sm font-bold ${accent}`}>专业技能</h2>
      <ul className="list-disc space-y-1 pl-5">
        {data.skills.map((s) => (
          <li
            key={s.block_id}
            className={blockCls(s.block_id)}
            onClick={() => handleBlockSelect(s.block_id, s.text)}
          >
            {s.text}
          </li>
        ))}
      </ul>
    </section>
  );

  const eduSection = data.education.length > 0 && (
    <section className="mb-4">
      <h2 className={`mb-2 border-b pb-1 text-sm font-bold ${accent}`}>教育背景</h2>
      {data.education.map((e) => (
        <div key={e.block_id} className="mb-1.5">
          <div className="flex items-baseline gap-2">
            <strong>{e.school}</strong>
            <span>{e.major} ({e.degree})</span>
            <span className="ml-auto text-xs text-slate-500">{e.period}</span>
          </div>
          {e.highlights && (
            <div className={blockCls(e.block_id)} onClick={() => handleBlockSelect(e.block_id, e.highlights)}>
              {e.highlights}
            </div>
          )}
        </div>
      ))}
    </section>
  );

  return (
    <div className="flex flex-col items-center gap-3">
      <div
        ref={sheetRef}
        className={`w-[794px] max-w-full min-h-[1000px] rounded bg-white shadow-md ${pad} leading-relaxed text-slate-900`}
      >
        <header className={`mb-4 border-b-2 pb-3 ${accent}`}>
          <h1
            className={`text-2xl font-extrabold ${blockCls("profile.name")}`}
            onClick={() => handleBlockSelect("profile.name", data.profile.name)}
          >
            {data.profile.name || "未命名候选人"}
          </h1>
          <div
            className={`mt-1 text-sm font-semibold ${blockCls("profile.title")}`}
            onClick={() => handleBlockSelect("profile.title", data.profile.title)}
          >
            {data.profile.title}
          </div>
          <div className="mt-1 text-xs text-slate-500">
            {[data.profile.phone, data.profile.email, data.profile.location, data.profile.github]
              .filter(Boolean)
              .join(" · ")}
          </div>
        </header>

        {templateId === "dual_column_tech" ? (
          <div className="grid grid-cols-3 gap-5">
            <div className="col-span-1">
              {skillsSection}
              {eduSection}
            </div>
            <div className="col-span-2">
              {renderExperiences("实习 / 工作经历", data.experiences)}
              {renderExperiences("核心项目经历", data.projects)}
            </div>
          </div>
        ) : (
          <>
            {eduSection}
            {skillsSection}
            {renderExperiences("实习 / 工作经历", data.experiences)}
            {renderExperiences("核心项目经历", data.projects)}
          </>
        )}
      </div>

      <div
        className={`rounded-full px-3.5 py-1 text-xs font-semibold ${
          pageCount > 1 ? "bg-amber-100 text-amber-800" : "bg-slate-200/80 text-slate-700"
        }`}
      >
        {pageCount === 1 ? "1 / 1 页 · 排版无溢出" : `当前约 ${pageCount} 页 · 可使用「精简防超页」压回单页`}
      </div>
    </div>
  );
}
```

```tsx
// frontend/src/features/resume/OriginalStyleCanvas.tsx
import { useEffect, useRef, useState } from "react";
import type { OriginalLayoutDocument } from "./types";

interface Props {
  versionId: number;
  layout: OriginalLayoutDocument;
  selectedBlockId: string | null;
  onSelectBlock: (blockId: string, text: string) => void;
  onAdjustFontSize: (blockId: string, nextSize: number) => void;
  onSwitchToTemplate: () => void;
}

export function OriginalStyleCanvas({
  versionId,
  layout,
  selectedBlockId,
  onSelectBlock,
  onAdjustFontSize,
  onSwitchToTemplate,
}: Props) {
  const [overflowBlocks, setOverflowBlocks] = useState<Record<string, boolean>>({});
  const blockRefs = useRef<Record<string, HTMLDivElement | null>>({});

  useEffect(() => {
    const next: Record<string, boolean> = {};
    for (const [bid, el] of Object.entries(blockRefs.current)) {
      if (el && el.scrollHeight > el.clientHeight + 2) {
        next[bid] = true;
      }
    }
    setOverflowBlocks(next);
  }, [layout]);

  const selectedBlock = layout.pages
    .flatMap((p) => p.blocks)
    .find((b) => b.block_id === selectedBlockId);

  return (
    <div className="flex flex-col items-center gap-3">
      {selectedBlock && (
        <div className="flex w-full max-w-[794px] items-center justify-between rounded-lg border border-amber-200 bg-amber-50 px-3 py-2 text-xs text-amber-900">
          <span>
            {overflowBlocks[selectedBlock.block_id]
              ? "⚠ 当前原样式文本框内容已溢出边界"
              : `原样式保真编辑 · 当前字号 ${selectedBlock.font_size}pt`}
          </span>
          <div className="flex gap-2">
            <button
              type="button"
              onClick={() =>
                onAdjustFontSize(selectedBlock.block_id, Math.max(7.5, Number((selectedBlock.font_size - 0.5).toFixed(1))))
              }
              className="rounded border border-amber-300 bg-white px-2 py-1 font-semibold hover:bg-amber-100"
            >
              微调字号 -0.5pt
            </button>
            <button
              type="button"
              onClick={onSwitchToTemplate}
              className="rounded bg-indigo-600 px-2.5 py-1 font-semibold text-white hover:bg-indigo-700"
            >
              一键切预设模板重排
            </button>
          </div>
        </div>
      )}

      {layout.source_type === "pdf" ? (
        layout.pages.map((page) => (
          <div
            key={page.page_index}
            className="relative overflow-hidden rounded bg-white shadow-md"
            style={{
              width: `${page.width}pt`,
              height: `${page.height}pt`,
              backgroundImage: `url(/api/resume/versions/${versionId}/page-bg/${page.page_index})`,
              backgroundSize: "100% 100%",
            }}
          >
            {page.blocks.map((b) => {
              const isSelected = selectedBlockId === b.block_id;
              const isOverflow = overflowBlocks[b.block_id];
              return (
                <div
                  key={b.block_id}
                  ref={(el) => {
                    blockRefs.current[b.block_id] = el;
                  }}
                  onClick={() => onSelectBlock(b.block_id, b.text)}
                  style={{
                    position: "absolute",
                    left: `${b.x}pt`,
                    top: `${b.y}pt`,
                    width: `${b.width}pt`,
                    height: `${b.height + 4}pt`,
                    fontSize: `${b.font_size}pt`,
                    color: b.color,
                    fontWeight: b.bold ? 700 : 400,
                    lineHeight: 1.25,
                    whiteSpace: "pre-wrap",
                  }}
                  className={`cursor-pointer rounded transition ${
                    isOverflow
                      ? "bg-amber-100/90 ring-2 ring-amber-500"
                      : isSelected
                        ? "bg-rose-50/85 ring-2 ring-rose-500"
                        : "hover:bg-rose-50/40"
                  }`}
                >
                  {b.text}
                </div>
              );
            })}
          </div>
        ))
      ) : (
        <div className="w-[794px] max-w-full rounded bg-white p-8 shadow-md space-y-2">
          {layout.pages.flatMap((p) => p.blocks).map((b) => (
            <div
              key={b.block_id}
              onClick={() => onSelectBlock(b.block_id, b.text)}
              style={{ fontSize: `${b.font_size}pt`, color: b.color, fontWeight: b.bold ? 700 : 400 }}
              className={`cursor-pointer rounded px-2 py-1 ${
                selectedBlockId === b.block_id ? "bg-amber-50 ring-2 ring-rose-400" : "hover:bg-slate-50"
              }`}
            >
              {b.text}
            </div>
          ))}
        </div>
      )}
    </div>
  );
}
```

- [ ] **步骤 4：运行前端测试验证通过并提交**

运行：
```powershell
pnpm --dir frontend test -- ResumeCanvas
```
预期：2 passed。

提交：
```powershell
git add frontend/src/features/resume
git commit -m "feat(frontend): add dual-mode resume canvas with 3 templates and PDF/DOCX original style editing"
```

---

### 任务 10：前端模块 1 — 右上黄框 Diff 精修区、右下蓝流式 Agent 对话与三栏精修台集成

**文件：**
- 创建：`frontend/src/features/resume/SelectedBlockDiffPanel.tsx`
- 创建：`frontend/src/features/resume/AgentChatPanel.tsx`
- 创建：`frontend/src/features/resume/ResumeStudioPage.tsx`
- 修改：`frontend/src/app/App.tsx`（将 `/resume` 路由接入 `ResumeStudioPage`）
- 测试：`frontend/src/features/resume/ResumeStudioPage.test.tsx`

- [ ] **步骤 1：编写失败的测试 `frontend/src/features/resume/ResumeStudioPage.test.tsx`**

```tsx
import { render, screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { MemoryRouter } from "react-router-dom";
import { describe, expect, it, vi } from "vitest";
import { ResumeStudioPage } from "./ResumeStudioPage";

const MOCK_VERSION = {
  id: 1,
  resume_id: 1,
  title: "林宇简历",
  track: "java_backend",
  source_file_type: "pdf",
  version_name: "Java后端开发_v1",
  render_mode: "template",
  template_id: "minimal_dev",
  bound_job_id: null,
  structured_data: {
    profile: { name: "林宇", title: "Java 后端工程师", phone: "", email: "", location: "", github: "", summary: "" },
    education: [],
    skills: [{ block_id: "s1", text: "Java / Redis" }],
    experiences: [],
    projects: [
      {
        block_id: "p1",
        organization: "秒杀系统",
        role: "后端",
        period: "2024",
        tech_stack: "Redis",
        bullets: [{ block_id: "p1_b1", text: "负责秒杀后端开发，提升了性能。" }],
      },
    ],
    awards: [],
  },
  original_layout: null,
  missing_keywords: ["Kafka", "RAG"],
  exported_pdf_url: null,
  exported_image_url: null,
  updated_at: "2026-11-21T00:00:00Z",
};

describe("ResumeStudioPage 3-pane workflow", () => {
  it("selects a block, streams agent STAR diff proposal, and accepts into live preview", async () => {
    const encoder = new TextEncoder();
    const ssePayload = [
      `data: ${JSON.stringify({ type: "delta", content: "已按 STAR 法则补充量化指标。" })}\n\n`,
      `data: ${JSON.stringify({
        type: "diff_proposal",
        proposal: {
          block_id: "p1_b1",
          original_text: "负责秒杀后端开发，提升了性能。",
          proposed_text: "主导秒杀链路重构，基于 Redis Lua 峰值 QPS 提升至 8500。",
          reason: "量化并发指标",
        },
      })}\n\n`,
      `data: ${JSON.stringify({ type: "done", clean_reply: "已按 STAR 法则补充量化指标。" })}\n\n`,
    ].join("");

    const fetchMock = vi.fn(async (input: RequestInfo | URL, init?: RequestInit) => {
      const url = String(input);
      if (url.endsWith("/api/resume/versions")) {
        return new Response(JSON.stringify([MOCK_VERSION]), { status: 200 });
      }
      if (url.endsWith("/api/core/jobs")) {
        return new Response(JSON.stringify([]), { status: 200 });
      }
      if (url.endsWith("/snapshots")) {
        return new Response(JSON.stringify([]), { status: 200 });
      }
      if (url.endsWith("/agent/chat")) {
        const stream = new ReadableStream({
          start(controller) {
            controller.enqueue(encoder.encode(ssePayload));
            controller.close();
          },
        });
        return new Response(stream, { status: 200, headers: { "Content-Type": "text/event-stream" } });
      }
      if (url.endsWith("/block") && init?.method === "PATCH") {
        const body = JSON.parse(String(init.body));
        const next = structuredClone(MOCK_VERSION);
        next.structured_data.projects[0].bullets[0].text = body.new_text;
        return new Response(JSON.stringify(next), { status: 200 });
      }
      return new Response("{}", { status: 200 });
    });
    vi.stubGlobal("fetch", fetchMock);

    render(
      <MemoryRouter>
        <ResumeStudioPage />
      </MemoryRouter>
    );

    await waitFor(() => expect(screen.getByText("负责秒杀后端开发，提升了性能。")).toBeInTheDocument());
    await userEvent.click(screen.getByText("负责秒杀后端开发，提升了性能。"));
    await userEvent.click(screen.getByRole("button", { name: "STAR法则量化" }));

    await waitFor(() =>
      expect(screen.getByText(/主导秒杀链路重构，基于 Redis Lua 峰值 QPS 提升至 8500/)).toBeInTheDocument()
    );
    await userEvent.click(screen.getByRole("button", { name: "一键采纳" }));

    await waitFor(() =>
      expect(screen.getAllByText(/8500/).length).toBeGreaterThan(0)
    );
  });
});
```

- [ ] **步骤 2：运行测试验证失败**

运行：
```powershell
pnpm --dir frontend test -- ResumeStudioPage
```
预期：FAIL，模块未找到。

- [ ] **步骤 3：实现 `SelectedBlockDiffPanel.tsx`、`AgentChatPanel.tsx`、`ResumeStudioPage.tsx` 并更新 `App.tsx`**

```tsx
// frontend/src/features/resume/SelectedBlockDiffPanel.tsx
import type { DiffProposal } from "./types";

interface Props {
  selectedBlockId: string | null;
  draftText: string;
  proposal: DiffProposal | null;
  saving: boolean;
  onDraftChange: (text: string) => void;
  onSaveManual: () => void;
  onAcceptProposal: () => void;
  onMoveProposalToEditor: () => void;
  onDismissProposal: () => void;
}

export function SelectedBlockDiffPanel({
  selectedBlockId,
  draftText,
  proposal,
  saving,
  onDraftChange,
  onSaveManual,
  onAcceptProposal,
  onMoveProposalToEditor,
  onDismissProposal,
}: Props) {
  return (
    <section className="flex flex-col rounded-xl border-2 border-amber-300 bg-white overflow-hidden">
      <div className="flex items-center justify-between border-b border-amber-100 bg-amber-50/70 px-4 py-2.5">
        <span className="rounded-md bg-amber-500 px-2.5 py-0.5 text-xs font-bold text-white">
          选中段落精修 &amp; Diff 对比
        </span>
        <span className="text-xs text-slate-500">
          {selectedBlockId ? `块 ID: ${selectedBlockId}` : "请在左侧点击或框选任意段落"}
        </span>
      </div>

      <div className="flex flex-1 flex-col gap-3 p-4 overflow-auto">
        {!selectedBlockId ? (
          <div className="flex flex-1 items-center justify-center rounded-lg border border-dashed border-amber-200 p-6 text-center text-sm text-slate-500">
            点击左侧简历画布中的任意项目要点或段落，即可在此处直接实时编辑，或交由下方 Agent 生成红绿 Diff 改写建议。
          </div>
        ) : proposal ? (
          <div className="space-y-3">
            {proposal.reason && (
              <div className="rounded-lg bg-indigo-50 px-3 py-1.5 text-xs font-semibold text-indigo-700">
                改写要点：{proposal.reason}
              </div>
            )}
            <div className="rounded-lg border border-rose-200 bg-rose-50 px-3.5 py-2.5 text-sm text-rose-900 line-through">
              - {proposal.original_text}
            </div>
            <div className="rounded-lg border border-emerald-200 bg-emerald-50 px-3.5 py-2.5 text-sm font-medium text-emerald-950">
              + {proposal.proposed_text}
            </div>
            <div className="flex flex-wrap gap-2 pt-1">
              <button
                type="button"
                disabled={saving}
                onClick={onAcceptProposal}
                className="rounded-lg bg-emerald-600 px-4 py-2 text-xs font-bold text-white hover:bg-emerald-700"
              >
                一键采纳
              </button>
              <button
                type="button"
                onClick={onMoveProposalToEditor}
                className="rounded-lg border border-slate-300 bg-white px-3.5 py-2 text-xs font-semibold text-slate-700 hover:bg-slate-50"
              >
                带入编辑框微调
              </button>
              <button
                type="button"
                onClick={onDismissProposal}
                className="rounded-lg border border-slate-200 bg-white px-3.5 py-2 text-xs font-semibold text-slate-500 hover:bg-slate-50"
              >
                撤销回退
              </button>
            </div>
          </div>
        ) : (
          <div className="flex flex-1 flex-col gap-3">
            <textarea
              aria-label="选中段落实时编辑框"
              rows={5}
              value={draftText}
              onChange={(e) => onDraftChange(e.target.value)}
              className="flex-1 w-full rounded-lg border border-amber-200 bg-amber-50/20 p-3 text-sm leading-relaxed focus:border-indigo-500 focus:outline-none"
            />
            <div className="flex items-center justify-between">
              <span className="text-xs text-slate-500">输入即实时同步左侧画布预览，保存后自动写入本地数据库</span>
              <button
                type="button"
                disabled={saving}
                onClick={onSaveManual}
                className="rounded-lg bg-indigo-600 px-4 py-1.5 text-xs font-bold text-white hover:bg-indigo-700"
              >
                {saving ? "保存中..." : "保存并留快照"}
              </button>
            </div>
          </div>
        )}
      </div>
    </section>
  );
}
```

```tsx
// frontend/src/features/resume/AgentChatPanel.tsx
import { useState } from "react";
import { streamResumeAgentChat } from "./api";
import type { DiffProposal } from "./types";

interface Message {
  role: "user" | "assistant";
  content: string;
}

const QUICK_ACTIONS = [
  { id: "star_quantify", label: "STAR法则量化", prompt: "请按 STAR 法则量化改写选中段落，突出核心技术方案与可量化收益。" },
  { id: "match_jd", label: "贴合JD补关键词", prompt: "请结合当前绑定的目标 JD，自然补齐缺失的关键技术关键词。" },
  { id: "concise_one_page", label: "精简防超页", prompt: "请在不丢失技术深度的前提下压缩字数，防止简历超出单页。" },
  { id: "interviewer_critique", label: "面试官视角挑刺", prompt: "请用大厂资深面试官视角指出这段的薄弱点，并给出更具工程说服力的改写版。" },
] as const;

interface Props {
  versionId: number;
  selectedBlockId: string | null;
  selectedText: string;
  boundJobId: number | null;
  onProposalReceived: (proposal: DiffProposal) => void;
}

export function AgentChatPanel({
  versionId,
  selectedBlockId,
  selectedText,
  boundJobId,
  onProposalReceived,
}: Props) {
  const [messages, setMessages] = useState<Message[]>([]);
  const [input, setInput] = useState("");
  const [streaming, setStreaming] = useState(false);

  async function sendInstruction(
    instruction: string,
    quickAction?: "star_quantify" | "match_jd" | "concise_one_page" | "interviewer_critique"
  ) {
    if (!selectedBlockId || !selectedText.trim() || !instruction.trim() || streaming) return;
    setMessages((prev) => [...prev, { role: "user", content: instruction }, { role: "assistant", content: "" }]);
    setInput("");
    setStreaming(true);

    let acc = "";
    await streamResumeAgentChat(
      versionId,
      {
        selected_block_id: selectedBlockId,
        selected_text: selectedText,
        instruction,
        quick_action: quickAction,
        job_posting_id: boundJobId,
      },
      {
        onDelta: (chunk) => {
          acc += chunk;
          setMessages((prev) => {
            const copy = [...prev];
            copy[copy.length - 1] = { role: "assistant", content: acc };
            return copy;
          });
        },
        onProposal: (proposal) => onProposalReceived(proposal),
        onDone: (cleanReply) => {
          setMessages((prev) => {
            const copy = [...prev];
            copy[copy.length - 1] = { role: "assistant", content: cleanReply || acc };
            return copy;
          });
          setStreaming(false);
        },
        onError: (message, partial) => {
          setMessages((prev) => {
            const copy = [...prev];
            copy[copy.length - 1] = {
              role: "assistant",
              content: `${partial ? partial + "\n\n" : ""}⚠ 流式中断：${message}（已保留部分生成内容，可重试或前往设置页切换模型）`,
            };
            return copy;
          });
          setStreaming(false);
        },
      }
    );
  }

  return (
    <section className="flex flex-col rounded-xl border-2 border-sky-300 bg-white overflow-hidden">
      <div className="flex items-center justify-between border-b border-sky-100 bg-sky-50/70 px-4 py-2.5">
        <span className="rounded-md bg-sky-500 px-2.5 py-0.5 text-xs font-bold text-white">
          简历 Agent 对话
        </span>
        <span className="text-xs text-slate-500">自动附带选中段落 + 全文 + 关联 JD</span>
      </div>

      <div className="flex flex-wrap gap-1.5 border-b border-slate-100 px-3 py-2">
        {QUICK_ACTIONS.map((qa) => (
          <button
            key={qa.id}
            type="button"
            disabled={!selectedBlockId || streaming}
            onClick={() => void sendInstruction(qa.prompt, qa.id)}
            className="rounded-md border border-indigo-200 bg-indigo-50/70 px-2.5 py-1 text-xs font-semibold text-indigo-700 hover:bg-indigo-100 disabled:opacity-40"
          >
            {qa.label}
          </button>
        ))}
      </div>

      <div className="flex-1 space-y-2.5 overflow-auto p-3 text-sm">
        {messages.length === 0 ? (
          <div className="text-xs text-slate-400">选中左侧段落后，点击上方快捷指令或在下方输入修改需求即可生成 Diff 提案。</div>
        ) : (
          messages.map((m, idx) => (
            <div
              key={idx}
              className={`max-w-[90%] rounded-xl px-3 py-2 text-xs leading-relaxed whitespace-pre-wrap ${
                m.role === "user"
                  ? "ml-auto bg-indigo-600 text-white"
                  : "bg-slate-100 text-slate-800 border border-slate-200"
              }`}
            >
              {m.content || (streaming ? "正在思考并生成 Diff 提案..." : "")}
            </div>
          ))
        )}
      </div>

      <form
        onSubmit={(e) => {
          e.preventDefault();
          void sendInstruction(input);
        }}
        className="flex gap-2 border-t border-slate-100 bg-slate-50 p-2.5"
      >
        <input
          value={input}
          onChange={(e) => setInput(e.target.value)}
          disabled={!selectedBlockId || streaming}
          placeholder={selectedBlockId ? "输入修改要求，如：突出高并发数据..." : "先在左侧选中一段文字"}
          className="flex-1 rounded-lg border border-slate-300 bg-white px-3 py-1.5 text-xs focus:border-indigo-500 focus:outline-none"
        />
        <button
          type="submit"
          disabled={!selectedBlockId || streaming || !input.trim()}
          className="rounded-lg bg-sky-600 px-3.5 py-1.5 text-xs font-bold text-white hover:bg-sky-700 disabled:opacity-40"
        >
          发送
        </button>
      </form>
    </section>
  );
}
```

```tsx
// frontend/src/features/resume/ResumeStudioPage.tsx
import { useEffect, useState } from "react";
import { useSearchParams } from "react-router-dom";
import { apiJson } from "../../shared/api";
import type { JobPosting } from "../../shared/types";
import {
  exportResume,
  forkResumeVersion,
  listResumeVersions,
  listSnapshots,
  restoreSnapshot,
  updateResumeBlock,
  updateResumeMeta,
  uploadResumeFile,
} from "./api";
import { AgentChatPanel } from "./AgentChatPanel";
import { OriginalStyleCanvas } from "./OriginalStyleCanvas";
import { ResumeTemplates } from "./ResumeTemplates";
import { SelectedBlockDiffPanel } from "./SelectedBlockDiffPanel";
import type { DiffProposal, ResumeSnapshot, ResumeVersion } from "./types";

function patchLocalText(version: ResumeVersion, blockId: string, text: string): ResumeVersion {
  const next = structuredClone(version);
  if (next.render_mode === "template") {
    const d = next.structured_data;
    if (blockId === "profile.name") d.profile.name = text;
    else if (blockId === "profile.title") d.profile.title = text;
    for (const s of [...d.skills, ...d.awards]) if (s.block_id === blockId) s.text = text;
    for (const e of d.education) if (e.block_id === blockId) e.highlights = text;
    for (const grp of [d.experiences, d.projects]) {
      for (const item of grp) {
        if (item.block_id === blockId) item.organization = text;
        for (const b of item.bullets) if (b.block_id === blockId) b.text = text;
      }
    }
  } else if (next.original_layout) {
    for (const page of next.original_layout.pages) {
      for (const blk of page.blocks) if (blk.block_id === blockId) blk.text = text;
    }
  }
  return next;
}

export function ResumeStudioPage() {
  const [searchParams] = useSearchParams();
  const [versions, setVersions] = useState<ResumeVersion[]>([]);
  const [active, setActive] = useState<ResumeVersion | null>(null);
  const [jobs, setJobs] = useState<JobPosting[]>([]);
  const [snapshots, setSnapshots] = useState<ResumeSnapshot[]>([]);
  const [selectedBlockId, setSelectedBlockId] = useState<string | null>(null);
  const [draftText, setDraftText] = useState("");
  const [proposal, setProposal] = useState<DiffProposal | null>(null);
  const [saving, setSaving] = useState(false);
  const [statusNotice, setStatusNotice] = useState("");
  const [showSnapshots, setShowSnapshots] = useState(false);

  useEffect(() => {
    void Promise.all([listResumeVersions(), apiJson<JobPosting[]>("/api/core/jobs")]).then(
      async ([vList, jList]) => {
        setVersions(vList);
        setJobs(jList);
        const targetVid = Number(searchParams.get("versionId"));
        const chosen = vList.find((v) => v.id === targetVid) ?? vList[0] ?? null;
        if (chosen) {
          const targetJobId = Number(searchParams.get("jobId"));
          if (targetJobId && chosen.bound_job_id !== targetJobId) {
            const bound = await updateResumeMeta(chosen.id, { bound_job_id: targetJobId });
            setActive(bound);
          } else {
            setActive(chosen);
          }
        }
      }
    );
  }, [searchParams]);

  useEffect(() => {
    if (!active) return;
    void listSnapshots(active.id).then(setSnapshots);
  }, [active?.id]);

  async function handleUpload(e: React.ChangeEvent<HTMLInputElement>) {
    const file = e.target.files?.[0];
    if (!file) return;
    setStatusNotice("正在解析上传的简历文档...");
    const created = await uploadResumeFile(file);
    setVersions((prev) => [created, ...prev]);
    setActive(created);
    setSelectedBlockId(null);
    setProposal(null);
    setStatusNotice(`已导入并解析：${created.version_name}`);
  }

  async function commitBlockText(text: string, createSnapshot: boolean, summary: string, fontSize?: number) {
    if (!active || !selectedBlockId) return;
    setSaving(true);
    try {
      const updated = await updateResumeBlock(active.id, {
        block_id: selectedBlockId,
        new_text: text,
        mode: active.render_mode,
        font_size: fontSize,
        create_snapshot: createSnapshot,
        change_summary: summary,
      });
      setActive(updated);
      setVersions((prev) => prev.map((v) => (v.id === updated.id ? updated : v)));
      setDraftText(text);
      setProposal(null);
      if (createSnapshot) {
        setSnapshots(await listSnapshots(updated.id));
      }
    } finally {
      setSaving(false);
    }
  }

  async function handleExport(fmt: "pdf" | "png") {
    if (!active) return;
    setStatusNotice(`正在无损渲染导出 ${fmt.toUpperCase()}...`);
    const res = await exportResume(active.id, fmt);
    setStatusNotice(res.notice || `导出成功 (${res.engine_used})，开始下载...`);
    window.open(res.download_url, "_blank");
  }

  async function handleFork() {
    if (!active) return;
    const name = window.prompt("输入新派生版本名称（如 AI 应用开发_v1）：", `${active.title}_AI版`);
    if (!name) return;
    const forked = await forkResumeVersion(active.id, name);
    setVersions((prev) => [forked, ...prev]);
    setActive(forked);
    setStatusNotice(`已派生新版本：${forked.version_name}`);
  }

  return (
    <div className="flex h-full flex-col overflow-hidden">
      {/* Top Workspace Toolbar */}
      <header className="flex flex-wrap items-center justify-between gap-2 border-b border-slate-200 bg-white px-5 py-3">
        <div className="flex flex-wrap items-center gap-2.5">
          {active && (
            <>
              <select
                aria-label="切换简历版本"
                value={active.id}
                onChange={(e) => {
                  const found = versions.find((v) => v.id === Number(e.target.value));
                  if (found) {
                    setActive(found);
                    setSelectedBlockId(null);
                    setProposal(null);
                  }
                }}
                className="rounded-lg border border-slate-300 bg-white px-2.5 py-1.5 text-xs font-bold"
              >
                {versions.map((v) => (
                  <option key={v.id} value={v.id}>{v.version_name}</option>
                ))}
              </select>
              <button type="button" onClick={handleFork} className="rounded-lg border px-2.5 py-1.5 text-xs font-semibold hover:bg-slate-50">
                + 派生版本
              </button>

              <div className="flex rounded-lg border border-slate-200 bg-slate-100 p-0.5 text-xs font-semibold">
                <button
                  type="button"
                  onClick={() => void updateResumeMeta(active.id, { render_mode: "template" }).then(setActive)}
                  className={`rounded-md px-2.5 py-1 ${active.render_mode === "template" ? "bg-white text-indigo-700 shadow-sm" : "text-slate-600"}`}
                >
                  预设模板
                </button>
                <button
                  type="button"
                  onClick={() => void updateResumeMeta(active.id, { render_mode: "original_style" }).then(setActive)}
                  className={`rounded-md px-2.5 py-1 ${active.render_mode === "original_style" ? "bg-white text-indigo-700 shadow-sm" : "text-slate-600"}`}
                >
                  原样式编辑
                </button>
              </div>

              {active.render_mode === "template" && (
                <select
                  aria-label="选择预设模板"
                  value={active.template_id}
                  onChange={(e) =>
                    void updateResumeMeta(active.id, {
                      template_id: e.target.value as ResumeVersion["template_id"],
                    }).then(setActive)
                  }
                  className="rounded-lg border border-slate-200 px-2 py-1.5 text-xs font-medium"
                >
                  <option value="minimal_dev">极简研发单页</option>
                  <option value="compact_single">紧凑高密度版</option>
                  <option value="dual_column_tech">双栏技术栈突出</option>
                </select>
              )}

              <select
                aria-label="绑定目标JD"
                value={active.bound_job_id ?? ""}
                onChange={(e) => {
                  const val = e.target.value;
                  void updateResumeMeta(
                    active.id,
                    val ? { bound_job_id: Number(val) } : { clear_bound_job: true }
                  ).then(setActive);
                }}
                className="rounded-lg border border-emerald-200 bg-emerald-50 px-2.5 py-1.5 text-xs font-semibold text-emerald-800"
              >
                <option value="">关联目标 JD（可选）</option>
                {jobs.map((j) => (
                  <option key={j.id} value={j.id}>
                    JD：{j.company} · {j.title}
                  </option>
                ))}
              </select>
            </>
          )}
        </div>

        <div className="flex items-center gap-2">
          <label className="cursor-pointer rounded-lg border border-slate-300 bg-white px-3 py-1.5 text-xs font-semibold hover:bg-slate-50">
            上传 PDF/Word
            <input type="file" accept=".pdf,.docx" className="hidden" onChange={handleUpload} />
          </label>
          {active && (
            <>
              <button
                type="button"
                onClick={() => setShowSnapshots((s) => !s)}
                className="rounded-lg border border-slate-300 bg-white px-3 py-1.5 text-xs font-semibold hover:bg-slate-50"
              >
                快照 ({snapshots.length})
              </button>
              <button
                type="button"
                onClick={() => void handleExport("pdf")}
                className="rounded-lg border border-slate-300 bg-white px-3 py-1.5 text-xs font-semibold hover:bg-slate-50"
              >
                导出 PDF
              </button>
              <button
                type="button"
                onClick={() => void handleExport("png")}
                className="rounded-lg bg-indigo-600 px-3.5 py-1.5 text-xs font-bold text-white hover:bg-indigo-700"
              >
                导出高清长图
              </button>
            </>
          )}
        </div>
      </header>

      {(statusNotice || (active && active.missing_keywords.length > 0)) && (
        <div className="flex flex-wrap items-center justify-between gap-2 border-b border-slate-200 bg-slate-50 px-5 py-1.5 text-xs">
          {active && active.missing_keywords.length > 0 ? (
            <div className="flex flex-wrap items-center gap-1.5">
              <span className="font-semibold text-amber-800">关联 JD 缺失关键词建议补充：</span>
              {active.missing_keywords.map((kw) => (
                <span key={kw} className="rounded bg-amber-100 px-2 py-0.5 font-semibold text-amber-900">
                  {kw}
                </span>
              ))}
            </div>
          ) : <span />}
          {statusNotice && <span className="font-semibold text-indigo-700">{statusNotice}</span>}
        </div>
      )}

      {/* Main 3-Pane Split Layout: Left Red Canvas + Right Stacked Yellow Diff & Blue Agent */}
      {!active ? (
        <div className="flex flex-1 items-center justify-center p-8">
          <div className="max-w-md rounded-2xl border-2 border-dashed border-slate-300 bg-white p-10 text-center space-y-3">
            <h2 className="text-lg font-bold">上传你的第一份简历开始三栏精修</h2>
            <p className="text-sm text-slate-500">支持 `.pdf` 与 `.docx`，自动提取结构化版本与原样式保真层。</p>
            <label className="inline-block cursor-pointer rounded-lg bg-indigo-600 px-5 py-2.5 text-sm font-bold text-white hover:bg-indigo-700">
              选择 PDF / Word 文件
              <input type="file" accept=".pdf,.docx" className="hidden" onChange={handleUpload} />
            </label>
          </div>
        </div>
      ) : (
        <div className="grid flex-1 grid-cols-1 gap-4 overflow-hidden p-4 lg:grid-cols-12">
          {/* Left Red Pane: Live Resume Preview */}
          <section className="flex flex-col overflow-hidden rounded-xl border-2 border-rose-300 bg-slate-100 lg:col-span-7">
            <div className="flex items-center justify-between border-b border-rose-100 bg-white px-4 py-2">
              <span className="rounded-md bg-rose-500 px-2.5 py-0.5 text-xs font-bold text-white">
                实时简历预览
              </span>
              <span className="text-xs text-slate-500">点击或框选任意段落同步右侧精修</span>
            </div>
            <div className="flex-1 overflow-auto p-5">
              {active.render_mode === "template" ? (
                <ResumeTemplates
                  data={active.structured_data}
                  templateId={active.template_id}
                  selectedBlockId={selectedBlockId}
                  onSelectBlock={(bid, text) => {
                    setSelectedBlockId(bid);
                    setDraftText(text);
                    setProposal(null);
                  }}
                />
              ) : active.original_layout ? (
                <OriginalStyleCanvas
                  versionId={active.id}
                  layout={active.original_layout}
                  selectedBlockId={selectedBlockId}
                  onSelectBlock={(bid, text) => {
                    setSelectedBlockId(bid);
                    setDraftText(text);
                    setProposal(null);
                  }}
                  onAdjustFontSize={(bid, nextSize) => {
                    const blk = active.original_layout?.pages
                      .flatMap((p) => p.blocks)
                      .find((b) => b.block_id === bid);
                    if (blk) {
                      setSelectedBlockId(bid);
                      void commitBlockText(blk.text, false, `字号调整为 ${nextSize}pt`, nextSize);
                    }
                  }}
                  onSwitchToTemplate={() =>
                    void updateResumeMeta(active.id, { render_mode: "template" }).then(setActive)
                  }
                />
              ) : null}
            </div>
          </section>

          {/* Right Column: Top Yellow Diff Panel + Bottom Blue Agent Chat */}
          <div className="grid grid-rows-2 gap-4 overflow-hidden lg:col-span-5">
            <SelectedBlockDiffPanel
              selectedBlockId={selectedBlockId}
              draftText={draftText}
              proposal={proposal}
              saving={saving}
              onDraftChange={(val) => {
                setDraftText(val);
                if (selectedBlockId) {
                  setActive((prev) => (prev ? patchLocalText(prev, selectedBlockId, val) : prev));
                }
              }}
              onSaveManual={() => void commitBlockText(draftText, true, "手动精修保存")}
              onAcceptProposal={() => {
                if (proposal) {
                  void commitBlockText(proposal.proposed_text, true, `采纳 Agent 建议：${proposal.reason}`);
                }
              }}
              onMoveProposalToEditor={() => {
                if (proposal) {
                  setDraftText(proposal.proposed_text);
                  setProposal(null);
                }
              }}
              onDismissProposal={() => setProposal(null)}
            />

            <AgentChatPanel
              versionId={active.id}
              selectedBlockId={selectedBlockId}
              selectedText={draftText}
              boundJobId={active.bound_job_id}
              onProposalReceived={setProposal}
            />
          </div>
        </div>
      )}

      {showSnapshots && active && (
        <div className="fixed right-6 top-16 z-40 w-80 rounded-xl border border-slate-200 bg-white p-4 shadow-xl">
          <div className="mb-2 flex items-center justify-between">
            <span className="text-sm font-bold">历史修改快照</span>
            <button type="button" onClick={() => setShowSnapshots(false)} className="text-xs text-slate-500">关闭</button>
          </div>
          {snapshots.length === 0 ? (
            <div className="text-xs text-slate-500">暂无快照（每次采纳 AI 修改或手动保存都会自动留痕）。</div>
          ) : (
            <div className="max-h-64 space-y-2 overflow-auto">
              {snapshots.map((s) => (
                <div key={s.id} className="flex items-center justify-between rounded-lg border p-2 text-xs">
                  <div>
                    <div className="font-semibold">{s.change_summary}</div>
                    <div className="text-[11px] text-slate-400">{new Date(s.created_at).toLocaleString()}</div>
                  </div>
                  <button
                    type="button"
                    onClick={async () => {
                      const restored = await restoreSnapshot(active.id, s.id);
                      setActive(restored);
                      setShowSnapshots(false);
                      setStatusNotice("已回滚到历史快照");
                    }}
                    className="rounded bg-indigo-50 px-2 py-1 font-semibold text-indigo-700"
                  >
                    回滚
                  </button>
                </div>
              ))}
            </div>
          )}
        </div>
      )}
    </div>
  );
}
```

更新 `frontend/src/app/App.tsx`，将 `path="resume"` 指向 `<ResumeStudioPage />`。

- [ ] **步骤 4：运行全部前端测试与构建并提交**

运行：
```powershell
pnpm --dir frontend test
pnpm --dir frontend build
```
预期：全部测试 PASS，TypeScript 与 Vite 构建 0 错误。

提交：
```powershell
git add frontend/src/features/resume frontend/src/app/App.tsx
git commit -m "feat(frontend): complete 3-pane Resume Studio with inline Diff and SSE Agent chat"
```

---

### 任务 11：全链路 E2E 冒烟测试、Windows 一键启动脚本与项目 README

**文件：**
- 创建：`backend/tests/test_e2e_phase0_phase1.py`
- 创建：`scripts/start.ps1`
- 创建：`scripts/start.bat`
- 创建：`README.md`

- [ ] **步骤 1：编写端到端全链路测试 `backend/tests/test_e2e_phase0_phase1.py`**

```python
# backend/tests/test_e2e_phase0_phase1.py
import io
import json
import zipfile
import docx
import fitz

from app.resume.router import get_ai_service_dep


class FullLifecycleMockAI:
    async def chat_completion(self, messages, *, tier="primary", temperature=0.3, response_format=None):
        return json.dumps(
            {
                "profile": {"name": "林宇", "title": "Java 后端 / AI 应用开发工程师", "location": "北京"},
                "education": [],
                "skills": [{"block_id": "s1", "text": "Java / Spring Boot / MySQL / Redis"}],
                "experiences": [],
                "projects": [
                    {
                        "block_id": "p1",
                        "organization": "高并发秒杀系统",
                        "role": "核心后端",
                        "period": "2024.03-2024.09",
                        "tech_stack": "Redis / Kafka",
                        "bullets": [{"block_id": "p1_b1", "text": "负责秒杀系统开发。"}],
                    }
                ],
                "awards": [],
            },
            ensure_ascii=False,
        )

    async def stream_chat_completion(self, messages, *, tier="primary", temperature=0.3):
        yield "建议量化并发指标。\n```diff_proposal\n"
        yield json.dumps({"proposed_text": "基于 Redis Lua + Kafka 实现 8500 QPS、0 超卖。", "reason": "STAR 量化"}, ensure_ascii=False)
        yield "\n```"


def _make_docx_bytes() -> bytes:
    buf = io.BytesIO()
    d = docx.Document()
    d.add_paragraph("林宇 · Java 后端工程师")
    d.add_paragraph("负责秒杀系统开发。")
    d.save(buf)
    return buf.getvalue()


async def test_phase0_phase1_full_lifecycle(api_client):
    app = api_client._transport.app
    app.dependency_overrides[get_ai_service_dep] = lambda: FullLifecycleMockAI()

    # 1. Save AI config & verify health
    cfg = await api_client.put(
        "/api/core/ai-config",
        json={"preset_name": "deepseek", "base_url": "https://api.deepseek.com/v1", "api_key": "sk-e2e-123456"},
    )
    assert cfg.status_code == 200
    assert (await api_client.get("/api/core/health")).status_code == 200

    # 2. Add target JD
    job = await api_client.post(
        "/api/core/jobs",
        json={"company": "字节跳动", "title": "Java+AI 后端", "jd_text": "需要 Java、Redis、Kafka、RAG、Agent"},
    )
    assert job.status_code == 201
    job_id = job.json()["id"]

    # 3. Upload DOCX -> bind JD -> check missing keywords
    up = await api_client.post(
        "/api/resume/upload",
        files={"file": ("linyu.docx", _make_docx_bytes(), "application/vnd.openxmlformats-officedocument.wordprocessingml.document")},
        data={"track": "java_backend"},
    )
    assert up.status_code == 201
    vid = up.json()["id"]

    bound = await api_client.patch(f"/api/resume/versions/{vid}", json={"bound_job_id": job_id})
    assert "RAG" in bound.json()["missing_keywords"]

    # 4. Accept Agent diff & verify snapshot rollback
    edited = await api_client.patch(
        f"/api/resume/versions/{vid}/block",
        json={
            "block_id": "p1_b1",
            "new_text": "基于 Redis Lua + Kafka 实现 8500 QPS、0 超卖。",
            "mode": "template",
            "create_snapshot": True,
            "change_summary": "采纳 STAR 量化",
        },
    )
    assert "8500" in edited.json()["structured_data"]["projects"][0]["bullets"][0]["text"]
    snaps = (await api_client.get(f"/api/resume/versions/{vid}/snapshots")).json()
    assert len(snaps) == 1

    # 5. Switch to original_style mode on DOCX, edit original block, export PDF (fallback graceful) & PNG
    await api_client.patch(f"/api/resume/versions/{vid}", json={"render_mode": "original_style"})
    orig_edit = await api_client.patch(
        f"/api/resume/versions/{vid}/block",
        json={"block_id": "docx_p1", "new_text": "主导高并发秒杀重构，峰值 QPS 8500。", "mode": "original_style"},
    )
    assert orig_edit.status_code == 200

    pdf_res = await api_client.post(f"/api/resume/versions/{vid}/export", json={"format": "pdf"})
    assert pdf_res.status_code == 200
    png_res = await api_client.post(f"/api/resume/versions/{vid}/export", json={"format": "png"})
    assert png_res.status_code == 200

    # 6. Dashboard summary & backup zip
    summary = (await api_client.get("/api/core/dashboard/summary")).json()
    assert summary["resume_version_count"] == 1
    assert summary["job_count"] == 1
    assert summary["recent_versions"][0]["has_exported_image"] is True

    backup = await api_client.post("/api/core/backup")
    assert backup.status_code == 200
    zf = zipfile.ZipFile(io.BytesIO(backup.content))
    assert any(n.endswith("offerpilot.db") for n in zf.namelist())
```

- [ ] **步骤 2：编写 Windows 一键启动脚本 `scripts/start.ps1`、`scripts/start.bat` 与 `README.md`**

```powershell
# scripts/start.ps1
$ErrorActionPreference = "Stop"
$Root = Split-Path -Parent $PSScriptRoot

Write-Host "[OfferPilot] Starting FastAPI backend on http://127.0.0.1:8000 ..." -ForegroundColor Cyan
Start-Process -FilePath "$Root\backend\.venv\Scripts\uvicorn.exe" `
  -ArgumentList "app.main:app", "--host", "127.0.0.1", "--port", "8000", "--reload" `
  -WorkingDirectory "$Root\backend"

Write-Host "[OfferPilot] Starting Vite frontend on http://127.0.0.1:5173 ..." -ForegroundColor Cyan
Start-Process -FilePath "pnpm" `
  -ArgumentList "--dir", "$Root\frontend", "dev" `
  -WorkingDirectory "$Root"

Start-Sleep -Seconds 3
Start-Process "http://127.0.0.1:5173"
Write-Host "[OfferPilot] Workbench opened at http://127.0.0.1:5173" -ForegroundColor Green
```

```bat
@echo off
powershell -ExecutionPolicy Bypass -File "%~dp0start.ps1"
```

写入 `README.md`：

```markdown
# OfferPilot 个人求职工作台

面向 Java 后端与 AI 应用开发工程师的本地一站式求职工作台。

## 环境要求
- Windows 10/11
- Python 3.12（`py -3.12`）
- Node.js 20+ 与 `pnpm`
- 本机已安装 Microsoft Edge 或 Google Chrome（用于无损 PDF/长图导出）

## 首次安装
```powershell
py -3.12 -m venv backend\.venv
backend\.venv\Scripts\python.exe -m pip install -e "backend[dev]"
pnpm --dir frontend install
```

## 一键启动
双击 `scripts\start.bat` 或在 PowerShell 中运行：
```powershell
.\scripts\start.ps1
```
浏览器将自动打开 `http://127.0.0.1:5173`，后端 API 运行在 `http://127.0.0.1:8000`。

## 阶段规划
- **Phase 0（已实现）**：统一工作台底座、SQLite 持久化、OpenAI 兼容双模型路由、目标 JD 池、AI 设置体检与 `data/` 备份
- **Phase 1（已实现）**：智能简历精修台（PDF/DOCX 解析、多版本管理、3 套预设模板 + 原样式实时编辑、左红/右上黄 Diff/右下蓝流式 Agent 三栏布局、快照回滚、高清 PDF & 长图导出）
- **Phase 2（规划中）**：星级面试知识库、混合检索 RAG 问答与语音模拟面试
- **Phase 3（规划中）**：Boss直聘官网原生 Chrome 侧边栏助手 & 五列求职进度看板
```

- [ ] **步骤 3：运行全量后端 + 前端测试与生产构建，确认全绿并提交**

运行：
```powershell
backend\.venv\Scripts\pytest.exe backend\tests -v
pnpm --dir frontend test
pnpm --dir frontend build
```
预期：全部后端与前端测试 100% PASS，生产构建 0 错误。

提交：
```powershell
git add backend/tests/test_e2e_phase0_phase1.py scripts README.md
git commit -m "chore: add Phase 0+1 full lifecycle E2E test, Windows launch scripts, and README"
```
