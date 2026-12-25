/**
 * @file KanbanPage.tsx
 * @description 求职投递进度五维看板页面，支持转化漏斗统计、渠道/关键词筛选、卡片拖拽流转与弹窗编辑。
 */
import { useCallback, useEffect, useRef, useState } from "react";
import { Link } from "react-router-dom";
import { formatErrorMessage } from "../../shared/api";
import { listResumeVersions } from "../resume/api";
import {
  createKanbanApplication,
  deleteKanbanApplication,
  getKanbanBoard,
  updateKanbanApplication,
} from "../boss/api";
import type { ApplicationCard, ApplicationStage, KanbanBoard } from "../boss/types";
import { KanbanCardModal } from "./KanbanCardModal";

/** 五维投递阶段列定义（顺序即看板列从左到右的流转顺序） */
const STAGES: Array<{ key: ApplicationStage; label: string }> = [
  { key: "to_filter", label: "待筛选" },
  { key: "greeted", label: "已打招呼" },
  { key: "chatting", label: "沟通中" },
  { key: "interviewing", label: "已约面试" },
  { key: "offer", label: "Offer" },
];

/** 投递渠道标识到中文徽章文案的映射 */
const SOURCE_BADGE: Record<string, string> = {
  boss: "Boss直聘",
  official: "官网",
  referral: "内推",
  manual: "手动",
};

/** 简历长图发送状态的徽章文案与样式映射 */
const IMAGE_BADGE: Record<string, { text: string; cls: string }> = {
  sent: { text: "长图已发", cls: "bg-emerald-50 text-emerald-700" },
  pending_hr_reply: { text: "待HR回复补发", cls: "bg-amber-50 text-amber-700" },
  not_sent: { text: "未发长图", cls: "bg-slate-100 text-slate-600" },
};

/**
 * 投递进度看板页面组件
 * 聚合 Boss 直聘、官网直投、内推与手动录入记录，提供拖拽换列、下拉改状态与一键跳转到改简历/模拟面试。
 */
export function KanbanPage() {
  const [board, setBoard] = useState<KanbanBoard | null>(null);
  const [versions, setVersions] = useState<Array<{ id: number; version_name: string }>>([]);
  const [sourceFilter, setSourceFilter] = useState("all");
  const [query, setQuery] = useState("");
  // 当前正在拖拽的卡片 ID 及正在请求后端更新的卡片 ID（用于禁用并发操作）
  const [draggingId, setDraggingId] = useState<number | null>(null);
  const [busyCardId, setBusyCardId] = useState<number | null>(null);
  const [modalOpen, setModalOpen] = useState(false);
  const [editingCard, setEditingCard] = useState<ApplicationCard | null>(null);
  const [errorMsg, setErrorMsg] = useState("");
  // 请求递增序号，防止筛选条件快速变化时旧响应覆盖新结果
  const loadSeqRef = useRef(0);

  /** 并行加载看板数据（含漏斗统计与卡片列表）及简历版本列表 */
  const reload = useCallback(async () => {
    const seq = ++loadSeqRef.current;
    setErrorMsg("");
    try {
      const [b, v] = await Promise.all([
        getKanbanBoard({ source: sourceFilter, q: query }),
        listResumeVersions(),
      ]);
      if (seq !== loadSeqRef.current) return;
      setBoard(b);
      setVersions(v.map((item) => ({ id: item.id, version_name: item.version_name })));
    } catch (err) {
      if (seq !== loadSeqRef.current) return;
      setErrorMsg(`加载投递进度看板失败：${formatErrorMessage(err)}`);
    }
  }, [sourceFilter, query]);

  useEffect(() => {
    void reload();
  }, [reload]);

  /** 更新单张投递卡片所处的看板阶段（拖拽落列或下拉框切换触发） */
  async function handleMoveStage(cardId: number, stage: ApplicationStage) {
    setErrorMsg("");
    setBusyCardId(cardId);
    try {
      await updateKanbanApplication(cardId, { stage });
      await reload();
    } catch (err) {
      setErrorMsg(`移动阶段失败：${formatErrorMessage(err)}`);
    } finally {
      setBusyCardId(null);
    }
  }

  /** 将「待HR回复补发」状态的卡片标记为长图已发送 */
  async function handleMarkImageSent(cardId: number) {
    setErrorMsg("");
    setBusyCardId(cardId);
    try {
      await updateKanbanApplication(cardId, { image_status: "sent" });
      await reload();
    } catch (err) {
      setErrorMsg(`更新长图状态失败：${formatErrorMessage(err)}`);
    } finally {
      setBusyCardId(null);
    }
  }

  const funnel = board?.funnel;

  return (
    <div className="p-6 space-y-5">
      {/* 顶部标题栏与手动录入入口 */}
      <div className="flex flex-wrap items-center justify-between gap-3">
        <div>
          <h1 className="text-xl font-bold">求职投递进度看板 & 转化漏斗</h1>
          <p className="mt-1 text-xs text-slate-500">
            统一汇聚 Boss 直聘、公司官网与内推全渠道记录，一键直达改简历与模拟面试闭环。
          </p>
        </div>
        <button
          type="button"
          onClick={() => {
            setEditingCard(null);
            setModalOpen(true);
          }}
          className="rounded-lg bg-indigo-600 px-4 py-2 text-xs font-semibold text-white hover:bg-indigo-700"
        >
          + 手动录入官网/内推
        </button>
      </div>

      {errorMsg && (
        <div className="rounded-lg border border-red-200 bg-red-50 px-4 py-2.5 text-xs font-semibold text-red-700">
          {errorMsg}
        </div>
      )}

      {/* 五阶段转化漏斗概览卡片（含回复率、邀面率与 Offer 率） */}
      <section className="grid grid-cols-2 gap-3 lg:grid-cols-5">
        <div className="rounded-xl border border-slate-200 bg-white p-3.5">
          <div className="text-[11px] font-semibold text-slate-500">待筛选</div>
          <div className="mt-1 text-xl font-extrabold">{funnel?.to_filter ?? 0}</div>
        </div>
        <div className="rounded-xl border border-slate-200 bg-white p-3.5">
          <div className="text-[11px] font-semibold text-slate-500">已打招呼 / 已投递</div>
          <div className="mt-1 text-xl font-extrabold">{funnel?.greeted ?? 0}</div>
        </div>
        <div className="rounded-xl border border-slate-200 bg-white p-3.5">
          <div className="text-[11px] font-semibold text-slate-500">沟通中</div>
          <div className="mt-1 flex items-baseline gap-2">
            <span className="text-xl font-extrabold">{funnel?.chatting ?? 0}</span>
            <span className="text-xs font-semibold text-indigo-600">
              回复率 {funnel?.reply_rate ?? 0}%
            </span>
          </div>
        </div>
        <div className="rounded-xl border border-slate-200 bg-white p-3.5">
          <div className="text-[11px] font-semibold text-slate-500">已约面试</div>
          <div className="mt-1 flex items-baseline gap-2">
            <span className="text-xl font-extrabold">{funnel?.interviewing ?? 0}</span>
            <span className="text-xs font-semibold text-emerald-600">
              邀面率 {funnel?.interview_rate ?? 0}%
            </span>
          </div>
        </div>
        <div className="rounded-xl border border-slate-200 bg-white p-3.5">
          <div className="text-[11px] font-semibold text-slate-500">Offer</div>
          <div className="mt-1 flex items-baseline gap-2">
            <span className="text-xl font-extrabold">{funnel?.offer ?? 0}</span>
            <span className="text-xs font-semibold text-amber-600">
              Offer率 {funnel?.offer_rate ?? 0}%
            </span>
          </div>
        </div>
      </section>

      {/* 关键词搜索与渠道筛选栏 */}
      <div className="flex flex-wrap items-center gap-3">
        <input
          placeholder="搜索公司、岗位、城市或复盘笔记..."
          className="w-64 rounded-lg border border-slate-300 bg-white px-3 py-1.5 text-xs"
          value={query}
          onChange={(e) => setQuery(e.target.value)}
        />
        <select
          aria-label="按投递渠道筛选"
          className="rounded-lg border border-slate-300 bg-white px-3 py-1.5 text-xs"
          value={sourceFilter}
          onChange={(e) => setSourceFilter(e.target.value)}
        >
          <option value="all">全部渠道</option>
          <option value="boss">Boss直聘</option>
          <option value="official">官网直投</option>
          <option value="referral">内推</option>
          <option value="manual">手动录入</option>
        </select>
      </div>

      {/* 五维可拖拽看板主区域 */}
      <div className="grid grid-cols-1 gap-4 xl:grid-cols-5">
        {STAGES.map((col) => {
          const cards = (board?.items ?? []).filter((item) => item.stage === col.key);
          return (
            <div
              key={col.key}
              onDragOver={(e) => e.preventDefault()}
              onDrop={() => {
                // 拖拽释放时仅当目标列与原阶段不同，才发起阶段流转更新
                if (draggingId !== null) {
                  const target = (board?.items ?? []).find((item) => item.id === draggingId);
                  setDraggingId(null);
                  if (target && target.stage !== col.key) {
                    void handleMoveStage(draggingId, col.key);
                  }
                }
              }}
              className="flex min-h-[380px] flex-col rounded-xl border border-slate-200 bg-slate-100/70 p-3 space-y-2.5"
            >
              {/* 列标题与卡片计数 */}
              <div className="flex items-center justify-between px-1">
                <span className="text-xs font-bold text-slate-700">{col.label}</span>
                <span className="rounded-full bg-white px-2 py-0.5 text-[11px] font-bold text-slate-600">
                  {cards.length}
                </span>
              </div>

              {cards.map((card) => {
                const imgMeta = IMAGE_BADGE[card.image_status] ?? IMAGE_BADGE.not_sent;
                const isBusy = busyCardId === card.id;
                return (
                  <article
                    key={card.id}
                    draggable
                    onDragStart={() => setDraggingId(card.id)}
                    onDragEnd={() => setDraggingId(null)}
                    className="rounded-lg border border-slate-200 bg-white p-3 shadow-sm space-y-2"
                  >
                    {/* 卡片头部：公司、岗位与来源渠道徽章 */}
                    <div className="flex items-start justify-between gap-2">
                      <div>
                        <div className="text-xs font-bold text-slate-900">{card.company}</div>
                        <div className="text-xs font-medium text-slate-700">{card.title}</div>
                      </div>
                      <span className="rounded bg-indigo-50 px-1.5 py-0.5 text-[10px] font-semibold text-indigo-700">
                        {SOURCE_BADGE[card.source] ?? card.source}
                      </span>
                    </div>

                    {/* 标签行：匹配度评分、长图发送状态、绑定简历版本 */}
                    <div className="flex flex-wrap gap-1.5 text-[10px]">
                      {card.match_score !== null && (
                        <span className="rounded bg-slate-100 px-1.5 py-0.5 font-semibold text-slate-700">
                          匹配 {card.match_score}分
                        </span>
                      )}
                      <span className={`rounded px-1.5 py-0.5 font-semibold ${imgMeta.cls}`}>
                        {imgMeta.text}
                      </span>
                      {card.resume_version_name && (
                        <span className="rounded bg-slate-100 px-1.5 py-0.5 text-slate-600">
                          {card.resume_version_name}
                        </span>
                      )}
                    </div>

                    {card.interview_time && (
                      <div className="text-[11px] font-semibold text-emerald-700">
                        面试：{card.interview_time}
                      </div>
                    )}
                    {card.review_notes && (
                      <div className="line-clamp-2 text-[11px] text-slate-500">{card.review_notes}</div>
                    )}

                    {/* 阶段下拉切换与详情编辑按钮 */}
                    <div className="flex items-center justify-between gap-1 pt-1 border-t border-slate-100">
                      <select
                        aria-label={`切换阶段 ${card.company}`}
                        disabled={isBusy}
                        className="rounded border border-slate-200 bg-slate-50 px-1.5 py-1 text-[11px] disabled:opacity-50"
                        value={card.stage}
                        onChange={(e) => void handleMoveStage(card.id, e.target.value as ApplicationStage)}
                      >
                        {STAGES.map((st) => (
                          <option key={st.key} value={st.key}>
                            {st.label}
                          </option>
                        ))}
                      </select>
                      <button
                        type="button"
                        onClick={() => {
                          setEditingCard(card);
                          setModalOpen(true);
                        }}
                        className="text-[11px] font-semibold text-slate-600 hover:text-indigo-600"
                      >
                        编辑笔记
                      </button>
                    </div>

                    {/* 跨模块直达操作：定向改简历、发起模拟面与补发长图确认 */}
                    <div className="flex flex-wrap gap-1.5">
                      <Link
                        to={`/resume?jobId=${card.job_posting_id}`}
                        className="rounded border border-indigo-200 bg-indigo-50 px-2 py-0.5 text-[10px] font-semibold text-indigo-700"
                      >
                        定向改简历
                      </Link>
                      <Link
                        to={`/interview?jobId=${card.job_posting_id}`}
                        className="rounded border border-slate-200 bg-slate-50 px-2 py-0.5 text-[10px] font-semibold text-slate-700"
                      >
                        发起模拟面
                      </Link>
                      {card.image_status === "pending_hr_reply" && (
                        <button
                          type="button"
                          disabled={isBusy}
                          onClick={() => void handleMarkImageSent(card.id)}
                          className="rounded border border-amber-200 bg-amber-50 px-2 py-0.5 text-[10px] font-semibold text-amber-800 disabled:opacity-50"
                        >
                          标为已补发长图
                        </button>
                      )}
                    </div>
                  </article>
                );
              })}
            </div>
          );
        })}
      </div>

      {/* 新增或编辑投递档案弹窗，通过 key 切换确保不同卡片状态完全重置 */}
      {modalOpen && (
        <KanbanCardModal
          key={editingCard ? editingCard.id : "create"}
          editingCard={editingCard}
          resumeVersions={versions}
          onClose={() => {
            setModalOpen(false);
            setEditingCard(null);
          }}
          onSaveCreate={async (payload) => {
            await createKanbanApplication(payload);
            await reload();
          }}
          onSaveEdit={async (cardId, payload) => {
            await updateKanbanApplication(cardId, payload);
            await reload();
          }}
          onDelete={async (cardId) => {
            await deleteKanbanApplication(cardId);
            await reload();
          }}
        />
      )}
    </div>
  );
}
