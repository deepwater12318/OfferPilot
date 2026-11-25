import { useState } from "react";
import { formatErrorMessage } from "../../shared/api";
import type {
  ApplicationCard,
  ApplicationStage,
  ImageStatus,
  JobSource,
} from "../boss/types";

interface Props {
  editingCard: ApplicationCard | null;
  resumeVersions: Array<{ id: number; version_name: string }>;
  onClose: () => void;
  onSaveCreate: (payload: {
    source: JobSource;
    company: string;
    title: string;
    salary_range: string;
    city: string;
    jd_text: string;
    resume_version_id: number | null;
    stage: ApplicationStage;
    interview_time: string;
    review_notes: string;
  }) => Promise<void>;
  onSaveEdit: (
    cardId: number,
    payload: {
      stage: ApplicationStage;
      resume_version_id: number | null;
      clear_resume_version: boolean;
      image_status: ImageStatus;
      interview_time: string;
      review_notes: string;
    }
  ) => Promise<void>;
  onDelete?: (cardId: number) => Promise<void>;
}

export function KanbanCardModal({
  editingCard,
  resumeVersions,
  onClose,
  onSaveCreate,
  onSaveEdit,
  onDelete,
}: Props) {
  const [source, setSource] = useState<JobSource>("official");
  const [company, setCompany] = useState("");
  const [title, setTitle] = useState("");
  const [salaryRange, setSalaryRange] = useState("");
  const [city, setCity] = useState("");
  const [jdText, setJdText] = useState("");
  const [stage, setStage] = useState<ApplicationStage>(editingCard?.stage ?? "greeted");
  const [resumeVersionId, setResumeVersionId] = useState<number | null>(
    editingCard ? editingCard.resume_version_id : resumeVersions[0]?.id ?? null
  );
  const [imageStatus, setImageStatus] = useState<ImageStatus>(editingCard?.image_status ?? "not_sent");
  const [interviewTime, setInterviewTime] = useState(editingCard?.interview_time ?? "");
  const [reviewNotes, setReviewNotes] = useState(editingCard?.review_notes ?? "");
  const [submitting, setSubmitting] = useState(false);
  const [confirmingDelete, setConfirmingDelete] = useState(false);
  const [modalError, setModalError] = useState("");

  async function handleSubmit(e: React.FormEvent) {
    e.preventDefault();
    if (submitting) return;
    setModalError("");

    if (!editingCard && (!company.trim() || !title.trim())) {
      setModalError("保存失败：请填写公司名称和岗位名称");
      return;
    }

    setSubmitting(true);
    try {
      if (editingCard) {
        await onSaveEdit(editingCard.id, {
          stage,
          resume_version_id: resumeVersionId,
          clear_resume_version: resumeVersionId === null,
          image_status: imageStatus,
          interview_time: interviewTime.trim(),
          review_notes: reviewNotes,
        });
      } else {
        await onSaveCreate({
          source,
          company: company.trim(),
          title: title.trim(),
          salary_range: salaryRange.trim(),
          city: city.trim(),
          jd_text: jdText,
          resume_version_id: resumeVersionId,
          stage,
          interview_time: interviewTime.trim(),
          review_notes: reviewNotes,
        });
      }
      onClose();
    } catch (err) {
      setModalError(`保存失败：${formatErrorMessage(err)}`);
    } finally {
      setSubmitting(false);
    }
  }

  async function handleConfirmDelete() {
    if (!editingCard || !onDelete || submitting) return;
    setModalError("");
    setSubmitting(true);
    try {
      await onDelete(editingCard.id);
      onClose();
    } catch (err) {
      setConfirmingDelete(false);
      setModalError(`删除失败：${formatErrorMessage(err)}`);
    } finally {
      setSubmitting(false);
    }
  }

  return (
    <div className="fixed inset-0 z-50 flex items-center justify-center bg-slate-900/40 p-4">
      <form
        onSubmit={(e) => void handleSubmit(e)}
        className="w-full max-w-lg rounded-xl bg-white p-6 space-y-3 shadow-xl"
      >
        <h3 className="text-base font-bold">
          {editingCard ? `编辑投递档案 · ${editingCard.company}` : "手动录入官网 / 内推投递"}
        </h3>

        {modalError && (
          <div className="rounded-lg border border-red-200 bg-red-50 px-3 py-2 text-xs font-semibold text-red-700">
            {modalError}
          </div>
        )}

        {!editingCard && (
          <>
            <div className="grid grid-cols-3 gap-2">
              <select
                aria-label="投递渠道"
                className="rounded-lg border border-slate-300 px-3 py-2 text-xs"
                value={source}
                onChange={(e) => setSource(e.target.value as JobSource)}
              >
                <option value="official">官网直投</option>
                <option value="referral">内推</option>
                <option value="manual">手动录入</option>
              </select>
              <input
                required
                placeholder="公司名称"
                className="rounded-lg border border-slate-300 px-3 py-2 text-xs"
                value={company}
                onChange={(e) => setCompany(e.target.value)}
              />
              <input
                required
                placeholder="岗位名称"
                className="rounded-lg border border-slate-300 px-3 py-2 text-xs"
                value={title}
                onChange={(e) => setTitle(e.target.value)}
              />
            </div>
            <div className="grid grid-cols-2 gap-2">
              <input
                placeholder="薪资范围（可选）"
                className="rounded-lg border border-slate-300 px-3 py-2 text-xs"
                value={salaryRange}
                onChange={(e) => setSalaryRange(e.target.value)}
              />
              <input
                placeholder="城市（可选）"
                className="rounded-lg border border-slate-300 px-3 py-2 text-xs"
                value={city}
                onChange={(e) => setCity(e.target.value)}
              />
            </div>
            <textarea
              rows={3}
              placeholder="岗位 JD 描述（保存后可直接绑定定向改简历/模拟面试）"
              className="w-full rounded-lg border border-slate-300 px-3 py-2 text-xs"
              value={jdText}
              onChange={(e) => setJdText(e.target.value)}
            />
          </>
        )}

        <div className="grid grid-cols-2 gap-2">
          <div>
            <label className="block text-[11px] font-semibold text-slate-600 mb-1">当前阶段</label>
            <select
              className="w-full rounded-lg border border-slate-300 px-3 py-2 text-xs"
              value={stage}
              onChange={(e) => setStage(e.target.value as ApplicationStage)}
            >
              <option value="to_filter">待筛选</option>
              <option value="greeted">已打招呼 / 已投递</option>
              <option value="chatting">沟通中</option>
              <option value="interviewing">已约面试</option>
              <option value="offer">Offer</option>
            </select>
          </div>
          <div>
            <label className="block text-[11px] font-semibold text-slate-600 mb-1">关联简历版本</label>
            <select
              className="w-full rounded-lg border border-slate-300 px-3 py-2 text-xs"
              value={resumeVersionId ?? ""}
              onChange={(e) => setResumeVersionId(e.target.value ? Number(e.target.value) : null)}
            >
              <option value="">未绑定</option>
              {resumeVersions.map((rv) => (
                <option key={rv.id} value={rv.id}>
                  {rv.version_name}
                </option>
              ))}
            </select>
          </div>
        </div>

        <div className="grid grid-cols-2 gap-2">
          {editingCard && (
            <div>
              <label className="block text-[11px] font-semibold text-slate-600 mb-1">图片简历状态</label>
              <select
                className="w-full rounded-lg border border-slate-300 px-3 py-2 text-xs"
                value={imageStatus}
                onChange={(e) => setImageStatus(e.target.value as ImageStatus)}
              >
                <option value="not_sent">未发送长图</option>
                <option value="pending_hr_reply">待 HR 回复补发</option>
                <option value="sent">长图已发</option>
              </select>
            </div>
          )}
          <div className={editingCard ? "" : "col-span-2"}>
            <label className="block text-[11px] font-semibold text-slate-600 mb-1">面试时间</label>
            <input
              placeholder="例如 2026-11-28 14:30"
              className="w-full rounded-lg border border-slate-300 px-3 py-2 text-xs"
              value={interviewTime}
              onChange={(e) => setInterviewTime(e.target.value)}
            />
          </div>
        </div>

        <div>
          <label className="block text-[11px] font-semibold text-slate-600 mb-1">面试复盘 / 备注笔记</label>
          <textarea
            rows={3}
            placeholder="记录 HR 沟通要点、技术一面追问难点、薪酬预期..."
            className="w-full rounded-lg border border-slate-300 px-3 py-2 text-xs"
            value={reviewNotes}
            onChange={(e) => setReviewNotes(e.target.value)}
          />
        </div>

        <div className="flex items-center justify-between pt-2">
          {editingCard && onDelete ? (
            confirmingDelete ? (
              <div className="flex items-center gap-2">
                <button
                  type="button"
                  disabled={submitting}
                  onClick={() => void handleConfirmDelete()}
                  className="rounded-lg bg-rose-600 px-3 py-1.5 text-xs font-semibold text-white hover:bg-rose-700 disabled:opacity-50"
                >
                  {submitting ? "删除中..." : "确认删除"}
                </button>
                <button
                  type="button"
                  disabled={submitting}
                  onClick={() => setConfirmingDelete(false)}
                  className="rounded-lg border border-slate-200 px-2.5 py-1.5 text-xs text-slate-600 disabled:opacity-50"
                >
                  保留
                </button>
              </div>
            ) : (
              <button
                type="button"
                disabled={submitting}
                onClick={() => {
                  setModalError("");
                  setConfirmingDelete(true);
                }}
                className="rounded-lg border border-rose-200 px-3 py-1.5 text-xs font-semibold text-rose-700 hover:bg-rose-50 disabled:opacity-50"
              >
                删除记录
              </button>
            )
          ) : (
            <span />
          )}
          <div className="flex gap-2">
            <button
              type="button"
              disabled={submitting}
              onClick={onClose}
              className="rounded-lg border px-3 py-1.5 text-xs disabled:opacity-50"
            >
              取消
            </button>
            <button
              type="submit"
              disabled={submitting}
              className="rounded-lg bg-indigo-600 px-4 py-1.5 text-xs font-semibold text-white hover:bg-indigo-700 disabled:opacity-50"
            >
              {submitting ? "保存中..." : "保存到看板"}
            </button>
          </div>
        </div>
      </form>
    </div>
  );
}
