import { useEffect, useRef, useState } from "react";
import type { MouseEvent as ReactMouseEvent, RefObject } from "react";

export interface MarqueeBoxRect {
  left: number;
  top: number;
  width: number;
  height: number;
}

/**
 * Returns click and mouse-up handlers for a selectable resume block so both
 * single clicks and drag text selections trigger onSelectBlock exactly once,
 * while yielding cleanly when a canvas-level marquee box drag just finished.
 */
export function useBlockSelection(
  onSelectBlock: (blockId: string, text: string) => void,
  shouldSuppressClick?: () => boolean
) {
  const handledSelectionBlockRef = useRef<string | null>(null);

  return function getBlockInteractionProps(blockId: string, fullText: string) {
    return {
      "data-block-id": blockId,
      "data-block-text": fullText,
      onClick: () => {
        if (shouldSuppressClick?.()) {
          handledSelectionBlockRef.current = null;
          return;
        }
        if (handledSelectionBlockRef.current === blockId) {
          handledSelectionBlockRef.current = null;
          return;
        }
        handledSelectionBlockRef.current = null;
        onSelectBlock(blockId, fullText);
      },
      onMouseUp: () => {
        if (shouldSuppressClick?.()) {
          handledSelectionBlockRef.current = null;
          return;
        }
        const selected = window.getSelection()?.toString().trim();
        if (selected) {
          handledSelectionBlockRef.current = blockId;
          setTimeout(() => {
            if (handledSelectionBlockRef.current === blockId) {
              handledSelectionBlockRef.current = null;
            }
          }, 0);
          onSelectBlock(blockId, fullText);
        } else {
          handledSelectionBlockRef.current = null;
        }
      },
    };
  };
}

interface HitItem {
  id: string;
  text: string;
  top: number;
  left: number;
  height: number;
  midY: number;
}

function sortHitsInReadingOrder(hits: HitItem[]): HitItem[] {
  if (hits.length <= 1) return hits;
  const sorted = [...hits].sort((a, b) => a.top - b.top || a.left - b.left);
  const rows: HitItem[][] = [];
  const rowMeta: Array<{ avgMidY: number; minH: number }> = [];

  for (const item of sorted) {
    if (rows.length > 0) {
      const prev = rowMeta[rowMeta.length - 1];
      const tol = Math.max(Math.min(item.height, prev.minH) * 0.5, 6);
      if (Math.abs(item.midY - prev.avgMidY) <= tol) {
        const row = rows[rows.length - 1];
        row.push(item);
        const n = row.length;
        prev.avgMidY = (prev.avgMidY * (n - 1) + item.midY) / n;
        prev.minH = Math.min(prev.minH, item.height);
        continue;
      }
    }
    rows.push([item]);
    rowMeta.push({ avgMidY: item.midY, minH: item.height });
  }

  const ordered: HitItem[] = [];
  for (const row of rows) {
    row.sort((a, b) => a.left - b.left);
    ordered.push(...row);
  }
  return ordered;
}

/**
 * Enables free-drag marquee box selection across any `[data-block-id]` blocks inside a canvas.
 * Drag distance >= 6px activates a visible selection box and emits all intersecting block IDs
 * sorted top-to-bottom, left-to-right on mouseup.
 */
export function useMarqueeSelection(
  containerRef: RefObject<HTMLDivElement | null>,
  onSelectBlocks: (blockIds: string[], mergedText: string) => void
) {
  const [marqueeRect, setMarqueeRect] = useState<MarqueeBoxRect | null>(null);
  const onSelectBlocksRef = useRef(onSelectBlocks);
  onSelectBlocksRef.current = onSelectBlocks;

  const suppressClickRef = useRef(false);
  const cleanupListenersRef = useRef<(() => void) | null>(null);

  useEffect(() => {
    return () => {
      cleanupListenersRef.current?.();
      cleanupListenersRef.current = null;
    };
  }, []);

  function shouldSuppressClick(): boolean {
    return suppressClickRef.current;
  }

  function handleMouseDown(e: ReactMouseEvent<HTMLDivElement>) {
    if (e.button !== 0) return;
    const target = e.target as HTMLElement | null;
    if (target?.closest("button, input, textarea, select, a")) return;

    cleanupListenersRef.current?.();
    const startX = e.clientX;
    const startY = e.clientY;
    let lastX = startX;
    let lastY = startY;
    let active = false;

    const handleMouseMove = (ev: MouseEvent) => {
      lastX = ev.clientX;
      lastY = ev.clientY;
      const dist = Math.hypot(lastX - startX, lastY - startY);
      if (!active && dist >= 6) {
        active = true;
      }
      if (!active) return;

      window.getSelection()?.removeAllRanges();
      const container = containerRef.current;
      if (!container) return;
      const cRect = container.getBoundingClientRect();
      const left = Math.min(startX, lastX);
      const top = Math.min(startY, lastY);
      const right = Math.max(startX, lastX);
      const bottom = Math.max(startY, lastY);
      setMarqueeRect({
        left: left - cRect.left,
        top: top - cRect.top,
        width: right - left,
        height: bottom - top,
      });
    };

    const handleMouseUp = (ev: MouseEvent) => {
      cleanup();
      if (!active) return;

      suppressClickRef.current = true;
      setTimeout(() => {
        suppressClickRef.current = false;
      }, 0);

      const endX = ev.clientX !== 0 || ev.clientY !== 0 ? ev.clientX : lastX;
      const endY = ev.clientX !== 0 || ev.clientY !== 0 ? ev.clientY : lastY;
      const boxLeft = Math.min(startX, endX);
      const boxTop = Math.min(startY, endY);
      const boxRight = Math.max(startX, endX);
      const boxBottom = Math.max(startY, endY);

      setMarqueeRect(null);

      const container = containerRef.current;
      if (!container) return;
      const nodes = container.querySelectorAll<HTMLElement>("[data-block-id]");
      const hits: HitItem[] = [];
      for (const el of nodes) {
        const bid = el.getAttribute("data-block-id");
        if (!bid) continue;
        const r = el.getBoundingClientRect();
        if (r.width <= 0 && r.height <= 0) continue;
        const intersects =
          r.right >= boxLeft && r.left <= boxRight && r.bottom >= boxTop && r.top <= boxBottom;
        if (intersects) {
          hits.push({
            id: bid,
            text: el.getAttribute("data-block-text") ?? el.textContent ?? "",
            top: r.top,
            left: r.left,
            height: Math.max(r.height, 1),
            midY: r.top + r.height / 2,
          });
        }
      }

      const ordered = sortHitsInReadingOrder(hits);
      const seen = new Set<string>();
      const ids: string[] = [];
      const texts: string[] = [];
      for (const item of ordered) {
        if (seen.has(item.id)) continue;
        seen.add(item.id);
        ids.push(item.id);
        texts.push(item.text);
      }
      if (ids.length > 0) {
        onSelectBlocksRef.current(ids, texts.join("\n"));
      }
    };

    const cleanup = () => {
      window.removeEventListener("mousemove", handleMouseMove);
      window.removeEventListener("mouseup", handleMouseUp);
      cleanupListenersRef.current = null;
    };

    cleanupListenersRef.current = cleanup;
    window.addEventListener("mousemove", handleMouseMove);
    window.addEventListener("mouseup", handleMouseUp);
  }

  return {
    marqueeRect,
    handleMouseDown,
    shouldSuppressClick,
  };
}
