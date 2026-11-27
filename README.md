<div align="center">

# OfferPilot · 个人 AI 求职工作台

**面向 Java 后端与 AI 应用开发工程师的本地隐私优先、一站式 AI 求职工作台**

[![Python](https://img.shields.io/badge/Python-3.12%2B-3776AB?logo=python&logoColor=white)](https://www.python.org/)
[![FastAPI](https://img.shields.io/badge/FastAPI-0.115%2B-009688?logo=fastapi&logoColor=white)](https://fastapi.tiangolo.com/)
[![React](https://img.shields.io/badge/React-18.3-61DAFB?logo=react&logoColor=black)](https://react.dev/)
[![TypeScript](https://img.shields.io/badge/TypeScript-5.6-3178C6?logo=typescript&logoColor=white)](https://www.typescriptlang.org/)
[![LanceDB](https://img.shields.io/badge/Vector%20DB-LanceDB%20%2B%20FTS5-FF6F00)](https://lancedb.com/)
[![Chrome Extension](https://img.shields.io/badge/Chrome%20Extension-MV3%20Side%20Panel-4285F4?logo=googlechrome&logoColor=white)](./chrome-extension)
[![License: MIT](https://img.shields.io/badge/License-MIT-yellow.svg)](LICENSE)

[核心功能](#-核心功能全景) · [界面预览](#-界面预览) · [系统架构](#-系统架构) · [快速开始](#-快速开始) · [Chrome 扩展](#-chrome-扩展使用指南) · [测试与构建](#-测试与构建) · [隐私与合规](#-隐私安全与合规说明)

</div>

---

## 项目简介

**OfferPilot** 是一套完全运行在本机的全栈求职辅助系统，打通 **「简历精修 → 八股积累与 RAG 问答 → 语音模拟面试 → Boss 直聘背调投递 → 投递进度转化漏斗」** 全流程：

- **本地数据主权**：SQLite 结构化数据、LanceDB 向量索引、本地 ONNX 模型缓存、上传简历与加密后的 API Key 统一存储在本地 `data/` 目录中，默认不上传第三方云盘。
- **双模型智能分流**：支持 OpenAI 兼容双模型路由（主力强模型负责简历精修与面试深挖，轻量快模型负责 JD 匹配打分与招呼语生成），即使在无外网 / LLM 离线状态下，本地向量检索与精排依然可用。
- **工程化全链路闭环**：内置 `FastAPI` + `React 18` + `FastEmbed ONNX` + `Chrome MV3 Side Panel`，覆盖 7 个工作台路由页面与端到端自动化联动。

---

## ✨ 核心功能全景

### 1. 求职工作台总览 & AI 设置体检（`/` · `/settings`）
- **全局总览与 JD 联动中心**：汇总简历版本数、统一 JD 池、投递阶段分布与历史面试记录，支持跨模块目标岗位联动。
- **OpenAI 兼容双模型路由**：预设 **DeepSeek / 阿里云百炼 Qwen / 智谱 GLM / OpenAI 中转站 / Ollama 本地离线** 等配置；API Key 经 `cryptography` 加密落盘，支持模型列表拉取与连通性测试。
- **系统依赖体检 & 一键备份**：自动检测 SQLite WAL 模式、Edge/Chrome 无损导出引擎、`data/` 读写权限、Boss Chrome 扩展心跳及 LanceDB + FTS5 混合检索引擎；支持一键将 `data/` 打包为 ZIP 下载备份。

### 2. 智能简历精修台（`/resume`）
- **原样式解析 & 多版本管理**：支持上传 `.pdf` / `.docx` 简历自动解析为可编辑块，支持版本 `Fork` 派生、绑定目标 JD 岗位，以及基于快照的历史撤回（Undo）。
- **三栏式精修体验**：**左侧实时预览**（支持原样式画布与 3 套预设模板）+ **右上选中段落 Diff 对比精修** + **右下流式简历 Agent 对话**。
- **高清无损导出**：通过本机 Edge / Chrome 无头渲染引擎一键导出高清 **PDF** 与长图 **PNG**（DOCX 原样式在未安装 LibreOffice 时自动走高保真 HTML 降级方案）。

### 3. 面试星级知识库 & 本地混合 RAG 私教（`/knowledge`）
- **海量开源八股自动拆解与清洗**：内置精选高频 Top 200 题库，并支持一键同步 **6 大热门开源面试仓库**（JavaGuide、小林 coding CS-Base、CyC2018 CS-Notes、二哥的 Java 进阶之路、Doocs Advanced-Java、LLM Interview Note）；同步时自动清洗广告与冗余 YAML Frontmatter，将整篇文档拆分为独立知识点。
- **星级优先级与沉浸式阅读弹窗**：
  - 按考频、重要度自动评级并按星级降序排列，支持 **全部平台 / 分类树 / 星级 / 掌握状态** 多维筛选与 **批量删除**。
  - 点击卡片开启 **居中弹窗阅读器**：支持 Markdown/代码高亮/图表渲染、**自测遮盖（遮挡答案 → 思考后揭晓）**、AI 深度扩写、上下题切换与键盘快捷键。
  - 支持本地 `.md` / `.pdf` 文档导入及 **牛客网面经粘贴自动拆分入库**。
- **本地 ONNX 向量 + FTS5 RRF 混合检索 + Cross-Encoder 精排**：
  - 向量化默认使用本地离线 **FastEmbed ONNX（`BAAI/bge-small-zh-v1.5`，512 维）**，结合 **LanceDB 语义召回 + SQLite FTS5 全文检索（RRF 融合）**，再经 **`BAAI/bge-reranker-v2-m3-int8` Cross-Encoder 精排**。
  - 流式 SSE 溯源问答会在回答中生成可点击的 `[1]` `[2]` 引用徽章，点击即可直接弹出对应原题精讲窗口；大模型未连接时自动降级输出本地高准标准答案。

### 4. 语音模拟面试 & 错题本复盘（`/interview`）
- **多模式 1v1 面试**：绑定指定简历版本与目标 JD，提供 `mixed`（综合）、`resume_deep_dive`（简历深挖）、`fundamentals`（八股基础）、`system_design`（系统设计）4 种模式，以及 `strict_bytedance`（字节高压风）、`system_architect`（架构师风）、`friendly_mentor`（温和导师风）3 种面试官风格。
- **实时语音交互 & 五维雷达图**：支持浏览器 Web Speech API 语音转文字（STT）与 **Edge-TTS** 中文语音播报，逐轮实时评分并更新五维能力雷达图。
- **自动错题沉淀**：面试中回答得分偏低的题目自动归档至 **错题本**，支持补充弱点笔记、标记已掌握并随时回顾。

### 5. Boss 直聘 Chrome 侧边栏助手 & 五阶段投递看板（`/boss` · `/kanban`）
- **Chrome MV3 Side Panel 原生附着**：运行在真实 `https://www.zhipin.com` 页面右侧，自动采集候选岗位 JD 与活跃度信息；支持联动企查查 / 爱企查补充企业工商背景信息。
- **智能打分与风控熔断**：结合绑定简历自动计算岗位匹配分并生成个性化招呼语；**默认开启 Dry-Run 演练模式**，遇到滑块或安全校验立即熔断暂停，等待人工验证后恢复。
- **五阶段转化漏斗看板**：按 **待筛选 → 已打招呼 → 沟通中 → 已约面试 → Offer** 五列可视化追踪每条投递记录，实时统计回复率、邀面率与 Offer 转化率。

---

## 📸 界面预览

> 说明：以下展示截图均采用虚构示例信息，并已完成隐私脱敏处理。

### 智能简历精修台（原样式预览 / 段落 Diff / 流式 Agent）
![智能简历精修台](docs/images/resume-studio.png)

### 星级知识库 & 本地混合 RAG 问答
![星级知识库与 RAG 问答](docs/images/knowledge-rag.png)

### 知识点居中阅读弹窗（自测遮盖 / 代码高亮 / 一键专项模拟面）
![知识点弹窗阅读器](docs/images/knowledge-modal.png)

### 语音模拟面试（五阶段深挖 & 实时能力雷达）
![语音模拟面试](docs/images/interview.png)

### 五阶段投递看板 & 转化漏斗
![求职投递进度看板](docs/images/kanban.png)

### AI 双模型路由 & 本地依赖体检
![AI 模型与系统体检](docs/images/settings.png)

---

## 🏗 系统架构

```mermaid
flowchart LR
    U["用户浏览器 (React 18 + Vite :5173)"] -->|"HTTP / SSE"| API["FastAPI 后端服务 (:8000)"]
    EXT["Chrome 扩展 (MV3 Side Panel)"] -->|"本地桥接 HTTP"| API
    EXT -.->|"页面采集 / Dry-Run"| BOSS["Boss直聘与工商查询页"]

    API --> DB["SQLite + FTS5 (data/offerpilot.db)"]
    API --> VDB["LanceDB 向量库 (data/lancedb)"]
    API --> ONNX["FastEmbed ONNX (bge-small-zh + bge-reranker-v2-m3)"]
    API --> EXPORT["Edge / Chrome 无头导出 (PDF & PNG)"]
    API --> LLM["OpenAI 兼容接口 / Ollama (主力强模型 + 轻量快模型)"]
```

---

## 🛠 技术栈

| 层级 | 核心技术与依赖 |
|---|---|
| **前端工作台** | React 18 · TypeScript · Vite · Tailwind CSS · React Router v6 · Lucide Icons · `react-markdown` + `remark-gfm` |
| **后端服务** | Python 3.12+ · FastAPI · Uvicorn · SQLAlchemy 2.0 · Pydantic v2 · `httpx` · `cryptography` |
| **文档处理与导出** | PyMuPDF (`pymupdf`) · `python-docx` · Playwright + 本机 Microsoft Edge / Google Chrome |
| **本地检索引擎** | LanceDB · SQLite FTS5 (RRF) · FastEmbed (`BAAI/bge-small-zh-v1.5`, `BAAI/bge-reranker-v2-m3-int8`) |
| **语音与浏览器扩展** | Web Speech API (STT) · `edge-tts` (TTS) · Chrome Extension Manifest V3 (Side Panel) |
| **自动化测试** | Pytest · `pytest-asyncio` · Vitest · Testing Library · `jsdom` |

---

## 📂 目录结构

```text
OfferPilot/
├── backend/
│   ├── app/
│   │   ├── config.py             # 全局配置与本地 data/ 目录管理（OFFERPILOT_* 环境变量）
│   │   ├── main.py               # FastAPI 入口、路由挂载、CORS 与 /api/healthz
│   │   ├── core/                 # SQLite 模型、加密存储、AI 双模型路由、JD 池、备份与系统体检
│   │   ├── resume/               # PDF/DOCX 解析、文本块编辑、快照撤回、Agent 精修与高清导出
│   │   ├── interview/            # 知识库 CRUD、开源仓库同步拆解、ONNX 向量/RRF/Rerank、模拟面试与 TTS
│   │   └── boss/                 # Boss 候选评价、工商背调、风控审计日志、五阶段看板服务
│   ├── tests/                    # 后端单测与阶段端到端回归测试（pytest）
│   └── pyproject.toml
├── frontend/
│   ├── src/
│   │   ├── app/                  # App.tsx 路由表（7 个工作台页面）与全局侧边导航 Layout.tsx
│   │   ├── features/             # dashboard / resume / knowledge / interview / boss / kanban / settings
│   │   └── shared/               # API 请求封装与共享 TypeScript 类型
│   └── package.json
├── chrome-extension/             # Chrome MV3 Side Panel 扩展（manifest.json / sidepanel / content 脚本）
├── scripts/
│   ├── start.ps1                 # Windows PowerShell 一键启动脚本（支持 -Restart / -NoBrowser）
│   └── start.bat                 # 双击一键启动批处理入口
├── docs/
│   ├── images/                   # README 展示截图（已做隐私脱敏）
│   └── superpowers/              # 架构设计与阶段实现文档
├── data/                         # 运行时本地数据目录（已被 .gitignore 忽略，不提交到 Git）
├── .gitignore
├── LICENSE
└── README.md
```

---

## 🚀 快速开始

### 1. 环境要求
- **操作系统**：Windows 10 / 11（一键脚本针对 Windows PowerShell 优化；Linux / macOS 可使用手动启动命令）
- **Python**：3.12+
- **Node.js**：20+ 与 `pnpm`（若未安装可执行 `npm install -g pnpm`）
- **浏览器**：本机已安装 **Microsoft Edge** 或 **Google Chrome**（用于简历 PDF / 长图高清导出及加载浏览器扩展）
- **可选组件**：LibreOffice（若未安装，DOCX 原样式导出将自动切换高保真 HTML 降级渲染，不影响正常导出）

### 2. 克隆并安装依赖

```powershell
git clone https://github.com/deepwater12318/OfferPilot.git
cd OfferPilot

# 1) 创建 Python 3.12 虚拟环境并安装后端及测试依赖
py -3.12 -m venv backend\.venv
backend\.venv\Scripts\python.exe -m pip install -e "backend[dev]"

# 2) 安装前端依赖
pnpm --dir frontend install
```

### 3. 启动工作台

#### 方式 A：Windows 一键启动（推荐）
双击 [`scripts/start.bat`](scripts/start.bat)，或在项目根目录 PowerShell 运行：

```powershell
.\scripts\start.ps1
```

可用参数：
- `.\scripts\start.ps1 -Restart`：强制重启已占用的 `8000` / `5173` 端口服务
- `.\scripts\start.ps1 -NoBrowser`：仅启动前后端，不自动弹出浏览器

启动成功后：
- 前端工作台地址：`http://127.0.0.1:5173`
- 后端 API & Swagger 文档：`http://127.0.0.1:8000/docs`

#### 方式 B：手动分别启动（开发调试推荐）

> **网络提示**：首次触发本地向量检索或导入同步时，`FastEmbed` 会自动下载 `BAAI/bge-small-zh-v1.5` 与 `BAAI/bge-reranker-v2-m3-int8` ONNX 模型至本地 `data/models/`，国内网络环境建议预先设置 HuggingFace 镜像变量 `HF_ENDPOINT=https://hf-mirror.com`。

```powershell
# 终端 1：启动 FastAPI 后端
$env:HF_ENDPOINT = "https://hf-mirror.com"
$env:HF_HUB_DISABLE_SYMLINKS_WARNING = "1"
backend\.venv\Scripts\uvicorn.exe app.main:app --app-dir backend --host 127.0.0.1 --port 8000 --reload

# 终端 2：启动 Vite 前端
pnpm --dir frontend dev
```

### 4. 首次使用引导
1. 打开 `http://127.0.0.1:5173/settings`（**AI 模型与向量设置**），填写你的大模型 Base URL 与 API Key（或选择 **Ollama 本地离线**），点击「**测试连通性**」并保存。
2. 前往 `/resume` 上传你的 PDF / DOCX 简历建立基准版本。
3. 前往 `/knowledge` 浏览内置高频题库，或点击仓库同步按钮按需拉取开源八股文全库构建本地检索索引。

---

## 🧩 Chrome 扩展使用指南

详细操作见 [`chrome-extension/README.md`](chrome-extension/README.md)，简要步骤如下：

1. 确认 OfferPilot 本地后端已在 `http://127.0.0.1:8000` 运行。
2. 打开 Chrome 地址栏 `chrome://extensions`，开启右上角 **开发者模式**。
3. 点击 **加载已解压的扩展程序**，选择项目根目录下的 `chrome-extension/` 文件夹。
4. 在 Chrome 打开并登录 `https://www.zhipin.com`，筛选目标城市/岗位后点击扩展图标展开侧边栏即可进行 **AI 打分与 Dry-Run 演练**。

---

## ⚙ 环境变量说明

后端通过 `OFFERPILOT_` 前缀读取配置（详见 [`backend/app/config.py`](backend/app/config.py)）：

| 变量名 | 默认值 | 说明 |
|---|---|---|
| `OFFERPILOT_HOST` | `127.0.0.1` | 后端监听地址 |
| `OFFERPILOT_PORT` | `8000` | 后端监听端口 |
| `OFFERPILOT_DATA_DIR` | `<repo>/data` | 本地数据根目录（SQLite、LanceDB、上传与导出、模型缓存） |
| `HF_ENDPOINT` | *(系统默认)* | 可设为 `https://hf-mirror.com` 加速本地 ONNX 模型首次下载 |

---

## 🧪 测试与构建

项目内置完整的后端、前端自动化测试及扩展静态检查：

```powershell
# 1. 后端完整单元测试 & API 回归测试（Pytest）
backend\.venv\Scripts\pytest.exe backend\tests -v

# 2. 前端单元测试（Vitest）与 TypeScript 类型检查 + 生产构建
pnpm --dir frontend test
pnpm --dir frontend build

# 3. Chrome 扩展脚本语法检查
node --check chrome-extension\background.js
node --check chrome-extension\company_content.js
node --check chrome-extension\content.js
node --check chrome-extension\selectors.js
node --check chrome-extension\sidepanel.js
```

---

## 🔒 隐私安全与合规说明

- **敏感数据隔离**：仓库 [`.gitignore`](.gitignore) 已默认忽略 `data/`、`backend/.venv/`、`frontend/node_modules/`、`frontend/dist/` 与 `.env`；**推送 GitHub 前切勿手动强制提交 `data/` 目录**，以免泄露个人简历、数据库、API Key 或本地浏览器状态。
- **第三方站点合规提示**：Boss 直聘侧边栏助手默认启用 **Dry-Run 演练模式** 与安全验证熔断机制，仅用于个人求职信息辅助整理与合规沟通辅助；请自觉控制操作频率并遵守目标平台的服务条款与法律法规，因违规操作引发的账号风险需由使用者自行承担。

---

## 🙏 致谢

知识库同步功能适配并致谢以下优秀开源面试与技术学习仓库：

- [Snailclimb/JavaGuide](https://github.com/Snailclimb/JavaGuide)
- [xiaolincoder/CS-Base](https://github.com/xiaolincoder/CS-Base)
- [CyC2018/CS-Notes](https://github.com/CyC2018/CS-Notes)
- [itwanger/toBeBetterJavaer](https://github.com/itwanger/toBeBetterJavaer)
- [doocs/advanced-java](https://github.com/doocs/advanced-java)
- [wdndev/llm_interview_note](https://github.com/wdndev/llm_interview_note)

---

## 📄 开源协议

本项目采用 [MIT License](LICENSE) 开源协议。
