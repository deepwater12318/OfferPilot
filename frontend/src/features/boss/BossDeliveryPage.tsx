import { useCallback, useEffect, useState } from "react";
import { Link } from "react-router-dom";
import { apiJson, formatErrorMessage } from "../../shared/api";
import type { JobPosting } from "../../shared/types";
import { exportResume, listResumeVersions } from "../resume/api";
import type { ResumeVersion } from "../resume/types";
import { evaluateBossJob, getBossConfig, listBossLogs, updateBossConfig } from "./api";
import type { BossConfig, BossDeliveryLog, BossEvaluateResult } from "./types";

const ACTION_LABELS: Record<string, string> = {
  evaluated: "规则/AI评估",
  skipped: "已跳过",
  dry_run: "Dry-Run 演练",
  greeted: "已打招呼",
  image_sent: "长图已发",
  pending_hr_reply: "待HR回复发图",
  risk_paused: "风控熔断",
  error: "执行异常",
};

export function BossDeliveryPage() {
  const [cfg, setCfg] = useState<BossConfig | null>(null);
  const [versions, setVersions] = useState<ResumeVersion[]>([]);
  const [jobs, setJobs] = useState<JobPosting[]>([]);
  const [logs, setLogs] = useState<BossDeliveryLog[]>([]);
  const [newBlacklistKw, setNewBlacklistKw] = useState("");
  const [newInactivePat, setNewInactivePat] = useState("");
  const [loadError, setLoadError] = useState("");
  const [notice, setNotice] = useState("");
  const [errorMsg, setErrorMsg] = useState("");
  const [saving, setSaving] = useState(false);
  const [exportingPng, setExportingPng] = useState(false);

  // Dry-Run JD Simulator state
  const [simCompany, setSimCompany] = useState("");
  const [simTitle, setSimTitle] = useState("");
  const [simHrActive, setSimHrActive] = useState("刚刚活跃");
  const [simJd, setSimJd] = useState("");
  const [evaluating, setEvaluating] = useState(false);
  const [simResult, setSimResult] = useState<BossEvaluateResult | null>(null);

  const reloadAll = useCallback(async () => {
    setLoadError("");
    try {
      const [c, v, j, l] = await Promise.all([
        getBossConfig(),
        listResumeVersions(),
        apiJson<JobPosting[]>("/api/core/jobs"),
        listBossLogs(30),
      ]);
      setCfg(c);
      setVersions(v);
      setJobs(j);
      setLogs(l);
    } catch (err) {
      setLoadError(`加载 Boss 投递控制台失败：${formatErrorMessage(err)}`);
    }
  }, []);

  useEffect(() => {
    void reloadAll();
  }, [reloadAll]);

  async function handleSaveConfig(e: React.FormEvent) {
    e.preventDefault();
    if (!cfg) return;
    setSaving(true);
    setNotice("");
    setErrorMsg("");
    try {
      const updated = await updateBossConfig({
        default_resume_version_id: cfg.default_resume_version_id,
        clear_default_resume: cfg.default_resume_version_id === null,
        mode: cfg.mode,
        dry_run: cfg.dry_run,
        score_threshold: cfg.score_threshold,
        delay_min_sec: cfg.delay_min_sec,
        delay_max_sec: cfg.delay_max_sec,
        daily_limit: cfg.daily_limit,
        blacklist_keywords: cfg.blacklist_keywords,
        inactive_hr_patterns: cfg.inactive_hr_patterns,
        greeting_template: cfg.greeting_template,
      });
      setCfg(updated);
      setNotice("投递策略已保存，Chrome 侧边栏将自动同步最新规则");
    } catch (err) {
      setErrorMsg(`保存策略失败：${formatErrorMessage(err)}`);
    } finally {
      setSaving(false);
    }
  }

  async function handleExportSelectedPng() {
    if (!cfg?.default_resume_version_id) return;
    setExportingPng(true);
    setNotice("");
    setErrorMsg("");
    try {
      await exportResume(cfg.default_resume_version_id, "png");
      const nextVersions = await listResumeVersions();
      setVersions(nextVersions);
      setNotice("已为当前默认简历生成高清 PNG 长图，可在 Boss 侧边栏直接发送");
    } catch (err) {
      setErrorMsg(`生成高清长图失败：${formatErrorMessage(err)}`);
    } finally {
      setExportingPng(false);
    }
  }

  async function handleRunSimulator(e: React.FormEvent) {
    e.preventDefault();
    const company = simCompany.trim();
    const title = simTitle.trim();
    const jdText = simJd.trim();
    if (!company || !title || !jdText) {
      setNotice("");
      setErrorMsg("请填写有效的模拟公司名称、岗位名称和 JD 正文（不能仅为空白）");
      return;
    }
    setEvaluating(true);
    setNotice("");
    setErrorMsg("");
    try {
      const result = await evaluateBossJob({
        external_job_id: `sim-${Date.now()}`,
        company,
        title,
        hr_active_text: simHrActive.trim(),
        jd_text: jdText,
        resume_version_id: cfg?.default_resume_version_id ?? null,
        persist: false,
      });
      setSimResult(result);
      setLogs(await listBossLogs(30));
    } catch (err) {
      setErrorMsg(`演练评估失败：${formatErrorMessage(err)}`);
    } finally {
      setEvaluating(false);
    }
  }

  function appendUniqueTag(
    field: "blacklist_keywords" | "inactive_hr_patterns",
    rawValue: string,
    clearInput: () => void
  ) {
    if (!cfg) return;
    const trimmed = rawValue.trim();
    if (!trimmed || cfg[field].includes(trimmed)) {
      clearInput();
      return;
    }
    setCfg({ ...cfg, [field]: [...cfg[field], trimmed] });
    clearInput();
  }

  if (!cfg) {
    if (loadError) {
      return (
        <div className="p-6">
          <div className="rounded-xl border border-red-200 bg-red-50 p-4 text-sm text-red-700 space-y-3">
            <div>{loadError}</div>
            <button
              type="button"
              onClick={() => void reloadAll()}
              className="rounded-lg border border-red-300 bg-white px-3 py-1.5 text-xs font-semibold"
            >
              重试加载
            </button>
          </div>
        </div>
      );
    }
    return <div className="p-8 text-sm text-slate-500">正在加载 Boss 投递策略...</div>;
  }

  const selectedVersion = versions.find((v) => v.id === cfg.default_resume_version_id) ?? null;

  return (
    <div className="p-6 space-y-6">
      <div className="flex flex-wrap items-center justify-between gap-3">
        <div>
          <h1 className="text-xl font-bold">Boss直聘原生侧边栏策略与演练台</h1>
          <p className="mt-1 text-xs text-slate-500">
            通过 Chrome Side Panel 扩展附着在真实 Boss 官网右侧，共享本策略与简历高清长图；严禁绕过人工验证。
          </p>
        </div>
        <div className="flex items-center gap-2">
          <a
            href="https://www.zhipin.com/web/geek/job"
            target="_blank"
            rel="noreferrer"
            className="rounded-lg border border-indigo-200 bg-indigo-50 px-3 py-2 text-xs font-semibold text-indigo-700"
          >
            打开 Boss直聘官网 ↗
          </a>
          <Link
            to="/kanban"
            className="rounded-lg bg-slate-900 px-3 py-2 text-xs font-semibold text-white"
          >
            前往投递看板 →
          </Link>
        </div>
      </div>

      {notice && (
        <div className="rounded-lg border border-emerald-200 bg-emerald-50 px-4 py-2.5 text-xs font-semibold text-emerald-700">
          {notice}
        </div>
      )}
      {errorMsg && (
        <div className="rounded-lg border border-red-200 bg-red-50 px-4 py-2.5 text-xs font-semibold text-red-700">
          {errorMsg}
        </div>
      )}

      {/* Chrome Extension Heartbeat & Installation Card */}
      <section className="rounded-xl border border-slate-200 bg-white p-4 flex flex-wrap items-center justify-between gap-4">
        <div className="space-y-1">
          <div className="flex items-center gap-2">
            <span
              className={`h-2.5 w-2.5 rounded-full ${
                cfg.extension_connected ? "bg-emerald-500" : "bg-amber-500"
              }`}
            />
            <span className="text-sm font-bold">
              {cfg.extension_connected
                ? `Chrome 侧边栏已连接（v${cfg.extension_version || "0.3.0"}）`
                : "Chrome 侧边栏未连接"}
            </span>
          </div>
          <p className="text-xs text-slate-500">
            安装方法：Chrome 打开 <code className="rounded bg-slate-100 px-1">chrome://extensions</code> →
            开启「开发者模式」→ 加载已解压的扩展程序 → 选择项目内 <code className="rounded bg-slate-100 px-1">chrome-extension/</code> 目录。
          </p>
        </div>
        <div className="rounded-lg bg-slate-50 px-3 py-2 text-xs font-semibold text-slate-700">
          今日已真实投递：{cfg.daily_sent_count} / {cfg.daily_limit}
        </div>
      </section>

      <div className="grid grid-cols-1 gap-6 lg:grid-cols-5">
        {/* Left: Strategy Form */}
        <form
          onSubmit={(e) => void handleSaveConfig(e)}
          className="lg:col-span-3 rounded-xl border border-slate-200 bg-white p-5 space-y-4"
        >
          <div className="flex items-center justify-between">
            <h2 className="text-base font-bold">投递策略与安全护栏配置</h2>
            <button
              type="submit"
              disabled={saving}
              className="rounded-lg bg-indigo-600 px-4 py-1.5 text-xs font-semibold text-white hover:bg-indigo-700 disabled:opacity-60"
            >
              {saving ? "保存中..." : "保存投递策略"}
            </button>
          </div>

          <div className="grid grid-cols-1 gap-4 sm:grid-cols-2">
            <div>
              <label className="block text-xs font-semibold text-slate-600 mb-1">
                默认投递简历版本（长图）
              </label>
              <div className="flex gap-2">
                <select
                  className="flex-1 rounded-lg border border-slate-300 px-3 py-2 text-xs"
                  value={cfg.default_resume_version_id ?? ""}
                  onChange={(e) =>
                    setCfg({
                      ...cfg,
                      default_resume_version_id: e.target.value ? Number(e.target.value) : null,
                    })
                  }
                >
                  <option value="">暂不指定</option>
                  {versions.map((v) => (
                    <option key={v.id} value={v.id}>
                      {v.version_name} {v.exported_image_url ? "(长图就绪)" : "(未导出PNG)"}
                    </option>
                  ))}
                </select>
                {selectedVersion && !selectedVersion.exported_image_url && (
                  <button
                    type="button"
                    disabled={exportingPng}
                    onClick={() => void handleExportSelectedPng()}
                    className="rounded-lg border border-indigo-200 bg-indigo-50 px-2.5 py-1.5 text-xs font-semibold text-indigo-700"
                  >
                    {exportingPng ? "导出中..." : "生成PNG"}
                  </button>
                )}
              </div>
            </div>

            <div>
              <label className="block text-xs font-semibold text-slate-600 mb-1">投递工作模式</label>
              <select
                className="w-full rounded-lg border border-slate-300 px-3 py-2 text-xs"
                value={cfg.mode}
                onChange={(e) => setCfg({ ...cfg, mode: e.target.value as "confirm" | "auto" })}
              >
                <option value="confirm">逐岗确认（先看 AI 评分与招呼语再发）</option>
                <option value="auto">托管自动（达标后随机节流连发）</option>
              </select>
            </div>
          </div>

          <div className="grid grid-cols-2 gap-4 sm:grid-cols-4">
            <div>
              <label className="block text-xs font-semibold text-slate-600 mb-1">
                AI 匹配阈值 ({cfg.score_threshold} 分)
              </label>
              <input
                type="range"
                min={0}
                max={100}
                className="w-full"
                value={cfg.score_threshold}
                onChange={(e) => setCfg({ ...cfg, score_threshold: Number(e.target.value) })}
              />
            </div>
            <div>
              <label className="block text-xs font-semibold text-slate-600 mb-1">最小间隔 (秒)</label>
              <input
                type="number"
                min={3}
                max={300}
                className="w-full rounded-lg border border-slate-300 px-3 py-1.5 text-xs"
                value={cfg.delay_min_sec}
                onChange={(e) => setCfg({ ...cfg, delay_min_sec: Number(e.target.value) })}
              />
            </div>
            <div>
              <label className="block text-xs font-semibold text-slate-600 mb-1">最大间隔 (秒)</label>
              <input
                type="number"
                min={3}
                max={600}
                className="w-full rounded-lg border border-slate-300 px-3 py-1.5 text-xs"
                value={cfg.delay_max_sec}
                onChange={(e) => setCfg({ ...cfg, delay_max_sec: Number(e.target.value) })}
              />
            </div>
            <div>
              <label className="block text-xs font-semibold text-slate-600 mb-1">每日安全上限</label>
              <input
                type="number"
                min={1}
                max={200}
                className="w-full rounded-lg border border-slate-300 px-3 py-1.5 text-xs"
                value={cfg.daily_limit}
                onChange={(e) => setCfg({ ...cfg, daily_limit: Number(e.target.value) })}
              />
            </div>
          </div>

          <label className="flex items-center gap-2 rounded-lg border border-amber-200 bg-amber-50 px-3 py-2 text-xs font-semibold text-amber-800">
            <input
              type="checkbox"
              checked={cfg.dry_run}
              onChange={(e) => setCfg({ ...cfg, dry_run: e.target.checked })}
            />
            默认开启 Dry-Run 演练模式（跑通扫描/过滤/AI 打分与生成招呼语，但屏蔽真实点击发送）
          </label>

          <div>
            <label className="block text-xs font-semibold text-slate-600 mb-1">
              公司 / JD 黑名单拦截词
            </label>
            <div className="flex flex-wrap gap-1.5 mb-2">
              {cfg.blacklist_keywords.map((kw) => (
                <span
                  key={kw}
                  className="inline-flex items-center gap-1 rounded-full bg-rose-50 px-2.5 py-1 text-xs font-medium text-rose-700"
                >
                  {kw}
                  <button
                    type="button"
                    aria-label={`移除 ${kw}`}
                    onClick={() =>
                      setCfg({
                        ...cfg,
                        blacklist_keywords: cfg.blacklist_keywords.filter((item) => item !== kw),
                      })
                    }
                    className="text-rose-500 hover:text-rose-800"
                  >
                    ×
                  </button>
                </span>
              ))}
            </div>
            <div className="flex gap-2">
              <input
                placeholder="新增黑名单词（如 外包、驻场、劳务派遣）"
                className="flex-1 rounded-lg border border-slate-300 px-3 py-1.5 text-xs"
                value={newBlacklistKw}
                onChange={(e) => setNewBlacklistKw(e.target.value)}
                onKeyDown={(e) => {
                  if (e.key === "Enter" && !e.nativeEvent.isComposing) {
                    e.preventDefault();
                    appendUniqueTag("blacklist_keywords", newBlacklistKw, () => setNewBlacklistKw(""));
                  }
                }}
              />
              <button
                type="button"
                onClick={() =>
                  appendUniqueTag("blacklist_keywords", newBlacklistKw, () => setNewBlacklistKw(""))
                }
                className="rounded-lg border border-slate-300 px-3 py-1.5 text-xs font-semibold"
              >
                添加
              </button>
            </div>
          </div>

          <div>
            <label className="block text-xs font-semibold text-slate-600 mb-1">
              HR 不活跃自动过滤词
            </label>
            <div className="flex flex-wrap gap-1.5 mb-2">
              {cfg.inactive_hr_patterns.map((pat) => (
                <span
                  key={pat}
                  className="inline-flex items-center gap-1 rounded-full bg-slate-100 px-2.5 py-1 text-xs font-medium text-slate-700"
                >
                  {pat}
                  <button
                    type="button"
                    aria-label={`移除不活跃过滤 ${pat}`}
                    onClick={() =>
                      setCfg({
                        ...cfg,
                        inactive_hr_patterns: cfg.inactive_hr_patterns.filter((item) => item !== pat),
                      })
                    }
                    className="text-slate-500 hover:text-slate-900"
                  >
                    ×
                  </button>
                </span>
              ))}
            </div>
            <div className="flex gap-2">
              <input
                placeholder="新增不活跃过滤词（如 半年前活跃、3月前活跃）"
                className="flex-1 rounded-lg border border-slate-300 px-3 py-1.5 text-xs"
                value={newInactivePat}
                onChange={(e) => setNewInactivePat(e.target.value)}
                onKeyDown={(e) => {
                  if (e.key === "Enter" && !e.nativeEvent.isComposing) {
                    e.preventDefault();
                    appendUniqueTag("inactive_hr_patterns", newInactivePat, () => setNewInactivePat(""));
                  }
                }}
              />
              <button
                type="button"
                onClick={() =>
                  appendUniqueTag("inactive_hr_patterns", newInactivePat, () => setNewInactivePat(""))
                }
                className="rounded-lg border border-slate-300 px-3 py-1.5 text-xs font-semibold"
              >
                添加过滤
              </button>
            </div>
          </div>

          <div>
            <label className="block text-xs font-semibold text-slate-600 mb-1">默认招呼语参考模板</label>
            <textarea
              rows={3}
              className="w-full rounded-lg border border-slate-300 px-3 py-2 text-xs"
              value={cfg.greeting_template}
              onChange={(e) => setCfg({ ...cfg, greeting_template: e.target.value })}
            />
          </div>
        </form>

        {/* Right: Dry-Run JD Simulator */}
        <section className="lg:col-span-2 rounded-xl border border-slate-200 bg-white p-5 space-y-4">
          <div className="flex items-center justify-between">
            <h2 className="text-base font-bold">Dry-Run 规则与招呼语演练</h2>
            {jobs.length > 0 && (
              <select
                className="max-w-[160px] rounded border border-slate-200 px-2 py-1 text-[11px]"
                defaultValue=""
                onChange={(e) => {
                  const picked = jobs.find((item) => item.id === Number(e.target.value));
                  if (picked) {
                    setSimCompany(picked.company);
                    setSimTitle(picked.title);
                    setSimHrActive(picked.hr_active_text || "刚刚活跃");
                    setSimJd(picked.jd_text);
                  }
                }}
              >
                <option value="">从 JD 池载入...</option>
                {jobs.map((j) => (
                  <option key={j.id} value={j.id}>
                    {j.company} · {j.title}
                  </option>
                ))}
              </select>
            )}
          </div>

          <form onSubmit={(e) => void handleRunSimulator(e)} className="space-y-3">
            <div className="grid grid-cols-2 gap-2">
              <input
                required
                placeholder="模拟公司名称"
                className="rounded-lg border border-slate-300 px-3 py-1.5 text-xs"
                value={simCompany}
                onChange={(e) => setSimCompany(e.target.value)}
              />
              <input
                required
                placeholder="模拟岗位名称"
                className="rounded-lg border border-slate-300 px-3 py-1.5 text-xs"
                value={simTitle}
                onChange={(e) => setSimTitle(e.target.value)}
              />
            </div>
            <input
              placeholder="HR 活跃状态（如 刚刚活跃 / 半年前活跃）"
              className="w-full rounded-lg border border-slate-300 px-3 py-1.5 text-xs"
              value={simHrActive}
              onChange={(e) => setSimHrActive(e.target.value)}
            />
            <textarea
              required
              rows={4}
              placeholder="粘贴或输入测试 JD 正文..."
              className="w-full rounded-lg border border-slate-300 px-3 py-2 text-xs"
              value={simJd}
              onChange={(e) => setSimJd(e.target.value)}
            />
            <button
              type="submit"
              disabled={evaluating}
              className="w-full rounded-lg bg-slate-900 py-2 text-xs font-semibold text-white hover:bg-slate-800 disabled:opacity-60"
            >
              {evaluating ? "评估中..." : "运行 Dry-Run 演练评估"}
            </button>
          </form>

          {simResult && (
            <div className="rounded-lg border border-slate-200 bg-slate-50 p-3 space-y-2 text-xs">
              <div className="flex items-center justify-between">
                <span className={simResult.passed ? "font-bold text-emerald-700" : "font-bold text-rose-700"}>
                  {simResult.passed ? "通过筛选，可投递" : `已拦截：${simResult.blocked_reason}`}
                </span>
                <span className="rounded-full bg-indigo-100 px-2 py-0.5 font-bold text-indigo-700">
                  {simResult.match_score} 分
                </span>
              </div>
              {simResult.missing_keywords.length > 0 && (
                <div className="text-slate-600">
                  缺失关键词：{simResult.missing_keywords.join(" / ")}
                </div>
              )}
              {simResult.greeting && (
                <div className="rounded border border-slate-200 bg-white p-2 text-slate-700">
                  {simResult.greeting}
                </div>
              )}
            </div>
          )}
        </section>
      </div>

      {/* Delivery & Risk Audit Log Table */}
      <section className="rounded-xl border border-slate-200 bg-white p-5">
        <h2 className="mb-3 text-base font-bold">最近投递、演练与风控审计日志</h2>
        {logs.length === 0 ? (
          <div className="text-xs text-slate-500">暂无记录，使用 Chrome 侧边栏或上方 Dry-Run 模拟器后将自动留痕。</div>
        ) : (
          <div className="overflow-x-auto">
            <table className="w-full text-left text-xs">
              <thead className="border-b border-slate-200 text-slate-500">
                <tr>
                  <th className="py-2 pr-3">动作</th>
                  <th className="py-2 pr-3">公司 · 岗位</th>
                  <th className="py-2 pr-3">评分</th>
                  <th className="py-2 pr-3">说明 / 招呼语</th>
                </tr>
              </thead>
              <tbody className="divide-y divide-slate-100">
                {logs.map((log) => (
                  <tr key={log.id}>
                    <td className="py-2 pr-3 font-semibold">{ACTION_LABELS[log.action] ?? log.action}</td>
                    <td className="py-2 pr-3">{log.company} · {log.title}</td>
                    <td className="py-2 pr-3">{log.score !== null ? `${log.score} 分` : "--"}</td>
                    <td className="py-2 pr-3 text-slate-600">{log.reason || log.greeting_text || "--"}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        )}
      </section>
    </div>
  );
}
