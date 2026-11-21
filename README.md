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
