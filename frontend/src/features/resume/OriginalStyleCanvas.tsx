import { useEffect, useRef, useState } from "react";
import type { OriginalLayoutDocument } from "./types";
import { useBlockSelection } from "./useBlockSelection";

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
  const blockInteraction = useBlockSelection(onSelectBlock);

  useEffect(() => {
    const next: Record<string, boolean> = {};
    for (const page of layout.pages) {
      for (const b of page.blocks) {
        const el = blockRefs.current[b.block_id];
        if (el && el.scrollHeight > el.clientHeight + 2) {
          next[b.block_id] = true;
        }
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
                onAdjustFontSize(
                  selectedBlock.block_id,
                  Math.max(7.5, Number((selectedBlock.font_size - 0.5).toFixed(1)))
                )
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
                  {...blockInteraction(b.block_id, b.text)}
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
        <div className="w-[794px] max-w-full space-y-2 rounded bg-white p-8 shadow-md">
          {layout.pages
            .flatMap((p) => p.blocks)
            .map((b) => (
              <div
                key={b.block_id}
                {...blockInteraction(b.block_id, b.text)}
                style={{ fontSize: `${b.font_size}pt`, color: b.color, fontWeight: b.bold ? 700 : 400 }}
                className={`cursor-pointer rounded px-2 py-1 ${
                  selectedBlockId === b.block_id
                    ? "bg-amber-50 ring-2 ring-rose-400"
                    : "hover:bg-slate-50"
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
