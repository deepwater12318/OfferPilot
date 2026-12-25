/**
 * 选中段落精修 & Diff 对比面板（右侧上方黄色面板）。
 * 负责展示左侧画布当前选中的单个或框选多个文本块：
 * - 当收到 Agent 的 `diff_proposal` 时，渲染红删绿增 Diff 对比视图，支持“一键采纳”、“带入编辑框微调”和“撤销回退”；
 * - 否则提供实时编辑框，输入内容会同步到左侧原样式画布预览，并支持“保存并留快照”或“放弃修改”。
 */
import type { DiffProposal } from "./types";

interface Props {
  selectedBlockId: string | null;
  selectedBlockIds?: string[];
  draftText: string;
  /** Agent 生成的红绿对比改写提案；非空时优先展示 Diff 对比模式 */
  proposal: DiffProposal | null;
  saving: boolean;
  isDirty?: boolean;
  onDraftChange: (text: string) => void;
  onSaveManual: () => void;
  onDiscardDraft?: () => void;
  onAcceptProposal: () => void;
  onMoveProposalToEditor: () => void;
  onDismissProposal: () => void;
}

/** 选中段落精修与 Agent Diff 对比卡片组件 */
export function SelectedBlockDiffPanel({
  selectedBlockId,
  selectedBlockIds,
  draftText,
  proposal,
  saving,
  isDirty = false,
  onDraftChange,
  onSaveManual,
  onDiscardDraft,
  onAcceptProposal,
  onMoveProposalToEditor,
  onDismissProposal,
}: Props) {
  // 统一归一化单选与框选多块的 ID 列表，兼容仅传 selectedBlockId 的调用方式
  const effectiveIds =
    selectedBlockIds && selectedBlockIds.length > 0
      ? selectedBlockIds
      : selectedBlockId
        ? [selectedBlockId]
        : [];
  const hasSelection = effectiveIds.length > 0;
  const selectionBadge =
    effectiveIds.length > 1
      ? `已框选 ${effectiveIds.length} 个区域块`
      : effectiveIds.length === 1
        ? `块 ID: ${effectiveIds[0]}`
        : "请在左侧点击或框选任意段落";

  return (
    <section className="flex flex-col overflow-hidden rounded-xl border-2 border-amber-300 bg-white">
      {/* 面板顶部标题栏与选中状态徽标 */}
      <div className="flex items-center justify-between border-b border-amber-100 bg-amber-50/70 px-4 py-2.5">
        <span className="rounded-md bg-amber-500 px-2.5 py-0.5 text-xs font-bold text-white">
          选中段落精修 &amp; Diff 对比
        </span>
        <span className="text-xs text-slate-500">{selectionBadge}</span>
      </div>

      <div className="flex flex-1 flex-col gap-3 overflow-auto p-4">
        {!hasSelection ? (
          /* 空状态：引导用户在左侧画布点击或框选段落 */
          <div className="flex flex-1 items-center justify-center rounded-lg border border-dashed border-amber-200 p-6 text-center text-sm text-slate-500">
            点击或拖拽框选左侧简历画布中的任意项目要点或段落，即可在此处直接实时编辑，或交由下方 Agent 生成红绿 Diff 改写建议。
          </div>
        ) : proposal ? (
          /* Diff 对比模式：展示改写要点、红色删除线原文与绿色新增改写版 */
          <div className="space-y-3">
            {proposal.reason && (
              <div className="rounded-lg bg-indigo-50 px-3 py-1.5 text-xs font-semibold text-indigo-700">
                改写要点：{proposal.reason}
              </div>
            )}
            <div className="rounded-lg border border-rose-200 bg-rose-50 px-3.5 py-2.5 text-sm text-rose-900 line-through">
              - {proposal.original_text}
            </div>
            <div className="rounded-lg border border-emerald-200 bg-emerald-50 px-3.5 py-2.5 text-sm font-medium text-emerald-950">
              + {proposal.proposed_text}
            </div>
            {/* Diff 操作按钮组：直接落库采纳 / 转入编辑框微调 / 丢弃提案 */}
            <div className="flex flex-wrap gap-2 pt-1">
              <button
                type="button"
                disabled={saving}
                onClick={onAcceptProposal}
                className="rounded-lg bg-emerald-600 px-4 py-2 text-xs font-bold text-white hover:bg-emerald-700 disabled:opacity-50"
              >
                一键采纳
              </button>
              <button
                type="button"
                onClick={onMoveProposalToEditor}
                className="rounded-lg border border-slate-300 bg-white px-3.5 py-2 text-xs font-semibold text-slate-700 hover:bg-slate-50"
              >
                带入编辑框微调
              </button>
              <button
                type="button"
                onClick={onDismissProposal}
                className="rounded-lg border border-slate-200 bg-white px-3.5 py-2 text-xs font-semibold text-slate-500 hover:bg-slate-50"
              >
                撤销回退
              </button>
            </div>
          </div>
        ) : (
          /* 实时手动精修模式：输入即触发左侧画布草稿实时重绘 */
          <div className="flex flex-1 flex-col gap-3">
            <textarea
              aria-label="选中段落实时编辑框"
              rows={5}
              value={draftText}
              onChange={(e) => onDraftChange(e.target.value)}
              className="w-full flex-1 rounded-lg border border-amber-200 bg-amber-50/20 p-3 text-sm leading-relaxed focus:border-indigo-500 focus:outline-none"
            />
            <div className="flex items-center justify-between gap-2">
              <span className="text-xs text-slate-500">输入即实时同步左侧画布预览，保存后自动写入本地数据库</span>
              <div className="flex shrink-0 items-center gap-2">
                {isDirty && onDiscardDraft && (
                  <button
                    type="button"
                    disabled={saving}
                    onClick={onDiscardDraft}
                    className="rounded-lg border border-slate-300 bg-white px-3 py-1.5 text-xs font-semibold text-slate-700 hover:bg-slate-50 disabled:opacity-50"
                  >
                    放弃修改
                  </button>
                )}
                <button
                  type="button"
                  disabled={saving}
                  onClick={onSaveManual}
                  className="rounded-lg bg-indigo-600 px-4 py-1.5 text-xs font-bold text-white hover:bg-indigo-700 disabled:opacity-50"
                >
                  {saving ? "保存中..." : "保存并留快照"}
                </button>
              </div>
            </div>
          </div>
        )}
      </div>
    </section>
  );
}
