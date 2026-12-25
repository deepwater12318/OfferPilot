/**
 * @file DashboardPage.tsx
 * @description 求职工作台总览首页组件，展示核心计数指标、目标 JD 跨模块联动入口、近期简历版本，以及手动导入 JD 弹窗。
 */
import { useCallback, useEffect, useState } from "react";
import { Link } from "react-router-dom";
import { apiJson, formatErrorMessage } from "../../shared/api";
import type { DashboardSummary } from "../../shared/types";

/**
 * 求职工作台总览页面
 * 作为应用默认首页，聚合简历版本数、JD 池数量、投递记录与已约面试数，并支持快捷录入目标 JD。
 */
export function DashboardPage() {
  // 首页聚合总览数据与加载错误信息
  const [summary, setSummary] = useState<DashboardSummary | null>(null);
  const [loadError, setLoadError] = useState("");
  // 「粘贴导入目标 JD」弹窗开关及表单状态
  const [showModal, setShowModal] = useState(false);
  const [company, setCompany] = useState("");
  const [title, setTitle] = useState("");
  const [salary, setSalary] = useState("");
  const [jdText, setJdText] = useState("");
  const [submitting, setSubmitting] = useState(false);
  const [submitError, setSubmitError] = useState("");

  /** 拉取最新工作台聚合统计数据 */
  const reload = useCallback(async () => {
    setLoadError("");
    try {
      const data = await apiJson<DashboardSummary>("/api/core/dashboard/summary");
      setSummary(data);
    } catch (err) {
      setLoadError(`加载工作台总览失败：${formatErrorMessage(err)}`);
    }
  }, []);

  useEffect(() => {
    void reload();
  }, [reload]);

  /** 提交手动粘贴的目标岗位 JD，保存后清空表单并刷新总览列表 */
  async function handleCreateJob(e: React.FormEvent) {
    e.preventDefault();
    setSubmitting(true);
    setSubmitError("");
    try {
      await apiJson("/api/core/jobs", {
        method: "POST",
        body: JSON.stringify({
          source: "manual",
          company,
          title,
          salary_range: salary,
          jd_text: jdText,
          track: "java_backend",
        }),
      });
      setShowModal(false);
      setCompany("");
      setTitle("");
      setSalary("");
      setJdText("");
      await reload();
    } catch (err) {
      setSubmitError(`保存 JD 失败：${formatErrorMessage(err)}`);
    } finally {
      setSubmitting(false);
    }
  }

  return (
    <div className="p-6 space-y-6">
      {/* 顶部标题与高频工作流快捷入口 */}
      <div className="flex items-center justify-between">
        <h1 className="text-xl font-bold">求职工作台总览</h1>
        <div className="flex gap-3">
          <button
            type="button"
            onClick={() => {
              setSubmitError("");
              setShowModal(true);
            }}
            className="rounded-lg border border-indigo-200 bg-indigo-50 px-4 py-2 text-sm font-semibold text-indigo-700"
          >
            + 粘贴导入目标 JD
          </button>
          <Link
            to="/boss"
            className="rounded-lg border border-slate-300 bg-white px-4 py-2 text-sm font-semibold text-slate-700 hover:bg-slate-50"
          >
            Boss直聘投递助手
          </Link>
          <Link
            to="/resume"
            className="rounded-lg bg-indigo-600 px-4 py-2 text-sm font-semibold text-white hover:bg-indigo-700"
          >
            进入智能简历精修台 →
          </Link>
        </div>
      </div>

      {/* 总览数据加载失败时的可重试提示条 */}
      {loadError && (
        <div className="flex items-center justify-between rounded-lg border border-red-200 bg-red-50 px-4 py-3 text-sm text-red-700">
          <span>{loadError}</span>
          <button
            type="button"
            onClick={() => void reload()}
            className="rounded border border-red-300 bg-white px-2.5 py-1 text-xs font-semibold text-red-700 hover:bg-red-100"
          >
            重试
          </button>
        </div>
      )}

      {/* 核心指标四宫格卡片 */}
      <div className="grid grid-cols-2 gap-4 lg:grid-cols-4">
        <div className="rounded-xl border border-slate-200 bg-white p-4">
          <div className="text-xs font-semibold text-slate-500">简历版本</div>
          <div className="mt-1 text-2xl font-extrabold">{summary?.resume_version_count ?? 0} 份</div>
        </div>
        <div className="rounded-xl border border-slate-200 bg-white p-4">
          <div className="text-xs font-semibold text-slate-500">统一 JD 池</div>
          <div className="mt-1 text-2xl font-extrabold">{summary?.job_count ?? 0} 个</div>
        </div>
        <Link to="/kanban" className="rounded-xl border border-slate-200 bg-white p-4 hover:border-indigo-300">
          <div className="text-xs font-semibold text-slate-500">投递记录</div>
          <div className="mt-1 text-2xl font-extrabold">{summary?.application_count ?? 0} 条</div>
        </Link>
        <Link to="/kanban" className="rounded-xl border border-slate-200 bg-white p-4 hover:border-indigo-300">
          <div className="text-xs font-semibold text-slate-500">已约面试</div>
          <div className="mt-1 text-2xl font-extrabold">{summary?.stage_counts?.interviewing ?? 0} 场</div>
        </Link>
      </div>

      {/* 主体两栏区：左侧目标 JD 联动中心，右侧多版本简历快捷列表 */}
      <div className="grid grid-cols-1 gap-5 lg:grid-cols-3">
        <section className="rounded-xl border border-slate-200 bg-white p-5 lg:col-span-2">
          <h2 className="mb-3 text-base font-bold">目标 JD 跨模块联动中心</h2>
          {(summary?.recent_jobs ?? []).length === 0 ? (
            <div className="rounded-lg border border-dashed border-slate-200 p-6 text-center text-sm text-slate-500">
              还没有录入目标 JD，点击右上角「+ 粘贴导入目标 JD」即可绑定到简历精修台做关键词诊断。
            </div>
          ) : (
            <div className="divide-y divide-slate-100">
              {summary?.recent_jobs.map((job) => (
                <div key={job.id} className="flex items-center justify-between py-3">
                  <div>
                    <div className="text-sm font-bold">
                      {job.title} · {job.company}
                    </div>
                    <div className="text-xs text-slate-500">{job.salary_range || "薪资面议"}</div>
                  </div>
                  {/* 携带 jobId 直达对应模块的定向上下文 */}
                  <div className="flex items-center gap-2">
                    <Link
                      to={`/resume?jobId=${job.id}`}
                      className="rounded-lg border border-indigo-200 bg-indigo-50 px-3 py-1.5 text-xs font-semibold text-indigo-700 hover:bg-indigo-100"
                    >
                      定向改简历
                    </Link>
                    <Link
                      to={`/interview?jobId=${job.id}`}
                      className="rounded-lg border border-emerald-200 bg-emerald-50 px-3 py-1.5 text-xs font-semibold text-emerald-700 hover:bg-emerald-100"
                    >
                      去模拟面试
                    </Link>
                  </div>
                </div>
              ))}
            </div>
          )}
        </section>

        <section className="rounded-xl border border-slate-200 bg-white p-5">
          <h2 className="mb-3 text-base font-bold">我的多版本简历</h2>
          {(summary?.recent_versions ?? []).length === 0 ? (
            <div className="rounded-lg border border-dashed border-slate-200 p-6 text-center text-sm text-slate-500">
              前往「简历精修台」上传你的 PDF / Word 简历开始精修。
            </div>
          ) : (
            <div className="space-y-2.5">
              {summary?.recent_versions.map((v) => (
                <Link
                  key={v.id}
                  to={`/resume?versionId=${v.id}`}
                  className="block rounded-lg border border-slate-200 p-3 hover:border-indigo-400"
                >
                  <div className="text-sm font-bold">{v.version_name}</div>
                  <div className="mt-1 flex gap-2 text-[11px] text-slate-500">
                    <span>原样式编辑</span>
                    {v.has_exported_image && <span className="text-emerald-600 font-semibold">· 已导出高清长图</span>}
                  </div>
                </Link>
              ))}
            </div>
          )}
        </section>
      </div>

      {/* 手动粘贴导入目标岗位 JD 弹窗 */}
      {showModal && (
        <div className="fixed inset-0 z-50 flex items-center justify-center bg-slate-900/40 p-4">
          <form onSubmit={(e) => void handleCreateJob(e)} className="w-full max-w-lg rounded-xl bg-white p-6 space-y-4 shadow-xl">
            <h3 className="text-base font-bold">粘贴导入目标岗位 JD</h3>
            {submitError && (
              <div className="rounded-lg border border-red-200 bg-red-50 px-3 py-2 text-xs font-medium text-red-700">
                {submitError}
              </div>
            )}
            <div className="grid grid-cols-2 gap-3">
              <input
                required
                placeholder="公司名称（如 字节跳动）"
                className="rounded-lg border border-slate-300 px-3 py-2 text-sm"
                value={company}
                onChange={(e) => setCompany(e.target.value)}
              />
              <input
                required
                placeholder="岗位名称（如 Java 后端）"
                className="rounded-lg border border-slate-300 px-3 py-2 text-sm"
                value={title}
                onChange={(e) => setTitle(e.target.value)}
              />
            </div>
            <input
              placeholder="薪资范围（可选，如 28-45K）"
              className="w-full rounded-lg border border-slate-300 px-3 py-2 text-sm"
              value={salary}
              onChange={(e) => setSalary(e.target.value)}
            />
            <textarea
              required
              rows={5}
              placeholder="粘贴完整职位描述 JD 正文..."
              className="w-full rounded-lg border border-slate-300 px-3 py-2 text-sm"
              value={jdText}
              onChange={(e) => setJdText(e.target.value)}
            />
            <div className="flex justify-end gap-2">
              <button
                type="button"
                onClick={() => setShowModal(false)}
                disabled={submitting}
                className="rounded-lg border px-4 py-2 text-sm"
              >
                取消
              </button>
              <button
                type="submit"
                disabled={submitting}
                className="rounded-lg bg-indigo-600 px-4 py-2 text-sm font-semibold text-white disabled:opacity-60"
              >
                {submitting ? "保存中..." : "保存到 JD 池"}
              </button>
            </div>
          </form>
        </div>
      )}
    </div>
  );
}
