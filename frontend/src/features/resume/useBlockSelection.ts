/**
 * 简历画布交互选择 Hooks：
 * 1. `useBlockSelection`：处理单块点击与文本划选，保证每个交互周期仅触发一次选中回调，并在框选刚结束时自动让位。
 * 2. `useMarqueeSelection`：实现画布级自由拖拽框选，通过矩形相交检测命中多个文本块并按阅读顺序（从上到下、从左到右）排序输出。
 */
import { useEffect, useRef, useState } from "react";
import type { MouseEvent as ReactMouseEvent, RefObject } from "react";

/** 框选虚线矩形的容器内相对坐标（单位：px） */
export interface MarqueeBoxRect {
  left: number;
  top: number;
  width: number;
  height: number;
}

/**
 * 为可点击文本块生成 `onClick` 与 `onMouseUp` 交互属性。
 * 既支持普通单击，也支持用户在块内划选文字；同时配合 `shouldSuppressClick` 避免框选松手触发误点击。
 */
export function useBlockSelection(
  onSelectBlock: (blockId: string, text: string) => void,
  shouldSuppressClick?: () => boolean
) {
  // 记录刚刚在 mouseUp 中已经处理过划选的 blockId，防止紧随其后的 click 事件重复触发
  const handledSelectionBlockRef = useRef<string | null>(null);

  return function getBlockInteractionProps(blockId: string, fullText: string) {
    return {
      "data-block-id": blockId,
      "data-block-text": fullText,
      onClick: () => {
        // 若画布刚完成一次框选拖拽，则抑制此次 click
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
          // 在当前事件循环结束后复位标志，避免影响下一次独立点击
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

/** 框选命中检测的单个候选文本块几何信息 */
interface HitItem {
  id: string;
  text: string;
  top: number;
  left: number;
  height: number;
  midY: number;
}

/**
 * 将框选命中的多个文本块按“阅读顺序”（先按行分组、同行内再从左到右）排序。
 * 由于同一行内不同字号或上标的文本块 `top` 可能有轻微偏差，这里通过垂直中心 `midY` 聚类判定是否属于同一行。
 */
function sortHitsInReadingOrder(hits: HitItem[]): HitItem[] {
  if (hits.length <= 1) return hits;
  const sorted = [...hits].sort((a, b) => a.top - b.top || a.left - b.left);
  const rows: HitItem[][] = [];
  const rowMeta: Array<{ avgMidY: number; minH: number }> = [];

  for (const item of sorted) {
    if (rows.length > 0) {
      const prev = rowMeta[rowMeta.length - 1];
      // 垂直中心差值在半行高（至少 6px）以内视为同一行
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
 * 画布级自由拖拽框选 Hook：监听容器 `mousedown` 并绑定全局 `mousemove`/`mouseup`。
 * 拖拽位移 >= 6px 时激活虚线框选矩形；松手后用轴对齐包围盒（AABB）相交算法筛选容器内所有 `[data-block-id]` 元素，
 * 按阅读顺序去重并合并文本后回调 `onSelectBlocks`。
 */
export function useMarqueeSelection(
  containerRef: RefObject<HTMLDivElement | null>,
  onSelectBlocks: (blockIds: string[], mergedText: string) => void
) {
  const [marqueeRect, setMarqueeRect] = useState<MarqueeBoxRect | null>(null);
  const onSelectBlocksRef = useRef(onSelectBlocks);
  onSelectBlocksRef.current = onSelectBlocks;

  // 框选刚松手时短暂置 true，防止松手瞬间触发底部文本块的 click 事件覆盖多选结果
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
    // 仅响应鼠标左键，且忽略按钮、输入框等表单控件上的点击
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
      // 移动超过 6px 才正式激活框选，避免普通点击误显示选框
      if (!active && dist >= 6) {
        active = true;
      }
      if (!active) return;

      // 框选过程中清除浏览器原生文本高亮，保持视觉干净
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

      // 兼容部分测试环境 mouseup 未携带坐标时回退到最后一次 mousemove 坐标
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
        // AABB 矩形相交判定：任意部分落入框选矩形内即视为命中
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
