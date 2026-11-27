import type { InterviewScores } from "./types";

interface RadarChartProps {
  scores: InterviewScores;
}

const AXES: Array<{ key: keyof InterviewScores; label: string }> = [
  { key: "project_depth", label: "项目深度" },
  { key: "fundamentals", label: "八股基础" },
  { key: "system_design", label: "高并发设计" },
  { key: "ai_engineering", label: "AI / RAG" },
  { key: "communication", label: "表达条理" },
];

export function RadarChart({ scores }: RadarChartProps) {
  const cx = 120;
  const cy = 110;
  const maxR = 72;
  const levels = [0.25, 0.5, 0.75, 1.0];

  const pointAt = (idx: number, ratio: number) => {
    const angle = (-Math.PI / 2) + (idx * 2 * Math.PI) / AXES.length;
    return [cx + maxR * ratio * Math.cos(angle), cy + maxR * ratio * Math.sin(angle)] as const;
  };

  const dataPoints = AXES.map((axis, i) => {
    const val = Math.max(0, Math.min(100, Number(scores[axis.key] || 0)));
    const ratio = Math.max(0.08, val / 100);
    return pointAt(i, ratio);
  });

  const polygonStr = dataPoints.map(([x, y]) => `${x.toFixed(1)},${y.toFixed(1)}`).join(" ");

  return (
    <div className="flex flex-col items-center">
      <svg viewBox="0 0 240 225" className="w-full max-w-[240px]" role="img" aria-label="五维面试能力雷达图">
        {levels.map((lvl) => {
          const pts = AXES.map((_, i) => pointAt(i, lvl))
            .map(([x, y]) => `${x.toFixed(1)},${y.toFixed(1)}`)
            .join(" ");
          return (
            <polygon
              key={lvl}
              points={pts}
              fill="none"
              stroke="#e2e8f0"
              strokeWidth="1"
            />
          );
        })}
        {AXES.map((_, i) => {
          const [x, y] = pointAt(i, 1);
          return (
            <line
              key={i}
              x1={cx}
              y1={cy}
              x2={x}
              y2={y}
              stroke="#e2e8f0"
              strokeWidth="1"
            />
          );
        })}
        <polygon
          points={polygonStr}
          fill="rgba(79, 70, 229, 0.18)"
          stroke="#4f46e5"
          strokeWidth="2"
        />
        {dataPoints.map(([x, y], i) => (
          <circle key={i} cx={x} cy={y} r="3.5" fill="#4f46e5" />
        ))}
        {AXES.map((axis, i) => {
          const [lx, ly] = pointAt(i, 1.24);
          const val = Math.round(Number(scores[axis.key] || 0));
          return (
            <text
              key={axis.key}
              x={lx}
              y={ly}
              textAnchor="middle"
              dominantBaseline="middle"
              className="fill-slate-600 text-[10px] font-medium"
            >
              {axis.label} {val > 0 ? val : "--"}
            </text>
          );
        })}
      </svg>
    </div>
  );
}
