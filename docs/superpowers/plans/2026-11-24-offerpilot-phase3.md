# OfferPilot Phase 3（Boss直聘原生侧边栏助手 & 求职进度看板）实现计划

> **面向 AI 代理的工作者：** 必需子技能：使用 `subagent-driven-development`（推荐）或 `executing-plans` 逐任务实现此计划。步骤使用复选框（`- [ ]`）语法来跟踪进度。

**目标：** 交付可与用户真实 Chrome 浏览器中 Boss直聘官网无缝联动的 **Chrome Manifest V3 原生侧边栏助手（`chrome-extension/`）**、工作台内 **Boss直聘策略控制与 Dry-Run 演练台（`/boss`）** 以及 **五列求职进度看板与转化漏斗（`/kanban`）**，打通「Boss 官网原生搜索筛选 → 黑名单/HR活跃度/去重规则过滤 + 轻量模型匹配打分与定制招呼语 → 逐岗确认或节流托管发送 + 模块 1 高清 PNG 长图自动附发（受限则自动标为 `pending_hr_reply`） → 五列看板全周期管理 → 一键跳转定向改简历/模拟面试」完整求职闭环。

**架构：** 采用三端本地协同架构：
1. **本地 FastAPI 后端（`backend/app/boss/`）**：基于现有 SQLite WAL 底座复用 `JobPosting`、`Application` 与 `ResumeVersion`，新增 `BossConfig` 与 `BossDeliveryLog` 两张表；提供策略配置、Chrome 扩展心跳与体检状态联动、确定性前置规则引擎 + `fast_model` JD 匹配打分与定制招呼语（含无 AI 时的确定性降级）、投递审计日志及 `/api/kanban/*` 五列看板与转化漏斗 CRUD；通过正则 `allow_origin_regex=r"^chrome-extension://.*$"` 向本地 MV3 扩展开放跨域访问。
2. **Chrome Manifest V3 Side Panel 扩展（`chrome-extension/`）**：纯原生 JS/HTML/CSS 实现（零构建步骤，直接在 `chrome://extensions` 加载已解压扩展目录），以浏览器右侧边栏形态附着在用户真实打开的 `https://www.zhipin.com/*` 标签页右侧；完整沿用 Boss 官网原生筛选与用户真实登录态，内置实时风控熔断监控（遇滑块/安全校验/登录失效/关键选择器缺失立即暂停并弹窗鸣音，绝不尝试自动求解或绕过验证码）。
3. **工作台前端页面（`frontend/src/features/boss/` 与 `frontend/src/features/kanban/`）**：`/boss` 提供扩展配对状态与安装引导、策略阈值/延迟/配额/黑名单配置、本地 JD Dry-Run 演练沙箱与投递审计日志；`/kanban` 提供顶部 5 阶段转化漏斗（含回复率/邀面率/Offer 率）、五列拖拽+下拉换列看板、手动录入官网/内推投递，以及直达 `/resume?jobId=...` 和 `/interview?jobId=...` 的深度联动。

**技术栈：** Python 3.12（`backend\.venv\Scripts\python.exe`、`backend\.venv\Scripts\pytest.exe`）、FastAPI、SQLAlchemy 2.0、Pydantic v2、httpx；Node v24（`pnpm --dir frontend`、`node --test`、`node --check`）；React 18、TypeScript、Vite、Tailwind CSS、React Router v6、Vitest、Testing Library；Chrome Extension Manifest V3（`sidePanel`、`activeTab`、`tabs`、`storage`、`scripting`）。

**规格：** [2026-11-21-offerpilot-design.md](file:///e:/AI工作站/get-a-job/docs/superpowers/specs/2026-11-21-offerpilot-design.md)（第 5、6、7、8 节）

---

## 全局约束

- **Windows 本地工具链约束**：后端必须使用 `backend\.venv\Scripts\python.exe` 与 `backend\.venv\Scripts\pytest.exe`（禁止调用可能命中 WindowsApps 存根的裸 `python`）；前端统一使用 `pnpm --dir frontend`；PowerShell 5.1 命令串联使用 `;` 而非 `&&`。
- **防风控与反绕过铁律（强制安全红线）**：`chrome-extension/` 中**绝不能包含任何尝试求解、点击通过、等待规避或绕过滑块验证码、图形验证码、安全校验或反爬拦截的逻辑**。Content Script 监测到验证页 URL、弹窗或关键按钮选择器缺失时，必须立即冻结投递队列、保留左侧原网页现场、向后端记录 `risk_paused` 日志、在侧边栏弹出醒目橙色提示条并播放提示音，等待用户在左侧 Boss 官网手动完成验证后点击「已完成人工验证，继续投递」恢复。
- **Dry-Run 安全门禁默认开启**：`BossConfig.dry_run` 默认值为 `True`。开启 Dry-Run 时允许完整执行岗位扫描、黑名单/HR活跃度/去重判断、AI 打分、定制招呼语生成与 `dry_run` 演练日志记录，但**严禁点击 Boss 页面「立即沟通/发送」或图片发送控件**，且**不得推进 `Application.stage`、不得消耗每日真实配额**。
- **存量数据库零破坏兼容**：绝不修改、清理或提交 `data/` 目录；新表仅通过 `Base.metadata.create_all(bind=engine)` 创建 `boss_configs` 与 `boss_delivery_logs`，不修改既有 `job_postings`、`applications`、`resume_versions` 字段结构（避免对用户本地 `data/offerpilot.db` 执行破坏性迁移）；SQLite 时间比较统一用 `_ensure_utc(dt)` 处理 naive/aware `datetime`。
- **模块边界清晰**：`BossConfig` 与 `BossDeliveryLog` 定义在 `backend/app/core/models.py`；`core/health_service.py` 仅读取 `core/models.py` 判断 `boss_extension` 在线状态，避免 `core` 与 `boss` 形成循环依赖；`boss` 复用 `core` 的 `AIService`、`job_service.upsert_job_posting` 以及 `resume.service` 的 `TECH_KEYWORDS` 与 `ResumeVersion` 查询。
- **服务自动重启**：每个阶段完成代码更新并跑通测试后，必须重启本地 FastAPI（`127.0.0.1:8000`）与 Vite（`127.0.0.1:5173`）守护服务并确认 HTTP 200 就绪。
- **严格 TDD**：每个任务均按「编写失败测试 → 运行验证失败 → 编写最少实现代码 → 运行验证通过 → 独立 Commit」闭环执行。

---

## 文件结构与职责锁定

### 前置脚本
- `scripts/start.ps1` — 已包含 `-Restart` 与 `-NoBrowser` 参数支持的现有工作区改动，任务 0 单独提交。

### 后端（`backend/`）
- 修改：`backend/app/core/models.py` — 新增 `BossConfig`（单例策略与心跳配置）与 `BossDeliveryLog`（投递、跳过、演练与风控审计日志）。
- 修改：`backend/app/core/schemas.py` — 扩展 `JobPostingCreate.source` 允许 `official` 与 `referral`。
- 修改：`backend/app/core/health_service.py` — 将 `boss_extension` 体检项升级为依据 `BossConfig.extension_last_seen_at`（120 秒内有效）返回真实连接状态与扩展加载指引。
- 修改：`backend/app/main.py` — 为 `CORSMiddleware` 增加 `allow_origin_regex=r"^chrome-extension://.*$"`，挂载 `boss_router` 与 `kanban_router`。
- 创建：`backend/app/boss/__init__.py` — 包声明。
- 创建：`backend/app/boss/schemas.py` — Boss 配置、心跳状态、评估请求/响应、投递动作记录、审计日志、看板漏斗、投递卡片、手工创建/更新投递记录的全部 Pydantic v2 模型。
- 创建：`backend/app/boss/service.py` — Boss 策略读写、心跳更新、在线状态与今日计数、前置规则过滤（去重/配额/黑名单/HR不活跃）、简历摘要与缺失词提取、`fast_model` 评估与定制招呼语（含确定性降级）、动作落库与日志查询。
- 创建：`backend/app/boss/kanban_service.py` — 五列看板数据聚合、转化漏斗比率统计、手工录入官网/内推职位+投递记录、阶段/长图状态/面试时间/复盘笔记更新与删除。
- 创建：`backend/app/boss/router.py` — 暴露 `/api/boss/*` 与 `/api/kanban/*` API 端点与 `get_ai_service_dep` 依赖注入。

### Chrome Manifest V3 扩展（`chrome-extension/`）
- 创建：`chrome-extension/manifest.json` — Manifest V3 清单（声明 `sidePanel`、`activeTab`、`tabs`、`storage`、`scripting` 及 Boss/本地后端权限）。
- 创建：`chrome-extension/selectors.js` — Boss 直聘多回退 DOM 选择器表、URL 职位 ID 提取、纯函数风控熔断判定 `detectRiskState`、安全随机延迟 `computeSafeDelayMs`（兼容 MV3 经典脚本全局挂载与 Node `require` 单元测试）。
- 创建：`chrome-extension/background.js` — 绑定工具栏图标打开侧边栏、每 60 秒向 `/api/boss/heartbeat` 发送心跳、代理拉取本地后端 PNG 简历长图转 base64 供 Content Script 构造 `File`。
- 创建：`chrome-extension/content.js` — 列表卡片扫描 `SCAN_JOBS`、点击选中读取详情 `SELECT_AND_READ_JOB`、受 `dryRun` 硬保护的打招呼执行 `EXECUTE_GREET`、`DataTransfer` 上传高清长图或回退 `pending_hr_reply` 的 `ATTACH_RESUME_IMAGE`、实时风控检测。
- 创建：`chrome-extension/sidepanel.html`、`chrome-extension/sidepanel.css`、`chrome-extension/sidepanel.js` — 右侧边栏完整 UI 与状态机（本地服务连接、简历版本选择与一键导出长图、逐岗确认/托管双模、Dry-Run 开关、匹配分与缺失关键词展示、可编辑招呼语、橙色风控熔断横幅+Web Audio 提示音+人工验证恢复按钮、活动日志与直达工作台看板）。
- 创建：`chrome-extension/README.md` — Windows Chrome 三步加载已解压扩展操作说明。

### 工作台前端（`frontend/src/`）
- 创建：`frontend/src/features/boss/types.ts` — Boss 策略、状态、评估、日志及看板漏斗与卡片的全部 TypeScript 类型定义。
- 创建：`frontend/src/features/boss/api.ts` — 对应 `/api/boss/*`、`/api/kanban/*` 与简历列表/导出的统一请求封装。
- 创建：`frontend/src/features/boss/BossDeliveryPage.tsx` — `/boss` 策略控制台、Chrome 扩展状态与加载引导、Dry-Run JD 演练模拟器与审计日志列表。
- 创建：`frontend/src/features/kanban/KanbanCardModal.tsx` — 新建官网/内推投递与编辑投递卡片详情/面试时间/复盘笔记的共用弹窗组件。
- 创建：`frontend/src/features/kanban/KanbanPage.tsx` — `/kanban` 顶部转化漏斗、搜索与来源筛选、五列拖拽 + 下拉换列看板、长图状态一键补发标记、跳转「定向改简历」与「发起模拟面」。
- 修改：`frontend/src/app/App.tsx` — 将 `/boss` 与 `/kanban` 从 `UpcomingPhase` 替换为 `<BossDeliveryPage />` 与 `<KanbanPage />`。
- 修改：`frontend/src/app/Layout.tsx` — 移除「Boss直聘投递」和「投递进度看板」的 `Phase 3` 徽章。
- 修改：`frontend/src/features/dashboard/DashboardPage.tsx` — 在总览页为投递看板与 Boss 投递提供直达链接与阶段统计联动（保持原有 KPI 文案与已有测试完全兼容）。

### 测试文件
- `backend/tests/boss/__init__.py`
- `backend/tests/boss/test_boss_config_and_health.py`
- `backend/tests/boss/test_boss_evaluate_and_actions.py`
- `backend/tests/boss/test_kanban_api.py`
- `backend/tests/test_e2e_phase3.py`
- `chrome-extension/tests/selectors.test.mjs`
- `frontend/src/features/boss/BossDeliveryPage.test.tsx`
- `frontend/src/features/kanban/KanbanPage.test.tsx`

---

### 任务 0：提交前置未暂存的 `scripts/start.ps1` 变更

**文件：**
- 修改：`scripts/start.ps1`（已有工作区改动）

- [ ] **步骤 1：核对工作区改动范围并运行基线测试确认绿灯**

运行：
```powershell
git status --short; backend\.venv\Scripts\pytest.exe backend\tests -q; pnpm --dir frontend test
```
预期：仅 `scripts/start.ps1` 为修改状态，后端 `56 passed`，前端 `23 passed`。

- [ ] **步骤 2：单独提交 `scripts/start.ps1`**

```powershell
git add scripts/start.ps1
git commit -m "chore: enhance start.ps1 with Restart and NoBrowser flags"
```

---

### 任务 1：后端 Phase 3 数据模型、CORS 扩展支持、心跳与体检升级

**文件：**
- 修改：`backend/app/core/models.py:102-113`
- 修改：`backend/app/core/schemas.py:74-86`
- 修改：`backend/app/core/health_service.py:1-126`
- 修改：`backend/app/main.py:1-58`
- 创建：`backend/app/boss/__init__.py`
- 创建：`backend/app/boss/schemas.py`
- 创建：`backend/app/boss/service.py`（本任务实现配置与心跳核心函数，任务 2 补齐评估与动作）
- 创建：`backend/app/boss/router.py`（本任务暴露 `config` / `heartbeat` / `status`，任务 2 补齐 `evaluate` / `record-action` / `logs`，任务 3 挂载 `kanban_router`）
- 测试：`backend/tests/boss/__init__.py`、`backend/tests/boss/test_boss_config_and_health.py`

- [ ] **步骤 1：编写失败测试 `backend/tests/boss/test_boss_config_and_health.py`**

```python
from datetime import datetime, timedelta, timezone

from app.core.models import BossConfig


async def test_boss_config_defaults_and_update_validation(api_client):
    res = await api_client.get("/api/boss/config")
    assert res.status_code == 200
    body = res.json()
    assert body["mode"] == "confirm"
    assert body["dry_run"] is True
    assert body["score_threshold"] == 75
    assert body["delay_min_sec"] == 18
    assert body["delay_max_sec"] == 42
    assert body["daily_limit"] == 60
    assert "外包" in body["blacklist_keywords"]
    assert "半年前活跃" in body["inactive_hr_patterns"]

    invalid_delay = await api_client.put(
        "/api/boss/config",
        json={"delay_min_sec": 50, "delay_max_sec": 20},
    )
    assert invalid_delay.status_code == 422

    updated = await api_client.put(
        "/api/boss/config",
        json={
            "mode": "auto",
            "dry_run": False,
            "score_threshold": 82,
            "delay_min_sec": 20,
            "delay_max_sec": 45,
            "daily_limit": 50,
            "blacklist_keywords": ["外包", "驻场", "劳务派遣"],
            "inactive_hr_patterns": ["半年前活跃"],
            "greeting_template": "您好，我有高并发 Java 与 RAG 实战经验，希望沟通。",
        },
    )
    assert updated.status_code == 200
    up_body = updated.json()
    assert up_body["mode"] == "auto"
    assert up_body["dry_run"] is False
    assert up_body["score_threshold"] == 82
    assert up_body["blacklist_keywords"] == ["外包", "驻场", "劳务派遣"]


async def test_boss_heartbeat_updates_status_and_health_check(api_client, test_settings):
    from app.core.database import create_engine_and_sessionmaker, init_db

    # 1. Initially extension is disconnected -> health check returns warn
    h1 = await api_client.get("/api/core/health")
    assert h1.status_code == 200
    checks1 = {c["name"]: c for c in h1.json()["checks"]}
    assert checks1["boss_extension"]["status"] == "warn"
    assert "chrome-extension" in checks1["boss_extension"]["detail"]

    st1 = await api_client.get("/api/boss/status")
    assert st1.status_code == 200
    assert st1.json()["connected"] is False

    # 2. Send heartbeat from chrome-extension origin -> CORS allows it & health turns ok
    hb = await api_client.post(
        "/api/boss/heartbeat",
        headers={"Origin": "chrome-extension://abcdefghijklmnopabcdefghijklmnop"},
        json={
            "extension_version": "0.3.0",
            "active_url": "https://www.zhipin.com/web/geek/job?query=Java",
            "status": "ready",
        },
    )
    assert hb.status_code == 200
    assert (
        hb.headers.get("access-control-allow-origin")
        == "chrome-extension://abcdefghijklmnopabcdefghijklmnop"
    )
    hb_body = hb.json()
    assert hb_body["connected"] is True
    assert hb_body["extension_version"] == "0.3.0"

    h2 = await api_client.get("/api/core/health")
    checks2 = {c["name"]: c for c in h2.json()["checks"]}
    assert checks2["boss_extension"]["status"] == "ok"
    assert "0.3.0" in checks2["boss_extension"]["detail"]

    # 3. Expire last_seen_at > 120s -> returns disconnected / warn again
    engine, session_local = create_engine_and_sessionmaker(test_settings.db_path)
    init_db(engine)
    db = session_local()
    try:
        cfg = db.query(BossConfig).first()
        assert cfg is not None
        cfg.extension_last_seen_at = datetime.now(timezone.utc) - timedelta(minutes=5)
        db.commit()
    finally:
        db.close()
        engine.dispose()

    st2 = await api_client.get("/api/boss/status")
    assert st2.status_code == 200
    assert st2.json()["connected"] is False
```

- [ ] **步骤 2：运行测试确认失败**

运行：
```powershell
backend\.venv\Scripts\pytest.exe backend\tests\boss\test_boss_config_and_health.py -v
```
预期：FAIL，报错 `ImportError: cannot import name 'BossConfig' from 'app.core.models'`。

- [ ] **步骤 3：更新 `backend/app/core/models.py`、`backend/app/core/schemas.py`、`backend/app/core/health_service.py`**

在 `backend/app/core/models.py` 末尾追加 `BossConfig` 与 `BossDeliveryLog`：
```python
class BossConfig(Base):
    __tablename__ = "boss_configs"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    default_resume_version_id: Mapped[int | None] = mapped_column(
        ForeignKey("resume_versions.id", ondelete="SET NULL"), nullable=True
    )
    mode: Mapped[str] = mapped_column(String(16), default="confirm")
    dry_run: Mapped[bool] = mapped_column(Boolean, default=True)
    score_threshold: Mapped[int] = mapped_column(Integer, default=75)
    delay_min_sec: Mapped[int] = mapped_column(Integer, default=18)
    delay_max_sec: Mapped[int] = mapped_column(Integer, default=42)
    daily_limit: Mapped[int] = mapped_column(Integer, default=60)
    blacklist_keywords_json: Mapped[str] = mapped_column(
        Text, default='["外包", "驻场", "人力", "劳务派遣", "培训机构"]'
    )
    inactive_hr_patterns_json: Mapped[str] = mapped_column(
        Text, default='["半年前活跃", "年前活跃", "3月前活跃", "近半年活跃"]'
    )
    greeting_template: Mapped[str] = mapped_column(
        Text,
        default="您好，我对贵司该岗位非常感兴趣，我的核心技术栈与项目经历高度契合，期待进一步沟通！",
    )
    extension_last_seen_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    extension_version: Mapped[str] = mapped_column(String(32), default="")
    extension_active_url: Mapped[str] = mapped_column(Text, default="")
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_utcnow, onupdate=_utcnow)


class BossDeliveryLog(Base):
    __tablename__ = "boss_delivery_logs"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    job_posting_id: Mapped[int | None] = mapped_column(
        ForeignKey("job_postings.id", ondelete="SET NULL"), nullable=True
    )
    application_id: Mapped[int | None] = mapped_column(
        ForeignKey("applications.id", ondelete="SET NULL"), nullable=True
    )
    external_job_id: Mapped[str] = mapped_column(String(128), default="")
    company: Mapped[str] = mapped_column(String(200), default="")
    title: Mapped[str] = mapped_column(String(200), default="")
    action: Mapped[str] = mapped_column(String(32), default="evaluated")
    score: Mapped[float | None] = mapped_column(Float, nullable=True)
    reason: Mapped[str] = mapped_column(Text, default="")
    greeting_text: Mapped[str] = mapped_column(Text, default="")
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_utcnow)
```

修改 `backend/app/core/schemas.py` 第 75 行：
```python
class JobPostingCreate(BaseModel):
    source: Literal["boss", "manual", "official", "referral"] = "manual"
```

更新 `backend/app/core/health_service.py`（保留已有 1~3 项检查并升级第 4 项）：
```python
from datetime import datetime, timezone
from pathlib import Path
import shutil
import sqlite3
import tempfile
import zipfile
from sqlalchemy import text
from sqlalchemy.orm import Session

from app.config import Settings
from app.core.models import BossConfig
from app.core.schemas import HealthCheckItem, SystemHealthOut


def _ensure_utc(dt: datetime | None) -> datetime | None:
    if dt is None:
        return None
    return dt if dt.tzinfo is not None else dt.replace(tzinfo=timezone.utc)
```
并将第 82~91 行 `# 4. Chrome Extension status` 替换为：
```python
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
```

- [ ] **步骤 4：创建 `backend/app/boss/__init__.py`、`backend/app/boss/schemas.py`、`backend/app/boss/service.py`（配置与心跳部分）与 `backend/app/boss/router.py`**

`backend/app/boss/__init__.py`：空文件或包 docstring `"""Boss delivery assistant and job application kanban module."""`。

`backend/app/boss/schemas.py`：
```python
from datetime import datetime
from typing import Literal
from pydantic import BaseModel, Field, model_validator

ApplicationStage = Literal["to_filter", "greeted", "chatting", "interviewing", "offer"]
ImageStatus = Literal["not_sent", "sent", "pending_hr_reply"]
BossDeliveryAction = Literal[
    "evaluated",
    "skipped",
    "dry_run",
    "greeted",
    "image_sent",
    "pending_hr_reply",
    "risk_paused",
    "error",
]
JobSource = Literal["boss", "manual", "official", "referral"]


class BossConfigOut(BaseModel):
    default_resume_version_id: int | None
    mode: Literal["confirm", "auto"]
    dry_run: bool
    score_threshold: int
    delay_min_sec: int
    delay_max_sec: int
    daily_limit: int
    blacklist_keywords: list[str]
    inactive_hr_patterns: list[str]
    greeting_template: str
    extension_connected: bool
    extension_last_seen_at: datetime | None
    extension_version: str
    extension_active_url: str
    daily_sent_count: int


class BossConfigUpdate(BaseModel):
    default_resume_version_id: int | None = None
    clear_default_resume: bool = False
    mode: Literal["confirm", "auto"] | None = None
    dry_run: bool | None = None
    score_threshold: int | None = Field(default=None, ge=0, le=100)
    delay_min_sec: int | None = Field(default=None, ge=3, le=300)
    delay_max_sec: int | None = Field(default=None, ge=3, le=600)
    daily_limit: int | None = Field(default=None, ge=1, le=200)
    blacklist_keywords: list[str] | None = None
    inactive_hr_patterns: list[str] | None = None
    greeting_template: str | None = None

    @model_validator(mode="after")
    def _validate_delay_range(self) -> "BossConfigUpdate":
        if (
            self.delay_min_sec is not None
            and self.delay_max_sec is not None
            and self.delay_min_sec > self.delay_max_sec
        ):
            raise ValueError("delay_min_sec 不能大于 delay_max_sec")
        return self


class BossHeartbeatRequest(BaseModel):
    extension_version: str = ""
    active_url: str = ""
    status: str = "ready"


class BossDeliveryLogOut(BaseModel):
    id: int
    job_posting_id: int | None
    application_id: int | None
    external_job_id: str
    company: str
    title: str
    action: str
    score: float | None
    reason: str
    greeting_text: str
    created_at: datetime


class BossStatusOut(BaseModel):
    connected: bool
    last_seen_at: datetime | None
    extension_version: str
    active_url: str
    daily_sent_count: int
    daily_limit: int
    recent_logs: list[BossDeliveryLogOut]


class BossEvaluateRequest(BaseModel):
    external_job_id: str | None = None
    company: str = Field(..., min_length=1)
    title: str = Field(..., min_length=1)
    salary_range: str = ""
    city: str = ""
    hr_name: str = ""
    hr_active_text: str = ""
    jd_text: str = Field(..., min_length=1)
    url: str = ""
    track: Literal["java_backend", "ai_app", "general"] = "java_backend"
    resume_version_id: int | None = None


class BossEvaluateOut(BaseModel):
    passed: bool
    blocked_reason: str
    duplicate: bool
    quota_exceeded: bool
    match_score: float
    missing_keywords: list[str]
    greeting: str
    reason: str
    job_posting_id: int
    application_id: int
    resume_version_id: int | None
    resume_version_name: str
    resume_image_ready: bool
    daily_sent_count: int
    daily_limit: int
    used_fallback: bool = False


class BossRecordActionRequest(BaseModel):
    job_posting_id: int | None = None
    application_id: int | None = None
    external_job_id: str = ""
    company: str = ""
    title: str = ""
    resume_version_id: int | None = None
    action: BossDeliveryAction
    score: float | None = None
    greeting_sent: str = ""
    image_status: ImageStatus | None = None
    reason: str = ""
    dry_run: bool = False


class BossRecordActionOut(BaseModel):
    ok: bool
    action: str
    application_id: int | None
    stage: str | None
    image_status: str | None
    daily_sent_count: int
    daily_limit: int


class ApplicationCardOut(BaseModel):
    id: int
    job_posting_id: int
    resume_version_id: int | None
    resume_version_name: str
    stage: str
    greeting_sent: str
    image_status: str
    interview_time: str
    review_notes: str
    updated_at: datetime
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


class KanbanFunnelOut(BaseModel):
    total: int
    to_filter: int
    greeted: int
    chatting: int
    interviewing: int
    offer: int
    reply_rate: float
    interview_rate: float
    offer_rate: float


class KanbanBoardOut(BaseModel):
    funnel: KanbanFunnelOut
    items: list[ApplicationCardOut]


class ApplicationCreate(BaseModel):
    job_posting_id: int | None = None
    source: JobSource = "official"
    external_job_id: str | None = None
    company: str | None = None
    title: str | None = None
    salary_range: str = ""
    city: str = ""
    hr_name: str = ""
    hr_active_text: str = ""
    jd_text: str = ""
    track: Literal["java_backend", "ai_app", "general"] = "java_backend"
    url: str = ""
    resume_version_id: int | None = None
    stage: ApplicationStage = "greeted"
    greeting_sent: str = ""
    image_status: ImageStatus = "not_sent"
    interview_time: str = ""
    review_notes: str = ""

    @model_validator(mode="after")
    def _validate_job_or_fields(self) -> "ApplicationCreate":
        if self.job_posting_id is None:
            if not (self.company or "").strip() or not (self.title or "").strip():
                raise ValueError("未指定 job_posting_id 时必须填写公司名称与岗位名称")
        return self


class ApplicationUpdate(BaseModel):
    stage: ApplicationStage | None = None
    resume_version_id: int | None = None
    clear_resume_version: bool = False
    greeting_sent: str | None = None
    image_status: ImageStatus | None = None
    interview_time: str | None = None
    review_notes: str | None = None
```

创建 `backend/app/boss/service.py` 先包含配置、心跳与状态函数（任务 2 直接在同一文件追加评估与动作函数）：
```python
from datetime import datetime, timezone
import json
from pathlib import Path
from fastapi import HTTPException
from sqlalchemy.orm import Session

from app.boss.schemas import (
    BossConfigOut,
    BossConfigUpdate,
    BossDeliveryLogOut,
    BossHeartbeatRequest,
    BossStatusOut,
)
from app.core.models import BossConfig, BossDeliveryLog, ResumeVersion


def _ensure_utc(dt: datetime | None) -> datetime | None:
    if dt is None:
        return None
    return dt if dt.tzinfo is not None else dt.replace(tzinfo=timezone.utc)


def _is_extension_connected(cfg: BossConfig) -> bool:
    last_seen = _ensure_utc(cfg.extension_last_seen_at)
    if last_seen is None:
        return False
    return (datetime.now(timezone.utc) - last_seen).total_seconds() <= 120


def _parse_str_list(raw: str | None, default: list[str]) -> list[str]:
    if not raw:
        return list(default)
    try:
        parsed = json.loads(raw)
        if isinstance(parsed, list):
            return [str(item).strip() for item in parsed if str(item).strip()]
    except json.JSONDecodeError:
        pass
    return list(default)


def get_or_create_boss_config(db: Session) -> BossConfig:
    cfg = db.query(BossConfig).first()
    if cfg is None:
        cfg = BossConfig()
        db.add(cfg)
        db.commit()
        db.refresh(cfg)
    return cfg


def count_today_real_greetings(db: Session) -> int:
    local_today = datetime.now().astimezone().date()
    rows = (
        db.query(BossDeliveryLog.created_at)
        .filter(BossDeliveryLog.action == "greeted")
        .all()
    )
    count = 0
    for (ts,) in rows:
        aware = _ensure_utc(ts)
        if aware is not None and aware.astimezone().date() == local_today:
            count += 1
    return count


def to_boss_log_out(row: BossDeliveryLog) -> BossDeliveryLogOut:
    return BossDeliveryLogOut(
        id=row.id,
        job_posting_id=row.job_posting_id,
        application_id=row.application_id,
        external_job_id=row.external_job_id,
        company=row.company,
        title=row.title,
        action=row.action,
        score=row.score,
        reason=row.reason,
        greeting_text=row.greeting_text,
        created_at=row.created_at,
    )


def to_boss_config_out(db: Session, cfg: BossConfig) -> BossConfigOut:
    return BossConfigOut(
        default_resume_version_id=cfg.default_resume_version_id,
        mode="auto" if cfg.mode == "auto" else "confirm",
        dry_run=bool(cfg.dry_run),
        score_threshold=cfg.score_threshold,
        delay_min_sec=cfg.delay_min_sec,
        delay_max_sec=cfg.delay_max_sec,
        daily_limit=cfg.daily_limit,
        blacklist_keywords=_parse_str_list(cfg.blacklist_keywords_json, []),
        inactive_hr_patterns=_parse_str_list(cfg.inactive_hr_patterns_json, []),
        greeting_template=cfg.greeting_template,
        extension_connected=_is_extension_connected(cfg),
        extension_last_seen_at=cfg.extension_last_seen_at,
        extension_version=cfg.extension_version or "",
        extension_active_url=cfg.extension_active_url or "",
        daily_sent_count=count_today_real_greetings(db),
    )


def update_boss_config(db: Session, payload: BossConfigUpdate) -> BossConfigOut:
    cfg = get_or_create_boss_config(db)
    if payload.clear_default_resume:
        cfg.default_resume_version_id = None
    elif payload.default_resume_version_id is not None:
        if db.get(ResumeVersion, payload.default_resume_version_id) is None:
            raise HTTPException(status_code=404, detail="指定的默认简历版本不存在")
        cfg.default_resume_version_id = payload.default_resume_version_id

    if payload.mode is not None:
        cfg.mode = payload.mode
    if payload.dry_run is not None:
        cfg.dry_run = payload.dry_run
    if payload.score_threshold is not None:
        cfg.score_threshold = payload.score_threshold

    next_min = payload.delay_min_sec if payload.delay_min_sec is not None else cfg.delay_min_sec
    next_max = payload.delay_max_sec if payload.delay_max_sec is not None else cfg.delay_max_sec
    if next_min > next_max:
        raise HTTPException(status_code=422, detail="最小延迟不能大于最大延迟")
    cfg.delay_min_sec = next_min
    cfg.delay_max_sec = next_max

    if payload.daily_limit is not None:
        cfg.daily_limit = payload.daily_limit
    if payload.blacklist_keywords is not None:
        cleaned = [kw.strip() for kw in payload.blacklist_keywords if kw.strip()]
        cfg.blacklist_keywords_json = json.dumps(cleaned, ensure_ascii=False)
    if payload.inactive_hr_patterns is not None:
        cleaned_hr = [kw.strip() for kw in payload.inactive_hr_patterns if kw.strip()]
        cfg.inactive_hr_patterns_json = json.dumps(cleaned_hr, ensure_ascii=False)
    if payload.greeting_template is not None:
        cfg.greeting_template = payload.greeting_template

    db.commit()
    db.refresh(cfg)
    return to_boss_config_out(db, cfg)


def record_heartbeat(db: Session, payload: BossHeartbeatRequest) -> BossStatusOut:
    cfg = get_or_create_boss_config(db)
    cfg.extension_last_seen_at = datetime.now(timezone.utc)
    if payload.extension_version:
        cfg.extension_version = payload.extension_version.strip()[:32]
    if payload.active_url:
        cfg.extension_active_url = payload.active_url.strip()
    db.commit()
    db.refresh(cfg)
    return get_boss_status(db)


def get_boss_status(db: Session, *, log_limit: int = 20) -> BossStatusOut:
    cfg = get_or_create_boss_config(db)
    logs = (
        db.query(BossDeliveryLog)
        .order_by(BossDeliveryLog.created_at.desc(), BossDeliveryLog.id.desc())
        .limit(log_limit)
        .all()
    )
    return BossStatusOut(
        connected=_is_extension_connected(cfg),
        last_seen_at=cfg.extension_last_seen_at,
        extension_version=cfg.extension_version or "",
        active_url=cfg.extension_active_url or "",
        daily_sent_count=count_today_real_greetings(db),
        daily_limit=cfg.daily_limit,
        recent_logs=[to_boss_log_out(row) for row in logs],
    )
```

创建 `backend/app/boss/router.py`（当前包含 `config` / `heartbeat` / `status` 路由）：
```python
from fastapi import APIRouter, Depends, Request
from sqlalchemy.orm import Session

from app.boss.schemas import BossConfigOut, BossConfigUpdate, BossHeartbeatRequest, BossStatusOut
from app.boss.service import (
    get_boss_status,
    get_or_create_boss_config,
    record_heartbeat,
    to_boss_config_out,
    update_boss_config,
)
from app.core.ai_service import build_ai_service


def _get_db(request: Request):
    session_local = request.app.state.session_local
    db = session_local()
    try:
        yield db
    finally:
        db.close()


def get_ai_service_dep(request: Request, db: Session = Depends(_get_db)):
    return build_ai_service(db, request.app.state.secret_box)


boss_router = APIRouter(prefix="/api/boss", tags=["boss"])


@boss_router.get("/config", response_model=BossConfigOut)
def api_get_boss_config(db: Session = Depends(_get_db)):
    cfg = get_or_create_boss_config(db)
    return to_boss_config_out(db, cfg)


@boss_router.put("/config", response_model=BossConfigOut)
def api_update_boss_config(payload: BossConfigUpdate, db: Session = Depends(_get_db)):
    return update_boss_config(db, payload)


@boss_router.post("/heartbeat", response_model=BossStatusOut)
def api_boss_heartbeat(payload: BossHeartbeatRequest, db: Session = Depends(_get_db)):
    return record_heartbeat(db, payload)


@boss_router.get("/status", response_model=BossStatusOut)
def api_boss_status(db: Session = Depends(_get_db)):
    return get_boss_status(db)
```

在 `backend/app/main.py` 引入 `boss_router` 并扩展 `CORSMiddleware`：
```python
from app.boss.router import boss_router
```
```python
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
    app.include_router(boss_router)
```

- [ ] **步骤 5：运行测试验证通过**

运行：
```powershell
backend\.venv\Scripts\pytest.exe backend\tests\boss\test_boss_config_and_health.py backend\tests\core\test_ai_and_health.py -v
```
预期：PASS（全部用例通过）。

- [ ] **步骤 6：Commit**

```powershell
git add backend/app/core/models.py backend/app/core/schemas.py backend/app/core/health_service.py backend/app/main.py backend/app/boss/__init__.py backend/app/boss/schemas.py backend/app/boss/service.py backend/app/boss/router.py backend/tests/boss/__init__.py backend/tests/boss/test_boss_config_and_health.py
git commit -m "feat(boss): add BossConfig/BossDeliveryLog models, extension heartbeat and CORS"
```

---

### 任务 2：后端 Boss 规则过滤、轻量模型评估打分、定制招呼语与动作记录

**文件：**
- 修改：`backend/app/boss/service.py`
- 修改：`backend/app/boss/router.py`
- 测试：`backend/tests/boss/test_boss_evaluate_and_actions.py`

- [ ] **步骤 1：编写失败测试 `backend/tests/boss/test_boss_evaluate_and_actions.py`**

```python
from datetime import datetime, timezone
import json

from app.boss.router import get_ai_service_dep
from app.core.ai_service import AIServiceError
from app.core.models import Application, BossDeliveryLog, JobPosting, Resume, ResumeVersion


class MockFastEvaluateAI:
    def __init__(self, *, score: float = 86, greeting: str = "", should_fail: bool = False):
        self.score = score
        self.greeting = greeting or "您好，我有高并发 Java 与 RAG 落地经验，非常期待沟通！"
        self.should_fail = should_fail
        self.calls: list[dict] = []

    async def chat_completion(
        self,
        messages,
        *,
        tier="primary",
        temperature=0.3,
        response_format=None,
    ):
        self.calls.append({"tier": tier, "messages": messages, "response_format": response_format})
        if self.should_fail:
            raise AIServiceError("upstream timeout")
        return json.dumps(
            {
                "match_score": self.score,
                "greeting": self.greeting,
                "reason": "Spring Boot 与 Redis 实战经验匹配",
            },
            ensure_ascii=False,
        )


def _seed_resume_version(db, *, image_path: str = "") -> ResumeVersion:
    resume = Resume(title="后端主简历", track="java_backend")
    db.add(resume)
    db.flush()
    structured = {
        "profile": {"name": "林宇", "title": "Java + AI 应用工程师"},
        "skills": [{"block_id": "s1", "text": "Java / Spring Boot / MySQL / Redis / Kafka"}],
        "projects": [
            {
                "block_id": "p1",
                "organization": "秒杀系统",
                "role": "核心后端",
                "bullets": [{"block_id": "p1_b1", "text": "使用 Redis Lua + Kafka 实现 8500 QPS"}],
            }
        ],
    }
    ver = ResumeVersion(
        resume_id=resume.id,
        version_name="Java 高并发版",
        render_mode="original_style",
        structured_json=json.dumps(structured, ensure_ascii=False),
        exported_image_path=image_path,
    )
    db.add(ver)
    db.commit()
    db.refresh(ver)
    return ver


async def test_evaluate_blacklist_inactive_hr_duplicate_and_quota(api_client, test_settings, tmp_path):
    from app.core.database import create_engine_and_sessionmaker, init_db

    app = api_client._transport.app
    mock_ai = MockFastEvaluateAI(score=88)
    app.dependency_overrides[get_ai_service_dep] = lambda: mock_ai

    img_file = tmp_path / "resume.png"
    img_file.write_bytes(b"\x89PNG\r\n\x1a\n")

    engine, session_local = create_engine_and_sessionmaker(test_settings.db_path)
    init_db(engine)
    db = session_local()
    try:
        ver = _seed_resume_version(db, image_path=str(img_file))
        vid = ver.id
    finally:
        db.close()
        engine.dispose()

    await api_client.put("/api/boss/config", json={"default_resume_version_id": vid, "score_threshold": 75, "daily_limit": 2})

    # 1. Blacklist hit short-circuits BEFORE calling LLM
    res_black = await api_client.post(
        "/api/boss/evaluate",
        json={
            "external_job_id": "boss-black-1",
            "company": "XX信息技术外包",
            "title": "Java 驻场开发",
            "hr_active_text": "刚刚活跃",
            "jd_text": "长期外包驻场开发 Java",
        },
    )
    assert res_black.status_code == 200
    assert res_black.json()["passed"] is False
    assert "黑名单" in res_black.json()["blocked_reason"]
    assert len(mock_ai.calls) == 0

    # 2. Inactive HR short-circuits BEFORE calling LLM
    res_inactive = await api_client.post(
        "/api/boss/evaluate",
        json={
            "external_job_id": "boss-inactive-1",
            "company": "米哈游",
            "title": "Java 开发",
            "hr_active_text": "半年前活跃",
            "jd_text": "负责服务端开发",
        },
    )
    assert res_inactive.status_code == 200
    assert res_inactive.json()["passed"] is False
    assert "活跃" in res_inactive.json()["blocked_reason"]
    assert len(mock_ai.calls) == 0

    # 3. Qualifying job invokes fast tier, detects missing_keywords, and marks resume_image_ready
    res_ok = await api_client.post(
        "/api/boss/evaluate",
        json={
            "external_job_id": "boss-ok-1",
            "company": "字节跳动",
            "title": "Java + AI 应用开发",
            "salary_range": "30-50K",
            "city": "北京",
            "hr_name": "张女士",
            "hr_active_text": "刚刚活跃",
            "jd_text": "熟悉 Java、Spring Boot、Redis、RAG、MCP 协议研发。",
            "url": "https://www.zhipin.com/job_detail/boss-ok-1.html",
        },
    )
    assert res_ok.status_code == 200
    ok_body = res_ok.json()
    assert ok_body["passed"] is True
    assert ok_body["match_score"] == 88
    assert "RAG" in ok_body["missing_keywords"]
    assert "MCP" in ok_body["missing_keywords"]
    assert ok_body["resume_image_ready"] is True
    assert len(mock_ai.calls) == 1
    assert mock_ai.calls[0]["tier"] == "fast"

    # 4. Dry-run action MUST NOT consume real quota or advance stage to greeted
    res_dry = await api_client.post(
        "/api/boss/record-action",
        json={
            "job_posting_id": ok_body["job_posting_id"],
            "application_id": ok_body["application_id"],
            "external_job_id": "boss-ok-1",
            "company": "字节跳动",
            "title": "Java + AI 应用开发",
            "resume_version_id": vid,
            "action": "dry_run",
            "score": 88,
            "greeting_sent": ok_body["greeting"],
            "reason": "Dry-Run 演练预览",
            "dry_run": True,
        },
    )
    assert res_dry.status_code == 200
    assert res_dry.json()["stage"] == "to_filter"
    assert res_dry.json()["daily_sent_count"] == 0

    # 5. Real greeted action advances stage & stores pending_hr_reply + increments daily count
    res_greet = await api_client.post(
        "/api/boss/record-action",
        json={
            "job_posting_id": ok_body["job_posting_id"],
            "application_id": ok_body["application_id"],
            "external_job_id": "boss-ok-1",
            "company": "字节跳动",
            "title": "Java + AI 应用开发",
            "resume_version_id": vid,
            "action": "greeted",
            "score": 88,
            "greeting_sent": ok_body["greeting"],
            "image_status": "pending_hr_reply",
            "dry_run": False,
        },
    )
    assert res_greet.status_code == 200
    assert res_greet.json()["stage"] == "greeted"
    assert res_greet.json()["image_status"] == "pending_hr_reply"
    assert res_greet.json()["daily_sent_count"] == 1

    # 6. Duplicate evaluation on already greeted external_job_id blocks without LLM call
    res_dup = await api_client.post(
        "/api/boss/evaluate",
        json={
            "external_job_id": "boss-ok-1",
            "company": "字节跳动",
            "title": "Java + AI 应用开发",
            "hr_active_text": "刚刚活跃",
            "jd_text": "熟悉 Java、Spring Boot、Redis",
        },
    )
    assert res_dup.status_code == 200
    assert res_dup.json()["passed"] is False
    assert res_dup.json()["duplicate"] is True
    assert len(mock_ai.calls) == 1

    # 7. Quota exhaustion blocks new job when daily_sent_count >= daily_limit (set limit=1)
    await api_client.put("/api/boss/config", json={"daily_limit": 1})
    res_quota = await api_client.post(
        "/api/boss/evaluate",
        json={
            "external_job_id": "boss-new-quota",
            "company": "小红书",
            "title": "AI 工程师",
            "hr_active_text": "今日活跃",
            "jd_text": "Python + RAG",
        },
    )
    assert res_quota.status_code == 200
    assert res_quota.json()["passed"] is False
    assert res_quota.json()["quota_exceeded"] is True


async def test_evaluate_ai_failure_uses_deterministic_fallback_and_logs(api_client):
    app = api_client._transport.app
    app.dependency_overrides[get_ai_service_dep] = lambda: MockFastEvaluateAI(should_fail=True)

    await api_client.put("/api/boss/config", json={"score_threshold": 40})
    res = await api_client.post(
        "/api/boss/evaluate",
        json={
            "external_job_id": "boss-fallback-1",
            "company": "腾讯",
            "title": "后端研发工程师",
            "hr_active_text": "刚刚活跃",
            "jd_text": "熟悉 Java、MySQL、Redis 服务端架构",
        },
    )
    assert res.status_code == 200
    body = res.json()
    assert body["used_fallback"] is True
    assert body["greeting"] != ""
    assert 0 <= body["match_score"] <= 100

    logs = await api_client.get("/api/boss/logs", params={"limit": 10})
    assert logs.status_code == 200
    assert len(logs.json()) >= 1
```

- [ ] **步骤 2：运行测试确认失败**

运行：
```powershell
backend\.venv\Scripts\pytest.exe backend\tests\boss\test_boss_evaluate_and_actions.py -v
```
预期：FAIL，报错 `404 Not Found`（`/api/boss/evaluate` 尚未实现）。

- [ ] **步骤 3：补齐 `backend/app/boss/service.py` 与 `backend/app/boss/router.py`**

在 `backend/app/boss/service.py` 中补充评估、规则检查、降级逻辑与动作记录函数：
```python
import re

from app.boss.schemas import (
    BossEvaluateRequest,
    BossEvaluateOut,
    BossRecordActionRequest,
    BossRecordActionOut,
)
from app.core.ai_service import AIServiceError
from app.core.job_service import upsert_job_posting
from app.core.models import Application, JobPosting
from app.core.schemas import JobPostingCreate
from app.resume.schemas import OriginalLayoutDocument, ResumeStructuredData
from app.resume.service import TECH_KEYWORDS


def _load_resume_blob_and_summary(version: ResumeVersion | None) -> tuple[str, str]:
    if version is None:
        return "", "暂无已上传简历（将使用通用求职描述）"

    parts: list[str] = [version.version_name]
    try:
        structured = ResumeStructuredData.model_validate(json.loads(version.structured_json or "{}"))
        parts.append(structured.profile.title)
        parts.append(structured.profile.summary)
        parts.extend(s.text for s in structured.skills)
        for exp in structured.experiences + structured.projects:
            parts.append(f"{exp.organization} {exp.role} {exp.tech_stack}")
            parts.extend(b.text for b in exp.bullets)
    except (json.JSONDecodeError, ValueError):
        pass

    try:
        raw_orig = json.loads(version.original_layout_json or "{}")
        if raw_orig and "source_type" in raw_orig:
            orig = OriginalLayoutDocument.model_validate(raw_orig)
            for page in orig.pages:
                for blk in page.blocks:
                    if not blk.hidden and blk.text.strip():
                        parts.append(blk.text.strip())
    except (json.JSONDecodeError, ValueError):
        pass

    blob = "\n".join(p for p in parts if p).strip()
    summary = blob[:1600] if blob else version.version_name
    return blob, summary


def _compute_missing_from_blob(resume_blob: str, jd_text: str) -> tuple[list[str], int, int]:
    resume_lower = resume_blob.lower()
    jd_lower = jd_text.lower()
    matched = 0
    total = 0
    missing: list[str] = []
    for kw in TECH_KEYWORDS:
        if kw.lower() in jd_lower:
            total += 1
            if kw.lower() in resume_lower:
                matched += 1
            else:
                missing.append(kw)
    return missing, matched, total


def _heuristic_score(matched: int, total: int, title: str, resume_blob: str) -> float:
    if total > 0:
        ratio = matched / total
        return round(min(92.0, 50.0 + ratio * 42.0), 1)
    overlap = 76.0 if ("java" in title.lower() and "java" in resume_blob.lower()) else 68.0
    return overlap


def _extract_json_object(raw: str) -> dict:
    text = raw.strip()
    fence = re.search(r"```(?:json)?\s*(\{.*\})\s*```", text, flags=re.DOTALL)
    if fence:
        text = fence.group(1)
    else:
        brace = re.search(r"\{.*\}", text, flags=re.DOTALL)
        if brace:
            text = brace.group(0)
    parsed = json.loads(text)
    if not isinstance(parsed, dict):
        raise ValueError("JSON root must be object")
    return parsed


def _resolve_resume_version(db: Session, requested_id: int | None, cfg: BossConfig) -> ResumeVersion | None:
    if requested_id is not None:
        v = db.get(ResumeVersion, requested_id)
        if v is not None:
            return v
    if cfg.default_resume_version_id is not None:
        v = db.get(ResumeVersion, cfg.default_resume_version_id)
        if v is not None:
            return v
    return db.query(ResumeVersion).order_by(ResumeVersion.updated_at.desc(), ResumeVersion.id.desc()).first()


def _ensure_application(db: Session, job_posting_id: int, resume_version_id: int | None) -> Application:
    app_row = (
        db.query(Application)
        .filter(Application.job_posting_id == job_posting_id)
        .order_by(Application.id.desc())
        .first()
    )
    if app_row is None:
        app_row = Application(
            job_posting_id=job_posting_id,
            resume_version_id=resume_version_id,
            stage="to_filter",
            image_status="not_sent",
        )
        db.add(app_row)
        db.commit()
        db.refresh(app_row)
    return app_row


def _write_delivery_log(
    db: Session,
    *,
    job_posting_id: int | None,
    application_id: int | None,
    external_job_id: str,
    company: str,
    title: str,
    action: str,
    score: float | None,
    reason: str,
    greeting_text: str,
) -> BossDeliveryLog:
    row = BossDeliveryLog(
        job_posting_id=job_posting_id,
        application_id=application_id,
        external_job_id=external_job_id,
        company=company,
        title=title,
        action=action,
        score=score,
        reason=reason,
        greeting_text=greeting_text,
    )
    db.add(row)
    db.commit()
    db.refresh(row)
    return row


async def evaluate_boss_job(
    db: Session,
    ai_service,
    payload: BossEvaluateRequest,
) -> BossEvaluateOut:
    cfg = get_or_create_boss_config(db)
    version = _resolve_resume_version(db, payload.resume_version_id, cfg)
    vid = version.id if version else None
    vname = version.version_name if version else "未选择简历版本"
    img_ready = bool(version and version.exported_image_path and Path(version.exported_image_path).exists())

    job = upsert_job_posting(
        db,
        JobPostingCreate(
            source="boss",
            external_job_id=payload.external_job_id,
            company=payload.company,
            title=payload.title,
            salary_range=payload.salary_range,
            city=payload.city,
            hr_name=payload.hr_name,
            hr_active_text=payload.hr_active_text,
            jd_text=payload.jd_text,
            track=payload.track,
            url=payload.url,
        ),
    )
    app_row = _ensure_application(db, job.id, vid)
    daily_sent = count_today_real_greetings(db)
    ext_id = job.external_job_id or ""

    def _blocked_result(*, reason: str, duplicate: bool = False, quota_exceeded: bool = False) -> BossEvaluateOut:
        _write_delivery_log(
            db,
            job_posting_id=job.id,
            application_id=app_row.id,
            external_job_id=ext_id,
            company=job.company,
            title=job.title,
            action="evaluated",
            score=0.0,
            reason=reason,
            greeting_text="",
        )
        return BossEvaluateOut(
            passed=False,
            blocked_reason=reason,
            duplicate=duplicate,
            quota_exceeded=quota_exceeded,
            match_score=0.0,
            missing_keywords=[],
            greeting="",
            reason=reason,
            job_posting_id=job.id,
            application_id=app_row.id,
            resume_version_id=vid,
            resume_version_name=vname,
            resume_image_ready=img_ready,
            daily_sent_count=daily_sent,
            daily_limit=cfg.daily_limit,
            used_fallback=False,
        )

    if app_row.stage != "to_filter":
        return _blocked_result(reason=f"该岗位已处于「{app_row.stage}」阶段，自动去重跳过", duplicate=True)

    if daily_sent >= cfg.daily_limit:
        return _blocked_result(
            reason=f"已达今日安全投递上限（{daily_sent}/{cfg.daily_limit}）",
            quota_exceeded=True,
        )

    blacklist = _parse_str_list(cfg.blacklist_keywords_json, [])
    haystack = f"{payload.company}\n{payload.title}\n{payload.jd_text}".lower()
    for kw in blacklist:
        if kw.lower() in haystack:
            return _blocked_result(reason=f"命中黑名单关键词「{kw}」")

    inactive_patterns = _parse_str_list(cfg.inactive_hr_patterns_json, [])
    hr_active_lower = (payload.hr_active_text or "").lower()
    for pat in inactive_patterns:
        if pat.lower() in hr_active_lower:
            return _blocked_result(reason=f"HR 长期未活跃（{payload.hr_active_text}）")

    resume_blob, resume_summary = _load_resume_blob_and_summary(version)
    missing_kw, matched_cnt, total_kw = _compute_missing_from_blob(resume_blob, payload.jd_text)

    used_fallback = False
    match_score = _heuristic_score(matched_cnt, total_kw, payload.title, resume_blob)
    greeting = cfg.greeting_template
    reason = "关键词启发式匹配"

    ai_cfg = getattr(ai_service, "config", None)
    ai_missing_base = ai_cfg is not None and not getattr(ai_cfg, "base_url", "").strip()
    if ai_missing_base:
        used_fallback = True
    else:
        prompt = (
            f"你是资深技术求职顾问。请结合候选人简历摘要与目标岗位 JD：\n"
            f"1. 给出 0~100 的岗位匹配分 match_score（数字）；\n"
            f"2. 用简体中文写一段 60~110 字诚恳专业的 Boss 直聘开场招呼语 greeting（突出与 JD 贴合的亮点，不夸大，可用参考模板：{cfg.greeting_template}）；\n"
            f"3. 用一句话概括评估理由 reason。\n"
            f"严格返回 JSON 对象：{{\"match_score\": 85, \"greeting\": \"...\", \"reason\": \"...\"}}\n\n"
            f"【岗位】{payload.company} · {payload.title}（{payload.salary_range} {payload.city}）\n"
            f"【HR】{payload.hr_name}（{payload.hr_active_text}）\n"
            f"【JD】\n{payload.jd_text[:1800]}\n\n"
            f"【简历摘要】\n{resume_summary}"
        )
        try:
            raw = await ai_service.chat_completion(
                [{"role": "user", "content": prompt}],
                tier="fast",
                temperature=0.3,
                response_format={"type": "json_object"},
            )
            parsed = _extract_json_object(raw)
            raw_score = float(parsed.get("match_score", match_score))
            match_score = round(max(0.0, min(100.0, raw_score)), 1)
            raw_greeting = str(parsed.get("greeting", "")).strip()
            if raw_greeting:
                greeting = raw_greeting
            raw_reason = str(parsed.get("reason", "")).strip()
            if raw_reason:
                reason = raw_reason
        except (AIServiceError, ValueError, TypeError, json.JSONDecodeError):
            used_fallback = True
            reason = f"AI 暂不可用，已降级为规则打分（匹配 {matched_cnt}/{total_kw} 项关键技术词）"

    job.match_score = match_score
    job.missing_keywords_json = json.dumps(missing_kw, ensure_ascii=False)
    db.commit()

    passed = match_score >= cfg.score_threshold
    blocked_reason = "" if passed else f"匹配分 {match_score} 低于设定阈值 {cfg.score_threshold}"
    _write_delivery_log(
        db,
        job_posting_id=job.id,
        application_id=app_row.id,
        external_job_id=ext_id,
        company=job.company,
        title=job.title,
        action="evaluated",
        score=match_score,
        reason=blocked_reason or reason,
        greeting_text=greeting,
    )
    return BossEvaluateOut(
        passed=passed,
        blocked_reason=blocked_reason,
        duplicate=False,
        quota_exceeded=False,
        match_score=match_score,
        missing_keywords=missing_kw,
        greeting=greeting,
        reason=reason,
        job_posting_id=job.id,
        application_id=app_row.id,
        resume_version_id=vid,
        resume_version_name=vname,
        resume_image_ready=img_ready,
        daily_sent_count=daily_sent,
        daily_limit=cfg.daily_limit,
        used_fallback=used_fallback,
    )


def record_boss_delivery_action(db: Session, payload: BossRecordActionRequest) -> BossRecordActionOut:
    cfg = get_or_create_boss_config(db)
    app_row: Application | None = None
    if payload.application_id is not None:
        app_row = db.get(Application, payload.application_id)
    elif payload.job_posting_id is not None:
        app_row = (
            db.query(Application)
            .filter(Application.job_posting_id == payload.job_posting_id)
            .order_by(Application.id.desc())
            .first()
        )
    elif payload.external_job_id.strip():
        job = db.query(JobPosting).filter(JobPosting.external_job_id == payload.external_job_id.strip()).first()
        if job is not None:
            app_row = (
                db.query(Application)
                .filter(Application.job_posting_id == job.id)
                .order_by(Application.id.desc())
                .first()
            )

    effective_action = "dry_run" if payload.dry_run and payload.action in ("greeted", "image_sent", "pending_hr_reply") else payload.action

    if app_row is not None and not payload.dry_run:
        if payload.resume_version_id is not None and db.get(ResumeVersion, payload.resume_version_id) is not None:
            app_row.resume_version_id = payload.resume_version_id
        if effective_action == "greeted":
            if app_row.stage == "to_filter":
                app_row.stage = "greeted"
            if payload.greeting_sent.strip():
                app_row.greeting_sent = payload.greeting_sent.strip()
            if payload.image_status is not None:
                app_row.image_status = payload.image_status
        elif effective_action == "image_sent":
            app_row.image_status = "sent"
        elif effective_action == "pending_hr_reply":
            app_row.image_status = "pending_hr_reply"
        db.commit()
        db.refresh(app_row)

    _write_delivery_log(
        db,
        job_posting_id=app_row.job_posting_id if app_row else payload.job_posting_id,
        application_id=app_row.id if app_row else payload.application_id,
        external_job_id=payload.external_job_id,
        company=payload.company,
        title=payload.title,
        action=effective_action,
        score=payload.score,
        reason=payload.reason,
        greeting_text=payload.greeting_sent,
    )

    return BossRecordActionOut(
        ok=True,
        action=effective_action,
        application_id=app_row.id if app_row else payload.application_id,
        stage=app_row.stage if app_row else None,
        image_status=app_row.image_status if app_row else payload.image_status,
        daily_sent_count=count_today_real_greetings(db),
        daily_limit=cfg.daily_limit,
    )


def list_boss_logs(db: Session, *, limit: int = 50) -> list[BossDeliveryLogOut]:
    rows = (
        db.query(BossDeliveryLog)
        .order_by(BossDeliveryLog.created_at.desc(), BossDeliveryLog.id.desc())
        .limit(max(1, min(limit, 200)))
        .all()
    )
    return [to_boss_log_out(row) for row in rows]
```

在 `backend/app/boss/router.py` 新增 `/evaluate`、`/record-action`、`/logs`：
```python
@boss_router.post("/evaluate", response_model=BossEvaluateOut)
async def api_evaluate_boss_job(
    payload: BossEvaluateRequest,
    db: Session = Depends(_get_db),
    ai_service=Depends(get_ai_service_dep),
):
    return await evaluate_boss_job(db, ai_service, payload)


@boss_router.post("/record-action", response_model=BossRecordActionOut)
def api_record_boss_action(payload: BossRecordActionRequest, db: Session = Depends(_get_db)):
    return record_boss_delivery_action(db, payload)


@boss_router.get("/logs", response_model=list[BossDeliveryLogOut])
def api_list_boss_logs(limit: int = 50, db: Session = Depends(_get_db)):
    return list_boss_logs(db, limit=limit)
```

- [ ] **步骤 4：运行测试验证通过**

运行：
```powershell
backend\.venv\Scripts\pytest.exe backend\tests\boss\test_boss_evaluate_and_actions.py -v
```
预期：PASS。

- [ ] **步骤 5：Commit**

```powershell
git add backend/app/boss/service.py backend/app/boss/router.py backend/tests/boss/test_boss_evaluate_and_actions.py
git commit -m "feat(boss): add rule engine, fast-model scoring fallback and delivery action logs"
```


---

### 任务 3：后端五列求职进度看板与转化漏斗 API（`/api/kanban/*`）

**文件：**
- 创建：`backend/app/boss/kanban_service.py`
- 修改：`backend/app/boss/router.py`
- 修改：`backend/app/main.py`
- 测试：`backend/tests/boss/test_kanban_api.py`

- [ ] **步骤 1：编写失败测试 `backend/tests/boss/test_kanban_api.py`**

```python
import json
from app.core.models import JobPosting, Resume, ResumeVersion


async def test_kanban_board_funnel_manual_create_stage_transition_and_delete(api_client, test_settings):
    from app.core.database import create_engine_and_sessionmaker, init_db

    engine, session_local = create_engine_and_sessionmaker(test_settings.db_path)
    init_db(engine)
    db = session_local()
    try:
        r = Resume(title="默认简历", track="java_backend")
        db.add(r)
        db.flush()
        v = ResumeVersion(resume_id=r.id, version_name="Java 社招版", render_mode="original_style")
        db.add(v)
        j = JobPosting(
            source="boss",
            external_job_id="boss-k-1",
            company="美团",
            title="后端工程师",
            salary_range="25-40K",
            city="北京",
            jd_text="Java + MySQL",
            track="java_backend",
            match_score=84.0,
            missing_keywords_json=json.dumps(["Kafka"]),
        )
        db.add(j)
        db.commit()
        vid, existing_jid = v.id, j.id
    finally:
        db.close()
        engine.dispose()

    # 1. Create application bound to existing Boss job
    c1 = await api_client.post(
        "/api/kanban/applications",
        json={
            "job_posting_id": existing_jid,
            "resume_version_id": vid,
            "stage": "greeted",
            "greeting_sent": "您好，希望沟通后端岗位",
            "image_status": "pending_hr_reply",
        },
    )
    assert c1.status_code == 201
    app1_id = c1.json()["id"]
    assert c1.json()["resume_version_name"] == "Java 社招版"
    assert c1.json()["missing_keywords"] == ["Kafka"]

    # 2. Manual create official-site referral job + application in one call
    c2 = await api_client.post(
        "/api/kanban/applications",
        json={
            "source": "referral",
            "company": "阿里巴巴",
            "title": "AI 应用研发工程师",
            "salary_range": "35-55K",
            "city": "杭州",
            "jd_text": "Python + RAG + Agent + LangGraph",
            "track": "ai_app",
            "stage": "interviewing",
            "image_status": "sent",
            "interview_time": "2026-11-28 14:30",
            "review_notes": "一面准备 RAG 召回优化细节",
        },
    )
    assert c2.status_code == 201
    app2_id = c2.json()["id"]
    assert c2.json()["source"] == "referral"

    # 3. Board returns accurate funnel rates & filter works
    board = await api_client.get("/api/kanban/board")
    assert board.status_code == 200
    b_data = board.json()
    funnel = b_data["funnel"]
    assert funnel["total"] == 2
    assert funnel["greeted"] == 1
    assert funnel["interviewing"] == 1
    # Replied+ (chatting + interviewing + offer) out of active delivered (greeted + chatting + interviewing + offer) = 1/2 = 50.0%
    assert funnel["reply_rate"] == 50.0
    assert funnel["interview_rate"] == 50.0
    assert funnel["offer_rate"] == 0.0

    filtered = await api_client.get("/api/kanban/board", params={"source": "referral", "q": "阿里"})
    assert filtered.status_code == 200
    assert len(filtered.json()["items"]) == 1
    assert filtered.json()["items"][0]["id"] == app2_id

    # 4. Patch card stage, image_status, interview_time & review_notes
    patched = await api_client.patch(
        f"/api/kanban/applications/{app1_id}",
        json={
            "stage": "offer",
            "image_status": "sent",
            "interview_time": "2026-12-01 10:00",
            "review_notes": "已口头 Offer",
        },
    )
    assert patched.status_code == 200
    assert patched.json()["stage"] == "offer"
    assert patched.json()["image_status"] == "sent"

    # 5. Delete & 404 check
    del_res = await api_client.delete(f"/api/kanban/applications/{app1_id}")
    assert del_res.status_code == 204
    missing_patch = await api_client.patch(f"/api/kanban/applications/{app1_id}", json={"stage": "offer"})
    assert missing_patch.status_code == 404
```

- [ ] **步骤 2：运行测试确认失败**

运行：
```powershell
backend\.venv\Scripts\pytest.exe backend\tests\boss\test_kanban_api.py -v
```
预期：FAIL，报错 `404 Not Found`。

- [ ] **步骤 3：创建 `backend/app/boss/kanban_service.py` 并更新 `router.py` 与 `main.py`**

写入 `backend/app/boss/kanban_service.py`：
```python
import json
from fastapi import HTTPException
from sqlalchemy.orm import Session

from app.boss.schemas import (
    ApplicationCardOut,
    ApplicationCreate,
    ApplicationUpdate,
    KanbanBoardOut,
    KanbanFunnelOut,
)
from app.core.job_service import upsert_job_posting
from app.core.models import Application, JobPosting, ResumeVersion
from app.core.schemas import JobPostingCreate


def _parse_missing(raw: str | None) -> list[str]:
    if not raw:
        return []
    try:
        parsed = json.loads(raw)
        return [str(x) for x in parsed] if isinstance(parsed, list) else []
    except json.JSONDecodeError:
        return []


def _to_card_out(db: Session, app_row: Application, job: JobPosting) -> ApplicationCardOut:
    resume_name = ""
    if app_row.resume_version_id is not None:
        rv = db.get(ResumeVersion, app_row.resume_version_id)
        if rv is not None:
            resume_name = rv.version_name
    return ApplicationCardOut(
        id=app_row.id,
        job_posting_id=job.id,
        resume_version_id=app_row.resume_version_id,
        resume_version_name=resume_name,
        stage=app_row.stage,
        greeting_sent=app_row.greeting_sent or "",
        image_status=app_row.image_status or "not_sent",
        interview_time=app_row.interview_time or "",
        review_notes=app_row.review_notes or "",
        updated_at=app_row.updated_at,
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
        missing_keywords=_parse_missing(job.missing_keywords_json),
        url=job.url,
    )


def _compute_funnel(items: list[ApplicationCardOut]) -> KanbanFunnelOut:
    counts = {
        "to_filter": 0,
        "greeted": 0,
        "chatting": 0,
        "interviewing": 0,
        "offer": 0,
    }
    for item in items:
        if item.stage in counts:
            counts[item.stage] += 1

    delivered = counts["greeted"] + counts["chatting"] + counts["interviewing"] + counts["offer"]
    replied = counts["chatting"] + counts["interviewing"] + counts["offer"]
    interviewed = counts["interviewing"] + counts["offer"]
    offers = counts["offer"]

    def _pct(num: int, den: int) -> float:
        return round((num / den) * 100.0, 1) if den > 0 else 0.0

    return KanbanFunnelOut(
        total=len(items),
        to_filter=counts["to_filter"],
        greeted=counts["greeted"],
        chatting=counts["chatting"],
        interviewing=counts["interviewing"],
        offer=counts["offer"],
        reply_rate=_pct(replied, delivered),
        interview_rate=_pct(interviewed, delivered),
        offer_rate=_pct(offers, delivered),
    )


def list_kanban_board(
    db: Session, *, source: str | None = None, query: str | None = None
) -> KanbanBoardOut:
    all_rows = (
        db.query(Application, JobPosting)
        .join(JobPosting, Application.job_posting_id == JobPosting.id)
        .order_by(Application.updated_at.desc(), Application.id.desc())
        .all()
    )
    all_cards = [_to_card_out(db, app_row, job) for app_row, job in all_rows]
    funnel = _compute_funnel(all_cards)

    src_filter = (source or "").strip().lower()
    q_filter = (query or "").strip().lower()
    filtered = all_cards
    if src_filter and src_filter != "all":
        filtered = [c for c in filtered if c.source.lower() == src_filter]
    if q_filter:
        filtered = [
            c
            for c in filtered
            if q_filter in c.company.lower()
            or q_filter in c.title.lower()
            or q_filter in c.city.lower()
            or q_filter in c.review_notes.lower()
        ]
    return KanbanBoardOut(funnel=funnel, items=filtered)


def create_kanban_application(db: Session, payload: ApplicationCreate) -> ApplicationCardOut:
    if payload.resume_version_id is not None and db.get(ResumeVersion, payload.resume_version_id) is None:
        raise HTTPException(status_code=404, detail="指定的简历版本不存在")

    if payload.job_posting_id is not None:
        job = db.get(JobPosting, payload.job_posting_id)
        if job is None:
            raise HTTPException(status_code=404, detail="关联的岗位 JD 不存在")
    else:
        job = upsert_job_posting(
            db,
            JobPostingCreate(
                source=payload.source,
                external_job_id=payload.external_job_id,
                company=(payload.company or "").strip(),
                title=(payload.title or "").strip(),
                salary_range=payload.salary_range,
                city=payload.city,
                hr_name=payload.hr_name,
                hr_active_text=payload.hr_active_text,
                jd_text=payload.jd_text.strip() or f"{payload.company} · {payload.title}",
                track=payload.track,
                url=payload.url,
            ),
        )

    app_row = (
        db.query(Application)
        .filter(Application.job_posting_id == job.id)
        .order_by(Application.id.desc())
        .first()
    )
    if app_row is None:
        app_row = Application(
            job_posting_id=job.id,
            resume_version_id=payload.resume_version_id,
            stage=payload.stage,
            greeting_sent=payload.greeting_sent,
            image_status=payload.image_status,
            interview_time=payload.interview_time,
            review_notes=payload.review_notes,
        )
        db.add(app_row)
    else:
        app_row.resume_version_id = payload.resume_version_id
        app_row.stage = payload.stage
        app_row.greeting_sent = payload.greeting_sent
        app_row.image_status = payload.image_status
        app_row.interview_time = payload.interview_time
        app_row.review_notes = payload.review_notes
    db.commit()
    db.refresh(app_row)
    return _to_card_out(db, app_row, job)


def update_kanban_application(
    db: Session, application_id: int, payload: ApplicationUpdate
) -> ApplicationCardOut:
    app_row = db.get(Application, application_id)
    if app_row is None:
        raise HTTPException(status_code=404, detail="投递记录不存在")
    job = db.get(JobPosting, app_row.job_posting_id)
    if job is None:
        raise HTTPException(status_code=404, detail="关联岗位不存在")

    if payload.clear_resume_version:
        app_row.resume_version_id = None
    elif payload.resume_version_id is not None:
        if db.get(ResumeVersion, payload.resume_version_id) is None:
            raise HTTPException(status_code=404, detail="指定的简历版本不存在")
        app_row.resume_version_id = payload.resume_version_id

    if payload.stage is not None:
        app_row.stage = payload.stage
    if payload.greeting_sent is not None:
        app_row.greeting_sent = payload.greeting_sent
    if payload.image_status is not None:
        app_row.image_status = payload.image_status
    if payload.interview_time is not None:
        app_row.interview_time = payload.interview_time
    if payload.review_notes is not None:
        app_row.review_notes = payload.review_notes

    db.commit()
    db.refresh(app_row)
    return _to_card_out(db, app_row, job)


def delete_kanban_application(db: Session, application_id: int) -> None:
    app_row = db.get(Application, application_id)
    if app_row is None:
        raise HTTPException(status_code=404, detail="投递记录不存在")
    db.delete(app_row)
    db.commit()
```

在 `backend/app/boss/router.py` 新增 `kanban_router`：
```python
from fastapi import Response, status

from app.boss.kanban_service import (
    create_kanban_application,
    delete_kanban_application,
    list_kanban_board,
    update_kanban_application,
)
from app.boss.schemas import ApplicationCardOut, ApplicationCreate, ApplicationUpdate, KanbanBoardOut

kanban_router = APIRouter(prefix="/api/kanban", tags=["kanban"])


@kanban_router.get("/board", response_model=KanbanBoardOut)
def api_get_kanban_board(source: str | None = None, q: str | None = None, db: Session = Depends(_get_db)):
    return list_kanban_board(db, source=source, query=q)


@kanban_router.post("/applications", response_model=ApplicationCardOut, status_code=status.HTTP_201_CREATED)
def api_create_kanban_application(payload: ApplicationCreate, db: Session = Depends(_get_db)):
    return create_kanban_application(db, payload)


@kanban_router.patch("/applications/{application_id}", response_model=ApplicationCardOut)
def api_update_kanban_application(
    application_id: int, payload: ApplicationUpdate, db: Session = Depends(_get_db)
):
    return update_kanban_application(db, application_id, payload)


@kanban_router.delete("/applications/{application_id}", status_code=status.HTTP_204_NO_CONTENT)
def api_delete_kanban_application(application_id: int, db: Session = Depends(_get_db)):
    delete_kanban_application(db, application_id)
    return Response(status_code=status.HTTP_204_NO_CONTENT)
```

在 `backend/app/main.py` 挂载 `kanban_router`：
```python
from app.boss.router import boss_router, kanban_router
```
```python
    app.include_router(boss_router)
    app.include_router(kanban_router)
```

- [ ] **步骤 4：运行测试验证通过**

运行：
```powershell
backend\.venv\Scripts\pytest.exe backend\tests\boss -v
```
预期：PASS（`boss` 目录下全部测试通过）。

- [ ] **步骤 5：Commit**

```powershell
git add backend/app/boss/kanban_service.py backend/app/boss/router.py backend/app/main.py backend/tests/boss/test_kanban_api.py
git commit -m "feat(kanban): add 5-stage application board and conversion funnel API"
```

---

### 任务 4：Chrome Manifest V3 Side Panel 原生官网助手扩展（`chrome-extension/`）

**文件：**
- 创建：`chrome-extension/manifest.json`
- 创建：`chrome-extension/selectors.js`
- 创建：`chrome-extension/background.js`
- 创建：`chrome-extension/content.js`
- 创建：`chrome-extension/sidepanel.html`
- 创建：`chrome-extension/sidepanel.css`
- 创建：`chrome-extension/sidepanel.js`
- 创建：`chrome-extension/README.md`
- 测试：`chrome-extension/tests/selectors.test.mjs`

- [ ] **步骤 1：编写失败测试 `chrome-extension/tests/selectors.test.mjs` 与模块配置校验**

```javascript
import assert from "node:assert/strict";
import { createRequire } from "node:module";
import test from "node:test";

const require = createRequire(import.meta.url);
const {
  BOSS_SELECTORS,
  computeSafeDelayMs,
  detectRiskState,
  extractJobIdFromUrl,
} = require("../selectors.js");

test("extractJobIdFromUrl parses zhipin job detail URLs cleanly", () => {
  assert.equal(
    extractJobIdFromUrl("https://www.zhipin.com/job_detail/abc123XYZ.html?ka=search_list"),
    "abc123XYZ"
  );
  assert.equal(
    extractJobIdFromUrl("https://www.zhipin.com/web/geek/job?jobId=job_998"),
    "job_998"
  );
  assert.equal(extractJobIdFromUrl(""), "");
});

test("detectRiskState triggers circuit-breaker on captcha URLs, modals, or login walls", () => {
  assert.deepEqual(
    detectRiskState({
      url: "https://www.zhipin.com/web/user/safe/verify-slider",
      title: "安全验证",
      bodyText: "请拖动滑块完成验证",
      visibleSelectors: [],
    }),
    { riskPaused: true, reason: "检测到 Boss 直聘安全校验或登录页面，请先在左侧原网页手动完成验证" }
  );

  assert.equal(
    detectRiskState({
      url: "https://www.zhipin.com/web/geek/job?query=Java",
      title: "Boss直聘",
      bodyText: "正常职位列表",
      visibleSelectors: [".geetest_panel"],
    }).riskPaused,
    true
  );

  assert.deepEqual(
    detectRiskState({
      url: "https://www.zhipin.com/web/geek/job?query=Java",
      title: "Java-BOSS直聘",
      bodyText: "后端开发工程师 25-40K",
      visibleSelectors: [],
    }),
    { riskPaused: false, reason: "" }
  );
});

test("computeSafeDelayMs stays bounded within [minSec, maxSec] and BOSS_SELECTORS defines image/greet selectors", () => {
  for (let i = 0; i < 20; i += 1) {
    const ms = computeSafeDelayMs(18, 42);
    assert.ok(ms >= 18000 && ms <= 42000);
  }
  assert.ok(Array.isArray(BOSS_SELECTORS.jobCards) && BOSS_SELECTORS.jobCards.length >= 2);
  assert.ok(Array.isArray(BOSS_SELECTORS.greetButtons) && BOSS_SELECTORS.greetButtons.length >= 2);
  assert.ok(Array.isArray(BOSS_SELECTORS.chatImageInputs) && BOSS_SELECTORS.chatImageInputs.length >= 2);
});
```

- [ ] **步骤 2：运行 Node 测试确认失败**

运行：
```powershell
node --test chrome-extension\tests\selectors.test.mjs
```
预期：FAIL，报错 `Cannot find module '../selectors.js'`。

- [ ] **步骤 3：创建 `chrome-extension/manifest.json` 与 `chrome-extension/selectors.js`**

写入 `chrome-extension/manifest.json`：
```json
{
  "manifest_version": 3,
  "name": "OfferPilot · Boss直聘投递助手",
  "version": "0.3.0",
  "description": "附着于真实 Boss直聘官网标签页的 Chrome Side Panel 投递助手（规则过滤 + AI 匹配打招呼 + 高清长图 + 防风控熔断）",
  "permissions": [
    "sidePanel",
    "activeTab",
    "tabs",
    "storage",
    "scripting"
  ],
  "host_permissions": [
    "https://www.zhipin.com/*",
    "http://127.0.0.1:8000/*",
    "http://localhost:8000/*"
  ],
  "background": {
    "service_worker": "background.js"
  },
  "side_panel": {
    "default_path": "sidepanel.html"
  },
  "action": {
    "default_title": "打开 OfferPilot Boss投递助手"
  },
  "content_scripts": [
    {
      "matches": [
        "https://www.zhipin.com/*"
      ],
      "js": [
        "selectors.js",
        "content.js"
      ],
      "run_at": "document_idle"
    }
  ]
}
```

写入 `chrome-extension/selectors.js`（兼容 MV3 classic script 与 CommonJS `require` 测试）：
```javascript
(function initOfferPilotSelectors(globalScope) {
  const BOSS_SELECTORS = {
    jobCards: [
      ".job-card-wrapper",
      ".job-list-box .job-card-body",
      ".recommend-job-card",
      "li.job-card-wrapper"
    ],
    cardTitle: [
      ".job-name",
      ".job-title .name",
      ".job-title",
      "a[href*='/job_detail/']"
    ],
    cardCompany: [
      ".company-name a",
      ".company-name",
      ".boss-info .company-name",
      ".company-text .name"
    ],
    cardSalary: [
      ".salary",
      ".job-limit .red",
      ".job-salary"
    ],
    cardCity: [
      ".job-area",
      ".job-area-wrapper",
      ".company-location"
    ],
    cardHrName: [
      ".info-public",
      ".boss-name",
      ".recruiter-name"
    ],
    detailContainer: [
      ".job-detail-box",
      ".job-detail-section",
      ".detail-content-wrap"
    ],
    detailJdText: [
      ".job-detail-body .job-sec-text",
      ".job-detail-box .job-sec-text",
      ".job-sec-text",
      ".job-detail-section .desc"
    ],
    detailHrActive: [
      ".boss-active-time",
      ".boss-online-tag",
      ".job-boss-info .active-time",
      ".boss-info-attr"
    ],
    greetButtons: [
      "a.btn-startchat",
      "button.btn-startchat",
      ".job-detail-box a[ka*='startchat']",
      ".op-btn-chat"
    ],
    chatInput: [
      "div.chat-input[contenteditable='true']",
      "#chat-input[contenteditable='true']",
      ".chat-editor textarea",
      "textarea.input-area"
    ],
    chatSendButton: [
      "button.btn-send",
      ".chat-op .btn-send",
      "button[type='submit'].send-btn"
    ],
    chatImageInputs: [
      "input[type='file'][accept*='image']",
      ".chat-tools input[type='file']",
      ".toolbar-box input[type='file']"
    ],
    riskPopups: [
      ".geetest_panel",
      ".geetest_wind",
      ".verify-slider",
      ".captcha-box",
      "#captcha-wrapper"
    ]
  };

  function extractJobIdFromUrl(url) {
    if (!url || typeof url !== "string") {
      return "";
    }
    const detailMatch = url.match(/\/job_detail\/([A-Za-z0-9_~-]+)(?:\.html)?/);
    if (detailMatch) {
      return detailMatch[1];
    }
    try {
      const parsed = new URL(url, "https://www.zhipin.com");
      return (
        parsed.searchParams.get("jobId") ||
        parsed.searchParams.get("encryptJobId") ||
        parsed.searchParams.get("lid") ||
        ""
      );
    } catch {
      return "";
    }
  }

  function detectRiskState({ url = "", title = "", bodyText = "", visibleSelectors = [] } = {}) {
    const lowerUrl = String(url).toLowerCase();
    const textBlob = `${title}\n${bodyText}`.slice(0, 4000);
    if (
      lowerUrl.includes("/safe/verify") ||
      lowerUrl.includes("/verify-slider") ||
      lowerUrl.includes("/web/user/login") ||
      lowerUrl.includes("/captcha")
    ) {
      return {
        riskPaused: true,
        reason: "检测到 Boss 直聘安全校验或登录页面，请先在左侧原网页手动完成验证",
      };
    }

    if (Array.isArray(visibleSelectors) && visibleSelectors.length > 0) {
      return {
        riskPaused: true,
        reason: `检测到可见人机验证弹窗（${visibleSelectors[0]}），队列已安全熔断暂停`,
      };
    }

    const riskKeywords = ["拖动滑块", "完成安全验证", "异常访问", "请先登录后查看"];
    for (const kw of riskKeywords) {
      if (textBlob.includes(kw)) {
        return {
          riskPaused: true,
          reason: `页面出现风控提示「${kw}」，队列已安全熔断暂停`,
        };
      }
    }

    return { riskPaused: false, reason: "" };
  }

  function computeSafeDelayMs(minSec = 18, maxSec = 42) {
    const lo = Math.max(3, Number(minSec) || 18);
    const hi = Math.max(lo, Number(maxSec) || 42);
    const sec = lo + Math.random() * (hi - lo);
    return Math.round(sec * 1000);
  }

  const exported = {
    BOSS_SELECTORS,
    extractJobIdFromUrl,
    detectRiskState,
    computeSafeDelayMs,
  };

  globalScope.OfferPilotSelectors = exported;
  if (typeof module !== "undefined" && module.exports) {
    module.exports = exported;
  }
})(typeof globalThis !== "undefined" ? globalThis : window);
```

- [ ] **步骤 4：运行 Node 测试验证 `selectors.js` 通过**

运行：
```powershell
node --test chrome-extension\tests\selectors.test.mjs
```
预期：PASS（3 passed）。

- [ ] **步骤 5：创建 `chrome-extension/background.js` 与 `chrome-extension/content.js`**

写入 `chrome-extension/background.js`：
```javascript
const DEFAULT_API_BASE = "http://127.0.0.1:8000";
const EXT_VERSION = chrome.runtime.getManifest().version;

async function getApiBase() {
  const stored = await chrome.storage.local.get(["apiBase"]);
  return (stored.apiBase || DEFAULT_API_BASE).replace(/\/+$/, "");
}

async function sendHeartbeat() {
  try {
    const apiBase = await getApiBase();
    const tabs = await chrome.tabs.query({ active: true, lastFocusedWindow: true });
    const activeUrl = tabs[0]?.url || "";
    await fetch(`${apiBase}/api/boss/heartbeat`, {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({
        extension_version: EXT_VERSION,
        active_url: activeUrl,
        status: "ready",
      }),
    });
  } catch {
    // Local backend may not be running yet; sidepanel handles offline banner cleanly.
  }
}

chrome.runtime.onInstalled.addListener(() => {
  if (chrome.sidePanel?.setPanelBehavior) {
    chrome.sidePanel.setPanelBehavior({ openPanelOnActionClick: true }).catch(() => {});
  }
  void sendHeartbeat();
});

chrome.runtime.onStartup.addListener(() => {
  if (chrome.sidePanel?.setPanelBehavior) {
    chrome.sidePanel.setPanelBehavior({ openPanelOnActionClick: true }).catch(() => {});
  }
  void sendHeartbeat();
});

setInterval(() => {
  void sendHeartbeat();
}, 45000);

chrome.runtime.onMessage.addListener((message, _sender, sendResponse) => {
  if (message?.type === "FETCH_RESUME_PNG") {
    (async () => {
      try {
        const apiBase = await getApiBase();
        const resp = await fetch(`${apiBase}/api/resume/versions/${message.versionId}/download/png`);
        if (!resp.ok) {
          sendResponse({ ok: false, error: `HTTP ${resp.status}` });
          return;
        }
        const buf = await resp.arrayBuffer();
        const bytes = new Uint8Array(buf);
        let binary = "";
        for (let i = 0; i < bytes.byteLength; i += 1) {
          binary += String.fromCharCode(bytes[i]);
        }
        sendResponse({
          ok: true,
          base64: btoa(binary),
          filename: message.filename || "resume.png",
        });
      } catch (err) {
        sendResponse({ ok: false, error: String(err) });
      }
    })();
    return true;
  }

  if (message?.type === "PING_HEARTBEAT") {
    void sendHeartbeat().then(() => sendResponse({ ok: true }));
    return true;
  }

  return false;
});
```

写入 `chrome-extension/content.js`：
```javascript
(() => {
  const { BOSS_SELECTORS, detectRiskState, extractJobIdFromUrl } = window.OfferPilotSelectors;

  function queryFirst(root, selectors) {
    if (!root) return null;
    for (const sel of selectors) {
      const el = root.querySelector(sel);
      if (el) return el;
    }
    return null;
  }

  function queryAllFirstMatch(selectors) {
    for (const sel of selectors) {
      const list = Array.from(document.querySelectorAll(sel));
      if (list.length > 0) return list;
    }
    return [];
  }

  function isElementVisible(el) {
    if (!el) return false;
    const style = window.getComputedStyle(el);
    if (style.display === "none" || style.visibility === "hidden" || Number(style.opacity) === 0) {
      return false;
    }
    const rect = el.getBoundingClientRect();
    return rect.width > 0 && rect.height > 0;
  }

  function inspectRisk() {
    const visibleSelectors = BOSS_SELECTORS.riskPopups.filter((sel) =>
      isElementVisible(document.querySelector(sel))
    );
    const bodyText = document.body?.innerText || "";
    return detectRiskState({
      url: window.location.href,
      title: document.title,
      bodyText,
      visibleSelectors,
    });
  }

  function sleep(ms) {
    return new Promise((resolve) => setTimeout(resolve, ms));
  }

  function scanJobs() {
    const risk = inspectRisk();
    if (risk.riskPaused) {
      return { ok: false, ...risk, jobs: [] };
    }
    const cards = queryAllFirstMatch(BOSS_SELECTORS.jobCards);
    if (cards.length === 0) {
      return {
        ok: false,
        riskPaused: false,
        jobs: [],
        error: "未检测到 Boss 职位列表卡片，请确认当前停留在职位搜索/推荐列表页",
      };
    }

    const jobs = cards.map((card, index) => {
      const titleEl = queryFirst(card, BOSS_SELECTORS.cardTitle);
      const companyEl = queryFirst(card, BOSS_SELECTORS.cardCompany);
      const salaryEl = queryFirst(card, BOSS_SELECTORS.cardSalary);
      const cityEl = queryFirst(card, BOSS_SELECTORS.cardCity);
      const hrEl = queryFirst(card, BOSS_SELECTORS.cardHrName);
      const linkEl = card.querySelector("a[href*='/job_detail/']") || titleEl;
      const href = linkEl?.getAttribute("href") || "";
      const url = href ? new URL(href, window.location.origin).toString() : window.location.href;
      const externalJobId =
        card.getAttribute("data-jobid") ||
        card.getAttribute("ka") ||
        extractJobIdFromUrl(url) ||
        `boss-card-${index}-${(companyEl?.textContent || "").trim()}`;

      return {
        index,
        external_job_id: externalJobId.trim(),
        title: (titleEl?.textContent || "未命名岗位").trim(),
        company: (companyEl?.textContent || "未知公司").trim(),
        salary_range: (salaryEl?.textContent || "").trim(),
        city: (cityEl?.textContent || "").trim(),
        hr_name: (hrEl?.textContent || "").trim(),
        url,
      };
    });

    return { ok: true, riskPaused: false, jobs };
  }

  async function selectAndReadJob(index) {
    const riskBefore = inspectRisk();
    if (riskBefore.riskPaused) {
      return { ok: false, ...riskBefore };
    }

    const cards = queryAllFirstMatch(BOSS_SELECTORS.jobCards);
    const card = cards[index];
    if (!card) {
      return {
        ok: false,
        riskPaused: true,
        reason: `关键选择器缺失：未找到第 ${index + 1} 个职位卡片，可能页面已跳转或 DOM 结构变化`,
      };
    }

    card.scrollIntoView({ behavior: "smooth", block: "center" });
    card.click();
    await sleep(950);

    const riskAfter = inspectRisk();
    if (riskAfter.riskPaused) {
      return { ok: false, ...riskAfter };
    }

    const detailBox = queryFirst(document, BOSS_SELECTORS.detailContainer) || document;
    const jdEl = queryFirst(detailBox, BOSS_SELECTORS.detailJdText) || queryFirst(document, BOSS_SELECTORS.detailJdText);
    const hrActiveEl = queryFirst(detailBox, BOSS_SELECTORS.detailHrActive) || queryFirst(document, BOSS_SELECTORS.detailHrActive);

    const jdText = (jdEl?.textContent || "").trim();
    if (!jdText) {
      return {
        ok: false,
        riskPaused: true,
        reason: "关键选择器缺失：未能读取右侧职位详情 JD 正文，请检查左侧页面是否触发验证或已切换视图",
      };
    }

    return {
      ok: true,
      riskPaused: false,
      jd_text: jdText,
      hr_active_text: (hrActiveEl?.textContent || "").trim(),
    };
  }

  async function attachImageIfAvailable(imagePayload) {
    if (!imagePayload?.base64) {
      return { imageStatus: "not_sent", detail: "未附带图片文件" };
    }
    const input = queryFirst(document, BOSS_SELECTORS.chatImageInputs);
    if (!input || input.disabled) {
      return {
        imageStatus: "pending_hr_reply",
        detail: "当前聊天工具栏未开放图片发送权限，已标记为「待 HR 回复后补发」",
      };
    }

    const binary = atob(imagePayload.base64);
    const bytes = new Uint8Array(binary.length);
    for (let i = 0; i < binary.length; i += 1) {
      bytes[i] = binary.charCodeAt(i);
    }
    const file = new File([bytes], imagePayload.filename || "resume.png", { type: "image/png" });
    const dt = new DataTransfer();
    dt.items.add(file);
    input.files = dt.files;
    input.dispatchEvent(new Event("change", { bubbles: true }));
    await sleep(600);

    return { imageStatus: "sent", detail: "高清长图简历已自动附发" };
  }

  async function executeGreet({ greetingText, dryRun, imagePayload }) {
    const risk = inspectRisk();
    if (risk.riskPaused) {
      return { ok: false, ...risk };
    }

    if (dryRun) {
      return {
        ok: true,
        dryRun: true,
        riskPaused: false,
        imageStatus: "not_sent",
        detail: "Dry-Run 演练模式拦截了真实点击：仅做打招呼与长图策略预演",
      };
    }

    const greetBtn = queryFirst(document, BOSS_SELECTORS.greetButtons);
    if (!greetBtn || !isElementVisible(greetBtn)) {
      return {
        ok: false,
        riskPaused: true,
        reason: "关键选择器缺失：未检测到可见的「立即沟通」按钮，队列已安全暂停",
      };
    }

    const btnText = (greetBtn.textContent || "").trim();
    greetBtn.click();
    await sleep(1100);

    const riskAfterClick = inspectRisk();
    if (riskAfterClick.riskPaused) {
      return { ok: false, ...riskAfterClick };
    }

    const chatBox = queryFirst(document, BOSS_SELECTORS.chatInput);
    const sendBtn = queryFirst(document, BOSS_SELECTORS.chatSendButton);
    if (chatBox && sendBtn && greetingText) {
      if (chatBox.tagName === "TEXTAREA" || chatBox.tagName === "INPUT") {
        chatBox.value = greetingText;
      } else {
        chatBox.textContent = greetingText;
      }
      chatBox.dispatchEvent(new Event("input", { bubbles: true }));
      await sleep(250);
      sendBtn.click();
      await sleep(800);
    } else if (!btnText.includes("继续沟通") && !btnText.includes("立即沟通")) {
      return {
        ok: false,
        riskPaused: true,
        reason: "未能打开或定位聊天发送框，请人工核查 Boss 页面状态",
      };
    }

    const imgResult = imagePayload ? await attachImageIfAvailable(imagePayload) : { imageStatus: "not_sent", detail: "" };
    return {
      ok: true,
      dryRun: false,
      riskPaused: false,
      imageStatus: imgResult.imageStatus,
      detail: imgResult.detail || "已发送定制招呼语",
    };
  }

  chrome.runtime.onMessage.addListener((msg, _sender, sendResponse) => {
    if (msg?.type === "CHECK_RISK") {
      sendResponse(inspectRisk());
      return false;
    }
    if (msg?.type === "SCAN_JOBS") {
      sendResponse(scanJobs());
      return false;
    }
    if (msg?.type === "SELECT_AND_READ_JOB") {
      void selectAndReadJob(msg.index).then(sendResponse);
      return true;
    }
    if (msg?.type === "EXECUTE_GREET") {
      void executeGreet(msg.payload || {}).then(sendResponse);
      return true;
    }
    return false;
  });
})();
```

- [ ] **步骤 6：创建 `chrome-extension/sidepanel.html`、`chrome-extension/sidepanel.css`、`chrome-extension/sidepanel.js` 与 `chrome-extension/README.md`**

写入 `chrome-extension/sidepanel.html`：
```html
<!doctype html>
<html lang="zh-CN">
  <head>
    <meta charset="UTF-8" />
    <meta name="viewport" content="width=device-width, initial-scale=1.0" />
    <title>OfferPilot Boss 投递助手</title>
    <link rel="stylesheet" href="sidepanel.css" />
  </head>
  <body>
    <header class="sp-header">
      <div class="sp-brand">
        <span class="sp-logo">OP</span>
        <div>
          <div class="sp-title">OfferPilot 投递助手</div>
          <div id="backendBadge" class="sp-status warn">检测本地后端中...</div>
        </div>
      </div>
      <a href="http://127.0.0.1:5173/kanban" target="_blank" rel="noreferrer" class="sp-link-btn">
        打开看板
      </a>
    </header>

    <section id="riskBanner" class="sp-risk-banner hidden">
      <div class="sp-risk-title">⚠️ 安全风控熔断 · 队列已暂停</div>
      <p id="riskReason" class="sp-risk-reason"></p>
      <button id="resumeRiskBtn" class="sp-btn sp-btn-warning">
        已完成人工验证，继续投递
      </button>
    </section>

    <section class="sp-card">
      <div class="sp-row">
        <label class="sp-label" for="resumeSelect">投递简历版本（长图）</label>
        <select id="resumeSelect" class="sp-select"></select>
      </div>
      <div class="sp-inline">
        <span id="imageReadyBadge" class="sp-chip">未检查长图状态</span>
        <button id="exportPngBtn" class="sp-btn sp-btn-ghost hidden" type="button">生成高清长图</button>
      </div>
      <div class="sp-grid2">
        <div class="sp-row">
          <label class="sp-label" for="modeSelect">投递模式</label>
          <select id="modeSelect" class="sp-select">
            <option value="confirm">逐岗确认（先看后发）</option>
            <option value="auto">托管自动（达标连发）</option>
          </select>
        </div>
        <div class="sp-row">
          <label class="sp-label">安全门禁</label>
          <label class="sp-toggle">
            <input type="checkbox" id="dryRunToggle" checked />
            <span>Dry-Run 演练</span>
          </label>
        </div>
      </div>
      <div class="sp-quota-bar">
        <span id="quotaText">今日真实打招呼：0 / 60</span>
        <span id="thresholdText">阈值 ≥ 75 分</span>
      </div>
    </section>

    <section class="sp-actions">
      <button id="scanBtn" class="sp-btn sp-btn-secondary" type="button">1. 扫描列表</button>
      <button id="startQueueBtn" class="sp-btn sp-btn-primary" type="button">2. 开始逐岗评估</button>
      <button id="pauseQueueBtn" class="sp-btn sp-btn-ghost hidden" type="button">暂停队列</button>
    </section>

    <section id="currentJobCard" class="sp-card hidden">
      <div class="sp-job-head">
        <div>
          <div id="jobTitle" class="sp-job-title"></div>
          <div id="jobMeta" class="sp-job-meta"></div>
        </div>
        <div id="scoreBadge" class="sp-score">-- 分</div>
      </div>
      <div id="blockReason" class="sp-block-alert hidden"></div>
      <div id="missingKeywordsWrap" class="sp-tags hidden"></div>
      <label class="sp-label" for="greetingInput">AI 定制招呼语（支持发送前手改）</label>
      <textarea id="greetingInput" class="sp-textarea" rows="4"></textarea>
      <div class="sp-confirm-btns">
        <button id="skipJobBtn" class="sp-btn sp-btn-ghost" type="button">跳过下一岗</button>
        <button id="sendGreetBtn" class="sp-btn sp-btn-primary" type="button">发送招呼 (+ 长图)</button>
      </div>
    </section>

    <section class="sp-card">
      <div class="sp-label">实时执行日志</div>
      <ul id="logList" class="sp-logs"></ul>
    </section>

    <script src="selectors.js"></script>
    <script src="sidepanel.js"></script>
  </body>
</html>
```

写入 `chrome-extension/sidepanel.css`：
```css
:root {
  color-scheme: light;
  font-family: -apple-system, BlinkMacSystemFont, "Segoe UI", "PingFang SC", "Microsoft YaHei", sans-serif;
}

* {
  box-sizing: border-box;
}

body {
  margin: 0;
  padding: 12px;
  background: #f8fafc;
  color: #0f172a;
  font-size: 13px;
}

.hidden {
  display: none !important;
}

.sp-header {
  display: flex;
  align-items: center;
  justify-content: space-between;
  margin-bottom: 10px;
}

.sp-brand {
  display: flex;
  align-items: center;
  gap: 8px;
}

.sp-logo {
  display: inline-flex;
  align-items: center;
  justify-content: center;
  width: 30px;
  height: 30px;
  border-radius: 8px;
  background: #4f46e5;
  color: #fff;
  font-weight: 800;
}

.sp-title {
  font-weight: 700;
  font-size: 14px;
}

.sp-status {
  font-size: 11px;
  margin-top: 2px;
}

.sp-status.ok {
  color: #059669;
}

.sp-status.warn {
  color: #d97706;
}

.sp-link-btn {
  text-decoration: none;
  font-size: 12px;
  font-weight: 600;
  color: #4f46e5;
  border: 1px solid #c7d2fe;
  background: #eef2ff;
  border-radius: 8px;
  padding: 5px 10px;
}

.sp-risk-banner {
  border: 1px solid #fb923c;
  background: #fff7ed;
  border-radius: 10px;
  padding: 10px;
  margin-bottom: 10px;
}

.sp-risk-title {
  color: #c2410c;
  font-weight: 700;
  margin-bottom: 4px;
}

.sp-risk-reason {
  margin: 0 0 8px 0;
  color: #9a3412;
  font-size: 12px;
}

.sp-card {
  background: #ffffff;
  border: 1px solid #e2e8f0;
  border-radius: 10px;
  padding: 10px;
  margin-bottom: 10px;
}

.sp-row {
  margin-bottom: 8px;
}

.sp-label {
  display: block;
  font-size: 11px;
  font-weight: 600;
  color: #475569;
  margin-bottom: 4px;
}

.sp-select,
.sp-textarea {
  width: 100%;
  border: 1px solid #cbd5e1;
  border-radius: 8px;
  padding: 6px 8px;
  font-size: 12px;
  background: #fff;
}

.sp-inline {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 8px;
  margin-bottom: 8px;
}

.sp-grid2 {
  display: grid;
  grid-template-columns: 1fr 1fr;
  gap: 8px;
}

.sp-toggle {
  display: inline-flex;
  align-items: center;
  gap: 6px;
  font-size: 12px;
  font-weight: 600;
  padding-top: 4px;
}

.sp-quota-bar {
  display: flex;
  justify-content: space-between;
  font-size: 11px;
  color: #64748b;
  border-top: 1px solid #f1f5f9;
  padding-top: 6px;
}

.sp-actions,
.sp-confirm-btns {
  display: flex;
  gap: 8px;
  margin-bottom: 10px;
}

.sp-btn {
  flex: 1;
  border: none;
  border-radius: 8px;
  padding: 8px 10px;
  font-size: 12px;
  font-weight: 600;
  cursor: pointer;
}

.sp-btn:disabled {
  opacity: 0.55;
  cursor: not-allowed;
}

.sp-btn-primary {
  background: #4f46e5;
  color: #fff;
}

.sp-btn-secondary {
  background: #0f172a;
  color: #fff;
}

.sp-btn-ghost {
  background: #f1f5f9;
  color: #334155;
}

.sp-btn-warning {
  width: 100%;
  background: #ea580c;
  color: #fff;
}

.sp-job-head {
  display: flex;
  justify-content: space-between;
  align-items: flex-start;
  gap: 8px;
  margin-bottom: 6px;
}

.sp-job-title {
  font-weight: 700;
  font-size: 13px;
}

.sp-job-meta {
  font-size: 11px;
  color: #64748b;
  margin-top: 2px;
}

.sp-score {
  background: #eef2ff;
  color: #4338ca;
  font-weight: 700;
  border-radius: 999px;
  padding: 3px 8px;
  white-space: nowrap;
}

.sp-block-alert {
  background: #fef2f2;
  color: #b91c1c;
  border-radius: 6px;
  padding: 6px 8px;
  font-size: 11px;
  margin-bottom: 6px;
}

.sp-tags {
  display: flex;
  flex-wrap: wrap;
  gap: 4px;
  margin-bottom: 8px;
}

.sp-chip {
  font-size: 11px;
  padding: 2px 6px;
  border-radius: 999px;
  background: #f1f5f9;
  color: #475569;
}

.sp-logs {
  list-style: none;
  margin: 0;
  padding: 0;
  max-height: 180px;
  overflow-y: auto;
  display: flex;
  flex-direction: column;
  gap: 4px;
  font-size: 11px;
  color: #475569;
}
```

写入 `chrome-extension/sidepanel.js`：
```javascript
const API_BASE = "http://127.0.0.1:8000";
const { computeSafeDelayMs } = window.OfferPilotSelectors;

const state = {
  config: null,
  versions: [],
  scannedJobs: [],
  cursor: 0,
  running: false,
  pausedByRisk: false,
  currentEval: null,
  currentRawJob: null,
};

const els = {
  backendBadge: document.getElementById("backendBadge"),
  riskBanner: document.getElementById("riskBanner"),
  riskReason: document.getElementById("riskReason"),
  resumeRiskBtn: document.getElementById("resumeRiskBtn"),
  resumeSelect: document.getElementById("resumeSelect"),
  imageReadyBadge: document.getElementById("imageReadyBadge"),
  exportPngBtn: document.getElementById("exportPngBtn"),
  modeSelect: document.getElementById("modeSelect"),
  dryRunToggle: document.getElementById("dryRunToggle"),
  quotaText: document.getElementById("quotaText"),
  thresholdText: document.getElementById("thresholdText"),
  scanBtn: document.getElementById("scanBtn"),
  startQueueBtn: document.getElementById("startQueueBtn"),
  pauseQueueBtn: document.getElementById("pauseQueueBtn"),
  currentJobCard: document.getElementById("currentJobCard"),
  jobTitle: document.getElementById("jobTitle"),
  jobMeta: document.getElementById("jobMeta"),
  scoreBadge: document.getElementById("scoreBadge"),
  blockReason: document.getElementById("blockReason"),
  missingKeywordsWrap: document.getElementById("missingKeywordsWrap"),
  greetingInput: document.getElementById("greetingInput"),
  skipJobBtn: document.getElementById("skipJobBtn"),
  sendGreetBtn: document.getElementById("sendGreetBtn"),
  logList: document.getElementById("logList"),
};

function appendLog(text) {
  const li = document.createElement("li");
  const ts = new Date().toLocaleTimeString("zh-CN", { hour12: false });
  li.textContent = `[${ts}] ${text}`;
  els.logList.prepend(li);
  while (els.logList.children.length > 30) {
    els.logList.removeChild(els.logList.lastChild);
  }
}

function playAlertBeep() {
  try {
    const AudioCtx = window.AudioContext || window.webkitAudioContext;
    if (!AudioCtx) return;
    const ctx = new AudioCtx();
    const osc = ctx.createOscillator();
    const gain = ctx.createGain();
    osc.type = "triangle";
    osc.frequency.value = 720;
    gain.gain.value = 0.08;
    osc.connect(gain);
    gain.connect(ctx.destination);
    osc.start();
    osc.stop(ctx.currentTime + 0.25);
  } catch {
    // Audio playback may be blocked before user gesture.
  }
}

async function apiJson(path, init = {}) {
  const resp = await fetch(`${API_BASE}${path}`, {
    headers: { "Content-Type": "application/json", ...(init.headers || {}) },
    ...init,
  });
  if (!resp.ok) {
    throw new Error(`HTTP ${resp.status}`);
  }
  return resp.json();
}

async function getActiveBossTab() {
  const tabs = await chrome.tabs.query({ active: true, lastFocusedWindow: true });
  const tab = tabs[0];
  if (!tab?.id || !tab.url?.startsWith("https://www.zhipin.com")) {
    throw new Error("请先切换到已打开的 https://www.zhipin.com 标签页");
  }
  return tab;
}

async function sendToActiveTab(message) {
  const tab = await getActiveBossTab();
  return chrome.tabs.sendMessage(tab.id, message);
}

function refreshResumeImageBadge() {
  const selectedId = Number(els.resumeSelect.value);
  const ver = state.versions.find((v) => v.id === selectedId);
  if (!ver) {
    els.imageReadyBadge.textContent = "请先在工作台上传简历";
    els.exportPngBtn.classList.add("hidden");
    return;
  }
  if (ver.exported_image_url) {
    els.imageReadyBadge.textContent = "高清长图已就绪";
    els.exportPngBtn.classList.add("hidden");
  } else {
    els.imageReadyBadge.textContent = "未生成 PNG 长图";
    els.exportPngBtn.classList.remove("hidden");
  }
}

async function loadInitialState() {
  try {
    const [config, versions] = await Promise.all([
      apiJson("/api/boss/config"),
      apiJson("/api/resume/versions"),
    ]);
    state.config = config;
    state.versions = versions;

    els.backendBadge.textContent = "已连接本地工作台";
    els.backendBadge.className = "sp-status ok";

    els.modeSelect.value = config.mode;
    els.dryRunToggle.checked = Boolean(config.dry_run);
    els.quotaText.textContent = `今日真实打招呼：${config.daily_sent_count} / ${config.daily_limit}`;
    els.thresholdText.textContent = `阈值 ≥ ${config.score_threshold} 分`;

    els.resumeSelect.innerHTML = "";
    versions.forEach((v) => {
      const opt = document.createElement("option");
      opt.value = String(v.id);
      opt.textContent = v.version_name;
      els.resumeSelect.appendChild(opt);
    });
    if (config.default_resume_version_id) {
      els.resumeSelect.value = String(config.default_resume_version_id);
    }
    refreshResumeImageBadge();
    chrome.runtime.sendMessage({ type: "PING_HEARTBEAT" });
  } catch (err) {
    els.backendBadge.textContent = `未连接本地后端 (${String(err)})`;
    els.backendBadge.className = "sp-status warn";
  }
}

async function triggerRiskPause(reason, rawJob = null) {
  state.running = false;
  state.pausedByRisk = true;
  els.pauseQueueBtn.classList.add("hidden");
  els.startQueueBtn.disabled = false;
  els.riskReason.textContent = reason;
  els.riskBanner.classList.remove("hidden");
  playAlertBeep();
  appendLog(`风控熔断：${reason}`);
  try {
    await apiJson("/api/boss/record-action", {
      method: "POST",
      body: JSON.stringify({
        external_job_id: rawJob?.external_job_id || "",
        company: rawJob?.company || "",
        title: rawJob?.title || "",
        action: "risk_paused",
        reason,
        dry_run: els.dryRunToggle.checked,
      }),
    });
  } catch {
    // Ignore logging error during risk pause.
  }
}

function renderEvaluatedJob(rawJob, evalData) {
  state.currentRawJob = rawJob;
  state.currentEval = evalData;
  els.currentJobCard.classList.remove("hidden");
  els.jobTitle.textContent = `${rawJob.title} · ${rawJob.company}`;
  els.jobMeta.textContent = [rawJob.salary_range, rawJob.city, rawJob.hr_name, rawJob.hr_active_text]
    .filter(Boolean)
    .join(" · ");
  els.scoreBadge.textContent = `${evalData.match_score} 分`;

  if (!evalData.passed && evalData.blocked_reason) {
    els.blockReason.textContent = `规则拦截：${evalData.blocked_reason}`;
    els.blockReason.classList.remove("hidden");
  } else {
    els.blockReason.classList.add("hidden");
  }

  els.missingKeywordsWrap.innerHTML = "";
  if (evalData.missing_keywords?.length) {
    els.missingKeywordsWrap.classList.remove("hidden");
    evalData.missing_keywords.forEach((kw) => {
      const span = document.createElement("span");
      span.className = "sp-chip";
      span.textContent = `缺:${kw}`;
      els.missingKeywordsWrap.appendChild(span);
    });
  } else {
    els.missingKeywordsWrap.classList.add("hidden");
  }

  els.greetingInput.value = evalData.greeting || "";
  els.sendGreetBtn.textContent = els.dryRunToggle.checked ? "模拟演练 (不发真实消息)" : "发送招呼 (+ 长图)";
}

async function fetchResumePngPayload(versionId) {
  const ver = state.versions.find((v) => v.id === versionId);
  if (!ver?.exported_image_url) return null;
  const resp = await chrome.runtime.sendMessage({
    type: "FETCH_RESUME_PNG",
    versionId,
    filename: `${ver.version_name}.png`,
  });
  return resp?.ok ? resp : null;
}

async function processNextJob() {
  if (!state.running || state.pausedByRisk) return;
  if (state.cursor >= state.scannedJobs.length) {
    state.running = false;
    els.pauseQueueBtn.classList.add("hidden");
    els.startQueueBtn.disabled = false;
    appendLog("当前列表岗位已处理完毕");
    return;
  }

  const rawJob = state.scannedJobs[state.cursor];
  appendLog(`读取岗位：${rawJob.company} - ${rawJob.title}`);
  const detail = await sendToActiveTab({ type: "SELECT_AND_READ_JOB", index: rawJob.index });
  if (!detail?.ok) {
    if (detail?.riskPaused) {
      await triggerRiskPause(detail.reason, rawJob);
      return;
    }
    state.cursor += 1;
    await processNextJob();
    return;
  }

  const fullJob = { ...rawJob, jd_text: detail.jd_text, hr_active_text: detail.hr_active_text };
  const evalData = await apiJson("/api/boss/evaluate", {
    method: "POST",
    body: JSON.stringify({
      ...fullJob,
      resume_version_id: Number(els.resumeSelect.value) || null,
    }),
  });
  renderEvaluatedJob(fullJob, evalData);
  els.quotaText.textContent = `今日真实打招呼：${evalData.daily_sent_count} / ${evalData.daily_limit}`;

  if (evalData.quota_exceeded) {
    state.running = false;
    els.pauseQueueBtn.classList.add("hidden");
    els.startQueueBtn.disabled = false;
    appendLog("已达每日安全配额上限，队列自动停止");
    return;
  }

  const isAuto = els.modeSelect.value === "auto";
  if (isAuto) {
    if (!evalData.passed) {
      await apiJson("/api/boss/record-action", {
        method: "POST",
        body: JSON.stringify({
          job_posting_id: evalData.job_posting_id,
          application_id: evalData.application_id,
          external_job_id: fullJob.external_job_id,
          company: fullJob.company,
          title: fullJob.title,
          action: "skipped",
          score: evalData.match_score,
          reason: evalData.blocked_reason,
          dry_run: els.dryRunToggle.checked,
        }),
      });
      appendLog(`自动跳过：${fullJob.company}（${evalData.blocked_reason}）`);
      state.cursor += 1;
      setTimeout(() => void processNextJob(), 1200);
      return;
    }

    await executeCurrentGreeting();
    const delayMs = computeSafeDelayMs(state.config?.delay_min_sec, state.config?.delay_max_sec);
    appendLog(`节流等待 ${Math.round(delayMs / 1000)}s 后处理下一岗...`);
    state.cursor += 1;
    setTimeout(() => void processNextJob(), els.dryRunToggle.checked ? 1500 : delayMs);
  } else {
    state.running = false;
    els.pauseQueueBtn.classList.add("hidden");
    els.startQueueBtn.disabled = false;
  }
}

async function executeCurrentGreeting() {
  if (!state.currentEval || !state.currentRawJob) return;
  const dryRun = els.dryRunToggle.checked;
  const greetingText = els.greetingInput.value.trim();
  const resumeId = Number(els.resumeSelect.value) || null;
  const imagePayload = !dryRun && resumeId ? await fetchResumePngPayload(resumeId) : null;

  const execRes = await sendToActiveTab({
    type: "EXECUTE_GREET",
    payload: { greetingText, dryRun, imagePayload },
  });

  if (!execRes?.ok && execRes?.riskPaused) {
    await triggerRiskPause(execRes.reason, state.currentRawJob);
    return;
  }

  const recorded = await apiJson("/api/boss/record-action", {
    method: "POST",
    body: JSON.stringify({
      job_posting_id: state.currentEval.job_posting_id,
      application_id: state.currentEval.application_id,
      external_job_id: state.currentRawJob.external_job_id,
      company: state.currentRawJob.company,
      title: state.currentRawJob.title,
      resume_version_id: resumeId,
      action: dryRun ? "dry_run" : "greeted",
      score: state.currentEval.match_score,
      greeting_sent: greetingText,
      image_status: execRes?.imageStatus || "not_sent",
      reason: execRes?.detail || "",
      dry_run: dryRun,
    }),
  });
  els.quotaText.textContent = `今日真实打招呼：${recorded.daily_sent_count} / ${recorded.daily_limit}`;
  appendLog(`${dryRun ? "[演练] " : ""}${state.currentRawJob.company}：${execRes?.detail || "已记录"}`);
}

els.resumeSelect.addEventListener("change", refreshResumeImageBadge);

els.exportPngBtn.addEventListener("click", async () => {
  const vid = Number(els.resumeSelect.value);
  if (!vid) return;
  els.exportPngBtn.disabled = true;
  try {
    await apiJson(`/api/resume/versions/${vid}/export`, {
      method: "POST",
      body: JSON.stringify({ format: "png" }),
    });
    await loadInitialState();
    appendLog("已生成高清简历长图 PNG");
  } catch (err) {
    appendLog(`生成长图失败：${String(err)}`);
  } finally {
    els.exportPngBtn.disabled = false;
  }
});

els.scanBtn.addEventListener("click", async () => {
  try {
    const res = await sendToActiveTab({ type: "SCAN_JOBS" });
    if (res?.riskPaused) {
      await triggerRiskPause(res.reason);
      return;
    }
    if (!res?.ok) {
      appendLog(res?.error || "扫描失败");
      return;
    }
    state.scannedJobs = res.jobs;
    state.cursor = 0;
    appendLog(`成功扫描到 ${res.jobs.length} 个列表岗位`);
  } catch (err) {
    appendLog(String(err));
  }
});

els.startQueueBtn.addEventListener("click", async () => {
  if (state.scannedJobs.length === 0) {
    els.scanBtn.click();
    return;
  }
  state.running = true;
  state.pausedByRisk = false;
  els.startQueueBtn.disabled = true;
  els.pauseQueueBtn.classList.remove("hidden");
  await processNextJob();
});

els.pauseQueueBtn.addEventListener("click", () => {
  state.running = false;
  els.pauseQueueBtn.classList.add("hidden");
  els.startQueueBtn.disabled = false;
  appendLog("用户手动暂停队列");
});

els.skipJobBtn.addEventListener("click", async () => {
  if (state.currentEval && state.currentRawJob) {
    await apiJson("/api/boss/record-action", {
      method: "POST",
      body: JSON.stringify({
        job_posting_id: state.currentEval.job_posting_id,
        application_id: state.currentEval.application_id,
        external_job_id: state.currentRawJob.external_job_id,
        company: state.currentRawJob.company,
        title: state.currentRawJob.title,
        action: "skipped",
        score: state.currentEval.match_score,
        reason: "用户手动跳过",
        dry_run: els.dryRunToggle.checked,
      }),
    });
  }
  state.cursor += 1;
  state.running = true;
  await processNextJob();
});

els.sendGreetBtn.addEventListener("click", async () => {
  await executeCurrentGreeting();
  state.cursor += 1;
  state.running = true;
  await processNextJob();
});

els.resumeRiskBtn.addEventListener("click", async () => {
  try {
    const check = await sendToActiveTab({ type: "CHECK_RISK" });
    if (check?.riskPaused) {
      els.riskReason.textContent = check.reason;
      playAlertBeep();
      return;
    }
    state.pausedByRisk = false;
    els.riskBanner.classList.add("hidden");
    appendLog("人工安全验证已通过，准备恢复队列");
  } catch (err) {
    appendLog(String(err));
  }
});

void loadInitialState();
```

写入 `chrome-extension/README.md`：
```markdown
# OfferPilot Boss直聘 Chrome Side Panel 扩展

## 安装与配对（仅需 3 步）
1. 确保本地 OfferPilot 后端正在运行（默认监听 `http://127.0.0.1:8000`）。
2. 在 Chrome 浏览器地址栏打开 `chrome://extensions`，开启右上角 **开发者模式**。
3. 点击 **加载已解压的扩展程序**，选择本目录 `chrome-extension/`。

## 使用说明
1. 在 Chrome 中打开真实 `https://www.zhipin.com` 并完成登录、城市/薪资/活跃度筛选。
2. 点击浏览器右上角扩展图标，右侧即会展开 OfferPilot 投递助手侧边栏。
3. **默认开启 Dry-Run 演练模式**：先完整试跑打分与招呼语预览，确认无误后再关闭演练模式开始真实沟通。
4. 若遇到滑块或安全校验，助手会立即熔断暂停，请直接在左侧 Boss 原页面手动完成验证后点击「已完成人工验证，继续投递」。
```

- [ ] **步骤 7：运行扩展语法检查与单元测试验证**

运行：
```powershell
node --check chrome-extension\selectors.js; node --check chrome-extension\background.js; node --check chrome-extension\content.js; node --check chrome-extension\sidepanel.js; node --test chrome-extension\tests\selectors.test.mjs
```
预期：全部检查 exit 0，Node 测试 `3 passed`。

- [ ] **步骤 8：Commit**

```powershell
git add chrome-extension
git commit -m "feat(extension): add Chrome MV3 side panel assistant with risk circuit breaker"
```


---

### 任务 5：工作台 Boss直聘策略控制台与 Dry-Run 演练模拟器（`/boss`）

**文件：**
- 创建：`frontend/src/features/boss/types.ts`
- 创建：`frontend/src/features/boss/api.ts`
- 创建：`frontend/src/features/boss/BossDeliveryPage.tsx`
- 测试：`frontend/src/features/boss/BossDeliveryPage.test.tsx`

- [ ] **步骤 1：编写失败测试 `frontend/src/features/boss/BossDeliveryPage.test.tsx`**

```tsx
import { render, screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { MemoryRouter } from "react-router-dom";
import { describe, expect, it, vi } from "vitest";
import { BossDeliveryPage } from "./BossDeliveryPage";

const INITIAL_CONFIG = {
  default_resume_version_id: 5,
  mode: "confirm",
  dry_run: true,
  score_threshold: 75,
  delay_min_sec: 18,
  delay_max_sec: 42,
  daily_limit: 60,
  blacklist_keywords: ["外包", "驻场"],
  inactive_hr_patterns: ["半年前活跃"],
  greeting_template: "您好，我有高并发 Java 与 AI 工程经验。",
  extension_connected: false,
  extension_last_seen_at: null,
  extension_version: "",
  extension_active_url: "",
  daily_sent_count: 3,
};

const VERSIONS = [
  {
    id: 5,
    resume_id: 1,
    title: "林宇简历",
    track: "java_backend",
    source_file_type: "pdf",
    version_name: "Java 高并发版",
    render_mode: "original_style",
    template_id: "minimal_dev",
    bound_job_id: null,
    structured_data: { profile: {}, education: [], skills: [], experiences: [], projects: [], awards: [] },
    original_layout: null,
    missing_keywords: [],
    exported_pdf_url: null,
    exported_image_url: "/api/resume/versions/5/download/png",
    updated_at: "2026-11-24T10:00:00Z",
  },
];

describe("BossDeliveryPage", () => {
  it("loads strategy config, updates blacklist/threshold, saves, and runs Dry-Run JD evaluation", async () => {
    const putBodies: Array<Record<string, unknown>> = [];
    const evalBodies: Array<Record<string, unknown>> = [];

    const fetchMock = vi.fn(async (input: RequestInfo | URL, init?: RequestInit) => {
      const url = String(input);
      const method = (init?.method ?? "GET").toUpperCase();
      if (url.endsWith("/api/boss/config") && method === "GET") {
        return new Response(JSON.stringify(INITIAL_CONFIG), { status: 200 });
      }
      if (url.endsWith("/api/boss/config") && method === "PUT") {
        const parsed = JSON.parse(init?.body as string) as Record<string, unknown>;
        putBodies.push(parsed);
        return new Response(JSON.stringify({ ...INITIAL_CONFIG, ...parsed }), { status: 200 });
      }
      if (url.startsWith("/api/boss/logs")) {
        return new Response(
          JSON.stringify([
            {
              id: 1,
              job_posting_id: 10,
              application_id: 20,
              external_job_id: "boss-1",
              company: "字节跳动",
              title: "Java 后端",
              action: "dry_run",
              score: 86,
              reason: "Dry-Run 演练",
              greeting_text: "您好！",
              created_at: "2026-11-24T12:00:00Z",
            },
          ]),
          { status: 200 }
        );
      }
      if (url.endsWith("/api/resume/versions")) {
        return new Response(JSON.stringify(VERSIONS), { status: 200 });
      }
      if (url.endsWith("/api/core/jobs")) {
        return new Response(JSON.stringify([]), { status: 200 });
      }
      if (url.endsWith("/api/boss/evaluate") && method === "POST") {
        const parsed = JSON.parse(init?.body as string) as Record<string, unknown>;
        evalBodies.push(parsed);
        return new Response(
          JSON.stringify({
            passed: true,
            blocked_reason: "",
            duplicate: false,
            quota_exceeded: false,
            match_score: 91,
            missing_keywords: ["Kafka"],
            greeting: "您好，我有高并发秒杀与 RAG 项目经历，欢迎约聊！",
            reason: "核心后端技术栈高度契合",
            job_posting_id: 11,
            application_id: 21,
            resume_version_id: 5,
            resume_version_name: "Java 高并发版",
            resume_image_ready: true,
            daily_sent_count: 3,
            daily_limit: 60,
            used_fallback: false,
          }),
          { status: 200 }
        );
      }
      return new Response("{}", { status: 200 });
    });
    vi.stubGlobal("fetch", fetchMock);

    render(
      <MemoryRouter>
        <BossDeliveryPage />
      </MemoryRouter>
    );

    await waitFor(() =>
      expect(screen.getByText(/Chrome 侧边栏未连接/)).toBeInTheDocument()
    );
    expect(screen.getByText(/今日已真实投递：3 \/ 60/)).toBeInTheDocument();

    // Add a blacklist keyword and save config
    await userEvent.type(screen.getByPlaceholderText(/新增黑名单词/), "培训机构");
    await userEvent.click(screen.getByRole("button", { name: "添加" }));
    expect(screen.getByText("培训机构")).toBeInTheDocument();

    await userEvent.click(screen.getByRole("button", { name: "保存投递策略" }));
    await waitFor(() => expect(screen.getByText(/策略已保存/)).toBeInTheDocument());
    expect(putBodies[0].blacklist_keywords).toEqual(["外包", "驻场", "培训机构"]);

    // Run Dry-Run JD Simulator
    await userEvent.type(screen.getByPlaceholderText(/模拟公司名称/), "美团");
    await userEvent.type(screen.getByPlaceholderText(/模拟岗位名称/), "Java 高并发工程师");
    await userEvent.type(screen.getByPlaceholderText(/粘贴或输入测试 JD/), "熟悉 Spring Boot、Redis、Kafka");
    await userEvent.click(screen.getByRole("button", { name: "运行 Dry-Run 演练评估" }));

    await waitFor(() => expect(screen.getByText("91 分")).toBeInTheDocument());
    expect(screen.getByText(/欢迎约聊/)).toBeInTheDocument();
    expect(evalBodies[0]).toMatchObject({ company: "美团", title: "Java 高并发工程师" });
  });
});
```

- [ ] **步骤 2：运行前端测试确认失败**

运行：
```powershell
pnpm --dir frontend test src/features/boss/BossDeliveryPage.test.tsx
```
预期：FAIL，报错 `Cannot find module './BossDeliveryPage'`。

- [ ] **步骤 3：创建 `frontend/src/features/boss/types.ts`、`api.ts`、`BossDeliveryPage.tsx`**

写入 `frontend/src/features/boss/types.ts`：
```typescript
export type ApplicationStage = "to_filter" | "greeted" | "chatting" | "interviewing" | "offer";
export type ImageStatus = "not_sent" | "sent" | "pending_hr_reply";
export type JobSource = "boss" | "manual" | "official" | "referral";

export interface BossConfig {
  default_resume_version_id: number | null;
  mode: "confirm" | "auto";
  dry_run: boolean;
  score_threshold: number;
  delay_min_sec: number;
  delay_max_sec: number;
  daily_limit: number;
  blacklist_keywords: string[];
  inactive_hr_patterns: string[];
  greeting_template: string;
  extension_connected: boolean;
  extension_last_seen_at: string | null;
  extension_version: string;
  extension_active_url: string;
  daily_sent_count: number;
}

export interface BossConfigUpdate {
  default_resume_version_id?: number | null;
  clear_default_resume?: boolean;
  mode?: "confirm" | "auto";
  dry_run?: boolean;
  score_threshold?: number;
  delay_min_sec?: number;
  delay_max_sec?: number;
  daily_limit?: number;
  blacklist_keywords?: string[];
  inactive_hr_patterns?: string[];
  greeting_template?: string;
}

export interface BossDeliveryLog {
  id: number;
  job_posting_id: number | null;
  application_id: number | null;
  external_job_id: string;
  company: string;
  title: string;
  action: string;
  score: number | null;
  reason: string;
  greeting_text: string;
  created_at: string;
}

export interface BossEvaluateResult {
  passed: boolean;
  blocked_reason: string;
  duplicate: boolean;
  quota_exceeded: boolean;
  match_score: number;
  missing_keywords: string[];
  greeting: string;
  reason: string;
  job_posting_id: number;
  application_id: number;
  resume_version_id: number | null;
  resume_version_name: string;
  resume_image_ready: boolean;
  daily_sent_count: number;
  daily_limit: number;
  used_fallback: boolean;
}

export interface ApplicationCard {
  id: number;
  job_posting_id: number;
  resume_version_id: number | null;
  resume_version_name: string;
  stage: ApplicationStage;
  greeting_sent: string;
  image_status: ImageStatus;
  interview_time: string;
  review_notes: string;
  updated_at: string;
  source: JobSource | string;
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
}

export interface KanbanFunnel {
  total: number;
  to_filter: number;
  greeted: number;
  chatting: number;
  interviewing: number;
  offer: number;
  reply_rate: number;
  interview_rate: number;
  offer_rate: number;
}

export interface KanbanBoard {
  funnel: KanbanFunnel;
  items: ApplicationCard[];
}
```

写入 `frontend/src/features/boss/api.ts`：
```typescript
import { apiJson } from "../../shared/api";
import type {
  ApplicationCard,
  ApplicationStage,
  BossConfig,
  BossConfigUpdate,
  BossDeliveryLog,
  BossEvaluateResult,
  ImageStatus,
  JobSource,
  KanbanBoard,
} from "./types";

export const getBossConfig = () => apiJson<BossConfig>("/api/boss/config");

export const updateBossConfig = (payload: BossConfigUpdate) =>
  apiJson<BossConfig>("/api/boss/config", {
    method: "PUT",
    body: JSON.stringify(payload),
  });

export const listBossLogs = (limit = 30) =>
  apiJson<BossDeliveryLog[]>(`/api/boss/logs?limit=${limit}`);

export const evaluateBossJob = (payload: {
  external_job_id?: string;
  company: string;
  title: string;
  salary_range?: string;
  city?: string;
  hr_name?: string;
  hr_active_text?: string;
  jd_text: string;
  track?: "java_backend" | "ai_app" | "general";
  resume_version_id?: number | null;
}) =>
  apiJson<BossEvaluateResult>("/api/boss/evaluate", {
    method: "POST",
    body: JSON.stringify(payload),
  });

export const getKanbanBoard = (params?: { source?: string; q?: string }) => {
  const qs = new URLSearchParams();
  if (params?.source && params.source !== "all") qs.set("source", params.source);
  if (params?.q?.trim()) qs.set("q", params.q.trim());
  const suffix = qs.toString() ? `?${qs.toString()}` : "";
  return apiJson<KanbanBoard>(`/api/kanban/board${suffix}`);
};

export const createKanbanApplication = (payload: {
  job_posting_id?: number;
  source?: JobSource;
  company?: string;
  title?: string;
  salary_range?: string;
  city?: string;
  jd_text?: string;
  track?: "java_backend" | "ai_app" | "general";
  url?: string;
  resume_version_id?: number | null;
  stage?: ApplicationStage;
  greeting_sent?: string;
  image_status?: ImageStatus;
  interview_time?: string;
  review_notes?: string;
}) =>
  apiJson<ApplicationCard>("/api/kanban/applications", {
    method: "POST",
    body: JSON.stringify(payload),
  });

export const updateKanbanApplication = (
  id: number,
  payload: Partial<{
    stage: ApplicationStage;
    resume_version_id: number | null;
    clear_resume_version: boolean;
    greeting_sent: string;
    image_status: ImageStatus;
    interview_time: string;
    review_notes: string;
  }>
) =>
  apiJson<ApplicationCard>(`/api/kanban/applications/${id}`, {
    method: "PATCH",
    body: JSON.stringify(payload),
  });

export const deleteKanbanApplication = (id: number) =>
  apiJson<void>(`/api/kanban/applications/${id}`, {
    method: "DELETE",
  });
```

写入 `frontend/src/features/boss/BossDeliveryPage.tsx`：
```tsx
import { useCallback, useEffect, useState } from "react";
import { Link } from "react-router-dom";
import { apiJson, formatErrorMessage } from "../../shared/api";
import type { JobPosting } from "../../shared/types";
import { exportResume, listResumeVersions } from "../resume/api";
import type { ResumeVersion } from "../resume/types";
import { evaluateBossJob, getBossConfig, listBossLogs, updateBossConfig } from "./api";
import type { BossConfig, BossDeliveryLog, BossEvaluateResult } from "./types";

const ACTION_LABELS: Record<string, string> = {
  evaluated: "规则/AI评估",
  skipped: "已跳过",
  dry_run: "Dry-Run 演练",
  greeted: "已打招呼",
  image_sent: "长图已发",
  pending_hr_reply: "待HR回复发图",
  risk_paused: "风控熔断",
  error: "执行异常",
};

export function BossDeliveryPage() {
  const [cfg, setCfg] = useState<BossConfig | null>(null);
  const [versions, setVersions] = useState<ResumeVersion[]>([]);
  const [jobs, setJobs] = useState<JobPosting[]>([]);
  const [logs, setLogs] = useState<BossDeliveryLog[]>([]);
  const [newBlacklistKw, setNewBlacklistKw] = useState("");
  const [newInactivePat, setNewInactivePat] = useState("");
  const [loadError, setLoadError] = useState("");
  const [notice, setNotice] = useState("");
  const [errorMsg, setErrorMsg] = useState("");
  const [saving, setSaving] = useState(false);
  const [exportingPng, setExportingPng] = useState(false);

  // Dry-Run JD Simulator state
  const [simCompany, setSimCompany] = useState("");
  const [simTitle, setSimTitle] = useState("");
  const [simHrActive, setSimHrActive] = useState("刚刚活跃");
  const [simJd, setSimJd] = useState("");
  const [evaluating, setEvaluating] = useState(false);
  const [simResult, setSimResult] = useState<BossEvaluateResult | null>(null);

  const reloadAll = useCallback(async () => {
    setLoadError("");
    try {
      const [c, v, j, l] = await Promise.all([
        getBossConfig(),
        listResumeVersions(),
        apiJson<JobPosting[]>("/api/core/jobs"),
        listBossLogs(30),
      ]);
      setCfg(c);
      setVersions(v);
      setJobs(j);
      setLogs(l);
    } catch (err) {
      setLoadError(`加载 Boss 投递控制台失败：${formatErrorMessage(err)}`);
    }
  }, []);

  useEffect(() => {
    void reloadAll();
  }, [reloadAll]);

  async function handleSaveConfig(e: React.FormEvent) {
    e.preventDefault();
    if (!cfg) return;
    setSaving(true);
    setNotice("");
    setErrorMsg("");
    try {
      const updated = await updateBossConfig({
        default_resume_version_id: cfg.default_resume_version_id,
        clear_default_resume: cfg.default_resume_version_id === null,
        mode: cfg.mode,
        dry_run: cfg.dry_run,
        score_threshold: cfg.score_threshold,
        delay_min_sec: cfg.delay_min_sec,
        delay_max_sec: cfg.delay_max_sec,
        daily_limit: cfg.daily_limit,
        blacklist_keywords: cfg.blacklist_keywords,
        inactive_hr_patterns: cfg.inactive_hr_patterns,
        greeting_template: cfg.greeting_template,
      });
      setCfg(updated);
      setNotice("投递策略已保存，Chrome 侧边栏将自动同步最新规则");
    } catch (err) {
      setErrorMsg(`保存策略失败：${formatErrorMessage(err)}`);
    } finally {
      setSaving(false);
    }
  }

  async function handleExportSelectedPng() {
    if (!cfg?.default_resume_version_id) return;
    setExportingPng(true);
    setErrorMsg("");
    try {
      await exportResume(cfg.default_resume_version_id, "png");
      await reloadAll();
      setNotice("已为当前默认简历生成高清 PNG 长图，可在 Boss 侧边栏直接发送");
    } catch (err) {
      setErrorMsg(`生成高清长图失败：${formatErrorMessage(err)}`);
    } finally {
      setExportingPng(false);
    }
  }

  async function handleRunSimulator(e: React.FormEvent) {
    e.preventDefault();
    setEvaluating(true);
    setErrorMsg("");
    try {
      const result = await evaluateBossJob({
        external_job_id: `sim-${Date.now()}`,
        company: simCompany,
        title: simTitle,
        hr_active_text: simHrActive,
        jd_text: simJd,
        resume_version_id: cfg?.default_resume_version_id ?? null,
      });
      setSimResult(result);
      setLogs(await listBossLogs(30));
    } catch (err) {
      setErrorMsg(`演练评估失败：${formatErrorMessage(err)}`);
    } finally {
      setEvaluating(false);
    }
  }

  function handleAddBlacklist() {
    if (!cfg) return;
    const kw = newBlacklistKw.trim();
    if (!kw || cfg.blacklist_keywords.includes(kw)) {
      setNewBlacklistKw("");
      return;
    }
    setCfg({ ...cfg, blacklist_keywords: [...cfg.blacklist_keywords, kw] });
    setNewBlacklistKw("");
  }

  function handleAddInactivePattern() {
    if (!cfg) return;
    const pat = newInactivePat.trim();
    if (!pat || cfg.inactive_hr_patterns.includes(pat)) {
      setNewInactivePat("");
      return;
    }
    setCfg({ ...cfg, inactive_hr_patterns: [...cfg.inactive_hr_patterns, pat] });
    setNewInactivePat("");
  }

  if (!cfg) {
    if (loadError) {
      return (
        <div className="p-6">
          <div className="rounded-xl border border-red-200 bg-red-50 p-4 text-sm text-red-700 space-y-3">
            <div>{loadError}</div>
            <button
              type="button"
              onClick={() => void reloadAll()}
              className="rounded-lg border border-red-300 bg-white px-3 py-1.5 text-xs font-semibold"
            >
              重试加载
            </button>
          </div>
        </div>
      );
    }
    return <div className="p-8 text-sm text-slate-500">正在加载 Boss 投递策略...</div>;
  }

  const selectedVersion = versions.find((v) => v.id === cfg.default_resume_version_id) ?? null;

  return (
    <div className="p-6 space-y-6">
      <div className="flex flex-wrap items-center justify-between gap-3">
        <div>
          <h1 className="text-xl font-bold">Boss直聘原生侧边栏策略与演练台</h1>
          <p className="mt-1 text-xs text-slate-500">
            通过 Chrome Side Panel 扩展附着在真实 Boss 官网右侧，共享本策略与简历高清长图；严禁绕过人工验证。
          </p>
        </div>
        <div className="flex items-center gap-2">
          <a
            href="https://www.zhipin.com/web/geek/job"
            target="_blank"
            rel="noreferrer"
            className="rounded-lg border border-indigo-200 bg-indigo-50 px-3 py-2 text-xs font-semibold text-indigo-700"
          >
            打开 Boss直聘官网 ↗
          </a>
          <Link
            to="/kanban"
            className="rounded-lg bg-slate-900 px-3 py-2 text-xs font-semibold text-white"
          >
            前往投递看板 →
          </Link>
        </div>
      </div>

      {notice && (
        <div className="rounded-lg border border-emerald-200 bg-emerald-50 px-4 py-2.5 text-xs font-semibold text-emerald-700">
          {notice}
        </div>
      )}
      {errorMsg && (
        <div className="rounded-lg border border-red-200 bg-red-50 px-4 py-2.5 text-xs font-semibold text-red-700">
          {errorMsg}
        </div>
      )}

      {/* Chrome Extension Heartbeat & Installation Card */}
      <section className="rounded-xl border border-slate-200 bg-white p-4 flex flex-wrap items-center justify-between gap-4">
        <div className="space-y-1">
          <div className="flex items-center gap-2">
            <span
              className={`h-2.5 w-2.5 rounded-full ${
                cfg.extension_connected ? "bg-emerald-500" : "bg-amber-500"
              }`}
            />
            <span className="text-sm font-bold">
              {cfg.extension_connected
                ? `Chrome 侧边栏已连接（v${cfg.extension_version || "0.3.0"}）`
                : "Chrome 侧边栏未连接"}
            </span>
          </div>
          <p className="text-xs text-slate-500">
            安装方法：Chrome 打开 <code className="rounded bg-slate-100 px-1">chrome://extensions</code> →
            开启「开发者模式」→ 加载已解压的扩展程序 → 选择项目内 <code className="rounded bg-slate-100 px-1">chrome-extension/</code> 目录。
          </p>
        </div>
        <div className="rounded-lg bg-slate-50 px-3 py-2 text-xs font-semibold text-slate-700">
          今日已真实投递：{cfg.daily_sent_count} / {cfg.daily_limit}
        </div>
      </section>

      <div className="grid grid-cols-1 gap-6 lg:grid-cols-5">
        {/* Left: Strategy Form */}
        <form onSubmit={(e) => void handleSaveConfig(e)} className="lg:col-span-3 rounded-xl border border-slate-200 bg-white p-5 space-y-4">
          <div className="flex items-center justify-between">
            <h2 className="text-base font-bold">投递策略与安全护栏配置</h2>
            <button
              type="submit"
              disabled={saving}
              className="rounded-lg bg-indigo-600 px-4 py-1.5 text-xs font-semibold text-white hover:bg-indigo-700 disabled:opacity-60"
            >
              {saving ? "保存中..." : "保存投递策略"}
            </button>
          </div>

          <div className="grid grid-cols-1 gap-4 sm:grid-cols-2">
            <div>
              <label className="block text-xs font-semibold text-slate-600 mb-1">
                默认投递简历版本（长图）
              </label>
              <div className="flex gap-2">
                <select
                  className="flex-1 rounded-lg border border-slate-300 px-3 py-2 text-xs"
                  value={cfg.default_resume_version_id ?? ""}
                  onChange={(e) =>
                    setCfg({
                      ...cfg,
                      default_resume_version_id: e.target.value ? Number(e.target.value) : null,
                    })
                  }
                >
                  <option value="">暂不指定</option>
                  {versions.map((v) => (
                    <option key={v.id} value={v.id}>
                      {v.version_name} {v.exported_image_url ? "(长图就绪)" : "(未导出PNG)"}
                    </option>
                  ))}
                </select>
                {selectedVersion && !selectedVersion.exported_image_url && (
                  <button
                    type="button"
                    disabled={exportingPng}
                    onClick={() => void handleExportSelectedPng()}
                    className="rounded-lg border border-indigo-200 bg-indigo-50 px-2.5 py-1.5 text-xs font-semibold text-indigo-700"
                  >
                    {exportingPng ? "导出中..." : "生成PNG"}
                  </button>
                )}
              </div>
            </div>

            <div>
              <label className="block text-xs font-semibold text-slate-600 mb-1">投递工作模式</label>
              <select
                className="w-full rounded-lg border border-slate-300 px-3 py-2 text-xs"
                value={cfg.mode}
                onChange={(e) => setCfg({ ...cfg, mode: e.target.value as "confirm" | "auto" })}
              >
                <option value="confirm">逐岗确认（先看 AI 评分与招呼语再发）</option>
                <option value="auto">托管自动（达标后随机节流连发）</option>
              </select>
            </div>
          </div>

          <div className="grid grid-cols-2 gap-4 sm:grid-cols-4">
            <div>
              <label className="block text-xs font-semibold text-slate-600 mb-1">
                AI 匹配阈值 ({cfg.score_threshold} 分)
              </label>
              <input
                type="range"
                min={0}
                max={100}
                className="w-full"
                value={cfg.score_threshold}
                onChange={(e) => setCfg({ ...cfg, score_threshold: Number(e.target.value) })}
              />
            </div>
            <div>
              <label className="block text-xs font-semibold text-slate-600 mb-1">最小间隔 (秒)</label>
              <input
                type="number"
                min={3}
                max={300}
                className="w-full rounded-lg border border-slate-300 px-3 py-1.5 text-xs"
                value={cfg.delay_min_sec}
                onChange={(e) => setCfg({ ...cfg, delay_min_sec: Number(e.target.value) })}
              />
            </div>
            <div>
              <label className="block text-xs font-semibold text-slate-600 mb-1">最大间隔 (秒)</label>
              <input
                type="number"
                min={3}
                max={600}
                className="w-full rounded-lg border border-slate-300 px-3 py-1.5 text-xs"
                value={cfg.delay_max_sec}
                onChange={(e) => setCfg({ ...cfg, delay_max_sec: Number(e.target.value) })}
              />
            </div>
            <div>
              <label className="block text-xs font-semibold text-slate-600 mb-1">每日安全上限</label>
              <input
                type="number"
                min={1}
                max={200}
                className="w-full rounded-lg border border-slate-300 px-3 py-1.5 text-xs"
                value={cfg.daily_limit}
                onChange={(e) => setCfg({ ...cfg, daily_limit: Number(e.target.value) })}
              />
            </div>
          </div>

          <label className="flex items-center gap-2 rounded-lg border border-amber-200 bg-amber-50 px-3 py-2 text-xs font-semibold text-amber-800">
            <input
              type="checkbox"
              checked={cfg.dry_run}
              onChange={(e) => setCfg({ ...cfg, dry_run: e.target.checked })}
            />
            默认开启 Dry-Run 演练模式（跑通扫描/过滤/AI 打分与生成招呼语，但屏蔽真实点击发送）
          </label>

          <div>
            <label className="block text-xs font-semibold text-slate-600 mb-1">
              公司 / JD 黑名单拦截词
            </label>
            <div className="flex flex-wrap gap-1.5 mb-2">
              {cfg.blacklist_keywords.map((kw) => (
                <span
                  key={kw}
                  className="inline-flex items-center gap-1 rounded-full bg-rose-50 px-2.5 py-1 text-xs font-medium text-rose-700"
                >
                  {kw}
                  <button
                    type="button"
                    aria-label={`移除 ${kw}`}
                    onClick={() =>
                      setCfg({
                        ...cfg,
                        blacklist_keywords: cfg.blacklist_keywords.filter((item) => item !== kw),
                      })
                    }
                    className="text-rose-500 hover:text-rose-800"
                  >
                    ×
                  </button>
                </span>
              ))}
            </div>
            <div className="flex gap-2">
              <input
                placeholder="新增黑名单词（如 外包、驻场、劳务派遣）"
                className="flex-1 rounded-lg border border-slate-300 px-3 py-1.5 text-xs"
                value={newBlacklistKw}
                onChange={(e) => setNewBlacklistKw(e.target.value)}
              />
              <button
                type="button"
                onClick={handleAddBlacklist}
                className="rounded-lg border border-slate-300 px-3 py-1.5 text-xs font-semibold"
              >
                添加
              </button>
            </div>
          </div>

          <div>
            <label className="block text-xs font-semibold text-slate-600 mb-1">
              HR 不活跃自动过滤词
            </label>
            <div className="flex flex-wrap gap-1.5 mb-2">
              {cfg.inactive_hr_patterns.map((pat) => (
                <span
                  key={pat}
                  className="inline-flex items-center gap-1 rounded-full bg-slate-100 px-2.5 py-1 text-xs font-medium text-slate-700"
                >
                  {pat}
                  <button
                    type="button"
                    aria-label={`移除不活跃过滤 ${pat}`}
                    onClick={() =>
                      setCfg({
                        ...cfg,
                        inactive_hr_patterns: cfg.inactive_hr_patterns.filter((item) => item !== pat),
                      })
                    }
                    className="text-slate-500 hover:text-slate-900"
                  >
                    ×
                  </button>
                </span>
              ))}
            </div>
            <div className="flex gap-2">
              <input
                placeholder="新增不活跃过滤词（如 半年前活跃、3月前活跃）"
                className="flex-1 rounded-lg border border-slate-300 px-3 py-1.5 text-xs"
                value={newInactivePat}
                onChange={(e) => setNewInactivePat(e.target.value)}
              />
              <button
                type="button"
                onClick={handleAddInactivePattern}
                className="rounded-lg border border-slate-300 px-3 py-1.5 text-xs font-semibold"
              >
                添加过滤
              </button>
            </div>
          </div>

          <div>
            <label className="block text-xs font-semibold text-slate-600 mb-1">默认招呼语参考模板</label>
            <textarea
              rows={3}
              className="w-full rounded-lg border border-slate-300 px-3 py-2 text-xs"
              value={cfg.greeting_template}
              onChange={(e) => setCfg({ ...cfg, greeting_template: e.target.value })}
            />
          </div>
        </form>

        {/* Right: Dry-Run JD Simulator */}
        <section className="lg:col-span-2 rounded-xl border border-slate-200 bg-white p-5 space-y-4">
          <div className="flex items-center justify-between">
            <h2 className="text-base font-bold">Dry-Run 规则与招呼语演练</h2>
            {jobs.length > 0 && (
              <select
                className="max-w-[160px] rounded border border-slate-200 px-2 py-1 text-[11px]"
                defaultValue=""
                onChange={(e) => {
                  const picked = jobs.find((item) => item.id === Number(e.target.value));
                  if (picked) {
                    setSimCompany(picked.company);
                    setSimTitle(picked.title);
                    setSimJd(picked.jd_text);
                  }
                }}
              >
                <option value="">从 JD 池载入...</option>
                {jobs.map((j) => (
                  <option key={j.id} value={j.id}>
                    {j.company} · {j.title}
                  </option>
                ))}
              </select>
            )}
          </div>

          <form onSubmit={(e) => void handleRunSimulator(e)} className="space-y-3">
            <div className="grid grid-cols-2 gap-2">
              <input
                required
                placeholder="模拟公司名称"
                className="rounded-lg border border-slate-300 px-3 py-1.5 text-xs"
                value={simCompany}
                onChange={(e) => setSimCompany(e.target.value)}
              />
              <input
                required
                placeholder="模拟岗位名称"
                className="rounded-lg border border-slate-300 px-3 py-1.5 text-xs"
                value={simTitle}
                onChange={(e) => setSimTitle(e.target.value)}
              />
            </div>
            <input
              placeholder="HR 活跃状态（如 刚刚活跃 / 半年前活跃）"
              className="w-full rounded-lg border border-slate-300 px-3 py-1.5 text-xs"
              value={simHrActive}
              onChange={(e) => setSimHrActive(e.target.value)}
            />
            <textarea
              required
              rows={4}
              placeholder="粘贴或输入测试 JD 正文..."
              className="w-full rounded-lg border border-slate-300 px-3 py-2 text-xs"
              value={simJd}
              onChange={(e) => setSimJd(e.target.value)}
            />
            <button
              type="submit"
              disabled={evaluating}
              className="w-full rounded-lg bg-slate-900 py-2 text-xs font-semibold text-white hover:bg-slate-800 disabled:opacity-60"
            >
              {evaluating ? "评估中..." : "运行 Dry-Run 演练评估"}
            </button>
          </form>

          {simResult && (
            <div className="rounded-lg border border-slate-200 bg-slate-50 p-3 space-y-2 text-xs">
              <div className="flex items-center justify-between">
                <span className={simResult.passed ? "font-bold text-emerald-700" : "font-bold text-rose-700"}>
                  {simResult.passed ? "通过筛选，可投递" : `已拦截：${simResult.blocked_reason}`}
                </span>
                <span className="rounded-full bg-indigo-100 px-2 py-0.5 font-bold text-indigo-700">
                  {simResult.match_score} 分
                </span>
              </div>
              {simResult.missing_keywords.length > 0 && (
                <div className="text-slate-600">
                  缺失关键词：{simResult.missing_keywords.join(" / ")}
                </div>
              )}
              {simResult.greeting && (
                <div className="rounded border border-slate-200 bg-white p-2 text-slate-700">
                  {simResult.greeting}
                </div>
              )}
            </div>
          )}
        </section>
      </div>

      {/* Delivery & Risk Audit Log Table */}
      <section className="rounded-xl border border-slate-200 bg-white p-5">
        <h2 className="mb-3 text-base font-bold">最近投递、演练与风控审计日志</h2>
        {logs.length === 0 ? (
          <div className="text-xs text-slate-500">暂无记录，使用 Chrome 侧边栏或上方 Dry-Run 模拟器后将自动留痕。</div>
        ) : (
          <div className="overflow-x-auto">
            <table className="w-full text-left text-xs">
              <thead className="border-b border-slate-200 text-slate-500">
                <tr>
                  <th className="py-2 pr-3">动作</th>
                  <th className="py-2 pr-3">公司 · 岗位</th>
                  <th className="py-2 pr-3">评分</th>
                  <th className="py-2 pr-3">说明 / 招呼语</th>
                </tr>
              </thead>
              <tbody className="divide-y divide-slate-100">
                {logs.map((log) => (
                  <tr key={log.id}>
                    <td className="py-2 pr-3 font-semibold">{ACTION_LABELS[log.action] ?? log.action}</td>
                    <td className="py-2 pr-3">{log.company} · {log.title}</td>
                    <td className="py-2 pr-3">{log.score !== null ? `${log.score} 分` : "--"}</td>
                    <td className="py-2 pr-3 text-slate-600">{log.reason || log.greeting_text || "--"}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        )}
      </section>
    </div>
  );
}
```

- [ ] **步骤 4：运行前端测试验证通过**

运行：
```powershell
pnpm --dir frontend test src/features/boss/BossDeliveryPage.test.tsx
```
预期：PASS。

- [ ] **步骤 5：Commit**

```powershell
git add frontend/src/features/boss/types.ts frontend/src/features/boss/api.ts frontend/src/features/boss/BossDeliveryPage.tsx frontend/src/features/boss/BossDeliveryPage.test.tsx
git commit -m "feat(frontend): add BossDeliveryPage strategy controls and Dry-Run simulator"
```

---

### 任务 6：工作台五列求职进度看板与转化漏斗（`/kanban`）

**文件：**
- 创建：`frontend/src/features/kanban/KanbanCardModal.tsx`
- 创建：`frontend/src/features/kanban/KanbanPage.tsx`
- 测试：`frontend/src/features/kanban/KanbanPage.test.tsx`

- [ ] **步骤 1：编写失败测试 `frontend/src/features/kanban/KanbanPage.test.tsx`**

```tsx
import { render, screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { MemoryRouter } from "react-router-dom";
import { describe, expect, it, vi } from "vitest";
import { KanbanPage } from "./KanbanPage";

const INITIAL_BOARD = {
  funnel: {
    total: 2,
    to_filter: 0,
    greeted: 1,
    chatting: 0,
    interviewing: 1,
    offer: 0,
    reply_rate: 50.0,
    interview_rate: 50.0,
    offer_rate: 0.0,
  },
  items: [
    {
      id: 101,
      job_posting_id: 11,
      resume_version_id: 5,
      resume_version_name: "Java 高并发版",
      stage: "greeted",
      greeting_sent: "您好，期待沟通",
      image_status: "pending_hr_reply",
      interview_time: "",
      review_notes: "",
      updated_at: "2026-11-24T12:00:00Z",
      source: "boss",
      external_job_id: "boss-101",
      company: "字节跳动",
      title: "Java 后端工程师",
      salary_range: "30-50K",
      city: "北京",
      hr_name: "张女士",
      hr_active_text: "刚刚活跃",
      jd_text: "精通 Java 与 Redis",
      track: "java_backend",
      match_score: 88,
      missing_keywords: ["Kafka"],
      url: "",
    },
    {
      id: 102,
      job_posting_id: 12,
      resume_version_id: 5,
      resume_version_name: "Java 高并发版",
      stage: "interviewing",
      greeting_sent: "",
      image_status: "sent",
      interview_time: "2026-11-28 15:00",
      review_notes: "一面重点复盘",
      updated_at: "2026-11-24T13:00:00Z",
      source: "referral",
      external_job_id: null,
      company: "蚂蚁集团",
      title: "AI 应用工程师",
      salary_range: "35-55K",
      city: "杭州",
      hr_name: "",
      hr_active_text: "",
      jd_text: "RAG + Agent",
      track: "ai_app",
      match_score: 92,
      missing_keywords: [],
      url: "",
    },
  ],
};

describe("KanbanPage", () => {
  it("renders conversion funnel, moves stage, marks pending image sent, and creates manual official referral", async () => {
    let boardState = structuredClone(INITIAL_BOARD);

    const fetchMock = vi.fn(async (input: RequestInfo | URL, init?: RequestInit) => {
      const url = String(input);
      const method = (init?.method ?? "GET").toUpperCase();
      if (url.startsWith("/api/kanban/board") && method === "GET") {
        return new Response(JSON.stringify(boardState), { status: 200 });
      }
      if (url.endsWith("/api/resume/versions")) {
        return new Response(JSON.stringify([{ id: 5, version_name: "Java 高并发版" }]), { status: 200 });
      }
      if (url.endsWith("/api/kanban/applications/101") && method === "PATCH") {
        const body = JSON.parse(init?.body as string) as Record<string, unknown>;
        boardState = {
          ...boardState,
          items: boardState.items.map((item) =>
            item.id === 101 ? { ...item, ...body } : item
          ),
        };
        return new Response(JSON.stringify(boardState.items[0]), { status: 200 });
      }
      if (url.endsWith("/api/kanban/applications") && method === "POST") {
        const body = JSON.parse(init?.body as string) as Record<string, unknown>;
        const created = {
          ...INITIAL_BOARD.items[0],
          id: 103,
          job_posting_id: 13,
          source: String(body.source ?? "official"),
          company: String(body.company ?? ""),
          title: String(body.title ?? ""),
          stage: String(body.stage ?? "greeted"),
        };
        boardState = { ...boardState, items: [created, ...boardState.items] };
        return new Response(JSON.stringify(created), { status: 201 });
      }
      return new Response("{}", { status: 200 });
    });
    vi.stubGlobal("fetch", fetchMock);

    render(
      <MemoryRouter>
        <KanbanPage />
      </MemoryRouter>
    );

    await waitFor(() => expect(screen.getByText("字节跳动")).toBeInTheDocument());
    expect(screen.getByText("蚂蚁集团")).toBeInTheDocument();
    expect(screen.getByText("回复率 50%")).toBeInTheDocument();
    expect(screen.getByText("待HR回复补发")).toBeInTheDocument();

    // Verify deep links to Resume Studio & Interview
    expect(screen.getAllByRole("link", { name: "定向改简历" })[0]).toHaveAttribute(
      "href",
      "/resume?jobId=11"
    );
    expect(screen.getAllByRole("link", { name: "发起模拟面" })[0]).toHaveAttribute(
      "href",
      "/interview?jobId=11"
    );

    // Move stage via accessible stage selector
    await userEvent.selectOptions(screen.getByLabelText("切换阶段 字节跳动"), "chatting");
    await waitFor(() =>
      expect(screen.getByLabelText("切换阶段 字节跳动")).toHaveValue("chatting")
    );

    // Add manual official application via modal
    await userEvent.click(screen.getByRole("button", { name: "+ 手动录入官网/内推" }));
    await userEvent.type(screen.getByPlaceholderText(/公司名称/), "腾讯云");
    await userEvent.type(screen.getByPlaceholderText(/岗位名称/), "后端研发");
    await userEvent.click(screen.getByRole("button", { name: "保存到看板" }));

    await waitFor(() => expect(screen.getByText("腾讯云")).toBeInTheDocument());
  });
});
```

- [ ] **步骤 2：运行前端测试确认失败**

运行：
```powershell
pnpm --dir frontend test src/features/kanban/KanbanPage.test.tsx
```
预期：FAIL，报错 `Cannot find module './KanbanPage'`。

- [ ] **步骤 3：创建 `frontend/src/features/kanban/KanbanCardModal.tsx` 与 `KanbanPage.tsx`**

写入 `frontend/src/features/kanban/KanbanCardModal.tsx`：
```tsx
import { useState } from "react";
import type {
  ApplicationCard,
  ApplicationStage,
  ImageStatus,
  JobSource,
} from "../boss/types";

interface Props {
  editingCard: ApplicationCard | null;
  resumeVersions: Array<{ id: number; version_name: string }>;
  onClose: () => void;
  onSaveCreate: (payload: {
    source: JobSource;
    company: string;
    title: string;
    salary_range: string;
    city: string;
    jd_text: string;
    resume_version_id: number | null;
    stage: ApplicationStage;
    interview_time: string;
    review_notes: string;
  }) => Promise<void>;
  onSaveEdit: (
    cardId: number,
    payload: {
      stage: ApplicationStage;
      resume_version_id: number | null;
      clear_resume_version: boolean;
      image_status: ImageStatus;
      interview_time: string;
      review_notes: string;
    }
  ) => Promise<void>;
  onDelete?: (cardId: number) => Promise<void>;
}

export function KanbanCardModal({
  editingCard,
  resumeVersions,
  onClose,
  onSaveCreate,
  onSaveEdit,
  onDelete,
}: Props) {
  const [source, setSource] = useState<JobSource>("official");
  const [company, setCompany] = useState("");
  const [title, setTitle] = useState("");
  const [salaryRange, setSalaryRange] = useState("");
  const [city, setCity] = useState("");
  const [jdText, setJdText] = useState("");
  const [stage, setStage] = useState<ApplicationStage>(editingCard?.stage ?? "greeted");
  const [resumeVersionId, setResumeVersionId] = useState<number | null>(
    editingCard?.resume_version_id ?? resumeVersions[0]?.id ?? null
  );
  const [imageStatus, setImageStatus] = useState<ImageStatus>(editingCard?.image_status ?? "not_sent");
  const [interviewTime, setInterviewTime] = useState(editingCard?.interview_time ?? "");
  const [reviewNotes, setReviewNotes] = useState(editingCard?.review_notes ?? "");
  const [submitting, setSubmitting] = useState(false);

  async function handleSubmit(e: React.FormEvent) {
    e.preventDefault();
    setSubmitting(true);
    try {
      if (editingCard) {
        await onSaveEdit(editingCard.id, {
          stage,
          resume_version_id: resumeVersionId,
          clear_resume_version: resumeVersionId === null,
          image_status: imageStatus,
          interview_time: interviewTime,
          review_notes: reviewNotes,
        });
      } else {
        await onSaveCreate({
          source,
          company,
          title,
          salary_range: salaryRange,
          city,
          jd_text: jdText,
          resume_version_id: resumeVersionId,
          stage,
          interview_time: interviewTime,
          review_notes: reviewNotes,
        });
      }
      onClose();
    } finally {
      setSubmitting(false);
    }
  }

  return (
    <div className="fixed inset-0 z-50 flex items-center justify-center bg-slate-900/40 p-4">
      <form
        onSubmit={(e) => void handleSubmit(e)}
        className="w-full max-w-lg rounded-xl bg-white p-6 space-y-3 shadow-xl"
      >
        <h3 className="text-base font-bold">
          {editingCard ? `编辑投递档案 · ${editingCard.company}` : "手动录入官网 / 内推投递"}
        </h3>

        {!editingCard && (
          <>
            <div className="grid grid-cols-3 gap-2">
              <select
                className="rounded-lg border border-slate-300 px-3 py-2 text-xs"
                value={source}
                onChange={(e) => setSource(e.target.value as JobSource)}
              >
                <option value="official">官网直投</option>
                <option value="referral">内推</option>
                <option value="manual">手动录入</option>
              </select>
              <input
                required
                placeholder="公司名称"
                className="rounded-lg border border-slate-300 px-3 py-2 text-xs"
                value={company}
                onChange={(e) => setCompany(e.target.value)}
              />
              <input
                required
                placeholder="岗位名称"
                className="rounded-lg border border-slate-300 px-3 py-2 text-xs"
                value={title}
                onChange={(e) => setTitle(e.target.value)}
              />
            </div>
            <div className="grid grid-cols-2 gap-2">
              <input
                placeholder="薪资范围（可选）"
                className="rounded-lg border border-slate-300 px-3 py-2 text-xs"
                value={salaryRange}
                onChange={(e) => setSalaryRange(e.target.value)}
              />
              <input
                placeholder="城市（可选）"
                className="rounded-lg border border-slate-300 px-3 py-2 text-xs"
                value={city}
                onChange={(e) => setCity(e.target.value)}
              />
            </div>
            <textarea
              rows={3}
              placeholder="岗位 JD 描述（保存后可直接绑定定向改简历/模拟面试）"
              className="w-full rounded-lg border border-slate-300 px-3 py-2 text-xs"
              value={jdText}
              onChange={(e) => setJdText(e.target.value)}
            />
          </>
        )}

        <div className="grid grid-cols-2 gap-2">
          <div>
            <label className="block text-[11px] font-semibold text-slate-600 mb-1">当前阶段</label>
            <select
              className="w-full rounded-lg border border-slate-300 px-3 py-2 text-xs"
              value={stage}
              onChange={(e) => setStage(e.target.value as ApplicationStage)}
            >
              <option value="to_filter">待筛选</option>
              <option value="greeted">已打招呼 / 已投递</option>
              <option value="chatting">沟通中</option>
              <option value="interviewing">已约面试</option>
              <option value="offer">Offer</option>
            </select>
          </div>
          <div>
            <label className="block text-[11px] font-semibold text-slate-600 mb-1">关联简历版本</label>
            <select
              className="w-full rounded-lg border border-slate-300 px-3 py-2 text-xs"
              value={resumeVersionId ?? ""}
              onChange={(e) => setResumeVersionId(e.target.value ? Number(e.target.value) : null)}
            >
              <option value="">未绑定</option>
              {resumeVersions.map((rv) => (
                <option key={rv.id} value={rv.id}>
                  {rv.version_name}
                </option>
              ))}
            </select>
          </div>
        </div>

        <div className="grid grid-cols-2 gap-2">
          {editingCard && (
            <div>
              <label className="block text-[11px] font-semibold text-slate-600 mb-1">图片简历状态</label>
              <select
                className="w-full rounded-lg border border-slate-300 px-3 py-2 text-xs"
                value={imageStatus}
                onChange={(e) => setImageStatus(e.target.value as ImageStatus)}
              >
                <option value="not_sent">未发送长图</option>
                <option value="pending_hr_reply">待 HR 回复补发</option>
                <option value="sent">长图已发</option>
              </select>
            </div>
          )}
          <div className={editingCard ? "" : "col-span-2"}>
            <label className="block text-[11px] font-semibold text-slate-600 mb-1">面试时间</label>
            <input
              placeholder="例如 2026-11-28 14:30"
              className="w-full rounded-lg border border-slate-300 px-3 py-2 text-xs"
              value={interviewTime}
              onChange={(e) => setInterviewTime(e.target.value)}
            />
          </div>
        </div>

        <div>
          <label className="block text-[11px] font-semibold text-slate-600 mb-1">面试复盘 / 备注笔记</label>
          <textarea
            rows={3}
            placeholder="记录 HR 沟通要点、技术一面追问难点、薪酬预期..."
            className="w-full rounded-lg border border-slate-300 px-3 py-2 text-xs"
            value={reviewNotes}
            onChange={(e) => setReviewNotes(e.target.value)}
          />
        </div>

        <div className="flex items-center justify-between pt-2">
          {editingCard && onDelete ? (
            <button
              type="button"
              disabled={submitting}
              onClick={async () => {
                setSubmitting(true);
                try {
                  await onDelete(editingCard.id);
                  onClose();
                } finally {
                  setSubmitting(false);
                }
              }}
              className="rounded-lg border border-rose-200 px-3 py-1.5 text-xs font-semibold text-rose-700"
            >
              删除记录
            </button>
          ) : (
            <span />
          )}
          <div className="flex gap-2">
            <button type="button" onClick={onClose} className="rounded-lg border px-3 py-1.5 text-xs">
              取消
            </button>
            <button
              type="submit"
              disabled={submitting}
              className="rounded-lg bg-indigo-600 px-4 py-1.5 text-xs font-semibold text-white"
            >
              {submitting ? "保存中..." : "保存到看板"}
            </button>
          </div>
        </div>
      </form>
    </div>
  );
}
```

写入 `frontend/src/features/kanban/KanbanPage.tsx`：
```tsx
import { useCallback, useEffect, useState } from "react";
import { Link } from "react-router-dom";
import { formatErrorMessage } from "../../shared/api";
import { listResumeVersions } from "../resume/api";
import {
  createKanbanApplication,
  deleteKanbanApplication,
  getKanbanBoard,
  updateKanbanApplication,
} from "../boss/api";
import type { ApplicationCard, ApplicationStage, KanbanBoard } from "../boss/types";
import { KanbanCardModal } from "./KanbanCardModal";

const STAGES: Array<{ key: ApplicationStage; label: string }> = [
  { key: "to_filter", label: "待筛选" },
  { key: "greeted", label: "已打招呼" },
  { key: "chatting", label: "沟通中" },
  { key: "interviewing", label: "已约面试" },
  { key: "offer", label: "Offer" },
];

const SOURCE_BADGE: Record<string, string> = {
  boss: "Boss直聘",
  official: "官网",
  referral: "内推",
  manual: "手动",
};

const IMAGE_BADGE: Record<string, { text: string; cls: string }> = {
  sent: { text: "长图已发", cls: "bg-emerald-50 text-emerald-700" },
  pending_hr_reply: { text: "待HR回复补发", cls: "bg-amber-50 text-amber-700" },
  not_sent: { text: "未发长图", cls: "bg-slate-100 text-slate-600" },
};

export function KanbanPage() {
  const [board, setBoard] = useState<KanbanBoard | null>(null);
  const [versions, setVersions] = useState<Array<{ id: number; version_name: string }>>([]);
  const [sourceFilter, setSourceFilter] = useState("all");
  const [query, setQuery] = useState("");
  const [draggingId, setDraggingId] = useState<number | null>(null);
  const [modalOpen, setModalOpen] = useState(false);
  const [editingCard, setEditingCard] = useState<ApplicationCard | null>(null);
  const [errorMsg, setErrorMsg] = useState("");

  const reload = useCallback(async () => {
    setErrorMsg("");
    try {
      const [b, v] = await Promise.all([
        getKanbanBoard({ source: sourceFilter, q: query }),
        listResumeVersions(),
      ]);
      setBoard(b);
      setVersions(v.map((item) => ({ id: item.id, version_name: item.version_name })));
    } catch (err) {
      setErrorMsg(`加载投递进度看板失败：${formatErrorMessage(err)}`);
    }
  }, [sourceFilter, query]);

  useEffect(() => {
    void reload();
  }, [reload]);

  async function handleMoveStage(cardId: number, stage: ApplicationStage) {
    setErrorMsg("");
    try {
      await updateKanbanApplication(cardId, { stage });
      await reload();
    } catch (err) {
      setErrorMsg(`移动阶段失败：${formatErrorMessage(err)}`);
    }
  }

  async function handleMarkImageSent(cardId: number) {
    setErrorMsg("");
    try {
      await updateKanbanApplication(cardId, { image_status: "sent" });
      await reload();
    } catch (err) {
      setErrorMsg(`更新长图状态失败：${formatErrorMessage(err)}`);
    }
  }

  const funnel = board?.funnel;

  return (
    <div className="p-6 space-y-5">
      <div className="flex flex-wrap items-center justify-between gap-3">
        <div>
          <h1 className="text-xl font-bold">求职投递进度看板 & 转化漏斗</h1>
          <p className="mt-1 text-xs text-slate-500">
            统一汇聚 Boss 直聘、公司官网与内推全渠道记录，一键直达改简历与模拟面试闭环。
          </p>
        </div>
        <button
          type="button"
          onClick={() => {
            setEditingCard(null);
            setModalOpen(true);
          }}
          className="rounded-lg bg-indigo-600 px-4 py-2 text-xs font-semibold text-white hover:bg-indigo-700"
        >
          + 手动录入官网/内推
        </button>
      </div>

      {errorMsg && (
        <div className="rounded-lg border border-red-200 bg-red-50 px-4 py-2.5 text-xs font-semibold text-red-700">
          {errorMsg}
        </div>
      )}

      {/* 5-Stage Conversion Funnel */}
      <section className="grid grid-cols-2 gap-3 lg:grid-cols-5">
        <div className="rounded-xl border border-slate-200 bg-white p-3.5">
          <div className="text-[11px] font-semibold text-slate-500">待筛选</div>
          <div className="mt-1 text-xl font-extrabold">{funnel?.to_filter ?? 0}</div>
        </div>
        <div className="rounded-xl border border-slate-200 bg-white p-3.5">
          <div className="text-[11px] font-semibold text-slate-500">已打招呼 / 已投递</div>
          <div className="mt-1 text-xl font-extrabold">{funnel?.greeted ?? 0}</div>
        </div>
        <div className="rounded-xl border border-slate-200 bg-white p-3.5">
          <div className="text-[11px] font-semibold text-slate-500">沟通中</div>
          <div className="mt-1 flex items-baseline gap-2">
            <span className="text-xl font-extrabold">{funnel?.chatting ?? 0}</span>
            <span className="text-xs font-semibold text-indigo-600">
              回复率 {funnel?.reply_rate ?? 0}%
            </span>
          </div>
        </div>
        <div className="rounded-xl border border-slate-200 bg-white p-3.5">
          <div className="text-[11px] font-semibold text-slate-500">已约面试</div>
          <div className="mt-1 flex items-baseline gap-2">
            <span className="text-xl font-extrabold">{funnel?.interviewing ?? 0}</span>
            <span className="text-xs font-semibold text-emerald-600">
              邀面率 {funnel?.interview_rate ?? 0}%
            </span>
          </div>
        </div>
        <div className="rounded-xl border border-slate-200 bg-white p-3.5">
          <div className="text-[11px] font-semibold text-slate-500">Offer</div>
          <div className="mt-1 flex items-baseline gap-2">
            <span className="text-xl font-extrabold">{funnel?.offer ?? 0}</span>
            <span className="text-xs font-semibold text-amber-600">
              Offer率 {funnel?.offer_rate ?? 0}%
            </span>
          </div>
        </div>
      </section>

      {/* Filters */}
      <div className="flex flex-wrap items-center gap-3">
        <input
          placeholder="搜索公司、岗位、城市或复盘笔记..."
          className="w-64 rounded-lg border border-slate-300 bg-white px-3 py-1.5 text-xs"
          value={query}
          onChange={(e) => setQuery(e.target.value)}
        />
        <select
          aria-label="按投递渠道筛选"
          className="rounded-lg border border-slate-300 bg-white px-3 py-1.5 text-xs"
          value={sourceFilter}
          onChange={(e) => setSourceFilter(e.target.value)}
        >
          <option value="all">全部渠道</option>
          <option value="boss">Boss直聘</option>
          <option value="official">官网直投</option>
          <option value="referral">内推</option>
          <option value="manual">手动录入</option>
        </select>
      </div>

      {/* 5-Column Draggable Kanban */}
      <div className="grid grid-cols-1 gap-4 xl:grid-cols-5">
        {STAGES.map((col) => {
          const cards = (board?.items ?? []).filter((item) => item.stage === col.key);
          return (
            <div
              key={col.key}
              onDragOver={(e) => e.preventDefault()}
              onDrop={() => {
                if (draggingId !== null) {
                  void handleMoveStage(draggingId, col.key);
                  setDraggingId(null);
                }
              }}
              className="flex min-h-[380px] flex-col rounded-xl border border-slate-200 bg-slate-100/70 p-3 space-y-2.5"
            >
              <div className="flex items-center justify-between px-1">
                <span className="text-xs font-bold text-slate-700">{col.label}</span>
                <span className="rounded-full bg-white px-2 py-0.5 text-[11px] font-bold text-slate-600">
                  {cards.length}
                </span>
              </div>

              {cards.map((card) => {
                const imgMeta = IMAGE_BADGE[card.image_status] ?? IMAGE_BADGE.not_sent;
                return (
                  <article
                    key={card.id}
                    draggable
                    onDragStart={() => setDraggingId(card.id)}
                    onDragEnd={() => setDraggingId(null)}
                    className="rounded-lg border border-slate-200 bg-white p-3 shadow-sm space-y-2"
                  >
                    <div className="flex items-start justify-between gap-2">
                      <div>
                        <div className="text-xs font-bold text-slate-900">{card.company}</div>
                        <div className="text-xs font-medium text-slate-700">{card.title}</div>
                      </div>
                      <span className="rounded bg-indigo-50 px-1.5 py-0.5 text-[10px] font-semibold text-indigo-700">
                        {SOURCE_BADGE[card.source] ?? card.source}
                      </span>
                    </div>

                    <div className="flex flex-wrap gap-1.5 text-[10px]">
                      {card.match_score !== null && (
                        <span className="rounded bg-slate-100 px-1.5 py-0.5 font-semibold text-slate-700">
                          匹配 {card.match_score}分
                        </span>
                      )}
                      <span className={`rounded px-1.5 py-0.5 font-semibold ${imgMeta.cls}`}>
                        {imgMeta.text}
                      </span>
                      {card.resume_version_name && (
                        <span className="rounded bg-slate-100 px-1.5 py-0.5 text-slate-600">
                          {card.resume_version_name}
                        </span>
                      )}
                    </div>

                    {card.interview_time && (
                      <div className="text-[11px] font-semibold text-emerald-700">
                        面试：{card.interview_time}
                      </div>
                    )}
                    {card.review_notes && (
                      <div className="line-clamp-2 text-[11px] text-slate-500">{card.review_notes}</div>
                    )}

                    <div className="flex items-center justify-between gap-1 pt-1 border-t border-slate-100">
                      <select
                        aria-label={`切换阶段 ${card.company}`}
                        className="rounded border border-slate-200 bg-slate-50 px-1.5 py-1 text-[11px]"
                        value={card.stage}
                        onChange={(e) => void handleMoveStage(card.id, e.target.value as ApplicationStage)}
                      >
                        {STAGES.map((st) => (
                          <option key={st.key} value={st.key}>
                            {st.label}
                          </option>
                        ))}
                      </select>
                      <button
                        type="button"
                        onClick={() => {
                          setEditingCard(card);
                          setModalOpen(true);
                        }}
                        className="text-[11px] font-semibold text-slate-600 hover:text-indigo-600"
                      >
                        编辑笔记
                      </button>
                    </div>

                    <div className="flex flex-wrap gap-1.5">
                      <Link
                        to={`/resume?jobId=${card.job_posting_id}`}
                        className="rounded border border-indigo-200 bg-indigo-50 px-2 py-0.5 text-[10px] font-semibold text-indigo-700"
                      >
                        定向改简历
                      </Link>
                      <Link
                        to={`/interview?jobId=${card.job_posting_id}`}
                        className="rounded border border-slate-200 bg-slate-50 px-2 py-0.5 text-[10px] font-semibold text-slate-700"
                      >
                        发起模拟面
                      </Link>
                      {card.image_status === "pending_hr_reply" && (
                        <button
                          type="button"
                          onClick={() => void handleMarkImageSent(card.id)}
                          className="rounded border border-amber-200 bg-amber-50 px-2 py-0.5 text-[10px] font-semibold text-amber-800"
                        >
                          标为已补发长图
                        </button>
                      )}
                    </div>
                  </article>
                );
              })}
            </div>
          );
        })}
      </div>

      {modalOpen && (
        <KanbanCardModal
          editingCard={editingCard}
          resumeVersions={versions}
          onClose={() => setModalOpen(false)}
          onSaveCreate={async (payload) => {
            await createKanbanApplication(payload);
            await reload();
          }}
          onSaveEdit={async (cardId, payload) => {
            await updateKanbanApplication(cardId, payload);
            await reload();
          }}
          onDelete={async (cardId) => {
            await deleteKanbanApplication(cardId);
            await reload();
          }}
        />
      )}
    </div>
  );
}
```

- [ ] **步骤 4：运行前端测试验证通过**

运行：
```powershell
pnpm --dir frontend test src/features/kanban/KanbanPage.test.tsx
```
预期：PASS。

- [ ] **步骤 5：Commit**

```powershell
git add frontend/src/features/kanban/KanbanCardModal.tsx frontend/src/features/kanban/KanbanPage.tsx frontend/src/features/kanban/KanbanPage.test.tsx
git commit -m "feat(kanban): add 5-stage application kanban, funnel and deep links"
```

---

### 任务 7：导航路由集成、工作台联动、Phase 3 E2E 测试与全量回归及服务重启

**文件：**
- 修改：`frontend/src/app/App.tsx:1-35`
- 修改：`frontend/src/app/Layout.tsx:12-20`
- 修改：`frontend/src/features/dashboard/DashboardPage.tsx:60-145`
- 测试：`backend/tests/test_e2e_phase3.py`

- [ ] **步骤 1：编写 Phase 3 端到端集成测试 `backend/tests/test_e2e_phase3.py`**

```python
import io
import json
import docx

from app.boss.router import get_ai_service_dep as boss_get_ai_service_dep
from app.resume.router import get_ai_service_dep as resume_get_ai_service_dep


class Phase3E2EMockAI:
    async def chat_completion(self, messages, *, tier="primary", temperature=0.3, response_format=None):
        if tier == "fast":
            return json.dumps(
                {
                    "match_score": 89.0,
                    "greeting": "您好，我有高并发秒杀与微服务调优实战，非常匹配贵司后端要求！",
                    "reason": "Java 与 Redis/Kafka 实战完全匹配",
                },
                ensure_ascii=False,
            )
        return json.dumps(
            {
                "profile": {"name": "林宇", "title": "Java 后端工程师"},
                "education": [],
                "skills": [{"block_id": "s1", "text": "Java / Spring Boot / Redis / MySQL"}],
                "experiences": [],
                "projects": [],
                "awards": [],
            },
            ensure_ascii=False,
        )


def _docx_bytes() -> bytes:
    buf = io.BytesIO()
    d = docx.Document()
    d.add_paragraph("林宇 · Java 后端开发")
    d.add_paragraph("精通 Java、Spring Boot、Redis、MySQL。")
    d.save(buf)
    return buf.getvalue()


async def test_phase3_full_closed_loop(api_client):
    app = api_client._transport.app
    mock_ai = Phase3E2EMockAI()
    app.dependency_overrides[resume_get_ai_service_dep] = lambda: mock_ai
    app.dependency_overrides[boss_get_ai_service_dep] = lambda: mock_ai

    # 1. Chrome extension heartbeat activates boss_extension health item
    hb = await api_client.post(
        "/api/boss/heartbeat",
        json={"extension_version": "0.3.0", "active_url": "https://www.zhipin.com/web/geek/job"},
    )
    assert hb.status_code == 200
    assert hb.json()["connected"] is True
    health = await api_client.get("/api/core/health")
    checks = {c["name"]: c for c in health.json()["checks"]}
    assert checks["boss_extension"]["status"] == "ok"

    # 2. Upload resume & export PNG long image
    up = await api_client.post(
        "/api/resume/upload",
        files={"file": ("linyu.docx", _docx_bytes(), "application/vnd.openxmlformats-officedocument.wordprocessingml.document")},
        data={"track": "java_backend"},
    )
    assert up.status_code == 201
    vid = up.json()["id"]
    exp_png = await api_client.post(f"/api/resume/versions/{vid}/export", json={"format": "png"})
    assert exp_png.status_code == 200

    # 3. Configure Boss default resume & threshold
    cfg = await api_client.put(
        "/api/boss/config",
        json={"default_resume_version_id": vid, "score_threshold": 75, "dry_run": True},
    )
    assert cfg.status_code == 200

    # 4. Evaluate qualifying job -> dry_run does not consume quota -> real greet moves to greeted + pending_hr_reply
    ev = await api_client.post(
        "/api/boss/evaluate",
        json={
            "external_job_id": "boss-e2e-88",
            "company": "字节跳动",
            "title": "Java 高并发工程师",
            "salary_range": "30-50K",
            "city": "北京",
            "hr_name": "王女士",
            "hr_active_text": "刚刚活跃",
            "jd_text": "精通 Java、Spring Boot、Redis、Kafka",
        },
    )
    assert ev.status_code == 200
    ev_body = ev.json()
    assert ev_body["passed"] is True
    assert ev_body["resume_image_ready"] is True

    dry = await api_client.post(
        "/api/boss/record-action",
        json={
            "job_posting_id": ev_body["job_posting_id"],
            "application_id": ev_body["application_id"],
            "external_job_id": "boss-e2e-88",
            "company": "字节跳动",
            "title": "Java 高并发工程师",
            "action": "dry_run",
            "dry_run": True,
        },
    )
    assert dry.json()["daily_sent_count"] == 0

    real = await api_client.post(
        "/api/boss/record-action",
        json={
            "job_posting_id": ev_body["job_posting_id"],
            "application_id": ev_body["application_id"],
            "external_job_id": "boss-e2e-88",
            "company": "字节跳动",
            "title": "Java 高并发工程师",
            "resume_version_id": vid,
            "action": "greeted",
            "score": ev_body["match_score"],
            "greeting_sent": ev_body["greeting"],
            "image_status": "pending_hr_reply",
            "dry_run": False,
        },
    )
    assert real.json()["stage"] == "greeted"
    assert real.json()["daily_sent_count"] == 1

    # 5. Kanban reflects record, supports advancing stage to interviewing, and Dashboard reflects interviewing count
    board1 = (await api_client.get("/api/kanban/board")).json()
    assert board1["funnel"]["greeted"] == 1
    assert board1["items"][0]["image_status"] == "pending_hr_reply"
    app_id = board1["items"][0]["id"]

    await api_client.patch(
        f"/api/kanban/applications/{app_id}",
        json={"stage": "interviewing", "image_status": "sent", "interview_time": "2026-11-30 14:00"},
    )
    board2 = (await api_client.get("/api/kanban/board")).json()
    assert board2["funnel"]["interviewing"] == 1
    assert board2["funnel"]["reply_rate"] == 100.0
    assert board2["funnel"]["interview_rate"] == 100.0

    summary = (await api_client.get("/api/core/dashboard/summary")).json()
    assert summary["stage_counts"]["interviewing"] == 1
```

- [ ] **步骤 2：更新 `frontend/src/app/App.tsx`、`Layout.tsx` 与 `DashboardPage.tsx`**

修改 `frontend/src/app/App.tsx`：
```tsx
import { BrowserRouter, Route, Routes } from "react-router-dom";
import { Layout } from "./Layout";
import { DashboardPage } from "../features/dashboard/DashboardPage";
import { ResumeStudioPage } from "../features/resume/ResumeStudioPage";
import { BossDeliveryPage } from "../features/boss/BossDeliveryPage";
import { KanbanPage } from "../features/kanban/KanbanPage";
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
          <Route path="resume" element={<ResumeStudioPage />} />
          <Route path="knowledge" element={<UpcomingPhase title="面试星级知识库 & RAG 问答" phase="Phase 2" />} />
          <Route path="interview" element={<UpcomingPhase title="语音模拟面试与复盘" phase="Phase 2" />} />
          <Route path="boss" element={<BossDeliveryPage />} />
          <Route path="kanban" element={<KanbanPage />} />
          <Route path="settings" element={<SettingsPage />} />
        </Route>
      </Routes>
    </BrowserRouter>
  );
}
```

修改 `frontend/src/app/Layout.tsx`（第 12-19 行移除 Phase 3 徽章）：
```tsx
const NAV_ITEMS = [
  { to: "/", label: "工作台总览", icon: LayoutDashboard },
  { to: "/resume", label: "简历精修台", icon: FileEdit },
  { to: "/knowledge", label: "面试星级知识库", icon: BookOpen, badge: "Phase 2" },
  { to: "/interview", label: "语音模拟面试", icon: Mic, badge: "Phase 2" },
  { to: "/boss", label: "Boss直聘投递", icon: Send },
  { to: "/kanban", label: "投递进度看板", icon: Kanban },
];
```

修改 `frontend/src/features/dashboard/DashboardPage.tsx` 第 64-114 行，将顶栏与 3/4 KPI 卡片增加直达 `/boss` 与 `/kanban` 入口（保持已有数字与文本 `"3 条"`、`"1 场"`、`"2 份"` 完全不变，确保已有 `DashboardPage.test.tsx` 零回归）：
```tsx
        <div className="flex gap-3">
          <button
            type="button"
            onClick={() => {
              setSubmitError("");
              setShowModal(true);
            }}
            className="rounded-lg border border-indigo-200 bg-indigo-50 px-4 py-2 text-sm font-semibold text-indigo-700"
          >
            + 粘贴导入目标 JD
          </button>
          <Link
            to="/boss"
            className="rounded-lg border border-slate-300 bg-white px-4 py-2 text-sm font-semibold text-slate-700 hover:bg-slate-50"
          >
            Boss直聘投递助手
          </Link>
          <Link
            to="/resume"
            className="rounded-lg bg-indigo-600 px-4 py-2 text-sm font-semibold text-white hover:bg-indigo-700"
          >
            进入智能简历精修台 →
          </Link>
        </div>
```
并将第 106-113 行的「投递记录」与「已约面试」卡片改为可跳转 `/kanban` 的联动卡片：
```tsx
        <Link to="/kanban" className="rounded-xl border border-slate-200 bg-white p-4 hover:border-indigo-300">
          <div className="text-xs font-semibold text-slate-500">投递记录</div>
          <div className="mt-1 text-2xl font-extrabold">{summary?.application_count ?? 0} 条</div>
        </Link>
        <Link to="/kanban" className="rounded-xl border border-slate-200 bg-white p-4 hover:border-indigo-300">
          <div className="text-xs font-semibold text-slate-500">已约面试</div>
          <div className="mt-1 text-2xl font-extrabold">{summary?.stage_counts?.interviewing ?? 0} 场</div>
        </Link>
```

- [ ] **步骤 3：运行全量验证套件并确认全部通过**

运行：
```powershell
backend\.venv\Scripts\pytest.exe backend\tests -v; node --check chrome-extension\selectors.js; node --check chrome-extension\background.js; node --check chrome-extension\content.js; node --check chrome-extension\sidepanel.js; node --test chrome-extension\tests\selectors.test.mjs; pnpm --dir frontend test; pnpm --dir frontend build
```
预期：后端 `pytest` 全部通过（无跳过/放宽），Chrome 扩展 JS 语法校验与 `node --test` 全部通过，前端 Vitest 与 `tsc --noEmit && vite build` exit 0。

- [ ] **步骤 4：自动重启前后两端服务并验证 HTTP 200 就绪**

按照全局约束「每次代码更新后自动重启服务」，重启后台守护进程（`127.0.0.1:8000` FastAPI + `127.0.0.1:5173` Vite），然后验证接口与页面可达：
```powershell
Invoke-WebRequest -UseBasicParsing http://127.0.0.1:8000/api/healthz | Select-Object StatusCode; Invoke-WebRequest -UseBasicParsing http://127.0.0.1:8000/api/boss/config | Select-Object StatusCode; Invoke-WebRequest -UseBasicParsing http://127.0.0.1:5173 | Select-Object StatusCode
```
预期：三项均返回 `StatusCode : 200`。

- [ ] **步骤 5：Commit**

```powershell
git add frontend/src/app/App.tsx frontend/src/app/Layout.tsx frontend/src/features/dashboard/DashboardPage.tsx backend/tests/test_e2e_phase3.py
git commit -m "feat(phase3): integrate Boss delivery and Kanban routes with end-to-end verification"
```

---

## 自检核对清单（完成编写与实现后的最终门禁）

1. **规格第 5 节全覆盖**：Chrome MV3 Side Panel（非 `<iframe>`）✅、逐岗确认 + 托管自动双模 ✅、黑名单/HR活跃度/已投去重 ✅、轻量快模型匹配打分与定制招呼语 ✅、高清 PNG 长图发送与 `pending_hr_reply` 回退 ✅、滑块/验证码熔断弹窗鸣音 + 绝无绕过 ✅、Dry-Run 默认开启 ✅、五列可拖拽看板与漏斗 ✅、官网/内推手动录入 ✅、直达定向改简历/模拟面试 ✅。
2. **数据与服务安全**：本地 `data/` 目录零改动、`boss_configs`/`boss_delivery_logs` 增量建表、代码更新后前后两端服务重启并验证 HTTP 200 ✅。
