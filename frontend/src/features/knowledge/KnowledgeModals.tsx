/**
 * @file 知识库三大导入与同步弹窗组件集合
 * 包含：
 * 1. SyncRepoModal：同步开源八股 Git 仓库（支持预设一键全量同步、镜像站加速、本地 Markdown 目录扫描）；
 * 2. NowcoderModal：粘贴牛客面经文本自动拆题、语义去重并叠加近期考频涨星；
 * 3. LocalImportModal：本地 .md/.txt/.pdf 上传或手动新建 Markdown 知识点。
 */
import { useEffect, useState } from "react";
import { FolderGit2, FileUp, Plus, Sparkles, X } from "lucide-react";
import { formatErrorMessage } from "../../shared/api";
import {
  createKnowledgeItem,
  fetchRepoPresets,
  importLocalDocument,
  importNowcoderText,
  syncAllPresetRepos,
  syncMarkdownRepo,
} from "./api";
import type { KnowledgeTrack, RepoPreset } from "./types";

/** 预设知识点分类目录选项 */
const CATEGORY_OPTIONS = [
  "Java 基础与集合",
  "JVM 与垃圾回收",
  "JUC 并发编程",
  "Spring 与微服务",
  "MySQL 事务与索引",
  "Redis 缓存与分布式",
  "计算机网络",
  "操作系统与 Linux",
  "消息队列与分布式系统",
  "系统设计与高并发场景",
  "大模型与 RAG 检索",
  "Agent 编排与工程实战",
  "牛客高频面经拆解库",
  "个人资料笔记",
];

interface SyncRepoModalProps {
  open: boolean;
  onClose: () => void;
  onDone: (msg: string) => void;
}

/**
 * 多仓库同步弹窗组件
 * 支持从预置平台挑选单库同步、一键全量同步 6 大八股平台、或指定本地目录/自定义 Git URL。
 */
export function SyncRepoModal({ open, onClose, onDone }: SyncRepoModalProps) {
  const [presets, setPresets] = useState<RepoPreset[]>([]);
  const [selectedPreset, setSelectedPreset] = useState("javaguide");
  const [repoUrl, setRepoUrl] = useState("");
  const [mirrorUrl, setMirrorUrl] = useState("");
  const [localPath, setLocalPath] = useState("");
  const [track, setTrack] = useState<KnowledgeTrack>("java_backend");
  const [maxFiles, setMaxFiles] = useState(500);
  const [submitting, setSubmitting] = useState(false);
  const [syncingAll, setSyncingAll] = useState(false);
  const [error, setError] = useState("");

  useEffect(() => {
    if (!open) return;
    // 打开弹窗时拉取后端预置的开源八股仓库清单
    fetchRepoPresets()
      .then((list) => {
        setPresets(list);
        if (list.length > 0 && !selectedPreset) {
          setSelectedPreset(list[0].id);
        }
      })
      .catch(() => {
        // 预设拉取失败时保留当前默认选项，不阻断用户手动输入路径
      });
  }, [open, selectedPreset]);

  if (!open) return null;

  const activePreset = presets.find((p) => p.id === selectedPreset);

  /** 提交单个仓库或本地目录同步请求 */
  const handleSubmit = async (e: React.FormEvent) => {
    e.preventDefault();
    setSubmitting(true);
    setError("");
    try {
      const res = await syncMarkdownRepo({
        // 当用户填写了本地路径或自定义 Git 地址时，优先使用自定义源而非预置 ID
        preset_id: localPath.trim() || repoUrl.trim() ? undefined : selectedPreset,
        repo_url: repoUrl.trim(),
        mirror_url: mirrorUrl.trim(),
        local_path: localPath.trim(),
        track: activePreset && !repoUrl.trim() && !localPath.trim() ? activePreset.track : track,
        max_files: maxFiles,
      });
      if (!res.ok) {
        setError(res.message);
        return;
      }
      onDone(res.message);
      onClose();
    } catch (err) {
      setError(formatErrorMessage(err));
    } finally {
      setSubmitting(false);
    }
  };

  /** 一键全量同步全部预置八股仓库 */
  const handleSyncAll = async () => {
    setSyncingAll(true);
    setError("");
    try {
      const res = await syncAllPresetRepos(Math.max(100, maxFiles));
      onDone(res.message);
      onClose();
    } catch (err) {
      setError(formatErrorMessage(err));
    } finally {
      setSyncingAll(false);
    }
  };

  return (
    <div className="fixed inset-0 z-50 flex items-center justify-center bg-slate-900/40 p-4">
      <div className="w-full max-w-xl rounded-2xl border border-slate-200 bg-white shadow-2xl">
        <div className="flex items-center justify-between border-b border-slate-100 px-6 py-4">
          <div className="flex items-center gap-2">
            <FolderGit2 className="h-5 w-5 text-indigo-600" />
            <h3 className="text-base font-bold text-slate-900">同步全网八股仓库 / 本地 Markdown 目录</h3>
          </div>
          <button
            type="button"
            onClick={onClose}
            className="rounded-lg p-1.5 text-slate-400 hover:bg-slate-100 hover:text-slate-700"
          >
            <X className="h-4 w-4" />
          </button>
        </div>

        <form onSubmit={handleSubmit} className="space-y-4 p-6 text-sm">
          <div>
            <div className="mb-1.5 flex items-center justify-between">
              <label className="text-xs font-semibold text-slate-600">
                精选开源八股平台预设（已清理广告与非技术随笔）
              </label>
              <button
                type="button"
                disabled={submitting || syncingAll}
                onClick={() => void handleSyncAll()}
                className="inline-flex items-center gap-1 rounded-lg bg-emerald-600 px-2.5 py-1 text-[11px] font-semibold text-white hover:bg-emerald-700 disabled:opacity-50"
              >
                <Sparkles className="h-3 w-3" />
                {syncingAll ? "全量拉取建索引中..." : "一键全量同步 6 大八股平台"}
              </button>
            </div>
            <div className="grid max-h-56 grid-cols-1 gap-2 overflow-y-auto pr-1">
              {presets.map((p) => (
                <button
                  key={p.id}
                  type="button"
                  onClick={() => {
                    setSelectedPreset(p.id);
                    setTrack(p.track);
                  }}
                  className={`rounded-xl border px-3.5 py-2 text-left transition ${
                    selectedPreset === p.id && !localPath.trim() && !repoUrl.trim()
                      ? "border-indigo-500 bg-indigo-50/70"
                      : "border-slate-200 hover:bg-slate-50"
                  }`}
                >
                  <div className="text-xs font-semibold text-slate-800">{p.name}</div>
                  <div className="mt-0.5 text-[11px] text-slate-500">{p.description}</div>
                </button>
              ))}
            </div>
          </div>

          <div className="grid grid-cols-2 gap-3">
            <div>
              <label className="mb-1 block text-xs font-medium text-slate-600">镜像站 URL（可选，防超时）</label>
              <input
                value={mirrorUrl}
                onChange={(e) => setMirrorUrl(e.target.value)}
                placeholder="https://gh-proxy.com/https://github.com/..."
                className="w-full rounded-lg border border-slate-200 px-3 py-2 text-xs outline-none focus:border-indigo-500"
              />
            </div>
            <div>
              <label className="mb-1 block text-xs font-medium text-slate-600">单库最多导入篇数</label>
              <input
                type="number"
                min={5}
                max={2000}
                value={maxFiles}
                onChange={(e) => setMaxFiles(Number(e.target.value) || 500)}
                className="w-full rounded-lg border border-slate-200 px-3 py-2 text-xs outline-none focus:border-indigo-500"
              />
            </div>
          </div>

          <div>
            <label className="mb-1 block text-xs font-medium text-slate-600">
              或直接扫描本地已克隆 Markdown 目录（离线推荐）
            </label>
            <input
              value={localPath}
              onChange={(e) => setLocalPath(e.target.value)}
              placeholder="例如 D:\notes\JavaGuide\docs"
              className="w-full rounded-lg border border-slate-200 px-3 py-2 text-xs outline-none focus:border-indigo-500"
            />
          </div>

          <div>
            <label className="mb-1 block text-xs font-medium text-slate-600">自定义 Git 仓库地址（可选）</label>
            <input
              value={repoUrl}
              onChange={(e) => setRepoUrl(e.target.value)}
              placeholder="https://github.com/your/notes.git"
              className="w-full rounded-lg border border-slate-200 px-3 py-2 text-xs outline-none focus:border-indigo-500"
            />
          </div>

          {error && (
            <div className="rounded-lg border border-rose-200 bg-rose-50 px-3 py-2 text-xs text-rose-700">
              {error}
            </div>
          )}

          <div className="flex justify-end gap-2 pt-2">
            <button
              type="button"
              onClick={onClose}
              className="rounded-lg border border-slate-200 px-4 py-2 text-xs font-medium text-slate-600 hover:bg-slate-50"
            >
              取消
            </button>
            <button
              type="submit"
              disabled={submitting}
              className="rounded-lg bg-indigo-600 px-4 py-2 text-xs font-semibold text-white hover:bg-indigo-700 disabled:opacity-50"
            >
              {submitting ? "正在切片与建索引..." : "立即同步并建立索引"}
            </button>
          </div>
        </form>
      </div>
    </div>
  );
}

interface NowcoderModalProps {
  open: boolean;
  onClose: () => void;
  onDone: (msg: string) => void;
}

/**
 * 牛客面经拆题导入弹窗
 * 粘贴原始面经文本后，后端自动按题拆分并与已有知识库做语义相似度合并，命中相似题则自动叠加近期考频涨星。
 */
export function NowcoderModal({ open, onClose, onDone }: NowcoderModalProps) {
  const [company, setCompany] = useState("");
  const [track, setTrack] = useState<KnowledgeTrack>("java_backend");
  const [rawText, setRawText] = useState("");
  const [submitting, setSubmitting] = useState(false);
  const [error, setError] = useState("");

  if (!open) return null;

  /** 校验面经长度并提交后端拆题与语义去重 */
  const handleSubmit = async (e: React.FormEvent) => {
    e.preventDefault();
    if (rawText.trim().length < 5) {
      setError("请粘贴至少 5 个字的面经内容");
      return;
    }
    setSubmitting(true);
    setError("");
    try {
      const res = await importNowcoderText({
        raw_text: rawText.trim(),
        company: company.trim() || "牛客面经",
        track,
      });
      onDone(
        `面经拆解入库完成：新增 ${res.created_count} 题，语义去重并提升近期考频 ${res.merged_count} 题`
      );
      setRawText("");
      onClose();
    } catch (err) {
      setError(formatErrorMessage(err));
    } finally {
      setSubmitting(false);
    }
  };

  return (
    <div className="fixed inset-0 z-50 flex items-center justify-center bg-slate-900/40 p-4">
      <div className="w-full max-w-xl rounded-2xl border border-slate-200 bg-white shadow-2xl">
        <div className="flex items-center justify-between border-b border-slate-100 px-6 py-4">
          <div className="flex items-center gap-2">
            <Sparkles className="h-5 w-5 text-amber-500" />
            <h3 className="text-base font-bold text-slate-900">粘贴牛客面经 · 智能拆题与自动涨星</h3>
          </div>
          <button
            type="button"
            onClick={onClose}
            className="rounded-lg p-1.5 text-slate-400 hover:bg-slate-100 hover:text-slate-700"
          >
            <X className="h-4 w-4" />
          </button>
        </div>

        <form onSubmit={handleSubmit} className="space-y-4 p-6 text-sm">
          <div className="grid grid-cols-2 gap-3">
            <div>
              <label className="mb-1 block text-xs font-medium text-slate-600">公司 / 面试轮次标签</label>
              <input
                value={company}
                onChange={(e) => setCompany(e.target.value)}
                placeholder="例如：字节后端一面"
                className="w-full rounded-lg border border-slate-200 px-3 py-2 text-xs outline-none focus:border-indigo-500"
              />
            </div>
            <div>
              <label className="mb-1 block text-xs font-medium text-slate-600">归属方向</label>
              <select
                value={track}
                onChange={(e) => setTrack(e.target.value as KnowledgeTrack)}
                className="w-full rounded-lg border border-slate-200 bg-white px-3 py-2 text-xs outline-none focus:border-indigo-500"
              >
                <option value="java_backend">Java 高并发后端</option>
                <option value="ai_app">AI 应用 / RAG & Agent</option>
              </select>
            </div>
          </div>

          <div>
            <label className="mb-1 block text-xs font-medium text-slate-600">
              粘贴面经原文（支持按编号自动拆分问题，已有相似考点会自动叠加近期考频涨星）
            </label>
            <textarea
              rows={7}
              value={rawText}
              onChange={(e) => setRawText(e.target.value)}
              placeholder={"1. Redis WatchDog 锁续期机制及主从脑裂丢锁怎么处理？\n2. MySQL MVCC ReadView 与间隙锁如何解决幻读？"}
              className="w-full rounded-xl border border-slate-200 px-3.5 py-2.5 text-xs outline-none focus:border-indigo-500"
            />
          </div>

          {error && (
            <div className="rounded-lg border border-rose-200 bg-rose-50 px-3 py-2 text-xs text-rose-700">
              {error}
            </div>
          )}

          <div className="flex justify-end gap-2">
            <button
              type="button"
              onClick={onClose}
              className="rounded-lg border border-slate-200 px-4 py-2 text-xs font-medium text-slate-600 hover:bg-slate-50"
            >
              取消
            </button>
            <button
              type="submit"
              disabled={submitting}
              className="rounded-lg bg-indigo-600 px-4 py-2 text-xs font-semibold text-white hover:bg-indigo-700 disabled:opacity-50"
            >
              {submitting ? "正在拆题与语义去重..." : "拆题入库并更新考频星级"}
            </button>
          </div>
        </form>
      </div>
    </div>
  );
}

interface LocalImportModalProps {
  open: boolean;
  onClose: () => void;
  onDone: (msg: string) => void;
}

/**
 * 本地资料导入与手动新建知识点弹窗
 * 提供「上传本地文件（.md / .txt / .pdf）」和「手动录入 Markdown 考点」两个切换页签。
 */
export function LocalImportModal({ open, onClose, onDone }: LocalImportModalProps) {
  const [tab, setTab] = useState<"file" | "manual">("file");
  const [file, setFile] = useState<File | null>(null);
  const [track, setTrack] = useState<KnowledgeTrack>("java_backend");
  const [category, setCategory] = useState("JVM 与并发编程");
  const [title, setTitle] = useState("");
  const [companyTag, setCompanyTag] = useState("个人整理");
  const [contentMd, setContentMd] = useState("");
  const [baseWeight, setBaseWeight] = useState(4.0);
  const [submitting, setSubmitting] = useState(false);
  const [error, setError] = useState("");

  if (!open) return null;

  /** 根据当前页签分别执行文件上传切片或手动创建知识点 */
  const handleSubmit = async (e: React.FormEvent) => {
    e.preventDefault();
    setSubmitting(true);
    setError("");
    try {
      if (tab === "file") {
        if (!file) {
          setError("请先选择一个 .md / .txt / .pdf 文件");
          setSubmitting(false);
          return;
        }
        const res = await importLocalDocument(file, track, category);
        onDone(`已导入本地文档《${res.title}》，切分生成 ${res.chunk_count} 个检索切片`);
        setFile(null);
      } else {
        if (!title.trim() || !contentMd.trim()) {
          setError("请填写知识点标题与 Markdown 正文");
          setSubmitting(false);
          return;
        }
        const created = await createKnowledgeItem({
          title: title.trim(),
          track,
          category,
          company_tag: companyTag.trim(),
          content_md: contentMd.trim(),
          base_weight: baseWeight,
        });
        onDone(`已新增知识点《${created.title}》（${created.display_star} ★）`);
        setTitle("");
        setContentMd("");
      }
      onClose();
    } catch (err) {
      setError(formatErrorMessage(err));
    } finally {
      setSubmitting(false);
    }
  };

  return (
    <div className="fixed inset-0 z-50 flex items-center justify-center bg-slate-900/40 p-4">
      <div className="w-full max-w-xl rounded-2xl border border-slate-200 bg-white shadow-2xl">
        <div className="flex items-center justify-between border-b border-slate-100 px-6 py-4">
          <div className="flex items-center gap-2">
            <FileUp className="h-5 w-5 text-indigo-600" />
            <h3 className="text-base font-bold text-slate-900">导入本地资料 / 手动新建知识点</h3>
          </div>
          <button
            type="button"
            onClick={onClose}
            className="rounded-lg p-1.5 text-slate-400 hover:bg-slate-100 hover:text-slate-700"
          >
            <X className="h-4 w-4" />
          </button>
        </div>

        <div className="flex gap-2 border-b border-slate-100 px-6 pt-3">
          <button
            type="button"
            onClick={() => setTab("file")}
            className={`border-b-2 pb-2.5 text-xs font-semibold transition ${
              tab === "file"
                ? "border-indigo-600 text-indigo-600"
                : "border-transparent text-slate-500 hover:text-slate-800"
            }`}
          >
            <FileUp className="mr-1 inline h-3.5 w-3.5" />
            上传本地 .md / .txt / .pdf
          </button>
          <button
            type="button"
            onClick={() => setTab("manual")}
            className={`border-b-2 pb-2.5 text-xs font-semibold transition ${
              tab === "manual"
                ? "border-indigo-600 text-indigo-600"
                : "border-transparent text-slate-500 hover:text-slate-800"
            }`}
          >
            <Plus className="mr-1 inline h-3.5 w-3.5" />
            手动录入 Markdown 考点
          </button>
        </div>

        <form onSubmit={handleSubmit} className="space-y-4 p-6 text-sm">
          <div className="grid grid-cols-2 gap-3">
            <div>
              <label className="mb-1 block text-xs font-medium text-slate-600">技术方向</label>
              <select
                value={track}
                onChange={(e) => setTrack(e.target.value as KnowledgeTrack)}
                className="w-full rounded-lg border border-slate-200 bg-white px-3 py-2 text-xs outline-none focus:border-indigo-500"
              >
                <option value="java_backend">Java 高并发后端</option>
                <option value="ai_app">AI 应用 / RAG & Agent</option>
                <option value="general">通用工程基础</option>
              </select>
            </div>
            <div>
              <label className="mb-1 block text-xs font-medium text-slate-600">分类目录</label>
              <select
                value={category}
                onChange={(e) => setCategory(e.target.value)}
                className="w-full rounded-lg border border-slate-200 bg-white px-3 py-2 text-xs outline-none focus:border-indigo-500"
              >
                {CATEGORY_OPTIONS.map((c) => (
                  <option key={c} value={c}>
                    {c}
                  </option>
                ))}
              </select>
            </div>
          </div>

          {tab === "file" ? (
            <div className="rounded-xl border-2 border-dashed border-slate-200 bg-slate-50/70 p-6 text-center">
              <input
                type="file"
                accept=".md,.markdown,.txt,.pdf"
                onChange={(e) => setFile(e.target.files?.[0] ?? null)}
                className="mx-auto block text-xs text-slate-600 file:mr-3 file:rounded-lg file:border-0 file:bg-indigo-50 file:px-3 file:py-1.5 file:text-xs file:font-semibold file:text-indigo-700 hover:file:bg-indigo-100"
              />
              <p className="mt-2 text-xs text-slate-500">支持个人八股笔记、项目架构复盘、PDF 讲义（自动切分 Parent-Child 切片）</p>
            </div>
          ) : (
            <>
              <div className="grid grid-cols-3 gap-3">
                <div className="col-span-2">
                  <label className="mb-1 block text-xs font-medium text-slate-600">知识点标题</label>
                  <input
                    value={title}
                    onChange={(e) => setTitle(e.target.value)}
                    placeholder="例如：Caffeine + Redis 二级缓存如何保证一致性？"
                    className="w-full rounded-lg border border-slate-200 px-3 py-2 text-xs outline-none focus:border-indigo-500"
                  />
                </div>
                <div>
                  <label className="mb-1 block text-xs font-medium text-slate-600">基础考频权重 (1-5)</label>
                  <input
                    type="number"
                    min={1}
                    max={5}
                    step={0.5}
                    value={baseWeight}
                    onChange={(e) => setBaseWeight(Number(e.target.value) || 4)}
                    className="w-full rounded-lg border border-slate-200 px-3 py-2 text-xs outline-none focus:border-indigo-500"
                  />
                </div>
              </div>
              <div>
                <label className="mb-1 block text-xs font-medium text-slate-600">来源 / 公司标签</label>
                <input
                  value={companyTag}
                  onChange={(e) => setCompanyTag(e.target.value)}
                  className="w-full rounded-lg border border-slate-200 px-3 py-2 text-xs outline-none focus:border-indigo-500"
                />
              </div>
              <div>
                <label className="mb-1 block text-xs font-medium text-slate-600">Markdown 内容</label>
                <textarea
                  rows={5}
                  value={contentMd}
                  onChange={(e) => setContentMd(e.target.value)}
                  placeholder="## 核心结论&#10;...&#10;&#10;## 面试高分追问兜底&#10;..."
                  className="w-full rounded-xl border border-slate-200 px-3.5 py-2.5 text-xs outline-none focus:border-indigo-500"
                />
              </div>
            </>
          )}

          {error && (
            <div className="rounded-lg border border-rose-200 bg-rose-50 px-3 py-2 text-xs text-rose-700">
              {error}
            </div>
          )}

          <div className="flex justify-end gap-2">
            <button
              type="button"
              onClick={onClose}
              className="rounded-lg border border-slate-200 px-4 py-2 text-xs font-medium text-slate-600 hover:bg-slate-50"
            >
              取消
            </button>
            <button
              type="submit"
              disabled={submitting}
              className="rounded-lg bg-indigo-600 px-4 py-2 text-xs font-semibold text-white hover:bg-indigo-700 disabled:opacity-50"
            >
              {submitting ? "处理中..." : tab === "file" ? "上传并建立索引" : "保存知识点"}
            </button>
          </div>
        </form>
      </div>
    </div>
  );
}
