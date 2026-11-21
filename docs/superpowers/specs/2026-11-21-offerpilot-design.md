# OfferPilot 个人求职工作台 — 系统蓝图与架构设计规格

- **日期**：2026-11-21
- **状态**：待用户最终审查
- **运行形态**：Windows 本地运行的个人 Web 工作台（`React + TypeScript` 前端 + `Python FastAPI` 本地后端 + `Chrome Side Panel` 扩展；所有数据纯本地化，后续可零业务重写封装桌面壳）
- **目标岗位方向**：Java 后端开发 ＋ AI 应用开发 / 大模型工程（天然支持多版本简历与分方向知识库）
- **首个实现周期**：**Phase 0（统一工作台底座与 AI 设置体检） + Phase 1（模块 1：智能简历精修台）**；Phase 2 与 Phase 3 各自进入后续独立的计划与实现周期。

---

## 1. 系统总览与架构边界

### 1.1 整体分层架构

```mermaid
flowchart TB
    subgraph Client["客户端层（运行于本机浏览器）"]
        WEB["React + Vite + TS 工作台\n(总览 / 简历精修 / 知识库 / 模拟面 / 看板 / 设置)"]
        EXT["Chrome Side Panel 侧边栏扩展\n(附着于 Boss直聘真实官网右侧)"]
    end

    subgraph Backend["FastAPI 本地后端 (127.0.0.1:8000)"]
        CORE["core 共享底座\nAI 双模型路由 · 统一 JD 池 · 看板服务 · 健康检查"]
        RESUME["resume 简历模块\nPDF/DOCX 解析 · 模板/原样式引擎 · Diff Agent · 导出"]
        INTERVIEW["interview 面试模块\n开源仓库同步 · 面经拆题 · 混合 RAG · 语音面试官"]
        BOSS["boss 投递模块\n规则过滤 · 招呼语微调 · 队列状态机 · 看板同步"]
    end

    subgraph Storage["纯本地持久化目录 (./data/)"]
        SQLITE["SQLite (WAL)\nofferpilot.db"]
        LANCE["LanceDB 向量库\n./data/lancedb/"]
        FILES["本地文件区\n简历原件 / 导出 PDF&PNG / 备份包"]
    end

    WEB <-->|"REST + SSE 流式 + WebSocket"| Backend
    EXT <-->|"HTTP + WebSocket (localhost)"| BOSS
    RESUME & INTERVIEW & BOSS -->|"通过 Service 接口共享数据与 AI"| CORE
    CORE & RESUME & INTERVIEW & BOSS --> SQLITE & LANCE & FILES
```

### 1.2 模块隔离原则
1. **单向依赖与接口隔离**：`resume`、`interview`、`boss` 三个业务子包只依赖 `core` 提供的 Service 接口（`AIService`、`JobPostingService`、`ApplicationService`、`ResumeReadService`），**禁止跨业务子包直接读写对方的数据表或内部实现**。
2. **数据完全收敛**：所有持久化资产（SQLite、LanceDB、上传原件、导出 PDF/PNG、配置与日志）统一存放在可配置的 `./data/` 根目录，备份与迁移只需打包该目录。
3. **本地安全边界**：FastAPI 默认仅监听 `127.0.0.1:8000`，仅允许本地工作台源与已配对的 Chrome Extension 访问；API Key 采用 Fernet 对称加密保存于本地 SQLite（本地密钥文件存放在 `./data/.secret.key` 并加入 `.gitignore`），Boss直聘登录态完全由用户在真实 Chrome 扫码维护，系统绝不采集或存储平台账号密码。

### 1.3 仓库目录规划

```text
get-a-job/
├── backend/
│   ├── app/
│   │   ├── main.py                  # FastAPI 入口、路由挂载、CORS 与生命周期管理
│   │   ├── config.py                # 路径与本地环境配置 (DATA_DIR, PORT 等)
│   │   ├── core/                    # 共享底座：DB 连接、AI 路由、JD 池、看板、体检与备份
│   │   ├── resume/                  # 模块 1：PDF/DOCX 解析回写、模板渲染、Agent Diff、导出
│   │   ├── interview/               # 模块 2：仓库同步、面经拆题、标星、混合 RAG、语音面试官
│   │   └── boss/                    # 模块 3：侧边栏桥接 API、黑名单过滤、招呼语微调、队列日志
│   ├── tests/                       # pytest 单元测试、契约测试与 RAG 金标准回归集
│   └── pyproject.toml               # uv / pip 依赖管理
├── frontend/
│   ├── src/
│   │   ├── app/                     # 路由、左侧固定导航壳、全局状态
│   │   ├── features/
│   │   │   ├── dashboard/           # 工作台总览（跨模块联动中心）
│   │   │   ├── resume/              # 模块 1：三栏简历精修台
│   │   │   ├── knowledge/           # 模块 2a：星级知识库 & RAG 问答
│   │   │   ├── mock-interview/      # 模块 2b：语音模拟面试 & 五维复盘
│   │   │   ├── kanban/              # 模块 3b：五列求职进度看板
│   │   │   └── settings/            # AI 模型路由、向量库、语音与体检设置
│   │   └── shared/                  # 通用 API 客户端、SSE/WS Hook、UI 基础组件
│   └── package.json
├── extension/                       # Phase 3：Chrome Manifest V3 Side Panel 扩展（Boss 官网侧边栏）
├── scripts/                         # 一键启动脚本 (start.ps1 / start.bat)
├── data/                            # 运行期本地数据目录（加入 .gitignore）
└── docs/superpowers/specs/          # 正式设计规格与后续计划文档
```

---

## 2. 统一共享数据底座（`core` 模块）

### 2.1 核心 SQLite 表结构（后端统一采用 SQLAlchemy 2.0 + Pydantic v2）

| 表名 | 核心职责 | 关键字段 |
| :--- | :--- | :--- |
| `ai_provider_configs` | 统一 OpenAI 兼容 LLM、Embedding 与语音配置 | `id`, `preset_name`, `base_url`, `api_key_encrypted`, `primary_model`（强模型）, `fast_model`（轻量模型）, `embedding_mode` (`local` \| `api`), `embedding_model`, `embedding_base_url`, `embedding_api_key_encrypted`, `stt_provider` (`web_speech` \| `whisper_api`), `tts_provider` (`edge_tts` \| `openai_tts`), `tts_voice`, `is_active` |
| `resumes` | 简历主实体（底稿分组） | `id`, `title`, `track` (`java_backend` \| `ai_app` \| `general`), `source_file_path`, `source_file_type` (`pdf` \| `docx`), `created_at` |
| `resume_versions` | 多版本简历独立实体 | `id`, `resume_id`, `version_name`（如 `Java后端开发_v3`）, `render_mode` (`template` \| `original_style`), `template_id`, `structured_json`, `original_layout_json`（原样式块与坐标/XML映射）, `exported_pdf_path`, `exported_image_path`, `updated_at` |
| `resume_snapshots` | 历史版本快照（支持一键撤销回滚） | `id`, `version_id`, `structured_json`, `original_layout_json`, `change_summary`, `created_at` |
| `job_postings` | 统一目标 JD 池（三模块联动中心） | `id`, `source` (`boss` \| `manual`), `external_job_id`（Boss 唯一岗位 ID，用于去重）, `company`, `title`, `salary_range`, `city`, `hr_name`, `hr_active_text`, `jd_text`, `track`, `match_score`, `missing_keywords_json`, `url`, `created_at` |
| `applications` | 五列求职进度看板记录 | `id`, `job_posting_id`, `resume_version_id`, `stage` (`to_filter` \| `greeted` \| `chatting` \| `interviewing` \| `offer` \| `archived`), `greeting_sent`, `image_status` (`not_sent` \| `sent` \| `pending_hr_reply`), `interview_time`, `review_notes`, `updated_at` |
| `knowledge_items` | 面试星级知识库条目（Phase 2） | `id`, `title`, `track`, `category`, `source_type` (`github_repo` \| `nowcoder` \| `local_file`), `source_ref`, `content_md`, `base_weight`, `recent_freq`, `computed_star`, `manual_star_override`, `mastery` (`unmastered` \| `fuzzy` \| `mastered`), `updated_at` |
| `wrong_questions` | 模拟面试错题复习本（Phase 2） | `id`, `knowledge_item_id`（可空）, `session_id`, `question_text`, `user_answer`, `ideal_answer`, `weakness_note`, `review_count`, `resolved`, `created_at` |
| `mock_interview_sessions` | 模拟面试会话与五维评分（Phase 2） | `id`, `resume_version_id`, `job_posting_id`（可空）, `mode`, `transcript_json`, `scores_json`（5 维分）, `overall_score`, `summary_md`, `created_at` |

### 2.2 跨模块数据联动闭环
1. **JD → 简历定向精修**：工作台总览或进度看板中点击任意 JD 的「定向改简历」，打开模块 1 并自动绑定 `job_posting_id`，前端高亮简历缺失的 JD 关键词，Agent 对话自动注入 JD 上下文。
2. **简历 → Boss 图片投递**：模块 1 导出高清长图 PNG 后，更新 `resume_versions.exported_image_path`；模块 3 侧边栏直接列出各版本已导出的长图供一键绑定发送。
3. **简历 + JD → 定制模拟面试**：看板「已约面试」卡片点击「按此 JD 模拟面」，打开模块 2 并自动带入所投 `resume_version_id` 与对应 `job_posting_id`，面试官优先深挖简历项目与该 JD 要求的技术栈。
4. **Boss 投递 → 统一 JD 池与看板**：侧边栏每次浏览保存或完成打招呼，自动写入 `job_postings` 与 `applications`（按 `external_job_id` 幂等去重）。

---

## 3. 模块 1：智能简历精修台（`resume`）

### 3.1 三栏 UI 交互规格（严格对齐三区工作流）
- **顶部工具栏**：多版本切换下拉（支持「基于当前版本派生新版本」）、模式切换开关（`预设模板` / `原样式编辑`）、关联目标 JD 徽章（显示匹配度与缺失关键词浮层）、操作按钮（`上传 PDF/Word`、`历史快照`、`导出 PDF`、`导出高清长图`）。
- **左侧栏 · 实时简历画布（约 50% 宽度）**：
  - 渲染 A4 比例实时预览，底部常驻页数与溢出状态提示（如 `1/1 页 · 排版无溢出` 或 `超出第 1 页 4 行 · 建议精简`）。
  - 支持两种选中交互：**单击选中整个结构化块/条目**，或**鼠标拖动框选任意子段文字**；选中区域高亮并显示当前块标签，内容实时同步到右上精修区。
- **右上栏 · 选中段落精修 & Diff 对比（右侧约 55% 高度）**：
  - 默认展示选中块的纯文本/轻格式编辑框，用户输入时通过防抖状态同步，**左侧画布毫秒级实时重绘**。
  - 当右下 Agent 返回改写提案时，此区自动切换为**改前/改后红绿行内 Diff 视图**，提供 `一键采纳`、`带入编辑框微调`、`撤销回退` 三个明确按钮；每次采纳自动生成一条 `resume_snapshots` 快照。
- **右下栏 · 简历 Agent 对话区（右侧约 45% 高度）**：
  - 顶部提供 4 个一键快捷指令芯片：`STAR法则量化`、`贴合JD补关键词`、`精简防超页`、`面试官视角挑刺`。
  - 每次发送自动组装上下文：`当前选中文本 + 所属区块路径 + 完整简历摘要 + 绑定 JD（如有）`。
  - 流式输出回复文本（SSE），同时通过结构化工具/JSON 块输出 `proposed_text` 与 `reason`，前端自动渲染至右上 Diff 对比区。

### 3.2 双模式编辑与渲染引擎

#### 模式 A：预设模板模式（结构化编辑 · 主力推荐）
1. **上传解析管线**：
   - `.pdf` 使用 `PyMuPDF (fitz)` 提取按阅读顺序排列的文本；`.docx` 使用 `python-docx` 读取段落与表格文本。
   - 调用主力 LLM 按严格 Pydantic JSON Schema 解析为 `ResumeStructuredData`（`profile`、`education[]`、`skills[]`、`experiences[]`、`projects[]`、`awards[]`），每个可编辑条目自动分配稳定 `block_id`。
2. **预设模板库**：内置 3 套面向 Java/AI 工程师的干净 HTML/CSS 模板——**极简研发单页版**、**紧凑高密度校招/社招版**、**双栏技术栈突出版**。所有修改实时驱动流式重排，绝不出现重叠或错行。

#### 模式 B：原样式保真编辑模式
1. **`.docx` 原样式编辑与回写**：
   - 解析 `.docx` 的每个段落与表格单元格，为文本节点分配 `block_id`，通过 `mammoth` / 自定义样式提取生成高保真 HTML 预览并绑定点击选中。
   - 用户编辑某段文本时，实时更新前端预览，同时后端通过 `python-docx` 在对应 `<w:p>` 内保留首 `<w:rPr>`（原有字体、字号、加粗、颜色）进行无损文本回写，保存新的 `.docx`。
   - 导出 PDF/PNG 时，Windows 上优先调用已安装的 LibreOffice (`soffice --headless --convert-to pdf`) 或 Word COM 转换以确保 100% 原版式一致；若本机两者均未安装，则明确提示用户并自动降级为「保真 HTML + Playwright 渲染导出」。
2. **`.pdf` 原样式实时改字**：
   - 上传时由 `PyMuPDF` 提取每页底图（抹除原文字区域或按背景色采样填充）以及每个文本块的 `bbox`（坐标宽高）、字号、字体粗细、文本色，序列化为 `original_layout_json`。
   - 前端按精确坐标在原版式画布上渲染可点击/框选的 HTML 文本覆盖层，用户修改文字时实时更新。
   - **溢出边界保护**：前端实时测量编辑后文本框 `scrollHeight / clientHeight`，一旦发生溢出立即标黄预警，提供两个一键修复动作：「微调当前块字号（-0.5pt 步进适配）」或「一键切换至预设模板自动重排」。

### 3.3 无损导出管线（打通模块 3）
- 后端使用 **Playwright Headless Chromium** 加载前端专用打印路由（`@page { size: A4; margin: 0; }`），分别生成：
  - **矢量高清 PDF**：文字可选可复制，兼容大厂 ATS 简历解析系统。
  - **高清长图 PNG**：`device_scale_factor=2`（或 300 DPI 等效清晰度），无损保存至 `./data/exports/{version_id}/resume.png`，并更新 `resume_versions.exported_image_path` 供 Boss直聘侧边栏直接选用。

### 3.4 模块 1 核心 API 契约
- `POST /api/resume/upload`：上传 `.pdf`/`.docx`，返回解析后的 `resume` 与初始 `version`（含结构化 JSON 与原样式映射）。
- `GET /api/resume/versions` / `POST /api/resume/versions/{id}/fork`：列出所有简历版本 / 基于现有版本派生新方向版本。
- `PATCH /api/resume/versions/{id}`：更新版本名称、渲染模式（`template` / `original_style`）、模板 ID 或绑定的目标 `job_posting_id`。
- `PATCH /api/resume/versions/{id}/block`：实时更新指定 `block_id` 文本并按需创建快照。
- `POST /api/resume/versions/{id}/snapshots/{snap_id}/restore`：一键回滚至历史快照。
- `POST /api/resume/versions/{id}/agent/chat`（SSE）：携带 `selected_block_id`、`selected_text`、`instruction`、`job_posting_id`，流式返回分析说明与结构化 `diff_proposal`。
- `POST /api/resume/versions/{id}/export`：参数 `format=pdf|png`，返回导出文件路径与前端下载 URL。

---

## 4. 模块 2：星级面试知识库、混合 RAG 与语音模拟面试（`interview`）

### 4.1 资料库接入与双维度标星算法
- **数据源接入器（3 类）**：
  1. **开源 Markdown 仓库同步器**：内置 JavaGuide、小林 coding 与精选大模型/RAG/Agent 开源仓库配置，通过 Git 浅克隆/增量拉取本地解析 Markdown 标题树入库，干净合法且可增量更新。
  2. **牛客面经智能拆题器**：支持用户直接粘贴整篇面经文本（或导入导出的文本/Markdown），由 LLM 自动拆分为独立面试题、识别公司与方向、匹配已有知识点做语义去重（余弦相似度 ≥ 0.88 视为同考点并使 `recent_freq += 1`）。
  3. **个人资料导入器**：支持拖拽导入本地 `.md`、`.pdf` 笔记。
- **综合标星计算（1.0~5.0 星，支持手动覆盖）**：
  - 公式：`computed_star = clamp(round(base_weight * 0.6 + min(5.0, 1.0 + log2(1 + recent_freq)) * 0.4, 1), 1.0, 5.0)`
  - 展示星级优先取 `manual_star_override ?? computed_star`；默认排序优先展示「高星级 + 未掌握/模糊」考点。

### 4.2 混合检索 RAG 问答引擎
- **切分与双索引**：按 Markdown `H1–H3` 标题边界执行父子语义切分（子块 300~500 字用于精准召回，返回时自动拼接父级上下文），同时写入：
  - **LanceDB 本地向量库**（默认使用本地免费 `BAAI/bge-small-zh-v1.5` CPU 推理，设置页可切换 OpenAI 兼容 Embedding API）；
  - **SQLite FTS5 全文检索表**（精准命中 `MVCC`、`TIME_WAIT`、`Redlock`、`Rerank` 等专业缩写与术语）。
- **召回与强引用输出**：查询时并发执行向量 Top-10 与 FTS5 Top-10，采用 RRF（Reciprocal Rank Fusion）合并取 Top-5；System Prompt 强制要求回答中每个核心结论附带 `[ref:chunk_id]` 标记，前端渲染为可点击原文徽章（点击直接定位左侧知识库原文段落与星级）。

### 4.3 语音模拟面试官与错题闭环
- **5 阶段面试状态机**：
  1. `intro`（自我介绍与技术栈摸底）
  2. `resume_deep_dive`（读取选定简历项目，针对核心难点连追 2~3 层工程细节）
  3. `fundamentals`（结合绑定 JD 与高星未掌握知识点抽查八股）
  4. `system_design`（高并发 Java 或 RAG/Agent 落地场景设计）
  5. `wrap_up`（生成五维能力雷达评分：`项目深度 / 八股基础 / 系统设计 / AI工程 / 表达条理`、逐题改进话术与总结）
- **免费优先的语音双模**：
  - STT（语音转文字）：默认使用浏览器内置 **Web Speech API（零成本即用）**，支持在设置页切换 OpenAI 兼容 **Whisper API**。
  - TTS（面试官语音播报）：默认调用后端 `edge-tts` 生成自然中文语音流（零成本），支持切换 OpenAI TTS；界面随时可切纯文字模式。
- **错题反写闭环**：复盘报告中单题得分 `< 70` 的题目自动写入 `wrong_questions`，若关联了已有 `knowledge_items`，自动将其掌握度降级为 `unmastered` 或 `fuzzy`。

---

## 5. 模块 3：Boss直聘官网原生侧边栏助手 & 求职进度看板（`boss`）

### 5.1 为什么采用「Chrome Side Panel + 真实官网」而非网页 `<iframe>`
- Boss直聘官网通过 `X-Frame-Options` / `CSP` 严格禁止被常规网页 `<iframe>` 嵌套；且强行重画一套脱离官网的抓取列表既容易因接口/DOM 变动失效，也丢失了 Boss 官网原生强大的多维筛选条。
- 因此模块 3 采用 **Chrome Manifest V3 Side Panel 扩展**直接附着在用户真实打开的 `https://www.zhipin.com` 标签页右侧（左 ~70% 为原生 Boss 官网，右 ~30% 为 OfferPilot 投递助手侧边栏），直接通过 `http://127.0.0.1:8000` 与本地后端通信：
  - 100% 沿用 Boss 官网原生搜索与筛选（城市、区县、薪资、经验、规模、活跃度）；
  - 使用用户真实 Chrome 浏览器指纹与扫码登录态，抗风控能力最强；
  - 遇到安全校验就在左侧原页面眼前，人工手动通过极其顺手。

### 5.2 侧边栏双模式投递流与图片简历联动
- **模式 1：逐岗确认模式（先看后发）**：用户选好 Boss 筛选列表后点击开始，Content Script 逐条读取岗位卡片与详情 JD → 发给本地后端做黑名单检查（外包/驻场关键词、HR 长期未活跃、`external_job_id` 已投去重）并用**轻量快模型**计算匹配度与微调打招呼语 → 侧边栏高亮展示拟发送招呼语 → 用户点击「发送招呼 + 图片简历」或「跳过下一岗」。
- **模式 2：托管自动模式（达标连发）**：设定 AI 匹配阈值（如 `≥ 75%`）、随机操作间隔（默认 `18~42` 秒）与每日安全配额上限（默认 `60` 次），达标岗位自动按节流队列依次处理。
- **高清图片简历自动投递策略**：
  - 侧边栏直接选择模块 1 某简历版本导出的高清 PNG（由本地后端提供文件流给扩展构造上传）。
  - 打招呼进入聊天窗口后，先检测聊天工具栏的图片发送控件是否可用：**可用则自动附发高清长图并记 `image_status = sent`；若平台规则限制必须对方回复后才可发图，绝不盲点报错，自动记 `image_status = pending_hr_reply` 同步至看板供后续一键补发**。
- **防风控熔断（强制铁律）**：
  - Content Script 持续监测滑块验证弹窗、安全拦截页、登录失效跳转或关键按钮选择器缺失。
  - **一旦触发任何一项，立即冻结投递队列、保留当前网页现场、侧边栏弹出高醒目橙色提示条并播放提示音**，等待用户在左侧 Boss 官网手动完成验证后点击「已完成验证，继续投递」恢复；**系统绝不包含任何尝试绕过验证码或反爬校验的逻辑**。

### 5.3 五列求职进度看板（工作台内）
- 展示顶部求职转化漏斗（`待筛选 → 已打招呼 → 沟通中（回复率） → 已约面试（邀面率） → Offer`）与五列可拖拽卡片看板。
- 支持手动录入大厂官网/内推投递或粘贴 JD；每张卡片记录所投简历版本、长图状态、面试时间与复盘笔记，并提供一键跳转按钮：**「定向改简历（模块 1）」** 与 **「按此 JD 发起模拟面试（模块 2）」**。

---

## 6. AI 设置体检、错误处理与降级矩阵

### 6.1 设置与系统体检（`/api/core/health`）
- **主力 / 轻量双模型分流**：复杂推理（简历解析、Diff 改写、模拟面试深挖与复盘）走 `primary_model`；高频轻量任务（批量 JD 匹配打分、招呼语微调）走 `fast_model`，兼顾速度与 Token 成本。
- **一键健康体检**：检查 4 项本地依赖并输出明确修复指引——`SQLite 可写性`、`LanceDB 与 Embedding 可用性`、`PDF/PNG 导出引擎（Playwright/LibreOffice）`、`Chrome 侧边栏配对状态`。
- **一键备份**：将 `./data/` 目录压缩为带时间戳的 `.zip` 供本地归档。

### 6.2 确定性错误处理与降级表

| 风险场景 | 检测机制 | 确定性降级/恢复行为 |
| :--- | :--- | :--- |
| LLM API 429 限流 / 超时 / 断流 | HTTP 状态码 + 30s 首字超时 | 指数退避重试 2 次；流式断线保留已输出的半截内容并提示「重试或切换模型」，不清空用户输入 |
| PDF 解析失真或原样式改字溢出 | 解析后块数校验 + 前端 `scrollHeight > clientHeight` | 解析低置信度时展示原始文本供校正；原样式溢出即时标黄并提供「微调字号」或「一键切预设模板」 |
| `.docx` 原样式导出缺少 LibreOffice/Word | 启动体检 & 导出前探测 | 明确提示本机未检测到 LibreOffice，自动降级为保真 HTML + Playwright 渲染导出，不报 500 崩溃 |
| 开源仓库拉取网络失败（GitHub 不通） | Git 命令超时与退出码检测 | 支持配置代理/镜像地址或导入本地已下载的 ZIP/文件夹，不影响已有知识库查询 |
| 模拟面试麦克风无权限 / Edge-TTS 断网 | 浏览器 Media/Speech 异常回调 & 后端异常 | 自动切换为纯文字对话输入框并顶部轻提示，保持当前面试轮次与上下文零丢失 |
| Boss直聘滑块验证 / 登录过期 / DOM 改版 | URL 与安全弹窗特征监控 + 选择器超时 | 立刻暂停任务队列、记录断点与日志、提醒人工在原页面处理；选择器失效时输出具体缺失元素名便于维护 |

---

## 7. 分层测试与验证策略

1. **后端单元测试与 API 契约测试（`pytest` + `httpx.AsyncClient`）**：
   - 使用独立临时 SQLite 与 `MockAIService` 覆盖所有核心逻辑：PDF/DOCX 提取与 XML 样式回写、JSON Schema 校验、快照回滚、Markdown 父子切分、双维度标星公式、黑名单/去重过滤、状态流转。
2. **RAG 召回质量回归测试（Phase 2 质量门禁）**：
   - 维护 20 道涵盖 Java 高并发/JVM/MySQL/Redis 与 RAG/Agent 的金标准测试题集，自动化校验混合检索 Top-5 命中率与回答引用标注完整率。
3. **前端交互与导出 E2E 验证**：
   - 重点覆盖模块 1 三栏交互（框选同步 → 手动编辑实时更新 → Diff 一键采纳与快照回滚 → 导出 PDF 与 PNG 非空且尺寸符合 A4 比例）。
4. **Boss 侧边栏演练模式（Dry-Run 安全门禁，Phase 3）**：
   - 提供显式 `Dry-Run` 开关：完整跑通列表读取、黑名单过滤、AI 匹配打分与定制招呼语生成流程，但**屏蔽真实点击「立即沟通/发送」动作**，验证无误后方可切回真实投递模式。

---

## 8. 分阶段落地路线图

每个阶段完成后均产出可独立运行、可实际用于求职的完整版本：

| 阶段 | 范围 | 独立验收标准（交付即可用） |
| :--- | :--- | :--- |
| **Phase 0（首批启动）** | 统一工作台骨架、SQLite 共享底座、OpenAI 兼容双模型路由、工作台总览壳子、AI 设置与系统体检页、Windows 一键启动脚本 | 一键启动后可打开本地工作台，配置 DeepSeek/Qwen/Ollama 等接口并测试连通，可录入/管理目标 JD |
| **Phase 1（首批启动）** | 模块 1：智能简历精修台（PDF/DOCX 上传解析、多版本管理、左红/右上黄 Diff/右下蓝 Agent 三栏交互、3 套预设模板 + 原样式编辑、快照回滚、高清 PDF & 长图 PNG 导出） | 上传你的真实简历即可在网页框选改写、关联 JD 诊断并无损导出 Java 版 & AI 版高清 PDF 与长图 |
| **Phase 2（第二周期）** | 模块 2：JavaGuide/小林coding/AI 专题同步、牛客面经粘贴拆题去重、双维度标星与掌握度、LanceDB + FTS5 混合 RAG（带原文跳转引用）、Web Speech + Edge-TTS 语音模拟面试与错题本 | 可系统按星级刷题、带出处问答，并基于模块 1 简历开展项目深挖语音模拟面试与错题复盘 |
| **Phase 3（第三周期）** | 模块 3：Boss直聘 Chrome Side Panel 扩展（原生官网联动、逐岗确认/托管双模、定制招呼语、模块 1 高清长图自动投递、验证码暂停护栏、Dry-Run 演练）+ 五列求职进度看板闭环 | 在真实 Chrome Boss 官网右侧打开助手侧边栏，完成安全筛选打招呼并自动打通看板 → 改简历 → 模拟面全闭环 |
