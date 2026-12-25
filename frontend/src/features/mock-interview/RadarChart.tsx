/**
 * 五维面试能力雷达图组件（纯 SVG 实现，无第三方图表库依赖）。
 * 展示项目深度、八股基础、高并发设计、AI / RAG 与表达条理五个维度的实时得分。
 */
import type { InterviewScores } from "./types";

interface RadarChartProps {
  /** 五维评分对象（各项取值 0-100） */
  scores: InterviewScores;
}

/** 雷达图五个坐标轴定义（按顺时针方向分布） */
const AXES: Array<{ key: keyof InterviewScores; label: string }> = [
  { key: "project_depth", label: "项目深度" },
  { key: "fundamentals", label: "八股基础" },
  { key: "system_design", label: "高并发设计" },
  { key: "ai_engineering", label: "AI / RAG" },
  { key: "communication", label: "表达条理" },
];

/** 绘制五维能力 SVG 雷达图：包含 4 层同心五边形网格、径向轴线、能力覆盖多边形及顶点标签 */
export function RadarChart({ scores }: RadarChartProps) {
  // SVG 画布中心点坐标、最大半径与同心网格刻度比例
  const cx = 120;
  const cy = 110;
  const maxR = 72;
  const levels = [0.25, 0.5, 0.75, 1.0];

  /** 根据轴索引与归一化比例计算 SVG 坐标，起始角 -90° 使首轴垂直朝上 */
  const pointAt = (idx: number, ratio: number) => {
    const angle = (-Math.PI / 2) + (idx * 2 * Math.PI) / AXES.length;
    return [cx + maxR * ratio * Math.cos(angle), cy + maxR * ratio * Math.sin(angle)] as const;
  };

  // 将得分钳制在 [0, 100]，并保留 0.08 的最小视觉半径，避免全 0 分时多边形完全塌缩成点
  const dataPoints = AXES.map((axis, i) => {
    const val = Math.max(0, Math.min(100, Number(scores[axis.key] || 0)));
    const ratio = Math.max(0.08, val / 100);
    return pointAt(i, ratio);
  });

  const polygonStr = dataPoints.map(([x, y]) => `${x.toFixed(1)},${y.toFixed(1)}`).join(" ");

  return (
    <div className="flex flex-col items-center">
      <svg viewBox="0 0 240 225" className="w-full max-w-[240px]" role="img" aria-label="五维面试能力雷达图">
        {/* 同心参考网格五边形（25% / 50% / 75% / 100%） */}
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
        {/* 从圆心发出的五条维度轴线 */}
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
        {/* 候选人当前能力覆盖区域 */}
        <polygon
          points={polygonStr}
          fill="rgba(79, 70, 229, 0.18)"
          stroke="#4f46e5"
          strokeWidth="2"
        />
        {/* 五个维度的数据顶点圆点 */}
        {dataPoints.map(([x, y], i) => (
          <circle key={i} cx={x} cy={y} r="3.5" fill="#4f46e5" />
        ))}
        {/* 外圈 1.24 倍半径处的维度名称与分值标签 */}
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
