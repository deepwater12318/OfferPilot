import { useEffect, useMemo, useRef, useState } from "react";
import type { OriginalBlock, OriginalLayoutDocument, OriginalPage } from "./types";
import { useBlockSelection, useMarqueeSelection } from "./useBlockSelection";

const PT_TO_PX = 96 / 72;

interface Props {
  versionId: number;
  layout: OriginalLayoutDocument;
  selectedBlockId: string | null;
  selectedBlockIds?: string[];
  assetRevision?: number;
  onSelectBlock: (blockId: string, text: string) => void;
  onSelectBlocks?: (blockIds: string[], mergedText: string) => void;
  onAdjustFontSize: (blockId: string, nextSize: number) => void;
  onRevertBlock?: (blockId: string) => void;
  onSwitchToTemplate: () => void;
}

function computeEditedBlockWidth(page: OriginalPage, block: OriginalBlock): number {
  if (!block.single_line || block.text.includes("\n")) {
    return block.width;
  }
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
    nearestRightX !== null ? nearestRightX - block.x - 4 : page.width - block.x - 8
  );
  const desired = block.width + Math.max(block.font_size * 1.5, 16);
  return Number(Math.min(maxAllowed, desired).toFixed(2));
}

export function OriginalStyleCanvas({
  versionId,
  layout,
  selectedBlockId,
  selectedBlockIds,
  assetRevision = 0,
  onSelectBlock,
  onSelectBlocks,
  onAdjustFontSize,
  onRevertBlock,
  onSwitchToTemplate,
}: Props) {
  const [overflowBlocks, setOverflowBlocks] = useState<Record<string, boolean>>({});
  const [containerWidth, setContainerWidth] = useState<number>(0);
  const outerRef = useRef<HTMLDivElement | null>(null);
  const canvasAreaRef = useRef<HTMLDivElement | null>(null);
  const blockRefs = useRef<Record<string, HTMLDivElement | null>>({});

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

  useEffect(() => {
    const next: Record<string, boolean> = {};
    for (const page of layout.pages) {
      for (const b of page.blocks) {
        // Only detect overflow for genuinely edited visible blocks; untouched PDF pixels never warn.
        if (!b.edited || b.hidden) continue;
        const el = blockRefs.current[b.block_id];
        if (
          el &&
          ((el.clientHeight > 0 && el.scrollHeight > el.clientHeight + 2) ||
            el.scrollHeight > b.height * PT_TO_PX + 6)
        ) {
          next[b.block_id] = true;
        }
      }
    }
    setOverflowBlocks(next);
  }, [layout]);

  const primarySelectedBlock =
    activeIds.length === 1
      ? layout.pages.flatMap((p) => p.blocks).find((b) => b.block_id === activeIds[0])
      : undefined;

  const revQuery = assetRevision > 0 ? `?r=${assetRevision}` : "";

  return (
    <div ref={outerRef} className="flex w-full flex-col items-center gap-3">
      {activeIds.length > 1 ? (
        <div className="flex w-full max-w-[794px] items-center justify-between rounded-lg border border-sky-200 bg-sky-50 px-3 py-2 text-xs text-sky-900">
          <span>
            已自由框选 {activeIds.length} 个区域块 · 可在右侧直接整段改写或交由 Agent 合并优化
          </span>
          <button
            type="button"
            onClick={onSwitchToTemplate}
            className="rounded bg-indigo-600 px-2.5 py-1 font-semibold text-white hover:bg-indigo-700"
          >
            一键切预设模板重排
          </button>
        </div>
      ) : primarySelectedBlock ? (
        <div className="flex w-full max-w-[794px] items-center justify-between rounded-lg border border-amber-200 bg-amber-50 px-3 py-2 text-xs text-amber-900">
          <span>
            {overflowBlocks[primarySelectedBlock.block_id]
              ? "⚠ 当前原样式文本框内容已溢出边界"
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
            <button
              type="button"
              onClick={onSwitchToTemplate}
              className="rounded bg-indigo-600 px-2.5 py-1 font-semibold text-white hover:bg-indigo-700"
            >
              一键切预设模板重排
            </button>
          </div>
        </div>
      ) : null}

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
            const scale =
              containerWidth > 0 && containerWidth < pagePxW
                ? Math.max(0.4, containerWidth / pagePxW)
                : 1;
            const origPageUrl = `/api/resume/versions/${versionId}/orig-page/${page.page_index}${revQuery}`;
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
                <div
                  data-testid={`pdf-page-${page.page_index}`}
                  className="relative overflow-hidden bg-white"
                  style={{
                    width: `${page.width}pt`,
                    height: `${page.height}pt`,
                    transform: scale < 1 ? `scale(${scale})` : undefined,
                    transformOrigin: "top left",
                    backgroundImage: `url(${origPageUrl})`,
                    backgroundSize: "100% 100%",
                  }}
                >
                  {page.blocks.map((b) => {
                    if (b.hidden) {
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
                    if (!b.edited) {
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
                              ? "bg-rose-500/15 ring-2 ring-rose-500"
                              : "hover:bg-rose-500/10 hover:ring-1 hover:ring-rose-400/70"
                          }`}
                        >
                          {b.text}
                        </div>
                      );
                    }

                    const isOverflow = Boolean(overflowBlocks[b.block_id]);
                    const renderWidth = computeEditedBlockWidth(page, b);
                    const resolvedLineHeight =
                      b.line_height && b.line_height > 0
                        ? b.line_height
                        : b.single_line
                          ? 1.05
                          : 1.4;
                    return (
                      <div
                        key={b.block_id}
                        ref={(el) => {
                          blockRefs.current[b.block_id] = el;
                        }}
                        {...blockInteraction(b.block_id, b.text)}
                        style={{
                          position: "absolute",
                          zIndex: isSelected ? 4 : 3,
                          left: `${b.x}pt`,
                          top: `${b.y}pt`,
                          width: `${renderWidth}pt`,
                          minHeight: `${b.height}pt`,
                          fontFamily: b.font_family || undefined,
                          fontStyle: b.italic ? "italic" : "normal",
                          fontSize: `${b.font_size}pt`,
                          color: b.color,
                          fontWeight: b.bold ? 700 : 400,
                          lineHeight: resolvedLineHeight,
                          whiteSpace: "pre-wrap",
                          backgroundImage: `url(${cleanBgUrl})`,
                          backgroundPosition: `-${b.x}pt -${b.y}pt`,
                          backgroundSize: `${page.width}pt ${page.height}pt`,
                          backgroundRepeat: "no-repeat",
                          boxShadow: isOverflow
                            ? "inset 0 0 0 9999px rgba(254, 243, 199, 0.55)"
                            : undefined,
                        }}
                        className={`cursor-pointer rounded transition ${
                          isOverflow
                            ? "bg-amber-100/90 ring-2 ring-amber-500"
                            : isSelected
                              ? "ring-2 ring-rose-500"
                              : "hover:ring-1 hover:ring-rose-400"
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
