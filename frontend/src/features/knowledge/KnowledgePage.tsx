/**
 * @file 面试星级知识库 & RAG 问答主页面
 * 采用三栏布局：
 * - 左栏：复习掌握进度条、技术方向切换、1★–5★ 考频金字塔筛选、错题本入口与知识树目录；
 * - 中栏：知识点卡片列表（支持多选批量删除、分批加载、按来源平台筛选）与错题本视图；
 * - 右栏：混合 RAG 精准问答侧边栏（RagChatPanel）；
 * 另附弹窗式知识点精讲阅读器（支持自测遮盖、AI 深度扩写、掌握度与手动定星、上下题切换）。
 */
import { useCallback, useEffect, useState } from "react";
import { useNavigate } from "react-router-dom";
import {
  BookOpen,
  CheckCircle2,
  ChevronLeft,
  ChevronRight,
  Eye,
  EyeOff,
  FileUp,
  FolderGit2,
  Mic,
  RotateCcw,
  Search,
  Sparkles,
  Star,
  StarHalf,
  Trash2,
  Wand2,
  X,
} from "lucide-react";
import { formatErrorMessage } from "../../shared/api";
import {
  batchDeleteKnowledgeItems,
  deleteKnowledgeItem,
  deleteWrongQuestion,
  expandKnowledgeItem,
  fetchKnowledgeDetail,
  fetchKnowledgeList,
  fetchWrongQuestions,
  seedStarterKnowledge,
  updateKnowledgeItem,
  updateWrongQuestion,
} from "./api";
import { LocalImportModal, NowcoderModal, SyncRepoModal } from "./KnowledgeModals";
import { MarkdownView } from "./MarkdownView";
import { RagChatPanel } from "./RagChatPanel";
import type {
  KnowledgeItemDetail,
  KnowledgeListResponse,
  KnowledgeTrack,
  MasteryLevel,
  WrongQuestion,
} from "./types";

/** 掌握度标签文案与样式映射 */
const MASTERY_LABEL: Record<MasteryLevel, { text: string; cls: string }> = {
  unmastered: { text: "待巩固", cls: "bg-rose-50 text-rose-700 border-rose-200" },
  fuzzy: { text: "半懂待复习", cls: "bg-amber-50 text-amber-700 border-amber-200" },
  mastered: { text: "已掌握", cls: "bg-emerald-50 text-emerald-700 border-emerald-200" },
};

type StarTierKey = "all" | "s5" | "s4" | "s3" | "s12";

/** 星级档位对应的后端过滤区间 */
const STAR_RANGE: Record<StarTierKey, { min?: number; max?: number }> = {
  all: {},
  s5: { min: 4.6 },
  s4: { min: 3.8, max: 4.59 },
  s3: { min: 2.8, max: 3.79 },
  s12: { max: 2.79 },
};

/** 剥离 Markdown 顶部 YAML Frontmatter 元数据块，避免正文阅读时直接暴露 */
function stripFrontmatterForDisplay(md: string): string {
  return md.replace(/^---\s*\r?\n[\s\S]*?\r?\n---\s*(?:\r?\n|$)/, "").trim();
}

/** 根据星级分值返回考频分级徽标（必考 / 高频 / 常考 / 拓展） */
function getStarTierBadge(star: number): { label: string; cls: string } {
  if (star >= 4.6) return { label: "必考", cls: "bg-rose-100 text-rose-700" };
  if (star >= 3.8) return { label: "高频", cls: "bg-amber-100 text-amber-800" };
  if (star >= 2.8) return { label: "常考", cls: "bg-indigo-100 text-indigo-700" };
  return { label: "拓展", cls: "bg-slate-100 text-slate-600" };
}

/** 渲染 5 颗星级图标（支持半星与四舍五入进位）及对应分级标签 */
function renderStarBadges(star: number) {
  const full = Math.floor(star);
  const hasHalf = star - full >= 0.3 && star - full < 0.8;
  const roundedFull = star - full >= 0.8 ? full + 1 : full;
  const tier = getStarTierBadge(star);
  return (
    <span className="inline-flex items-center gap-0.5 text-amber-500">
      {Array.from({ length: 5 }, (_, idx) => {
        if (idx < roundedFull) {
          return <Star key={idx} className="h-3.5 w-3.5 fill-amber-400 text-amber-500" />;
        }
        if (idx === roundedFull && hasHalf) {
          return <StarHalf key={idx} className="h-3.5 w-3.5 fill-amber-400 text-amber-500" />;
        }
        return <Star key={idx} className="h-3.5 w-3.5 text-slate-200" />;
      })}
      <span className="ml-1 text-xs font-bold text-amber-700">{star.toFixed(1)}</span>
      <span className={`ml-1 rounded px-1.5 py-0.5 text-[10px] font-semibold ${tier.cls}`}>
        {tier.label}
      </span>
    </span>
  );
}

/** 面试星级知识库主页面组件 */
export function KnowledgePage() {
  const navigate = useNavigate();
  const [listData, setListData] = useState<KnowledgeListResponse | null>(null);
  const [selectedDetail, setSelectedDetail] = useState<KnowledgeItemDetail | null>(null);
  const [wrongQuestions, setWrongQuestions] = useState<WrongQuestion[]>([]);
  const [viewMode, setViewMode] = useState<"knowledge" | "wrong_book">("knowledge");

  const [trackFilter, setTrackFilter] = useState<"all" | KnowledgeTrack>("all");
  const [categoryFilter, setCategoryFilter] = useState("");
  const [sourceFilter, setSourceFilter] = useState("all");
  const [starFilter, setStarFilter] = useState<StarTierKey>("all");
  const [onlyUnmastered, setOnlyUnmastered] = useState(false);
  const [searchQuery, setSearchQuery] = useState("");
  const [sortBy, setSortBy] = useState<"priority" | "star" | "freq">("star");
  const [visibleLimit, setVisibleLimit] = useState(60);

  const [loading, setLoading] = useState(true);
  const [seeding, setSeeding] = useState(false);
  const [expanding, setExpanding] = useState(false);
  const [selfTestMask, setSelfTestMask] = useState(false);
  const [readerOpen, setReaderOpen] = useState(false);
  const [selectedIds, setSelectedIds] = useState<number[]>([]);
  const [batchDeleting, setBatchDeleting] = useState(false);
  const [banner, setBanner] = useState("");
  const [error, setError] = useState("");

  const [syncOpen, setSyncOpen] = useState(false);
  const [nowcoderOpen, setNowcoderOpen] = useState(false);
  const [localImportOpen, setLocalImportOpen] = useState(false);

  /** 根据左侧筛选条件拉取知识点列表，并清理失效的勾选与详情弹窗状态 */
  const loadKnowledge = useCallback(async () => {
    setLoading(true);
    setError("");
    try {
      const range = STAR_RANGE[starFilter];
      const data = await fetchKnowledgeList({
        track: trackFilter,
        category: categoryFilter || undefined,
        source_tag: sourceFilter !== "all" ? sourceFilter : undefined,
        min_star: range.min,
        max_star: range.max,
        only_unmastered: onlyUnmastered,
        q: searchQuery,
        sort: sortBy,
      });
      setListData(data);
      // 筛选条件变化时重置分页展示条数，保持首屏流畅
      setVisibleLimit(60);
      const validSet = new Set(data.items.map((i) => i.id));
      setSelectedIds((prev) => prev.filter((id) => validSet.has(id)));
      if (selectedDetail && !validSet.has(selectedDetail.id)) {
        setSelectedDetail(null);
        setReaderOpen(false);
      }
    } catch (err) {
      setError(formatErrorMessage(err));
    } finally {
      setLoading(false);
    }
  }, [trackFilter, categoryFilter, sourceFilter, starFilter, onlyUnmastered, searchQuery, sortBy]); // eslint-disable-line react-hooks/exhaustive-deps

  /** 按当前技术方向拉取错题本记录 */
  const loadWrongBook = useCallback(async () => {
    try {
      const rows = await fetchWrongQuestions({ track: trackFilter });
      setWrongQuestions(rows);
    } catch {
      // 初始静默加载，避免影响主知识库渲染
    }
  }, [trackFilter]);

  useEffect(() => {
    void loadKnowledge();
    void loadWrongBook();
  }, [loadKnowledge, loadWrongBook]);

  useEffect(() => {
    // 详情弹窗打开时支持 Esc 快捷键关闭
    if (!readerOpen) return;
    const onKeyDown = (evt: KeyboardEvent) => {
      if (evt.key === "Escape") {
        setReaderOpen(false);
      }
    };
    window.addEventListener("keydown", onKeyDown);
    return () => window.removeEventListener("keydown", onKeyDown);
  }, [readerOpen]);

  /** 打开知识点精讲详情弹窗（自动切回知识库视图并关闭自测遮罩） */
  const handleSelectItem = async (itemId: number) => {
    setViewMode("knowledge");
    setSelfTestMask(false);
    setReaderOpen(true);
    try {
      const detail = await fetchKnowledgeDetail(itemId);
      setSelectedDetail(detail);
    } catch (err) {
      setReaderOpen(false);
      setError(formatErrorMessage(err));
    }
  };

  /** 一键导入内置 Top 200 高频题库 */
  const handleSeedStarter = async () => {
    setSeeding(true);
    setError("");
    try {
      const res = await seedStarterKnowledge(false);
      setBanner(
        res.created_count > 0
          ? `已导入 ${res.created_count} 道 Java + AI Top 200 精选考点，共构建 ${res.chunk_count} 个检索切片！`
          : `知识库已包含全部 ${res.total_count} 道精选考点（幂等跳过重复）。`
      );
      await loadKnowledge();
    } catch (err) {
      setError(formatErrorMessage(err));
    } finally {
      setSeeding(false);
    }
  };

  /** 触发 AI 对当前知识点进行深度源码与追问扩写 */
  const handleExpandItem = async () => {
    if (!selectedDetail || expanding) return;
    setExpanding(true);
    setError("");
    try {
      const updated = await expandKnowledgeItem(selectedDetail.id);
      setSelectedDetail(updated);
      setBanner(`已完成《${updated.title}》深度源码/追问内容扩写并更新索引`);
      await loadKnowledge();
    } catch (err) {
      setError(formatErrorMessage(err));
    } finally {
      setExpanding(false);
    }
  };

  /** 更新知识点掌握度或手动定星并同步刷新列表 */
  const handlePatchItem = async (
    itemId: number,
    patch: Parameters<typeof updateKnowledgeItem>[1]
  ) => {
    try {
      const updated = await updateKnowledgeItem(itemId, patch);
      setSelectedDetail(updated);
      await loadKnowledge();
    } catch (err) {
      setError(formatErrorMessage(err));
    }
  };

  /** 删除单条知识点及其索引切片 */
  const handleDeleteItem = async (itemId: number) => {
    try {
      await deleteKnowledgeItem(itemId);
      setSelectedIds((prev) => prev.filter((id) => id !== itemId));
      if (selectedDetail?.id === itemId) {
        setSelectedDetail(null);
        setReaderOpen(false);
      }
      setBanner("知识点及其向量/全文索引切片已移除");
      await loadKnowledge();
    } catch (err) {
      setError(formatErrorMessage(err));
    }
  };

  /** 切换单条知识点的批量勾选状态 */
  const toggleSelectItem = (itemId: number) => {
    setSelectedIds((prev) =>
      prev.includes(itemId) ? prev.filter((id) => id !== itemId) : [...prev, itemId]
    );
  };

  const visibleItems = listData ? listData.items.slice(0, visibleLimit) : [];
  const visibleIds = visibleItems.map((i) => i.id);
  const allVisibleSelected =
    visibleIds.length > 0 && visibleIds.every((id) => selectedIds.includes(id));

  /** 全选或取消勾选当前可见范围内的所有知识点 */
  const handleToggleSelectAll = () => {
    if (allVisibleSelected) {
      setSelectedIds([]);
    } else {
      setSelectedIds(visibleIds);
    }
  };

  /** 批量删除已勾选的知识点 */
  const handleBatchDelete = async () => {
    if (selectedIds.length === 0 || batchDeleting) return;
    setBatchDeleting(true);
    setError("");
    try {
      const res = await batchDeleteKnowledgeItems(selectedIds);
      if (selectedDetail && selectedIds.includes(selectedDetail.id)) {
        setSelectedDetail(null);
      }
      setSelectedIds([]);
      setBanner(`已批量删除 ${res.deleted_count} 条知识点及其向量/全文索引切片`);
      await loadKnowledge();
    } catch (err) {
      setError(formatErrorMessage(err));
    } finally {
      setBatchDeleting(false);
    }
  };

  const totalAllInTrack =
    listData?.categories.reduce((acc, c) => acc + c.count, 0) ?? 0;
  const masteredCount = Math.max(0, totalAllInTrack - (listData?.unmastered_count ?? 0));
  const masteryPct =
    totalAllInTrack > 0 ? Math.round((masteredCount / totalAllInTrack) * 100) : 0;

  return (
    <div className="flex h-full flex-col gap-4 p-5">
      {/* 顶部工具栏：搜索框与四类知识导入入口 */}
      <header className="flex flex-wrap items-center justify-between gap-3 rounded-2xl border border-slate-200 bg-white px-5 py-3.5 shadow-sm">
        <div className="flex flex-wrap items-center gap-3">
          <div>
            <h1 className="text-lg font-bold text-slate-900">面试星级知识库 & RAG 问答</h1>
            <p className="text-xs text-slate-500">
              1★–5★ 考频金字塔分级 · 精讲答案与自测背诵 · 本地 ONNX 语义向量 + Cross-Encoder 重排
            </p>
          </div>
          <div className="relative ml-2">
            <Search className="pointer-events-none absolute left-3 top-2.5 h-3.5 w-3.5 text-slate-400" />
            <input
              value={searchQuery}
              onChange={(e) => setSearchQuery(e.target.value)}
              placeholder="搜知识点标题、底层关键词..."
              className="w-60 rounded-xl border border-slate-200 bg-slate-50 py-1.5 pl-8 pr-3 text-xs outline-none focus:border-indigo-500 focus:bg-white"
            />
          </div>
        </div>

        <div className="flex flex-wrap items-center gap-2">
          <button
            type="button"
            disabled={seeding}
            onClick={() => void handleSeedStarter()}
            className="inline-flex items-center gap-1.5 rounded-xl border border-emerald-200 bg-emerald-50 px-3 py-2 text-xs font-semibold text-emerald-800 hover:bg-emerald-100 disabled:opacity-50"
          >
            <BookOpen className="h-3.5 w-3.5 text-emerald-600" />
            {seeding ? "正在导入 Top 200..." : "一键导入 Top 200 高频题库"}
          </button>
          <button
            type="button"
            onClick={() => setSyncOpen(true)}
            className="inline-flex items-center gap-1.5 rounded-xl border border-slate-200 bg-white px-3 py-2 text-xs font-semibold text-slate-700 hover:bg-slate-50"
          >
            <FolderGit2 className="h-3.5 w-3.5 text-indigo-600" />
            同步全网八股仓库
          </button>
          <button
            type="button"
            onClick={() => setNowcoderOpen(true)}
            className="inline-flex items-center gap-1.5 rounded-xl border border-amber-200 bg-amber-50 px-3 py-2 text-xs font-semibold text-amber-800 hover:bg-amber-100"
          >
            <Sparkles className="h-3.5 w-3.5 text-amber-600" />
            粘贴牛客面经自动加星
          </button>
          <button
            type="button"
            onClick={() => setLocalImportOpen(true)}
            className="inline-flex items-center gap-1.5 rounded-xl bg-indigo-600 px-3.5 py-2 text-xs font-semibold text-white hover:bg-indigo-700"
          >
            <FileUp className="h-3.5 w-3.5" />
            + 导入本地文档
          </button>
        </div>
      </header>

      {banner && (
        <div className="flex items-center justify-between rounded-xl border border-emerald-200 bg-emerald-50 px-4 py-2 text-xs font-medium text-emerald-800">
          <span>{banner}</span>
          <button type="button" onClick={() => setBanner("")} className="underline">
            关闭
          </button>
        </div>
      )}
      {error && (
        <div className="rounded-xl border border-rose-200 bg-rose-50 px-4 py-2 text-xs font-medium text-rose-700">
          {error}
        </div>
      )}

      {/* 主体三栏网格布局 */}
      <div className="grid min-h-0 flex-1 grid-cols-12 gap-4">
        {/* 左栏（3列）：复习进度、技术方向、星级金字塔筛选与知识树 */}
        <aside className="col-span-12 flex flex-col gap-3 rounded-2xl border border-slate-200 bg-white p-4 shadow-sm lg:col-span-3">
          {/* 复习掌握进度卡片 */}
          <div className="rounded-xl border border-slate-100 bg-gradient-to-br from-indigo-50/70 via-white to-emerald-50/60 p-3">
            <div className="flex items-center justify-between text-xs font-bold text-slate-800">
              <span>复习掌握进度</span>
              <span className="text-emerald-700">
                {masteredCount} / {totalAllInTrack} ({masteryPct}%)
              </span>
            </div>
            <div className="mt-2 h-2 w-full overflow-hidden rounded-full bg-slate-200">
              <div
                className="h-full rounded-full bg-gradient-to-r from-indigo-500 to-emerald-500 transition-all"
                style={{ width: `${masteryPct}%` }}
              />
            </div>
          </div>

          <div>
            <div className="mb-1.5 text-[11px] font-bold uppercase tracking-wider text-slate-400">
              技术方向切换
            </div>
            <div className="grid grid-cols-3 gap-1.5 rounded-xl bg-slate-100 p-1">
              {[
                { id: "all", label: "全部" },
                { id: "java_backend", label: "Java后端" },
                { id: "ai_app", label: "AI应用" },
              ].map((tab) => (
                <button
                  key={tab.id}
                  type="button"
                  onClick={() => setTrackFilter(tab.id as "all" | KnowledgeTrack)}
                  className={`rounded-lg py-1.5 text-xs font-semibold transition ${
                    trackFilter === tab.id
                      ? "bg-white text-indigo-600 shadow-sm"
                      : "text-slate-600 hover:text-slate-900"
                  }`}
                >
                  {tab.label}
                </button>
              ))}
            </div>
          </div>

          <div>
            <div className="mb-1.5 text-[11px] font-bold uppercase tracking-wider text-slate-400">
              1★–5★ 星级与专题筛选
            </div>
            <div className="space-y-1">
              {[
                { key: "s5" as const, label: "★★★★★ 核弹必考 (≥ 4.6★)", badge: listData?.high_star_count },
                { key: "s4" as const, label: "★★★★ 大厂高频 (3.8–4.5★)", badge: listData?.mid_star_count },
                { key: "s3" as const, label: "★★★ 常考原理 (2.8–3.7★)" },
                { key: "s12" as const, label: "★★ / ★ 进阶与拓展 (< 2.8★)" },
              ].map((row) => (
                <button
                  key={row.key}
                  type="button"
                  onClick={() => {
                    setViewMode("knowledge");
                    setStarFilter((prev) => (prev === row.key ? "all" : row.key));
                    setOnlyUnmastered(false);
                  }}
                  className={`flex w-full items-center justify-between rounded-xl px-3 py-1.5 text-xs font-medium transition ${
                    viewMode === "knowledge" && starFilter === row.key
                      ? "bg-indigo-50 font-semibold text-indigo-700"
                      : "text-slate-700 hover:bg-slate-50"
                  }`}
                >
                  <span>{row.label}</span>
                  {row.badge !== undefined && <span className="font-bold">{row.badge}</span>}
                </button>
              ))}

              <button
                type="button"
                onClick={() => {
                  setViewMode("knowledge");
                  setStarFilter("all");
                  setOnlyUnmastered((v) => !v);
                }}
                className={`flex w-full items-center justify-between rounded-xl px-3 py-1.5 text-xs font-medium transition ${
                  viewMode === "knowledge" && onlyUnmastered
                    ? "bg-rose-50 font-semibold text-rose-700"
                    : "text-slate-700 hover:bg-slate-50"
                }`}
              >
                <span>待巩固 / 未掌握专题</span>
                <span className="font-bold">{listData?.unmastered_count ?? 0}</span>
              </button>

              <button
                type="button"
                onClick={() => {
                  setViewMode("wrong_book");
                  void loadWrongBook();
                }}
                className={`flex w-full items-center justify-between rounded-xl px-3 py-1.5 text-xs font-semibold transition ${
                  viewMode === "wrong_book"
                    ? "bg-amber-50 text-amber-800"
                    : "text-slate-700 hover:bg-slate-50"
                }`}
              >
                <span>我的错题复习本</span>
                <span className="rounded-full bg-amber-100 px-2 py-0.5 text-[11px] font-bold text-amber-800">
                  {listData?.wrong_question_count ?? wrongQuestions.length}
                </span>
              </button>
            </div>
          </div>

          <div className="min-h-0 flex-1 overflow-y-auto border-t border-slate-100 pt-3">
            <div className="mb-2 flex items-center justify-between">
              <span className="text-[11px] font-bold uppercase tracking-wider text-slate-400">
                知识树目录 ({listData?.categories.length ?? 0})
              </span>
              {(categoryFilter || starFilter !== "all") && (
                <button
                  type="button"
                  onClick={() => {
                    setCategoryFilter("");
                    setStarFilter("all");
                  }}
                  className="text-[11px] text-indigo-600 hover:underline"
                >
                  全部重置
                </button>
              )}
            </div>
            <div className="space-y-1">
              <button
                type="button"
                onClick={() => {
                  setViewMode("knowledge");
                  setCategoryFilter("");
                  setStarFilter("all");
                }}
                className={`flex w-full items-center justify-between rounded-lg px-2.5 py-1.5 text-xs ${
                  categoryFilter === "" && starFilter === "all" && viewMode === "knowledge"
                    ? "bg-slate-100 font-semibold text-slate-900"
                    : "text-slate-600 hover:bg-slate-50"
                }`}
              >
                <span>全部知识点</span>
                <span>{totalAllInTrack}</span>
              </button>
              {listData?.categories.map((cat) => (
                <button
                  key={cat.category}
                  type="button"
                  onClick={() => {
                    setViewMode("knowledge");
                    setCategoryFilter(cat.category);
                  }}
                  className={`flex w-full items-center justify-between rounded-lg px-2.5 py-1.5 text-left text-xs ${
                    categoryFilter === cat.category && viewMode === "knowledge"
                      ? "bg-indigo-50 font-semibold text-indigo-700"
                      : "text-slate-600 hover:bg-slate-50"
                  }`}
                >
                  <span className="flex items-center gap-1.5 truncate">
                    <span
                      className={`h-2 w-2 shrink-0 rounded-full ${
                        cat.track === "ai_app" ? "bg-violet-500" : "bg-sky-500"
                      }`}
                    />
                    <span className="truncate">{cat.category}</span>
                  </span>
                  <span className="shrink-0 text-slate-400">{cat.count}</span>
                </button>
              ))}
            </div>
          </div>
        </aside>

        {/* 中栏（5列）：知识点卡片列表或我的错题复习本 */}
        <section className="col-span-12 flex min-h-0 flex-col gap-3 rounded-2xl border border-slate-200 bg-white p-4 shadow-sm lg:col-span-5">
          {viewMode === "wrong_book" ? (
            <div className="flex min-h-0 flex-1 flex-col gap-3">
              <div className="flex items-center justify-between border-b border-slate-100 pb-2">
                <div>
                  <h2 className="text-sm font-bold text-slate-900">我的错题复习本（{wrongQuestions.length}）</h2>
                  <p className="text-[11px] text-slate-500">
                    来自模拟面试低分（&lt; 70 分）自动沉淀与 RAG 问答主动收藏
                  </p>
                </div>
                <button
                  type="button"
                  onClick={() => setViewMode("knowledge")}
                  className="rounded-lg border border-slate-200 px-2.5 py-1 text-xs text-slate-600 hover:bg-slate-50"
                >
                  返回知识库
                </button>
              </div>
              <div className="flex-1 space-y-2.5 overflow-y-auto pr-1">
                {wrongQuestions.length === 0 ? (
                  <div className="rounded-xl border border-dashed border-slate-200 p-8 text-center text-xs text-slate-500">
                    暂无错题记录。完成模拟面试或点击 RAG 回答中的「收入错题本」即可沉淀复习！
                  </div>
                ) : (
                  wrongQuestions.map((wq) => (
                    <div key={wq.id} className="rounded-xl border border-slate-200 bg-slate-50/50 p-3.5 text-xs">
                      <div className="flex items-start justify-between gap-2">
                        <div className="font-bold text-slate-900">{wq.title}</div>
                        <div className="flex shrink-0 items-center gap-1.5">
                          {wq.score !== null && (
                            <span className="rounded bg-rose-100 px-1.5 py-0.5 text-[11px] font-bold text-rose-700">
                              {wq.score}分
                            </span>
                          )}
                          <span
                            className={`rounded px-1.5 py-0.5 text-[10px] font-semibold ${
                              wq.resolved
                                ? "bg-emerald-100 text-emerald-700"
                                : "bg-amber-100 text-amber-800"
                            }`}
                          >
                            {wq.resolved ? "已攻克" : "待复习"}
                          </span>
                        </div>
                      </div>
                      <p className="mt-1.5 text-slate-700">
                        <span className="font-semibold text-slate-500">原题：</span>
                        {wq.question_text}
                      </p>
                      {wq.weakness_note && (
                        <p className="mt-1 text-rose-700">
                          <span className="font-semibold">失分诊断：</span>
                          {wq.weakness_note}
                        </p>
                      )}
                      {wq.ideal_answer && (
                        <p className="mt-1 rounded-lg bg-white p-2 text-slate-600">
                          <span className="font-semibold text-indigo-700">满分要点：</span>
                          {wq.ideal_answer}
                        </p>
                      )}
                      <div className="mt-2.5 flex flex-wrap items-center justify-between gap-2">
                        <span className="text-[11px] text-slate-400">已复习 {wq.review_count} 次</span>
                        <div className="flex gap-1.5">
                          <button
                            type="button"
                            onClick={async () => {
                              await updateWrongQuestion(wq.id, {
                                resolved: !wq.resolved,
                                increment_review: true,
                              });
                              await loadWrongBook();
                              await loadKnowledge();
                            }}
                            className="inline-flex items-center gap-1 rounded-lg border border-slate-200 bg-white px-2.5 py-1 text-[11px] font-medium text-slate-700 hover:bg-slate-100"
                          >
                            <CheckCircle2 className="h-3.5 w-3.5 text-emerald-600" />
                            {wq.resolved ? "标回待复习" : "已攻克 +1"}
                          </button>
                          {wq.knowledge_item_id && (
                            <button
                              type="button"
                              onClick={() => navigate(`/interview?knowledgeId=${wq.knowledge_item_id}`)}
                              className="inline-flex items-center gap-1 rounded-lg bg-indigo-50 px-2.5 py-1 text-[11px] font-semibold text-indigo-700 hover:bg-indigo-100"
                            >
                              <Mic className="h-3.5 w-3.5" />
                              重测追问
                            </button>
                          )}
                          <button
                            type="button"
                            onClick={async () => {
                              await deleteWrongQuestion(wq.id);
                              await loadWrongBook();
                              await loadKnowledge();
                            }}
                            className="rounded-lg p-1 text-slate-400 hover:bg-rose-50 hover:text-rose-600"
                          >
                            <Trash2 className="h-3.5 w-3.5" />
                          </button>
                        </div>
                      </div>
                    </div>
                  ))
                )}
              </div>
            </div>
          ) : listData && listData.total === 0 && !searchQuery && !categoryFilter && sourceFilter === "all" && starFilter === "all" && trackFilter === "all" ? (
            <div className="flex flex-1 flex-col items-center justify-center rounded-xl border border-dashed border-slate-200 bg-slate-50/70 p-8 text-center">
              <BookOpen className="h-10 w-10 text-indigo-500" />
              <h2 className="mt-3 text-base font-bold text-slate-900">知识库暂为空</h2>
              <p className="mt-1 max-w-sm text-xs text-slate-500">
                可一键导入精选 Top 200 Java 高并发 + AI 大模型/Agent 高频面试真题（1★–5★ 分级标星、精讲答案与代码），也可同步本地笔记或粘贴牛客面经。
              </p>
              <button
                type="button"
                disabled={seeding}
                onClick={() => void handleSeedStarter()}
                className="mt-4 rounded-xl bg-indigo-600 px-5 py-2.5 text-xs font-semibold text-white shadow-sm hover:bg-indigo-700 disabled:opacity-50"
              >
                {seeding ? "正在切片建索引..." : "一键导入 Top 200 高频面试题库"}
              </button>
            </div>
          ) : (
            <>
              {/* 来源平台过滤胶囊栏（超过 1 个来源时显示） */}
              {(listData?.sources?.length ?? 0) > 1 && (
                <div className="flex flex-wrap items-center gap-1.5 pb-1">
                  <button
                    type="button"
                    onClick={() => setSourceFilter("all")}
                    className={`rounded-full px-2.5 py-0.5 text-[11px] font-medium transition ${
                      sourceFilter === "all"
                        ? "bg-indigo-600 text-white"
                        : "bg-slate-100 text-slate-600 hover:bg-slate-200"
                    }`}
                  >
                    全部平台 ({totalAllInTrack})
                  </button>
                  {listData?.sources?.map((s) => (
                    <button
                      key={s.source}
                      type="button"
                      onClick={() =>
                        setSourceFilter((prev) => (prev === s.source ? "all" : s.source))
                      }
                      className={`rounded-full px-2.5 py-0.5 text-[11px] font-medium transition ${
                        sourceFilter === s.source
                          ? "bg-indigo-600 text-white"
                          : "bg-slate-100 text-slate-600 hover:bg-slate-200"
                      }`}
                    >
                      {s.source} ({s.count})
                    </button>
                  ))}
                </div>
              )}

              {/* 列表全选、批量删除及排序工具条 */}
              <div className="flex flex-wrap items-center justify-between gap-2 border-b border-slate-100 pb-2">
                <div className="flex items-center gap-2.5">
                  <label className="flex cursor-pointer items-center gap-1.5 text-xs font-medium text-slate-600">
                    <input
                      type="checkbox"
                      checked={allVisibleSelected}
                      onChange={handleToggleSelectAll}
                      aria-label="全选当前列表"
                      className="h-3.5 w-3.5 rounded border-slate-300 text-indigo-600"
                    />
                    <span>
                      全选 ({visibleItems.length}/{listData?.items.length ?? 0})
                    </span>
                  </label>
                  {selectedIds.length > 0 && (
                    <div className="flex items-center gap-1.5">
                      <span className="text-[11px] font-semibold text-indigo-700">
                        已选 {selectedIds.length} 项
                      </span>
                      <button
                        type="button"
                        onClick={() => setSelectedIds([])}
                        className="rounded border border-slate-200 px-1.5 py-0.5 text-[11px] text-slate-500 hover:bg-slate-50"
                      >
                        取消勾选
                      </button>
                      <button
                        type="button"
                        disabled={batchDeleting}
                        onClick={() => void handleBatchDelete()}
                        className="inline-flex items-center gap-1 rounded-lg bg-rose-600 px-2.5 py-1 text-[11px] font-semibold text-white hover:bg-rose-700 disabled:opacity-50"
                      >
                        <Trash2 className="h-3 w-3" />
                        {batchDeleting ? "删除中..." : `批量删除 (${selectedIds.length})`}
                      </button>
                    </div>
                  )}
                </div>
                <select
                  value={sortBy}
                  onChange={(e) => setSortBy(e.target.value as "priority" | "star" | "freq")}
                  className="rounded-lg border border-slate-200 bg-white px-2 py-1 text-[11px] text-slate-600 outline-none"
                >
                  <option value="star">按重要程度排序（星级高→低）</option>
                  <option value="priority">按突击优先级排序</option>
                  <option value="freq">按近期考频排序</option>
                </select>
              </div>

              {/* 可滚动的知识点卡片列表（支持渐进式加载更多） */}
              <div className="min-h-0 flex-1 space-y-2 overflow-y-auto pr-1">
                {loading && !listData ? (
                  <div className="py-6 text-center text-xs text-slate-400">正在加载知识点...</div>
                ) : listData?.items.length === 0 ? (
                  <div className="py-6 text-center text-xs text-slate-400">当前筛选条件下无匹配知识点</div>
                ) : (
                  <>
                  {visibleItems.map((item) => {
                    const active = readerOpen && selectedDetail?.id === item.id;
                    const checked = selectedIds.includes(item.id);
                    const badge = MASTERY_LABEL[item.mastery] ?? MASTERY_LABEL.unmastered;
                    return (
                      <div
                        key={item.id}
                        onClick={() => void handleSelectItem(item.id)}
                        className={`cursor-pointer rounded-xl border p-3 transition ${
                          active
                            ? "border-indigo-500 bg-indigo-50/50 shadow-sm"
                            : checked
                              ? "border-rose-200 bg-rose-50/30"
                              : "border-slate-200 hover:border-indigo-300 hover:bg-slate-50/80"
                        }`}
                      >
                        <div className="flex items-center justify-between gap-2">
                          <div className="flex flex-wrap items-center gap-1.5">
                            <input
                              type="checkbox"
                              checked={checked}
                              onClick={(e) => e.stopPropagation()}
                              onChange={() => toggleSelectItem(item.id)}
                              aria-label={`选择 ${item.title}`}
                              className="h-3.5 w-3.5 rounded border-slate-300 text-indigo-600"
                            />
                            {renderStarBadges(item.display_star)}
                            {item.manual_star_override !== null && (
                              <span className="rounded bg-indigo-100 px-1.5 py-0.5 text-[10px] font-semibold text-indigo-700">
                                置顶
                              </span>
                            )}
                          </div>
                          <div className="flex items-center gap-1.5">
                            <span className="max-w-[95px] truncate rounded bg-indigo-50 px-1.5 py-0.5 text-[10px] font-medium text-indigo-700">
                              {item.category}
                            </span>
                            {item.company_tag && (
                              <span className="max-w-[90px] truncate rounded bg-slate-100 px-1.5 py-0.5 text-[10px] text-slate-600">
                                {item.company_tag}
                              </span>
                            )}
                            <span className={`rounded border px-1.5 py-0.5 text-[10px] font-semibold ${badge.cls}`}>
                              {badge.text}
                            </span>
                            <button
                              type="button"
                              aria-label={`删除 ${item.title}`}
                              onClick={(e) => {
                                e.stopPropagation();
                                void handleDeleteItem(item.id);
                              }}
                              className="rounded p-0.5 text-slate-400 hover:bg-rose-50 hover:text-rose-600"
                              title="删除该知识点"
                            >
                              <Trash2 className="h-3.5 w-3.5" />
                            </button>
                          </div>
                        </div>
                        <div className="mt-1.5 text-xs font-bold text-slate-900">{item.title}</div>
                        {item.summary && item.summary !== item.title && (
                          <div className="mt-0.5 line-clamp-1 text-[11px] text-slate-500">
                            {item.summary}
                          </div>
                        )}
                      </div>
                    );
                  })}
                  {listData && visibleItems.length < listData.items.length && (
                    <div className="flex items-center justify-center gap-2 py-2">
                      <button
                        type="button"
                        onClick={() => setVisibleLimit((v) => v + 60)}
                        className="rounded-lg border border-indigo-200 bg-indigo-50 px-3 py-1 text-[11px] font-semibold text-indigo-700 hover:bg-indigo-100"
                      >
                        加载更多 (+60 / 剩余 {listData.items.length - visibleItems.length})
                      </button>
                      <button
                        type="button"
                        onClick={() => setVisibleLimit(listData.items.length)}
                        className="rounded-lg border border-slate-200 bg-white px-3 py-1 text-[11px] text-slate-600 hover:bg-slate-50"
                      >
                        展开全部 ({listData.items.length})
                      </button>
                    </div>
                  )}
                  </>
                )}
              </div>
            </>
          )}
        </section>

        {/* 右栏（4列）：混合 RAG 精准问答面板 */}
        <div className="col-span-12 min-h-0 lg:col-span-4">
          <RagChatPanel
            trackFilter={trackFilter}
            onJumpToKnowledgeItem={(id) => void handleSelectItem(id)}
            onStartMockWithItem={(id) =>
              navigate(id ? `/interview?knowledgeId=${id}` : "/interview")
            }
            onWrongQuestionAdded={() => {
              void loadWrongBook();
              void loadKnowledge();
            }}
            onNotify={(msg) => setBanner(msg)}
          />
        </div>
      </div>

      {/* 知识点精讲弹窗阅读器（支持自测遮盖、AI 扩写、掌握度打卡、手动定星及上下题切换） */}
      {readerOpen && selectedDetail && (() => {
        const listItems = listData?.items ?? [];
        const curIdx = listItems.findIndex((i) => i.id === selectedDetail.id);
        const prevItem = curIdx > 0 ? listItems[curIdx - 1] : null;
        const nextItem = curIdx >= 0 && curIdx < listItems.length - 1 ? listItems[curIdx + 1] : null;
        return (
          <div
            role="dialog"
            aria-modal="true"
            aria-label={selectedDetail.title}
            onClick={() => setReaderOpen(false)}
            className="fixed inset-0 z-50 flex items-center justify-center bg-slate-900/50 p-4 backdrop-blur-[1px]"
          >
            <div
              onClick={(e) => e.stopPropagation()}
              className="flex h-[88vh] w-full max-w-4xl flex-col rounded-2xl border border-slate-200 bg-white shadow-2xl"
            >
              {/* 弹窗头部：分类、星级、考频标签与快捷操作按钮 */}
              <div className="flex flex-wrap items-start justify-between gap-3 border-b border-slate-100 px-6 py-4">
                <div className="min-w-0 flex-1">
                  <div className="flex flex-wrap items-center gap-2">
                    <span className="rounded-md bg-indigo-100/80 px-2 py-0.5 text-[11px] font-bold text-indigo-800">
                      {selectedDetail.category}
                    </span>
                    {selectedDetail.company_tag && (
                      <span className="rounded bg-slate-100 px-2 py-0.5 text-[11px] font-medium text-slate-600">
                        {selectedDetail.company_tag}
                      </span>
                    )}
                    {renderStarBadges(selectedDetail.display_star)}
                    <span className="text-[11px] text-slate-500">
                      考频 {selectedDetail.recent_freq} 次 · 复习 {selectedDetail.review_count} 次
                    </span>
                  </div>
                  <h2 className="mt-2 text-base font-bold text-slate-900">{selectedDetail.title}</h2>
                </div>

                <div className="flex flex-wrap items-center gap-1.5">
                  <button
                    type="button"
                    onClick={() => setSelfTestMask((v) => !v)}
                    className={`inline-flex items-center gap-1 rounded-lg border px-2.5 py-1.5 text-xs font-semibold transition ${
                      selfTestMask
                        ? "border-amber-300 bg-amber-50 text-amber-800"
                        : "border-slate-200 bg-white text-slate-700 hover:bg-slate-50"
                    }`}
                  >
                    {selfTestMask ? <Eye className="h-3.5 w-3.5" /> : <EyeOff className="h-3.5 w-3.5" />}
                    {selfTestMask ? "揭晓答案" : "自测遮盖"}
                  </button>
                  <button
                    type="button"
                    disabled={expanding}
                    onClick={() => void handleExpandItem()}
                    className="inline-flex items-center gap-1 rounded-lg border border-violet-200 bg-violet-50 px-2.5 py-1.5 text-xs font-semibold text-violet-700 hover:bg-violet-100 disabled:opacity-50"
                  >
                    <Wand2 className="h-3.5 w-3.5" />
                    {expanding ? "扩写中..." : "AI 深度扩写"}
                  </button>
                  <button
                    type="button"
                    onClick={() => navigate(`/interview?knowledgeId=${selectedDetail.id}`)}
                    className="inline-flex items-center gap-1 rounded-lg bg-indigo-600 px-2.5 py-1.5 text-xs font-semibold text-white hover:bg-indigo-700"
                  >
                    <Mic className="h-3.5 w-3.5" />
                    专项模拟面
                  </button>
                  <button
                    type="button"
                    onClick={() => void handleDeleteItem(selectedDetail.id)}
                    className="rounded-lg border border-slate-200 bg-white p-1.5 text-slate-400 hover:border-rose-200 hover:text-rose-600"
                    title="删除知识点"
                  >
                    <Trash2 className="h-4 w-4" />
                  </button>
                  <button
                    type="button"
                    aria-label="关闭弹窗"
                    onClick={() => setReaderOpen(false)}
                    className="rounded-lg border border-slate-200 bg-white p-1.5 text-slate-500 hover:bg-slate-100 hover:text-slate-800"
                  >
                    <X className="h-4 w-4" />
                  </button>
                </div>
              </div>

              {/* 控制条：掌握度切换 + 1-5★ 手动置顶定星/恢复自动计算 */}
              <div className="flex flex-wrap items-center justify-between gap-2 border-b border-slate-100 bg-slate-50/70 px-6 py-2.5 text-xs">
                <div className="flex items-center gap-1.5">
                  <span className="font-semibold text-slate-600">掌握度：</span>
                  {(["unmastered", "fuzzy", "mastered"] as MasteryLevel[]).map((m) => (
                    <button
                      key={m}
                      type="button"
                      onClick={() =>
                        void handlePatchItem(selectedDetail.id, {
                          mastery: m,
                          increment_review: true,
                        })
                      }
                      className={`rounded-lg border px-2.5 py-0.5 font-medium transition ${
                        selectedDetail.mastery === m
                          ? MASTERY_LABEL[m].cls
                          : "border-slate-200 bg-white text-slate-600 hover:bg-slate-100"
                      }`}
                    >
                      {MASTERY_LABEL[m].text}
                    </button>
                  ))}
                </div>

                <div className="flex flex-wrap items-center gap-1">
                  <span className="font-semibold text-slate-600">定星：</span>
                  {[5.0, 4.0, 3.0, 2.0, 1.0].map((val) => (
                    <button
                      key={val}
                      type="button"
                      onClick={() =>
                        void handlePatchItem(selectedDetail.id, { manual_star_override: val })
                      }
                      className={`rounded-lg border px-2 py-0.5 font-semibold ${
                        selectedDetail.manual_star_override === val
                          ? "border-amber-400 bg-amber-50 text-amber-800"
                          : "border-slate-200 bg-white text-slate-600 hover:bg-slate-100"
                      }`}
                    >
                      {val.toFixed(0)}★
                    </button>
                  ))}
                  {selectedDetail.manual_star_override !== null && (
                    <button
                      type="button"
                      onClick={() =>
                        void handlePatchItem(selectedDetail.id, { clear_manual_star: true })
                      }
                      title="恢复公式计算星级"
                      className="inline-flex items-center gap-1 rounded-lg border border-slate-200 bg-white px-2 py-0.5 text-slate-500 hover:bg-slate-100"
                    >
                      <RotateCcw className="h-3 w-3" />
                      自动({selectedDetail.computed_star.toFixed(1)}★)
                    </button>
                  )}
                </div>
              </div>

              {/* 正文阅读区：支持开启「自测遮盖」先口述再揭晓答案 */}
              <div className="min-h-0 flex-1 overflow-y-auto px-6 py-5">
                {selfTestMask ? (
                  <div className="flex h-full min-h-[220px] flex-col items-center justify-center rounded-2xl border border-dashed border-amber-200 bg-amber-50/40 p-8 text-center">
                    <EyeOff className="h-10 w-10 text-amber-500" />
                    <p className="mt-3 text-sm font-bold text-slate-800">
                      自测背诵中：先用 60 秒自己口述这道题的核心结论、底层机制与追问兜底
                    </p>
                    <button
                      type="button"
                      onClick={() => setSelfTestMask(false)}
                      className="mt-4 rounded-xl bg-amber-500 px-5 py-2 text-xs font-semibold text-white hover:bg-amber-600"
                    >
                      思考完成，揭晓标准精讲答案
                    </button>
                  </div>
                ) : (
                  <MarkdownView content={stripFrontmatterForDisplay(selectedDetail.content_md)} />
                )}
              </div>

              {/* 弹窗底部：按当前列表排序的上一题 / 下一题导航 */}
              <div className="flex items-center justify-between border-t border-slate-100 bg-slate-50/60 px-6 py-3 text-xs">
                <span className="text-slate-500">
                  {curIdx >= 0 ? `第 ${curIdx + 1} / ${listItems.length} 题（按当前筛选排序）` : "知识点精讲详情"}
                </span>
                <div className="flex items-center gap-2">
                  <button
                    type="button"
                    disabled={!prevItem}
                    onClick={() => prevItem && void handleSelectItem(prevItem.id)}
                    className="inline-flex items-center gap-1 rounded-xl border border-slate-200 bg-white px-3 py-1.5 font-semibold text-slate-700 hover:bg-slate-50 disabled:opacity-40"
                  >
                    <ChevronLeft className="h-3.5 w-3.5" />
                    上一题
                  </button>
                  <button
                    type="button"
                    disabled={!nextItem}
                    onClick={() => nextItem && void handleSelectItem(nextItem.id)}
                    className="inline-flex items-center gap-1 rounded-xl border border-slate-200 bg-white px-3 py-1.5 font-semibold text-slate-700 hover:bg-slate-50 disabled:opacity-40"
                  >
                    下一题
                    <ChevronRight className="h-3.5 w-3.5" />
                  </button>
                </div>
              </div>
            </div>
          </div>
        );
      })()}

      {/* 导入与同步弹窗集合 */}
      <SyncRepoModal
        open={syncOpen}
        onClose={() => setSyncOpen(false)}
        onDone={(msg) => {
          setBanner(msg);
          void loadKnowledge();
        }}
      />
      <NowcoderModal
        open={nowcoderOpen}
        onClose={() => setNowcoderOpen(false)}
        onDone={(msg) => {
          setBanner(msg);
          void loadKnowledge();
        }}
      />
      <LocalImportModal
        open={localImportOpen}
        onClose={() => setLocalImportOpen(false)}
        onDone={(msg) => {
          setBanner(msg);
          void loadKnowledge();
        }}
      />
    </div>
  );
}
