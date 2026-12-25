/**
 * 原样式保真简历画布组件（左侧红色面板核心画布）。
 * 核心渲染机制：
 * - PDF 模式：以后端高精度渲染的整页图作为底图，按容器宽度等比自适应缩放（最低 0.4 倍）；
 *   非编辑状态下在每个文本块坐标处叠加“透明矢量交互块”（`color: transparent`），实现原生排版零走样与可点击选中；
 *   正在实时输入预览的草稿块（`isActivelyTyping`）则使用干净背景局部擦除原文字并按原字体/行高/首行缩进即时重绘，同时检测高度是否溢出。
 * - DOCX 模式：按解析出的块列表流式渲染样式文本，同样支持点击与拖拽框选。
 */
import { useEffect, useMemo, useRef, useState } from "react";
import type { OriginalBlock, OriginalLayoutDocument, OriginalPage } from "./types";
import { useBlockSelection, useMarqueeSelection } from "./useBlockSelection";

/** 排版点（pt）到 CSS 像素（px）的换算比例（96dpi / 72pt） */
const PT_TO_PX = 96 / 72;
const EMPTY_IDS: string[] = [];

interface Props {
  versionId: number;
  layout: OriginalLayoutDocument;
  selectedBlockId: string | null;
  selectedBlockIds?: string[];
  isDirty?: boolean;
  /** 当前正在右侧编辑框实时输入、需要在画布上局部即时重绘的块 ID 列表 */
  liveDraftBlockIds?: string[];
  /** 资源版本号，保存或重解析后递增以强制刷新底图缓存 */
  assetRevision?: number;
  onSelectBlock: (blockId: string, text: string) => void;
  onSelectBlocks?: (blockIds: string[], mergedText: string) => void;
  onAdjustFontSize: (blockId: string, nextSize: number) => void;
  onRevertBlock?: (blockId: string) => void;
}

/**
 * 计算实时编辑块的安全渲染宽度（pt）：
 * 检索同一水平行右侧最近的相邻块，防止实时编辑预览文字横向覆盖右侧同排元素（如时间、公司名）。
 */
function computeEditedBlockWidth(page: OriginalPage, block: OriginalBlock): number {
  let nearestRightX: number | null = null;
  const bTop = block.y;
  const bBottom = block.y + block.height;
  for (const other of page.blocks) {
    if (other.block_id === block.block_id || other.hidden) continue;
    const oTop = other.y;
    const oBottom = other.y + other.height;
    if (Math.min(bBottom, oBottom) <= Math.max(bTop, oTop) + 1) continue;
    if (other.x >= block.x + block.width - 2) {
      if (nearestRightX === null || other.x < nearestRightX) {
        nearestRightX = other.x;
      }
    }
  }
  const maxAllowed = Math.max(
    block.width,
    nearestRightX !== null ? nearestRightX - block.x - 4 : page.width - block.x - 16
  );
  if (!block.single_line || block.text.includes("\n")) {
    return Number(Math.min(maxAllowed, block.width + Math.max(block.font_size * 0.8, 8)).toFixed(2));
  }
  const desired = block.width + Math.max(block.font_size * 1.5, 16);
  return Number(Math.min(maxAllowed, desired).toFixed(2));
}

/**
 * 计算当前块距离下方最近文本块的可用垂直高度（px），用于实时编辑时判断是否发生纵向溢出重叠。
 */
function computeAvailableHeightPx(page: OriginalPage, block: OriginalBlock): number {
  let nextBelowY = page.height - 16;
  const bRight = block.x + Math.max(block.width, 20);
  for (const other of page.blocks) {
    if (other.block_id === block.block_id || other.hidden) continue;
    if (other.y < block.y + Math.max(block.height * 0.6, 6)) continue;
    const horizOverlap =
      Math.min(bRight, other.x + other.width) > Math.max(block.x, other.x) + 2;
    if (!horizOverlap && other.x > block.x + block.width + 20) continue;
    if (other.y < nextBelowY) {
      nextBelowY = other.y;
    }
  }
  const availPt = Math.max(block.height, nextBelowY - block.y - 2);
  return availPt * PT_TO_PX;
}

/** 原样式保真简历预览画布组件 */
export function OriginalStyleCanvas({
  versionId,
  layout,
  selectedBlockId,
  selectedBlockIds,
  isDirty = false,
  liveDraftBlockIds = EMPTY_IDS,
  assetRevision = 0,
  onSelectBlock,
  onSelectBlocks,
  onAdjustFontSize,
  onRevertBlock,
}: Props) {
  const [overflowBlocks, setOverflowBlocks] = useState<Record<string, boolean>>({});
  const [containerWidth, setContainerWidth] = useState<number>(0);
  const outerRef = useRef<HTMLDivElement | null>(null);
  const canvasAreaRef = useRef<HTMLDivElement | null>(null);
  const blockRefs = useRef<Record<string, HTMLDivElement | null>>({});

  // 汇总当前高亮选中的块 ID（支持多块框选与单块点击）
  const activeIds = useMemo(
    () =>
      selectedBlockIds && selectedBlockIds.length > 0
        ? selectedBlockIds
        : selectedBlockId
          ? [selectedBlockId]
          : [],
    [selectedBlockIds, selectedBlockId]
  );
  const selectedIdSet = useMemo(() => new Set(activeIds), [activeIds]);
  const liveDraftKey = isDirty ? liveDraftBlockIds.join(",") : "";
  const liveDraftIdSet = useMemo(
    () => new Set(liveDraftKey ? liveDraftKey.split(",") : []),
    [liveDraftKey]
  );

  // 挂载画布级自由拖拽框选与单块点击交互
  const { marqueeRect, handleMouseDown, shouldSuppressClick } = useMarqueeSelection(
    canvasAreaRef,
    (blockIds, mergedText) => {
      if (onSelectBlocks) {
        onSelectBlocks(blockIds, mergedText);
      } else if (blockIds.length > 0) {
        onSelectBlock(blockIds[0], mergedText);
      }
    }
  );
  const blockInteraction = useBlockSelection(onSelectBlock, shouldSuppressClick);

  // 监听外层容器宽度变化，动态计算 PDF 页面自适应缩放比
  useEffect(() => {
    const el = outerRef.current;
    if (!el || typeof ResizeObserver === "undefined") return;
    const updateWidth = () => {
      const nextWidth = el.clientWidth;
      if (nextWidth > 0) {
        setContainerWidth(nextWidth);
      }
    };
    updateWidth();
    const observer = new ResizeObserver(updateWidth);
    observer.observe(el);
    return () => observer.disconnect();
  }, []);

  // 实时编辑草稿变化后，对比 DOM 实际滚动高度与下方可用空间，提示是否存在重叠溢出风险
  useEffect(() => {
    const next: Record<string, boolean> = {};
    if (isDirty) {
      for (const page of layout.pages) {
        for (const b of page.blocks) {
          if (!liveDraftIdSet.has(b.block_id) || b.hidden) continue;
          const el = blockRefs.current[b.block_id];
          if (!el) continue;
          const availPx = computeAvailableHeightPx(page, b);
          if (el.scrollHeight > availPx + 4) {
            next[b.block_id] = true;
          }
        }
      }
    }
    setOverflowBlocks((prev) => {
      const prevKeys = Object.keys(prev);
      const nextKeys = Object.keys(next);
      if (
        prevKeys.length === nextKeys.length &&
        nextKeys.every((k) => prev[k] === next[k])
      ) {
        return prev;
      }
      return next;
    });
  }, [layout, isDirty, liveDraftIdSet]);

  const primarySelectedBlock =
    activeIds.length === 1
      ? layout.pages.flatMap((p) => p.blocks).find((b) => b.block_id === activeIds[0])
      : undefined;

  const revQuery = assetRevision > 0 ? `?r=${assetRevision}` : "";

  return (
    <div ref={outerRef} className="flex w-full flex-col items-center gap-3">
      {/* 顶部上下文工具条：多块框选提示，或单块字号微调/单段还原原文 */}
      {activeIds.length > 1 ? (
        <div className="flex w-full max-w-[794px] items-center justify-between rounded-lg border border-sky-200 bg-sky-50 px-3 py-2 text-xs text-sky-900">
          <span>
            已自由框选 {activeIds.length} 个区域块 · 可在右侧直接整段改写或交由 Agent 合并优化，系统将自动保持原文档字体与缩进
          </span>
        </div>
      ) : primarySelectedBlock ? (
        <div className="flex w-full max-w-[794px] items-center justify-between rounded-lg border border-amber-200 bg-amber-50 px-3 py-2 text-xs text-amber-900">
          <span>
            {overflowBlocks[primarySelectedBlock.block_id]
              ? "⚠ 当前编辑内容行数较多，可能与下方段落重叠（可适当精简或调小字号）"
              : `原样式保真编辑 · 当前字号 ${primarySelectedBlock.font_size}pt`}
          </span>
          <div className="flex flex-wrap gap-2">
            <button
              type="button"
              onClick={() =>
                onAdjustFontSize(
                  primarySelectedBlock.block_id,
                  Math.max(7.5, Number((primarySelectedBlock.font_size - 0.5).toFixed(1)))
                )
              }
              className="rounded border border-amber-300 bg-white px-2 py-1 font-semibold hover:bg-amber-100"
            >
              微调字号 -0.5pt
            </button>
            <button
              type="button"
              onClick={() =>
                onAdjustFontSize(
                  primarySelectedBlock.block_id,
                  Math.min(36, Number((primarySelectedBlock.font_size + 0.5).toFixed(1)))
                )
              }
              className="rounded border border-amber-300 bg-white px-2 py-1 font-semibold hover:bg-amber-100"
            >
              +0.5pt
            </button>
            {primarySelectedBlock.edited && onRevertBlock && (
              <button
                type="button"
                onClick={() => onRevertBlock(primarySelectedBlock.block_id)}
                className="rounded border border-rose-300 bg-white px-2 py-1 font-semibold text-rose-700 hover:bg-rose-50"
              >
                还原此段原文
              </button>
            )}
          </div>
        </div>
      ) : null}

      {/* 画布交互主区域：绑定 mousedown 以支持全局拖拽框选 */}
      <div
        ref={canvasAreaRef}
        data-testid="original-canvas-area"
        onMouseDown={handleMouseDown}
        className="relative flex flex-col items-center gap-4 select-none"
      >
        {layout.source_type === "pdf" ? (
          layout.pages.map((page) => {
            const pagePxW = page.width * PT_TO_PX;
            const pagePxH = page.height * PT_TO_PX;
            // 容器窄于页面实际宽度时按比例缩放，最低保留 0.4 倍保证可读性
            const scale =
              containerWidth > 0 && containerWidth < pagePxW
                ? Math.max(0.4, containerWidth / pagePxW)
                : 1;
            const renderedPageUrl = `/api/resume/versions/${versionId}/rendered-page/${page.page_index}${revQuery}`;
            const cleanBgUrl = `/api/resume/versions/${versionId}/page-bg/${page.page_index}${revQuery}`;

            return (
              <div
                key={page.page_index}
                style={
                  scale < 1
                    ? {
                        width: `${Math.round(pagePxW * scale)}px`,
                        height: `${Math.round(pagePxH * scale)}px`,
                      }
                    : undefined
                }
                className="relative overflow-hidden rounded shadow-md"
              >
                {/* 内层按真实 pt 尺寸定位所有矢量块，再通过 transform scale 整体等比缩放 */}
                <div
                  data-testid={`pdf-page-${page.page_index}`}
                  className="relative overflow-hidden bg-white"
                  style={{
                    width: `${page.width}pt`,
                    height: `${page.height}pt`,
                    transform: scale < 1 ? `scale(${scale})` : undefined,
                    transformOrigin: "top left",
                    backgroundImage: `url(${renderedPageUrl})`,
                    backgroundSize: "100% 100%",
                  }}
                >
                  {page.blocks.map((b) => {
                    if (b.hidden) {
                      // 多块合并实时预览时，用干净底图遮罩被吸收的旧子块原文，避免透出重影
                      if (!isDirty || !liveDraftIdSet.has(b.block_id)) {
                        return null;
                      }
                      return (
                        <div
                          key={b.block_id}
                          aria-hidden="true"
                          style={{
                            position: "absolute",
                            zIndex: 1,
                            left: `${b.x}pt`,
                            top: `${b.y}pt`,
                            width: `${b.width}pt`,
                            height: `${b.height}pt`,
                            backgroundImage: `url(${cleanBgUrl})`,
                            backgroundPosition: `-${b.x}pt -${b.y}pt`,
                            backgroundSize: `${page.width}pt ${page.height}pt`,
                            backgroundRepeat: "no-repeat",
                          }}
                          className="pointer-events-none"
                        />
                      );
                    }

                    const isSelected = selectedIdSet.has(b.block_id);
                    const isActivelyTyping = liveDraftIdSet.has(b.block_id);

                    // 常规状态：叠加透明矢量交互块，视觉直接透出后端渲染的高保真页面底图
                    if (!isActivelyTyping) {
                      return (
                        <div
                          key={b.block_id}
                          {...blockInteraction(b.block_id, b.text)}
                          style={{
                            position: "absolute",
                            zIndex: isSelected ? 3 : 2,
                            left: `${b.x}pt`,
                            top: `${b.y}pt`,
                            width: `${b.width}pt`,
                            height: `${b.height}pt`,
                            fontSize: `${b.font_size}pt`,
                            color: "transparent",
                            lineHeight: 1.2,
                            overflow: "hidden",
                            userSelect: "none",
                          }}
                          className={`cursor-pointer rounded transition ${
                            isSelected
                              ? "bg-rose-500/10 ring-2 ring-rose-500"
                              : "hover:bg-rose-500/5 hover:ring-1 hover:ring-rose-400/70"
                          }`}
                        >
                          {b.text}
                        </div>
                      );
                    }

                    // 实时输入预览态：使用干净底图覆盖原文字并按原字体/行高即时渲染最新草稿
                    const isOverflow = Boolean(overflowBlocks[b.block_id]);
                    const renderWidth = computeEditedBlockWidth(page, b);
                    const resolvedLineHeight =
                      b.line_height && b.line_height > 0
                        ? b.line_height
                        : b.single_line
                          ? 1.05
                          : 1.2;
                    return (
                      <div
                        key={b.block_id}
                        ref={(el) => {
                          blockRefs.current[b.block_id] = el;
                        }}
                        {...blockInteraction(b.block_id, b.text)}
                        style={{
                          position: "absolute",
                          zIndex: 4,
                          left: `${b.x}pt`,
                          top: `${b.y}pt`,
                          width: `${renderWidth}pt`,
                          minHeight: `${b.height}pt`,
                          fontFamily: b.font_family || undefined,
                          fontStyle: b.italic ? "italic" : "normal",
                          fontSize: `${b.font_size}pt`,
                          color: b.color,
                          fontWeight: b.bold ? 700 : 400,
                          textIndent:
                            b.text_indent && b.text_indent > 0
                              ? `${b.text_indent}pt`
                              : undefined,
                          lineHeight: resolvedLineHeight,
                          whiteSpace: "pre-wrap",
                          backgroundImage: `url(${cleanBgUrl})`,
                          backgroundPosition: `-${b.x}pt -${b.y}pt`,
                          backgroundSize: `${page.width}pt ${page.height}pt`,
                          backgroundRepeat: "no-repeat",
                        }}
                        className={`cursor-pointer rounded transition ${
                          isOverflow
                            ? "ring-2 ring-amber-500"
                            : "ring-2 ring-rose-500"
                        }`}
                      >
                        {b.text}
                      </div>
                    );
                  })}
                </div>
              </div>
            );
          })
        ) : (
          /* DOCX 源文档降级渲染模式：按块顺序垂直流式排列并保留基础字号与粗斜体样式 */
          <div className="w-[794px] max-w-full space-y-2 rounded bg-white p-8 shadow-md">
            {layout.pages
              .flatMap((p) => p.blocks)
              .filter((b) => !b.hidden)
              .map((b) => (
                <div
                  key={b.block_id}
                  {...blockInteraction(b.block_id, b.text)}
                  style={{
                    fontFamily: b.font_family || undefined,
                    fontStyle: b.italic ? "italic" : "normal",
                    fontSize: `${b.font_size}pt`,
                    color: b.color,
                    fontWeight: b.bold ? 700 : 400,
                  }}
                  className={`cursor-pointer rounded px-2 py-1 ${
                    selectedIdSet.has(b.block_id)
                      ? "bg-amber-50 ring-2 ring-rose-400"
                      : "hover:bg-slate-50"
                  }`}
                >
                  {b.text}
                </div>
              ))}
          </div>
        )}

        {/* 自由拖拽框选时显示的蓝色虚线选框 */}
        {marqueeRect && (
          <div
            data-testid="marquee-box"
            style={{
              position: "absolute",
              left: `${marqueeRect.left}px`,
              top: `${marqueeRect.top}px`,
              width: `${marqueeRect.width}px`,
              height: `${marqueeRect.height}px`,
              zIndex: 50,
            }}
            className="pointer-events-none rounded border-2 border-dashed border-sky-500 bg-sky-400/15"
          />
        )}
      </div>
    </div>
  );
}
