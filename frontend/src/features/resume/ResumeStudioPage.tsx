/**
 * 简历工作台主页面（三栏协同精修布局）：
 * - 顶部工具栏：版本切换/派生/删除、绑定目标 JD、上传 PDF/Word、AI 重新解析、撤回（支持 Ctrl+Z）、历史快照与导出（PDF/长图）。
 * - 左侧（红框）：`OriginalStyleCanvas` 原样式保真实时预览，支持单块点击、拖拽自由框选、实时草稿预览与字号微调。
 * - 右上（黄框）：`SelectedBlockDiffPanel` 选中段落精修与 Agent 红绿 Diff 对比。
 * - 右下（蓝框）：`AgentChatPanel` 流式对话，自动注入上下文并生成 `diff_proposal`。
 */
import { useEffect, useRef, useState } from "react";
import { useSearchParams } from "react-router-dom";
import { apiJson, formatErrorMessage } from "../../shared/api";
import type { JobPosting } from "../../shared/types";
import {
  deleteResumeVersion,
  exportResume,
  forkResumeVersion,
  listResumeVersions,
  listSnapshots,
  reparseResumeVersion,
  restoreSnapshot,
  revertResumeBlock,
  undoResumeVersion,
  updateResumeBlock,
  updateResumeBlocks,
  updateResumeMeta,
  uploadResumeFile,
} from "./api";
import { AgentChatPanel } from "./AgentChatPanel";
import { OriginalStyleCanvas } from "./OriginalStyleCanvas";
import { SelectedBlockDiffPanel } from "./SelectedBlockDiffPanel";
import type { DiffProposal, OriginalBlock, ResumeSnapshot, ResumeVersion } from "./types";

/** 从原样式布局中查找指定 blockId 的当前可见文本 */
function getBlockText(version: ResumeVersion, blockId: string | null): string | null {
  if (!blockId || !version.original_layout) return null;
  for (const page of version.original_layout.pages) {
    for (const blk of page.blocks) {
      if (blk.block_id === blockId && !blk.hidden) return blk.text;
    }
  }
  return null;
}

/** 按顺序提取多个选定块的文本并拼接为多行字符串（任一块缺失返回 null） */
function getBlocksText(version: ResumeVersion, blockIds: string[]): string | null {
  if (blockIds.length === 0) return null;
  const parts: string[] = [];
  for (const bid of blockIds) {
    const t = getBlockText(version, bid);
    if (t === null) return null;
    parts.push(t);
  }
  return parts.join("\n");
}

/** DOCX 多块联合编辑时，将改写后的多行文本按行分配回各个槽位块（超出部分合并到末块） */
function distributeLinesToSlots(text: string, count: number): string[] {
  if (count <= 1) return [text];
  const lines = text.replace(/\r\n/g, "\n").split("\n");
  if (lines.length <= count) {
    return Array.from({ length: count }, (_, idx) => (idx < lines.length ? lines[idx] : ""));
  }
  return [...lines.slice(0, count - 1), lines.slice(count - 1).join("\n")];
}

/**
 * 统计框选 PDF 区域内的主排版样式（按字符数加权选出主导字体/字号/颜色/粗斜体），
 * 并通过行基线聚类推断实际行高与首行缩进，供多块合并实时预览保持原版式。
 */
function computeDominantPdfRegionStyle(blocks: OriginalBlock[]): {
  fontSize: number;
  fontFamily?: string;
  rawFontName?: string;
  latinFontName?: string;
  color: string;
  bold: boolean;
  italic?: boolean;
  lineHeight: number;
  baselineY: number;
  textIndent: number;
} {
  const weights = new Map<
    string,
    {
      weight: number;
      fontSize: number;
      fontFamily?: string;
      rawFontName?: string;
      color: string;
      bold: boolean;
      italic?: boolean;
    }
  >();
  const latinWeights = new Map<string, number>();
  for (const b of blocks) {
    const weight = Math.max((b.original_text || b.text).trim().length, 1);
    const key = `${b.font_family ?? ""}|${b.raw_font_name ?? ""}|${b.font_size}|${b.color}|${b.bold}|${Boolean(b.italic)}`;
    const prev = weights.get(key);
    if (prev) {
      prev.weight += weight;
    } else {
      weights.set(key, {
        weight,
        fontSize: b.font_size,
        fontFamily: b.font_family,
        rawFontName: b.raw_font_name,
        color: b.color,
        bold: b.bold,
        italic: b.italic,
      });
    }
    if (b.latin_font_name) {
      latinWeights.set(b.latin_font_name, (latinWeights.get(b.latin_font_name) ?? 0) + weight);
    }
  }
  const dominant = Array.from(weights.values()).sort((a, b) => b.weight - a.weight)[0];
  const dominantLatin = Array.from(latinWeights.entries()).sort((a, b) => b[1] - a[1])[0]?.[0];

  const effBase = (b: OriginalBlock) => {
    if (b.baseline_y && b.baseline_y > b.y && b.baseline_y <= b.y + b.height + 2) {
      return b.baseline_y;
    }
    return Number((b.y + Math.min(b.height, dominant.fontSize) * 0.85).toFixed(2));
  };

  // 按有效基线聚成逻辑行，再根据相邻行距中位数反推合理的 CSS lineHeight
  const sortedByRow = [...blocks].sort((a, b) => effBase(a) - effBase(b) || a.x - b.x);
  const rowGroups: OriginalBlock[][] = [];
  const rowBases: number[] = [];
  const tol = Math.max(dominant.fontSize * 0.45, 3.5);
  for (const b of sortedByRow) {
    const bBase = effBase(b);
    if (rowBases.length === 0 || Math.abs(bBase - rowBases[rowBases.length - 1]) > tol) {
      rowGroups.push([b]);
      rowBases.push(bBase);
    } else {
      rowGroups[rowGroups.length - 1].push(b);
    }
  }

  const baselineY = rowBases[0] ?? 0;
  const minX = Math.min(...blocks.map((b) => b.x));
  const firstRowMinX = rowGroups[0]
    ? Math.min(...rowGroups[0].map((b) => b.x + (b.text_indent && b.text_indent > 0 ? b.text_indent : 0)))
    : minX;
  const textIndent =
    rowGroups.length >= 2 && firstRowMinX - minX >= 4
      ? Number((firstRowMinX - minX).toFixed(2))
      : blocks[0].text_indent ?? 0;

  let lineHeight = 1.25;
  if (rowBases.length >= 2) {
    const deltas: number[] = [];
    for (let i = 0; i < rowBases.length - 1; i += 1) {
      const dy = rowBases[i + 1] - rowBases[i];
      if (dy >= dominant.fontSize * 0.9 && dy <= dominant.fontSize * 2.5) {
        deltas.push(dy);
      }
    }
    if (deltas.length > 0) {
      deltas.sort((a, b) => a - b);
      const mid = deltas[Math.floor(deltas.length / 2)];
      lineHeight = Number(
        Math.max(1.08, Math.min(mid / Math.max(dominant.fontSize, 1), 1.8)).toFixed(2)
      );
    }
  } else {
    const positive = blocks.find((b) => (b.line_height ?? 0) > 0)?.line_height;
    if (positive) lineHeight = positive;
  }

  return {
    fontSize: dominant.fontSize,
    fontFamily: dominant.fontFamily,
    rawFontName: dominant.rawFontName,
    latinFontName: dominantLatin,
    color: dominant.color,
    bold: dominant.bold,
    italic: dominant.italic,
    lineHeight,
    baselineY,
    textIndent,
  };
}

/**
 * 在前端本地对简历布局执行即时草稿补丁（未写库），用于右侧输入时驱动左侧画布同步重绘：
 * - 单块：直接替换目标块文本；
 * - PDF 同页多块框选：将选区合并到主块并继承区域主导样式，其余子块临时置为 hidden；
 * - DOCX 多块：按行号拆分写回各槽位。
 */
function patchLocalBlocks(version: ResumeVersion, blockIds: string[], text: string): ResumeVersion {
  const ordered = Array.from(new Set(blockIds.filter(Boolean)));
  if (ordered.length === 0 || !version.original_layout) return version;
  const next = structuredClone(version);

  const blockMap = new Map<string, { pageIndex: number; block: OriginalBlock }>();
  for (const page of next.original_layout!.pages) {
    for (const blk of page.blocks) {
      blockMap.set(blk.block_id, { pageIndex: page.page_index, block: blk });
    }
  }
  const found = ordered
    .map((bid) => blockMap.get(bid))
    .filter((item): item is { pageIndex: number; block: OriginalBlock } => Boolean(item));
  if (found.length === 0) return next;

  if (found.length === 1) {
    const blk = found[0].block;
    blk.text = text;
    blk.edited = true;
    blk.hidden = false;
    if (text.includes("\n")) {
      blk.single_line = false;
      if ((blk.line_height ?? 0) <= 1.15) {
        blk.line_height = 1.25;
      }
    }
  } else if (next.original_layout!.source_type === "pdf") {
    const samePage = found.every((f) => f.pageIndex === found[0].pageIndex);
    if (samePage) {
      const blocks = found.map((f) => f.block);
      const dom = computeDominantPdfRegionStyle(blocks);
      const minX = Math.min(...blocks.map((b) => b.x));
      const minY = Math.min(...blocks.map((b) => b.y));
      const maxX = Math.max(...blocks.map((b) => b.x + b.width));
      const maxY = Math.max(...blocks.map((b) => b.y + b.height));
      const primary = blocks[0];
      primary.x = Number(minX.toFixed(2));
      primary.y = Number(minY.toFixed(2));
      primary.width = Number(Math.max(maxX - minX, 1).toFixed(2));
      primary.height = Number(Math.max(maxY - minY, 1).toFixed(2));
      primary.text = text;
      primary.edited = true;
      primary.hidden = false;
      primary.single_line = false;
      primary.font_size = dom.fontSize;
      primary.font_family = dom.fontFamily;
      primary.raw_font_name = dom.rawFontName;
      primary.latin_font_name = dom.latinFontName;
      primary.color = dom.color;
      primary.bold = dom.bold;
      primary.italic = dom.italic;
      primary.line_height = dom.lineHeight;
      primary.baseline_y = dom.baselineY;
      primary.text_indent = dom.textIndent;
      for (const absorbed of blocks.slice(1)) {
        absorbed.hidden = true;
        absorbed.edited = true;
        absorbed.text = "";
      }
    }
  } else {
    const slots = distributeLinesToSlots(text, found.length);
    found.forEach((item, idx) => {
      item.block.text = slots[idx];
      item.block.edited = true;
      item.block.hidden = false;
    });
  }
  return next;
}

/** 简历工作台页面主组件 */
export function ResumeStudioPage() {
  const [searchParams] = useSearchParams();
  const [versions, setVersions] = useState<ResumeVersion[]>([]);
  const [active, setActive] = useState<ResumeVersion | null>(null);
  const [jobs, setJobs] = useState<JobPosting[]>([]);
  const [snapshots, setSnapshots] = useState<ResumeSnapshot[]>([]);
  const [selectedBlockIds, setSelectedBlockIds] = useState<string[]>([]);
  const [draftText, setDraftText] = useState("");
  const [isDirty, setIsDirty] = useState(false);
  const [proposal, setProposal] = useState<DiffProposal | null>(null);
  const [saving, setSaving] = useState(false);
  const [deleting, setDeleting] = useState(false);
  const [reparsing, setReparsing] = useState(false);
  const [assetRevision, setAssetRevision] = useState(0);
  const [parseWarning, setParseWarning] = useState("");
  const [statusNotice, setStatusNotice] = useState("");
  const [errorNotice, setErrorNotice] = useState("");
  const [showSnapshots, setShowSnapshots] = useState(false);

  // 保存最近一次已落库的后端版本快照，便于本地实时草稿放弃修改或增量 patch 时作为基准底本
  const committedActiveRef = useRef<ResumeVersion | null>(null);
  // 异步请求期间用于校验当前选中块是否仍为请求发起时的选区
  const selectedBlockIdsRef = useRef<string[]>([]);
  const selectedBlockId = selectedBlockIds[0] ?? null;
  const selectionKey = selectedBlockIds.join(",");

  /** 更新当前选区并重置草稿文本与待审 Diff 提案 */
  function setSelection(bids: string[], text = "") {
    const normalized = Array.from(new Set(bids.filter(Boolean)));
    selectedBlockIdsRef.current = normalized;
    setSelectedBlockIds(normalized);
    setDraftText(text);
    setProposal(null);
    setIsDirty(false);
  }

  /** 将后端返回的最新简历版本同步到 committedActiveRef、active 与版本列表 */
  function syncVersionState(updated: ResumeVersion) {
    committedActiveRef.current = updated;
    setActive(updated);
    setVersions((prev) => prev.map((v) => (v.id === updated.id ? updated : v)));
  }

  // 初始化加载简历版本与岗位 JD 列表，支持 URL 参数 versionId / jobId 自动定位与绑定
  useEffect(() => {
    let cancelled = false;

    async function loadInitial() {
      try {
        const [vList, jList] = await Promise.all([
          listResumeVersions(),
          apiJson<JobPosting[]>("/api/core/jobs"),
        ]);
        if (cancelled) return;
        setVersions(vList);
        setJobs(jList);
        setErrorNotice("");
        const targetVid = Number(searchParams.get("versionId"));
        const chosen = vList.find((v) => v.id === targetVid) ?? vList[0] ?? null;
        if (chosen) {
          committedActiveRef.current = chosen;
          setActive(chosen);
          setParseWarning(chosen.parse_warning || "");
          const targetJobId = Number(searchParams.get("jobId"));
          if (targetJobId && chosen.bound_job_id !== targetJobId) {
            try {
              const bound = await updateResumeMeta(chosen.id, { bound_job_id: targetJobId });
              if (cancelled) return;
              syncVersionState(bound);
            } catch (err) {
              if (!cancelled) {
                setErrorNotice(`自动绑定目标 JD 失败：${formatErrorMessage(err)}`);
              }
            }
          }
        }
      } catch (err) {
        if (!cancelled) {
          setErrorNotice(`加载简历工作台失败：${formatErrorMessage(err)}`);
        }
      }
    }

    void loadInitial();
    return () => {
      cancelled = true;
    };
  }, [searchParams]);

  // 切换当前激活简历版本时拉取对应的历史修改快照列表
  useEffect(() => {
    if (!active) {
      setSnapshots([]);
      return;
    }
    let cancelled = false;
    const versionId = active.id;

    async function fetchSnapshots() {
      try {
        const list = await listSnapshots(versionId);
        if (!cancelled) {
          setSnapshots(list);
        }
      } catch (err) {
        if (!cancelled) {
          setErrorNotice(`加载历史快照失败：${formatErrorMessage(err)}`);
        }
      }
    }

    void fetchSnapshots();
    return () => {
      cancelled = true;
    };
  }, [active?.id]);

  /**
   * 提交单块或多块文本（或字号）修改到后端持久化，可选自动生成快照并递增底图版本号。
   */
  async function commitBlocksText(
    targetBlockIds: string[],
    text: string,
    createSnapshot: boolean,
    summary: string,
    fontSize?: number
  ): Promise<boolean> {
    const ordered = Array.from(new Set(targetBlockIds.filter(Boolean)));
    if (!active || ordered.length === 0) return false;
    const reqKey = ordered.join(",");

    setSaving(true);
    setErrorNotice("");
    try {
      const updated =
        ordered.length === 1
          ? await updateResumeBlock(active.id, {
              block_id: ordered[0],
              new_text: text,
              mode: "original_style",
              font_size: fontSize,
              create_snapshot: createSnapshot,
              change_summary: summary,
            })
          : await updateResumeBlocks(active.id, {
              block_ids: ordered,
              new_text: text,
              mode: "original_style",
              font_size: fontSize,
              create_snapshot: createSnapshot,
              change_summary: summary,
            });
      syncVersionState(updated);
      setAssetRevision((n) => n + 1);
      if (selectedBlockIdsRef.current.join(",") === reqKey) {
        // PDF 多块保存后服务端会将区域合并到主块 ordered[0]，前端选区同步收敛为主块 ID
        if (
          ordered.length > 1 &&
          updated.original_layout?.source_type === "pdf"
        ) {
          const primaryId = ordered[0];
          selectedBlockIdsRef.current = [primaryId];
          setSelectedBlockIds([primaryId]);
          setDraftText(getBlockText(updated, primaryId) ?? text);
          setIsDirty(false);
        } else {
          setDraftText(getBlocksText(updated, ordered) ?? text);
          setIsDirty(false);
        }
      }
      setProposal((curr) =>
        curr && (curr.block_id === reqKey || (ordered.length === 1 && curr.block_id === ordered[0]))
          ? null
          : curr
      );
      if (createSnapshot) {
        try {
          setSnapshots(await listSnapshots(updated.id));
        } catch (err) {
          setErrorNotice(`刷新快照列表失败：${formatErrorMessage(err)}`);
        }
      }
      return true;
    } catch (err) {
      setErrorNotice(`保存失败：${formatErrorMessage(err)}`);
      return false;
    } finally {
      setSaving(false);
    }
  }

  /** 更新简历元信息（如绑定/解绑 JD），若有未保存草稿会先自动保存 */
  async function applyMetaUpdate(
    versionId: number,
    patch: Parameters<typeof updateResumeMeta>[1],
    notice?: string
  ) {
    try {
      setErrorNotice("");
      if (isDirty && selectedBlockIds.length > 0 && active && active.id === versionId) {
        const saved = await commitBlocksText(
          selectedBlockIds,
          draftText,
          true,
          "切换配置前自动保存"
        );
        if (!saved) return;
      }
      const updated = await updateResumeMeta(versionId, patch);
      syncVersionState(updated);

      if (patch.render_mode !== undefined) {
        setSelection([], "");
      } else if (selectedBlockIdsRef.current.length > 0) {
        const refreshed = getBlocksText(updated, selectedBlockIdsRef.current);
        if (refreshed !== null) {
          setDraftText(refreshed);
          setIsDirty(false);
        } else {
          setSelection([], "");
        }
      }

      if (notice) setStatusNotice(notice);
    } catch (err) {
      setErrorNotice(`更新简历配置失败：${formatErrorMessage(err)}`);
    }
  }

  /** 选中多个或单个文本块；切换选区前若当前存在未保存草稿，先自动落库保留 */
  function handleSelectBlocks(bids: string[], text: string) {
    const normalized = Array.from(new Set(bids.filter(Boolean)));
    if (normalized.length === 0) return;
    const nextKey = normalized.join(",");

    if (isDirty && selectedBlockIds.length > 0 && selectionKey !== nextKey && active) {
      const prevIds = [...selectedBlockIds];
      const prevText = draftText;
      void (async () => {
        const saved = await commitBlocksText(prevIds, prevText, true, "切换段落前自动保存");
        if (!saved) return;
        setSelection(normalized, text);
      })();
      return;
    }
    if (selectionKey === nextKey) {
      setProposal(null);
      return;
    }
    setSelection(normalized, text);
  }

  function handleSelectBlock(bid: string, text: string) {
    handleSelectBlocks([bid], text);
  }

  /** 上传本地 PDF / DOCX 文件并创建新简历版本 */
  async function handleUpload(e: React.ChangeEvent<HTMLInputElement>) {
    const file = e.target.files?.[0];
    if (!file) return;
    setErrorNotice("");
    setParseWarning("");
    setStatusNotice("正在解析上传的简历文档...");
    try {
      const created = await uploadResumeFile(file);
      committedActiveRef.current = created;
      setVersions((prev) => [created, ...prev]);
      setActive(created);
      setSelection([], "");
      setParseWarning(created.parse_warning || "");
      setStatusNotice(`已导入并解析：${created.version_name}`);
    } catch (err) {
      setStatusNotice("");
      setErrorNotice(`上传并解析简历失败：${formatErrorMessage(err)}`);
    } finally {
      e.target.value = "";
    }
  }

  /** 触发后端重新提取高精度原样式并调用 AI 结构化解析 */
  async function handleReparse() {
    if (!active || reparsing) return;
    const targetId = active.id;
    setReparsing(true);
    setErrorNotice("");
    setParseWarning("");
    setStatusNotice("正在高精度提取原样式并重新调用 AI 解析...");
    try {
      const reparsed = await reparseResumeVersion(targetId);
      syncVersionState(reparsed);
      setAssetRevision((n) => n + 1);
      setSelection([], "");
      setParseWarning(reparsed.parse_warning || "");
      try {
        setSnapshots(await listSnapshots(reparsed.id));
      } catch (err) {
        setErrorNotice(`刷新快照列表失败：${formatErrorMessage(err)}`);
      }
      setStatusNotice(
        reparsed.parse_warning
          ? "已刷新高精度原样式版面（AI 结构化解析已降级，请查看上方提示）"
          : "AI 重新解析完成，已同步刷新结构化内容与原样式版面"
      );
    } catch (err) {
      setStatusNotice("");
      setErrorNotice(`AI 重新解析失败：${formatErrorMessage(err)}`);
    } finally {
      setReparsing(false);
    }
  }

  /** 导出当前版本为无损 PDF 或高清长图并在新标签页打开下载 */
  async function handleExport(fmt: "pdf" | "png") {
    if (!active) return;
    const targetId = active.id;
    setErrorNotice("");
    setStatusNotice(`正在无损渲染导出 ${fmt.toUpperCase()}...`);
    try {
      const res = await exportResume(targetId, fmt);
      const urlPatch =
        fmt === "pdf"
          ? { exported_pdf_url: res.download_url }
          : { exported_image_url: res.download_url };
      setActive((prev) => (prev && prev.id === targetId ? { ...prev, ...urlPatch } : prev));
      setVersions((prev) =>
        prev.map((v) => (v.id === targetId ? { ...v, ...urlPatch } : v))
      );
      setStatusNotice(res.notice || `导出成功 (${res.engine_used})，开始下载...`);
      window.open(res.download_url, "_blank");
    } catch (err) {
      setStatusNotice("");
      setErrorNotice(`导出 ${fmt.toUpperCase()} 失败：${formatErrorMessage(err)}`);
    }
  }

  /** 基于当前版本派生独立分支版本 */
  async function handleFork() {
    if (!active) return;
    const name = window.prompt("输入新派生版本名称（如 AI 应用开发_v1）：", `${active.title}_AI版`);
    if (!name || !name.trim()) return;
    setErrorNotice("");
    try {
      if (isDirty && selectedBlockIds.length > 0) {
        const saved = await commitBlocksText(
          selectedBlockIds,
          draftText,
          true,
          "派生版本前自动保存"
        );
        if (!saved) return;
      }
      const forked = await forkResumeVersion(active.id, name.trim());
      committedActiveRef.current = forked;
      setVersions((prev) => [forked, ...prev]);
      setActive(forked);
      setSelection([], "");
      setStatusNotice(`已派生新版本：${forked.version_name}`);
    } catch (err) {
      setErrorNotice(`派生版本失败：${formatErrorMessage(err)}`);
    }
  }

  /** 切换到指定简历版本（切换前自动保存未落库草稿） */
  async function handleSwitchVersion(nextVersionId: number) {
    if (!active || active.id === nextVersionId) return;
    const found = versions.find((v) => v.id === nextVersionId);
    if (!found) return;
    if (isDirty && selectedBlockIds.length > 0) {
      const saved = await commitBlocksText(
        selectedBlockIds,
        draftText,
        true,
        "切换版本前自动保存"
      );
      if (!saved) return;
    }
    committedActiveRef.current = found;
    setActive(found);
    setParseWarning(found.parse_warning || "");
    setSelection([], "");
    setShowSnapshots(false);
  }

  /** 放弃当前未保存的本地草稿，将画布与编辑框恢复到 committedActiveRef 状态 */
  function handleDiscardDraft() {
    const committed = committedActiveRef.current;
    if (!committed) return;
    setActive(committed);
    if (selectedBlockIdsRef.current.length > 0) {
      const originalDraft = getBlocksText(committed, selectedBlockIdsRef.current);
      if (originalDraft !== null) {
        setDraftText(originalDraft);
        setIsDirty(false);
      } else {
        setSelection([], "");
      }
    } else {
      setIsDirty(false);
    }
    setStatusNotice("已放弃未保存修改");
  }

  /** 撤回上一步修改：若有本地未保存草稿优先放弃草稿，否则调用后端快照撤回 */
  async function handleUndo() {
    if (!active || saving || deleting) return;
    if (isDirty && committedActiveRef.current) {
      handleDiscardDraft();
      return;
    }
    if (snapshots.length === 0) return;
    setSaving(true);
    setErrorNotice("");
    try {
      const undone = await undoResumeVersion(active.id);
      syncVersionState(undone);
      setAssetRevision((n) => n + 1);
      if (selectedBlockIdsRef.current.length > 0) {
        const refreshed = getBlocksText(undone, selectedBlockIdsRef.current);
        if (refreshed !== null) {
          setDraftText(refreshed);
          setProposal(null);
          setIsDirty(false);
        } else {
          setSelection([], "");
        }
      } else {
        setSelection([], "");
      }
      setSnapshots(await listSnapshots(undone.id));
      setStatusNotice("已撤回上一步修改");
    } catch (err) {
      setErrorNotice(`撤回失败：${formatErrorMessage(err)}`);
    } finally {
      setSaving(false);
    }
  }

  const handleUndoRef = useRef(handleUndo);
  handleUndoRef.current = handleUndo;

  // 监听全局 Ctrl+Z / Cmd+Z 快捷键触发撤回（表单输入聚焦时保留浏览器原生撤销）
  useEffect(() => {
    function onKeyDown(e: KeyboardEvent) {
      if (!(e.ctrlKey || e.metaKey) || e.shiftKey || e.altKey) return;
      if (e.key.toLowerCase() !== "z") return;
      const target = e.target as HTMLElement | null;
      if (
        target &&
        (target.tagName === "INPUT" ||
          target.tagName === "TEXTAREA" ||
          target.tagName === "SELECT" ||
          target.isContentEditable)
      ) {
        return;
      }
      if (isDirty || snapshots.length > 0) {
        e.preventDefault();
        void handleUndoRef.current();
      }
    }
    window.addEventListener("keydown", onKeyDown);
    return () => window.removeEventListener("keydown", onKeyDown);
  }, [isDirty, snapshots.length]);

  /** 将单个已编辑块一键还原为最初上传时的原文与排版样式 */
  async function handleRevertBlock(blockId: string) {
    if (!active || saving || deleting) return;
    setSaving(true);
    setErrorNotice("");
    try {
      const reverted = await revertResumeBlock(active.id, blockId);
      syncVersionState(reverted);
      setAssetRevision((n) => n + 1);
      const refreshed = getBlockText(reverted, blockId);
      if (refreshed !== null) {
        selectedBlockIdsRef.current = [blockId];
        setSelectedBlockIds([blockId]);
        setDraftText(refreshed);
        setProposal(null);
        setIsDirty(false);
      } else {
        setSelection([], "");
      }
      setSnapshots(await listSnapshots(reverted.id));
      setStatusNotice("已还原该段落原文样式");
    } catch (err) {
      setErrorNotice(`还原原文失败：${formatErrorMessage(err)}`);
    } finally {
      setSaving(false);
    }
  }

  /** 删除当前激活的简历版本 */
  async function handleDeleteVersion() {
    if (!active || deleting || saving) return;
    if (!window.confirm(`确认删除简历版本「${active.version_name}」？此操作不可恢复。`)) {
      return;
    }
    const targetId = active.id;
    setDeleting(true);
    setErrorNotice("");
    try {
      await deleteResumeVersion(targetId);
      const remaining = versions.filter((v) => v.id !== targetId);
      setVersions(remaining);
      const nextActive = remaining[0] ?? null;
      committedActiveRef.current = nextActive;
      setActive(nextActive);
      setSelection([], "");
      setSnapshots([]);
      setShowSnapshots(false);
      setParseWarning(nextActive?.parse_warning || "");
      setStatusNotice("已删除简历版本");
    } catch (err) {
      setErrorNotice(`删除版本失败：${formatErrorMessage(err)}`);
    } finally {
      setDeleting(false);
    }
  }

  /** 将简历回滚到指定的历史快照 */
  async function handleRestoreSnapshot(snapshotId: number) {
    if (!active) return;
    setErrorNotice("");
    try {
      const restored = await restoreSnapshot(active.id, snapshotId);
      syncVersionState(restored);
      setAssetRevision((n) => n + 1);
      if (selectedBlockIdsRef.current.length > 0) {
        const refreshed = getBlocksText(restored, selectedBlockIdsRef.current);
        if (refreshed !== null) {
          setDraftText(refreshed);
          setProposal(null);
          setIsDirty(false);
        } else {
          setSelection([], "");
        }
      } else {
        setSelection([], "");
      }
      setShowSnapshots(false);
      setStatusNotice("已回滚到历史快照");
    } catch (err) {
      setErrorNotice(`回滚快照失败：${formatErrorMessage(err)}`);
    }
  }

  /** 从 DiffProposal 的 block_id 字段解析目标块 ID 列表（兼容逗号拼接的多块框选键） */
  function resolveProposalTargetIds(targetProposal: DiffProposal): string[] {
    if (targetProposal.block_id === selectionKey && selectedBlockIds.length > 0) {
      return selectedBlockIds;
    }
    return targetProposal.block_id
      .split(",")
      .map((s) => s.trim())
      .filter(Boolean);
  }

  return (
    <div className="flex h-full flex-col overflow-hidden">
      {/* 顶部工作台工具栏：版本切换/派生/删除、绑定目标 JD、上传/重解析、撤回/快照与导出 */}
      <header className="flex flex-wrap items-center justify-between gap-2 border-b border-slate-200 bg-white px-5 py-3">
        <div className="flex flex-wrap items-center gap-2.5">
          {active && (
            <>
              <select
                aria-label="切换简历版本"
                value={active.id}
                onChange={(e) => void handleSwitchVersion(Number(e.target.value))}
                className="rounded-lg border border-slate-300 bg-white px-2.5 py-1.5 text-xs font-bold"
              >
                {versions.map((v) => (
                  <option key={v.id} value={v.id}>
                    {v.version_name}
                  </option>
                ))}
              </select>
              <button
                type="button"
                onClick={() => void handleFork()}
                className="rounded-lg border px-2.5 py-1.5 text-xs font-semibold hover:bg-slate-50"
              >
                + 派生版本
              </button>
              <button
                type="button"
                disabled={saving || deleting}
                onClick={() => void handleDeleteVersion()}
                className="rounded-lg border border-rose-200 bg-rose-50 px-2.5 py-1.5 text-xs font-semibold text-rose-700 hover:bg-rose-100 disabled:opacity-50"
              >
                删除版本
              </button>

              <select
                aria-label="绑定目标JD"
                value={active.bound_job_id ?? ""}
                onChange={(e) => {
                  const val = e.target.value;
                  void applyMetaUpdate(
                    active.id,
                    val ? { bound_job_id: Number(val) } : { clear_bound_job: true }
                  );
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

        <div className="flex flex-wrap items-center gap-2">
          <label className="cursor-pointer rounded-lg border border-slate-300 bg-white px-3 py-1.5 text-xs font-semibold hover:bg-slate-50">
            上传 PDF/Word
            <input type="file" accept=".pdf,.docx" className="hidden" onChange={(e) => void handleUpload(e)} />
          </label>
          {active && (
            <>
              <button
                type="button"
                disabled={reparsing || saving || deleting}
                onClick={() => void handleReparse()}
                className="rounded-lg border border-amber-300 bg-amber-50 px-3 py-1.5 text-xs font-semibold text-amber-900 hover:bg-amber-100 disabled:opacity-50"
              >
                {reparsing ? "AI 解析中..." : "AI 重新解析"}
              </button>
              <button
                type="button"
                disabled={saving || deleting || (!isDirty && snapshots.length === 0)}
                onClick={() => void handleUndo()}
                title="撤回上一步修改 (Ctrl+Z)"
                className="rounded-lg border border-slate-300 bg-white px-3 py-1.5 text-xs font-semibold hover:bg-slate-50 disabled:cursor-not-allowed disabled:opacity-45"
              >
                撤回
              </button>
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

      {/* 解析降级告警条 */}
      {parseWarning && (
        <div
          role="status"
          data-testid="parse-warning-banner"
          className="flex items-center justify-between gap-3 border-b border-amber-300 bg-amber-50 px-5 py-2 text-xs text-amber-950"
        >
          <span className="font-semibold">⚠ {parseWarning}</span>
          <button
            type="button"
            onClick={() => setParseWarning("")}
            className="shrink-0 rounded border border-amber-300 bg-white px-2 py-0.5 text-[11px] font-semibold text-amber-900 hover:bg-amber-100"
          >
            知道了
          </button>
        </div>
      )}

      {/* 关联 JD 缺失关键词提示与操作状态/错误消息栏 */}
      {(errorNotice || statusNotice || (active && active.missing_keywords.length > 0)) && (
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
          ) : (
            <span />
          )}
          <div className="flex flex-wrap items-center gap-3">
            {errorNotice && (
              <span role="alert" className="font-semibold text-rose-700">
                {errorNotice}
              </span>
            )}
            {statusNotice && <span className="font-semibold text-indigo-700">{statusNotice}</span>}
          </div>
        </div>
      )}

      {/* 主体三栏协同布局：左侧红框原样式画布 + 右上黄框 Diff 精修 + 右下蓝框 Agent 对话 */}
      {!active ? (
        <div className="flex flex-1 items-center justify-center p-8">
          <div className="max-w-md space-y-3 rounded-2xl border-2 border-dashed border-slate-300 bg-white p-10 text-center">
            <h2 className="text-lg font-bold">上传你的第一份简历开始三栏精修</h2>
            <p className="text-sm text-slate-500">支持 `.pdf` 与 `.docx`，自动提取结构化版本与原样式保真层。</p>
            <label className="inline-block cursor-pointer rounded-lg bg-indigo-600 px-5 py-2.5 text-sm font-bold text-white hover:bg-indigo-700">
              选择 PDF / Word 文件
              <input type="file" accept=".pdf,.docx" className="hidden" onChange={(e) => void handleUpload(e)} />
            </label>
          </div>
        </div>
      ) : (
        <div className="grid flex-1 grid-cols-1 gap-4 overflow-hidden p-4 lg:grid-cols-12">
          {/* 左侧红框面板：原样式保真简历画布与实时草稿同步预览 */}
          <section className="flex flex-col overflow-hidden rounded-xl border-2 border-rose-300 bg-slate-100 lg:col-span-7">
            <div className="flex items-center justify-between border-b border-rose-100 bg-white px-4 py-2">
              <span className="rounded-md bg-rose-500 px-2.5 py-0.5 text-xs font-bold text-white">
                实时简历预览
              </span>
              <span className="text-xs text-slate-500">点击单段，或按住左键拖拽画框自由选中任意区域</span>
            </div>
            <div className="flex-1 overflow-auto p-5">
              {active.original_layout ? (
                <OriginalStyleCanvas
                  versionId={active.id}
                  layout={active.original_layout}
                  selectedBlockId={selectedBlockId}
                  selectedBlockIds={selectedBlockIds}
                  isDirty={isDirty}
                  liveDraftBlockIds={isDirty ? selectedBlockIds : []}
                  assetRevision={assetRevision}
                  onSelectBlock={handleSelectBlock}
                  onSelectBlocks={handleSelectBlocks}
                  onAdjustFontSize={(bid, nextSize) => {
                    const blk = active.original_layout?.pages
                      .flatMap((p) => p.blocks)
                      .find((b) => b.block_id === bid);
                    if (blk) {
                      selectedBlockIdsRef.current = [bid];
                      setSelectedBlockIds([bid]);
                      void commitBlocksText([bid], blk.text, true, `字号调整为 ${nextSize}pt`, nextSize);
                    }
                  }}
                  onRevertBlock={(bid) => void handleRevertBlock(bid)}
                />
              ) : (
                <div className="mx-auto max-w-md rounded-xl border border-dashed border-slate-300 bg-white p-8 text-center text-sm text-slate-600">
                  当前版本缺少原样式版面数据，请点击右上角「AI 重新解析」或重新上传 PDF/Word 文件。
                </div>
              )}
            </div>
          </section>

          {/* 右侧双栏堆叠：上方黄色 Diff/手动编辑区 + 下方蓝色 Agent 流式对话区 */}
          <div className="grid grid-rows-2 gap-4 overflow-hidden lg:col-span-5">
            <SelectedBlockDiffPanel
              selectedBlockId={selectedBlockId}
              selectedBlockIds={selectedBlockIds}
              draftText={draftText}
              proposal={proposal}
              saving={saving}
              isDirty={isDirty}
              onDraftChange={(val) => {
                setDraftText(val);
                setIsDirty(true);
                if (selectedBlockIds.length > 0) {
                  setActive((prev) =>
                    prev ? patchLocalBlocks(committedActiveRef.current ?? prev, selectedBlockIds, val) : prev
                  );
                }
              }}
              onSaveManual={() => {
                if (selectedBlockIds.length > 0) {
                  void commitBlocksText(
                    selectedBlockIds,
                    draftText,
                    true,
                    selectedBlockIds.length > 1
                      ? `手动精修框选的 ${selectedBlockIds.length} 个区域块`
                      : "手动精修保存"
                  );
                }
              }}
              onDiscardDraft={handleDiscardDraft}
              onAcceptProposal={() => {
                if (proposal) {
                  const targetIds = resolveProposalTargetIds(proposal);
                  void commitBlocksText(
                    targetIds,
                    proposal.proposed_text,
                    true,
                    `采纳 Agent 建议：${proposal.reason}`
                  );
                }
              }}
              onMoveProposalToEditor={() => {
                if (proposal) {
                  const nextText = proposal.proposed_text;
                  const targetIds = resolveProposalTargetIds(proposal);
                  selectedBlockIdsRef.current = targetIds;
                  setSelectedBlockIds(targetIds);
                  setDraftText(nextText);
                  setProposal(null);
                  setIsDirty(true);
                  setActive((prev) =>
                    prev ? patchLocalBlocks(committedActiveRef.current ?? prev, targetIds, nextText) : prev
                  );
                }
              }}
              onDismissProposal={() => setProposal(null)}
            />

            <AgentChatPanel
              key={active.id}
              versionId={active.id}
              selectedBlockId={selectionKey || null}
              selectedText={draftText}
              boundJobId={active.bound_job_id}
              onProposalReceived={setProposal}
            />
          </div>
        </div>
      )}

      {/* 右上角浮层：历史修改快照列表与一键回滚 */}
      {showSnapshots && active && (
        <div className="fixed right-6 top-16 z-40 w-80 rounded-xl border border-slate-200 bg-white p-4 shadow-xl">
          <div className="mb-2 flex items-center justify-between">
            <span className="text-sm font-bold">历史修改快照</span>
            <button type="button" onClick={() => setShowSnapshots(false)} className="text-xs text-slate-500">
              关闭
            </button>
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
                    onClick={() => void handleRestoreSnapshot(s.id)}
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
