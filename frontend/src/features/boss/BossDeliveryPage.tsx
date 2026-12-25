/**
 * @file Boss 直聘后台自动获取与工商背调投递台主页面
 * 核心能力：
 * 1. 会话管理与 Chrome 扩展联动状态栏：支持扫码/滑块实时互动窗口、Cookie 免扫码注入以及查看扩展在线心跳；
 * 2. 后台 Worker 状态轮询：实时追踪抓取、工商补查、批量投递进度与风控熔断事件；
 * 3. 候选岗位工商背调审核面板：核对企查查/爱企查参保人数与资本年限，支持微调招呼语、拉黑公司与批量投递/Dry-Run 演练；
 * 4. 投递策略与过滤配置表单 + Dry-Run 规则演练模拟器 + 最近投递与风控审计日志表。
 */
import { useCallback, useEffect, useMemo, useRef, useState } from "react";
import { Link } from "react-router-dom";
import { apiJson, formatErrorMessage } from "../../shared/api";
import type { JobPosting } from "../../shared/types";
import { exportResume, listResumeVersions } from "../resume/api";
import type { ResumeVersion } from "../resume/types";
import {
  batchDeliverBossCandidates,
  clearBossCandidates,
  closeBossLoginWindow,
  enrichBossCandidates,
  evaluateBossJob,
  fetchBossCandidates,
  getBossCities,
  getBossConfig,
  getBossWorkerStatus,
  importBossCookies,
  listBossCandidates,
  listBossLogs,
  openBossLoginWindow,
  sendBossLoginAction,
  stopBossWorker,
  updateBossCandidate,
  updateBossConfig,
} from "./api";
import type {
  BossCandidate,
  BossConfig,
  BossDeliveryLog,
  BossEvaluateResult,
  BossLoginActionPayload,
  BossWorkerStatus,
  CityOption,
} from "./types";

/** 投递审计日志动作枚举对应的中文标签 */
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

/** 候选岗位状态徽标文案与样式 */
const CANDIDATE_STATUS_META: Record<string, { label: string; cls: string }> = {
  pending: { label: "待选投递", cls: "bg-indigo-50 text-indigo-700 border-indigo-200" },
  greeted: { label: "已打招呼", cls: "bg-emerald-50 text-emerald-700 border-emerald-200" },
  dry_run: { label: "演练完成", cls: "bg-sky-50 text-sky-700 border-sky-200" },
  skipped: { label: "已跳过", cls: "bg-slate-100 text-slate-600 border-slate-200" },
  blacklisted: { label: "已拉黑", cls: "bg-rose-50 text-rose-700 border-rose-200" },
  failed: { label: "投递失败", cls: "bg-red-50 text-red-700 border-red-200" },
};

/** 城市列表接口降级时使用的快捷城市备选 */
const QUICK_CITIES = ["全国", "福州", "厦门", "杭州", "上海", "北京", "深圳", "广州", "成都", "武汉"];

/** 需要持续轮询后端状态的 Worker 运行态集合 */
const ACTIVE_WORKER_STATES = new Set(["fetching", "enriching", "delivering"]);

/** 判断候选岗位是否允许勾选参与本次批量投递（已打招呼或已拉黑的不可重复投递） */
function isDeliverableCandidate(c: BossCandidate): boolean {
  return c.status !== "greeted" && c.status !== "blacklisted";
}

/** 根据参保人数给出风险分层颜色样式（0人标红预警、1~19人标黄提示、>=20人标绿） */
function insuredBadgeClass(num: number | null | undefined, text: string): string {
  if (num === 0) return "bg-rose-50 text-rose-700 border-rose-200";
  if (typeof num === "number" && num > 0 && num < 20) return "bg-amber-50 text-amber-700 border-amber-200";
  if (typeof num === "number" && num >= 20) return "bg-emerald-50 text-emerald-700 border-emerald-200";
  if (text && text !== "未公示") return "bg-slate-100 text-slate-700 border-slate-200";
  return "bg-slate-50 text-slate-500 border-slate-200";
}

/** Boss 直聘投递控制台页面组件 */
export function BossDeliveryPage() {
  const [cfg, setCfg] = useState<BossConfig | null>(null);
  const [versions, setVersions] = useState<ResumeVersion[]>([]);
  const [jobs, setJobs] = useState<JobPosting[]>([]);
  const [logs, setLogs] = useState<BossDeliveryLog[]>([]);
  const [candidates, setCandidates] = useState<BossCandidate[]>([]);
  const [workerStatus, setWorkerStatus] = useState<BossWorkerStatus | null>(null);
  const [supportedCities, setSupportedCities] = useState<CityOption[]>([]);

  const [selectedIds, setSelectedIds] = useState<number[]>([]);
  const [draftGreetings, setDraftGreetings] = useState<Record<number, string>>({});

  const [newBlacklistKw, setNewBlacklistKw] = useState("");
  const [newInactivePat, setNewInactivePat] = useState("");
  const [newIncludeKw, setNewIncludeKw] = useState("");
  const [newTargetCity, setNewTargetCity] = useState("");

  const [loadError, setLoadError] = useState("");
  const [notice, setNotice] = useState("");
  const [errorMsg, setErrorMsg] = useState("");
  const [saving, setSaving] = useState(false);
  const [exportingPng, setExportingPng] = useState(false);
  const [submittingAction, setSubmittingAction] = useState(false);

  // Dry-Run 单岗位 JD 模拟器表单状态
  const [simCompany, setSimCompany] = useState("");
  const [simTitle, setSimTitle] = useState("");
  const [simCity, setSimCity] = useState("");
  const [simHrActive, setSimHrActive] = useState("刚刚活跃");
  const [simJd, setSimJd] = useState("");
  const [evaluating, setEvaluating] = useState(false);
  const [simResult, setSimResult] = useState<BossEvaluateResult | null>(null);

  // 记录上一次 Worker 状态，用于在状态切换瞬间触发列表/日志全量刷新
  const prevWorkerStateRef = useRef<string>("idle");
  const loginImgRef = useRef<HTMLImageElement | null>(null);
  // 记录远程验证窗口中鼠标拖拽滑块的起点坐标
  const dragStartRef = useRef<{ x: number; y: number } | null>(null);
  const [frameTick, setFrameTick] = useState(0);
  const [loginInputText, setLoginInputText] = useState("");
  const [loginActionBusy, setLoginActionBusy] = useState(false);

  const [cookiePanelOpen, setCookiePanelOpen] = useState(false);
  const [cookieTarget, setCookieTarget] = useState<"boss" | "qichacha" | "aiqicha">("boss");
  const [cookieHeaderText, setCookieHeaderText] = useState("");
  const [importingCookies, setImportingCookies] = useState(false);

  /** 更新候选岗位列表，同时智能维护当前多选勾选 ID（首次加载全选可投岗位，后续尽量保留用户已有勾选） */
  const syncCandidatesState = useCallback((rows: BossCandidate[]) => {
    setCandidates(rows);
    setSelectedIds((prev) => {
      const deliverableIds = rows.filter(isDeliverableCandidate).map((r) => r.id);
      if (prev.length === 0) {
        return deliverableIds;
      }
      const validSet = new Set(deliverableIds);
      const kept = prev.filter((id) => validSet.has(id));
      return kept.length > 0 ? kept : deliverableIds;
    });
  }, []);

  /** 刷新运营数据（最新候选列表、投递日志与配置中的今日已投计数/扩展心跳） */
  const refreshOperationalData = useCallback(async () => {
    const [nextCandidates, nextLogs, nextCfg] = await Promise.all([
      listBossCandidates({ batchId: "latest", limit: 50 }),
      listBossLogs(30),
      getBossConfig(),
    ]);
    syncCandidatesState(nextCandidates);
    setLogs(nextLogs);
    setCfg(nextCfg);
  }, [syncCandidatesState]);

  /** 初始化全量加载控制台所需配置、简历版本、JD 池、日志、候选列表与 Worker 状态 */
  const reloadAll = useCallback(async () => {
    setLoadError("");
    try {
      const [c, v, j, l, candList, ws, cities] = await Promise.all([
        getBossConfig(),
        listResumeVersions(),
        apiJson<JobPosting[]>("/api/core/jobs"),
        listBossLogs(30),
        listBossCandidates({ batchId: "latest", limit: 50 }),
        getBossWorkerStatus().catch(() => null),
        getBossCities().catch(() => []),
      ]);
      setCfg(c);
      setVersions(v);
      setJobs(j);
      setLogs(l);
      syncCandidatesState(candList);
      if (ws) {
        setWorkerStatus(ws);
        prevWorkerStateRef.current = ws.state;
      }
      setSupportedCities(cities);
    } catch (err) {
      setLoadError(`加载 Boss 投递控制台失败：${formatErrorMessage(err)}`);
    }
  }, [syncCandidatesState]);

  useEffect(() => {
    void reloadAll();
  }, [reloadAll]);

  // 当后台正在抓取/查工商/投递，或实时登录窗口处于打开状态时，开启状态轮询
  const shouldPollWorker = Boolean(
    workerStatus && (ACTIVE_WORKER_STATES.has(workerStatus.state) || workerStatus.login_window_open)
  );
  const isLoginViewerOpen = Boolean(workerStatus?.login_window_open);

  useEffect(() => {
    // 远程扫码/验证画面开启时，每 800ms 递增 frameTick 强制刷新截图帧
    if (!isLoginViewerOpen) return undefined;
    const frameTimer = window.setInterval(() => {
      setFrameTick((t) => t + 1);
    }, 800);
    return () => window.clearInterval(frameTimer);
  }, [isLoginViewerOpen]);

  useEffect(() => {
    // 每 1500ms 轮询 Worker 状态；任务运行中或状态跃迁时同步拉取最新候选与投递日志
    if (!shouldPollWorker) return undefined;
    const timer = window.setInterval(async () => {
      try {
        const ws = await getBossWorkerStatus();
        const prevState = prevWorkerStateRef.current;
        prevWorkerStateRef.current = ws.state;
        setWorkerStatus(ws);
        if (ws.login_window_open && ws.login_has_screenshot) {
          setFrameTick((t) => t + 1);
        }
        if (ACTIVE_WORKER_STATES.has(ws.state) || prevState !== ws.state) {
          const [candRows, nextCfg, nextLogs] = await Promise.all([
            listBossCandidates({ batchId: "latest", limit: 50 }),
            getBossConfig(),
            listBossLogs(30),
          ]);
          syncCandidatesState(candRows);
          setCfg(nextCfg);
          setLogs(nextLogs);
        }
      } catch {
        // 忽略偶发轮询网络抖动，等待下一轮重试
      }
    }, 1500);
    return () => window.clearInterval(timer);
  }, [shouldPollWorker, syncCandidatesState]);

  /** 将表单中映射出的全量策略配置持久化到后端 */
  async function saveStrategyPayload(targetCfg: BossConfig): Promise<BossConfig> {
    return updateBossConfig({
      default_resume_version_id: targetCfg.default_resume_version_id,
      clear_default_resume: targetCfg.default_resume_version_id === null,
      mode: targetCfg.mode,
      dry_run: targetCfg.dry_run,
      score_threshold: targetCfg.score_threshold,
      delay_min_sec: targetCfg.delay_min_sec,
      delay_max_sec: targetCfg.delay_max_sec,
      daily_limit: targetCfg.daily_limit,
      blacklist_keywords: targetCfg.blacklist_keywords,
      inactive_hr_patterns: targetCfg.inactive_hr_patterns,
      greeting_template: targetCfg.greeting_template,
      ai_match_enabled: targetCfg.ai_match_enabled,
      include_keywords: targetCfg.include_keywords,
      include_match_mode: targetCfg.include_match_mode,
      target_cities: targetCfg.target_cities,
      batch_size: targetCfg.batch_size,
      company_lookup_enabled: targetCfg.company_lookup_enabled,
      company_lookup_provider: targetCfg.company_lookup_provider,
      send_resume_image: targetCfg.send_resume_image,
      headless_worker: targetCfg.headless_worker,
    });
  }

  /** 提交保存投递策略与风控规则 */
  async function handleSaveConfig(e: React.FormEvent) {
    e.preventDefault();
    if (!cfg) return;
    setSaving(true);
    setNotice("");
    setErrorMsg("");
    try {
      const updated = await saveStrategyPayload(cfg);
      setCfg(updated);
      setNotice("投递策略已保存，后台引擎与 Chrome 侧边栏均已同步最新规则");
    } catch (err) {
      setErrorMsg(`保存策略失败：${formatErrorMessage(err)}`);
    } finally {
      setSaving(false);
    }
  }

  /** 为当前选中的默认简历生成高清 PNG 长图，供打招呼后自动附发 */
  async function handleExportSelectedPng() {
    if (!cfg?.default_resume_version_id) return;
    setExportingPng(true);
    setNotice("");
    setErrorMsg("");
    try {
      await exportResume(cfg.default_resume_version_id, "png");
      const nextVersions = await listResumeVersions();
      setVersions(nextVersions);
      setNotice("已为当前默认简历生成高清 PNG 长图，可在批量打招呼时自动附发");
    } catch (err) {
      setErrorMsg(`生成高清长图失败：${formatErrorMessage(err)}`);
    } finally {
      setExportingPng(false);
    }
  }

  /** 打开指定站点（Boss / 企查查 / 爱企查）的实时扫码验证浏览器窗口 */
  async function handleOpenLogin(target: "boss" | "qichacha" | "aiqicha") {
    setErrorMsg("");
    setNotice("");
    try {
      const ws = await openBossLoginWindow(target);
      setWorkerStatus(ws);
      prevWorkerStateRef.current = ws.state;
      setFrameTick((t) => t + 1);
      const label = target === "boss" ? "Boss直聘" : target === "aiqicha" ? "爱企查" : "企查查";
      setNotice(`已开启 ${label} 实时扫码/验证画面（见下方互动面板），完成后点击「我已扫码，关闭登录窗」即可。`);
    } catch (err) {
      setErrorMsg(`打开登录窗口失败：${formatErrorMessage(err)}`);
    }
  }

  /** 关闭登录窗并标记会话已认证持久化 */
  async function handleCloseLogin() {
    setErrorMsg("");
    try {
      const ws = await closeBossLoginWindow(true);
      setWorkerStatus(ws);
      prevWorkerStateRef.current = ws.state;
      setNotice("登录会话已持久化保存，可继续拉取岗位或核查工商信息");
    } catch (err) {
      setErrorMsg(`关闭登录窗口失败：${formatErrorMessage(err)}`);
    }
  }

  function openCookieImportFor(target: "boss" | "qichacha" | "aiqicha") {
    setCookieTarget(target);
    setCookiePanelOpen(true);
    setErrorMsg("");
  }

  /** 导入浏览器 Cookie 到后台 Playwright 上下文 */
  async function handleImportCookies(e: React.FormEvent) {
    e.preventDefault();
    const raw = cookieHeaderText.trim();
    if (!raw) {
      setErrorMsg("请先粘贴从浏览器 F12 → Network 复制的 Cookie 请求头或 JSON Cookie 数组");
      return;
    }
    setImportingCookies(true);
    setErrorMsg("");
    setNotice("");
    try {
      const res = await importBossCookies({ target: cookieTarget, cookie_header: raw });
      setWorkerStatus(res.worker_status);
      prevWorkerStateRef.current = res.worker_status.state;
      setCookieHeaderText("");
      setCookiePanelOpen(false);
      if (!res.has_auth_cookie && cookieTarget === "boss") {
        setErrorMsg(res.message);
      } else {
        setNotice(res.message);
      }
    } catch (err) {
      setErrorMsg(`导入 Cookie 失败：${formatErrorMessage(err)}`);
    } finally {
      setImportingCookies(false);
    }
  }

  /** 向远程浏览器画面派发鼠键/导航交互动作 */
  async function dispatchViewerAction(payload: BossLoginActionPayload) {
    setLoginActionBusy(true);
    setErrorMsg("");
    try {
      const ws = await sendBossLoginAction(payload);
      setWorkerStatus(ws);
      prevWorkerStateRef.current = ws.state;
      setFrameTick((t) => t + 1);
    } catch (err) {
      setErrorMsg(`互动操作失败：${formatErrorMessage(err)}`);
    } finally {
      setLoginActionBusy(false);
    }
  }

  /** 将渲染图片上的鼠标点击坐标等比映射回后台 Playwright 浏览器视口坐标 */
  function toViewportCoords(e: React.MouseEvent<HTMLImageElement>): { x: number; y: number } {
    const img = loginImgRef.current;
    const vw = workerStatus?.login_viewport_width || 1280;
    const vh = workerStatus?.login_viewport_height || 760;
    if (!img) return { x: 0, y: 0 };
    const rect = img.getBoundingClientRect();
    const rx = rect.width > 0 ? (e.clientX - rect.left) / rect.width : 0;
    const ry = rect.height > 0 ? (e.clientY - rect.top) / rect.height : 0;
    return {
      x: Math.max(0, Math.min(vw - 1, Math.round(rx * vw))),
      y: Math.max(0, Math.min(vh - 1, Math.round(ry * vh))),
    };
  }

  function handleViewerMouseDown(e: React.MouseEvent<HTMLImageElement>) {
    e.preventDefault();
    dragStartRef.current = toViewportCoords(e);
  }

  /** 根据按下与抬起坐标距离自动判定为点击（<8px）或拖拽滑块（>=8px） */
  function handleViewerMouseUp(e: React.MouseEvent<HTMLImageElement>) {
    e.preventDefault();
    const start = dragStartRef.current;
    dragStartRef.current = null;
    if (!start) return;
    const end = toViewportCoords(e);
    const dist = Math.hypot(end.x - start.x, end.y - start.y);
    if (dist < 8) {
      void dispatchViewerAction({ action: "click", x: end.x, y: end.y });
    } else {
      void dispatchViewerAction({
        action: "drag",
        x: start.x,
        y: start.y,
        end_x: end.x,
        end_y: end.y,
      });
    }
  }

  /** 启动后台获取候选岗位任务（先保存当前表单策略，确保后端筛选规则与页面一致） */
  async function handleFetchCandidates() {
    if (!cfg) return;
    setSubmittingAction(true);
    setNotice("");
    setErrorMsg("");
    try {
      // 先同步保存页面上的最新筛选条件，确保服务端 AI 开关、城市、白名单、黑名单与 UI 一致
      const updated = await saveStrategyPayload(cfg);
      setCfg(updated);
      const ws = await fetchBossCandidates({
        batch_size: updated.batch_size,
        target_cities: updated.target_cities,
        include_keywords: updated.include_keywords,
        company_lookup_enabled: updated.company_lookup_enabled,
        company_lookup_provider: updated.company_lookup_provider,
      });
      setWorkerStatus(ws);
      prevWorkerStateRef.current = ws.state;
      setNotice(`已启动后台获取：目标 ${updated.batch_size} 家候选岗位`);
    } catch (err) {
      setErrorMsg(`启动后台获取失败：${formatErrorMessage(err)}`);
    } finally {
      setSubmittingAction(false);
    }
  }

  /** 触发整批或单家候选企业的工商信息补查/刷新 */
  async function handleEnrichBatch(candidateIds?: number[]) {
    if (!cfg) return;
    setSubmittingAction(true);
    setNotice("");
    setErrorMsg("");
    try {
      const ws = await enrichBossCandidates({
        batch_id: candidateIds ? undefined : "latest",
        candidate_ids: candidateIds,
        provider: cfg.company_lookup_provider,
        force_refresh: true,
      });
      setWorkerStatus(ws);
      prevWorkerStateRef.current = ws.state;
      setNotice("已启动工商信息补查/刷新任务");
    } catch (err) {
      setErrorMsg(`补查工商信息失败：${formatErrorMessage(err)}`);
    } finally {
      setSubmittingAction(false);
    }
  }

  /** 停止当前正在执行的后台 Worker 任务 */
  async function handleStopWorker() {
    setErrorMsg("");
    try {
      const ws = await stopBossWorker();
      setWorkerStatus(ws);
      prevWorkerStateRef.current = ws.state;
    } catch (err) {
      setErrorMsg(`停止任务失败：${formatErrorMessage(err)}`);
    }
  }

  /** 对已勾选的候选岗位发起批量自动打招呼（或 Dry-Run 演练），附带用户微调后的招呼语 */
  async function handleBatchDeliver() {
    if (!cfg || selectedIds.length === 0) return;
    setSubmittingAction(true);
    setNotice("");
    setErrorMsg("");
    try {
      const greetingsPayload: Record<number, string> = {};
      for (const cid of selectedIds) {
        const draft = draftGreetings[cid];
        if (draft !== undefined && draft.trim()) {
          greetingsPayload[cid] = draft.trim();
        }
      }
      const ws = await batchDeliverBossCandidates({
        candidate_ids: selectedIds,
        dry_run: cfg.dry_run,
        send_resume_image: cfg.send_resume_image,
        greetings: greetingsPayload,
      });
      setWorkerStatus(ws);
      prevWorkerStateRef.current = ws.state;
      setNotice(
        cfg.dry_run
          ? `已启动 Dry-Run 批量演练（${selectedIds.length} 个选中岗位）`
          : `已启动后台批量自动打招呼（${selectedIds.length} 个选中岗位）`
      );
    } catch (err) {
      setErrorMsg(`批量投递启动失败：${formatErrorMessage(err)}`);
    } finally {
      setSubmittingAction(false);
    }
  }

  /** 对单条候选岗位执行快捷操作：拉黑公司或跳过 */
  async function handleCandidateQuickAction(
    cand: BossCandidate,
    action: "blacklist" | "skip"
  ) {
    setErrorMsg("");
    setNotice("");
    try {
      await updateBossCandidate(cand.id, {
        status: action === "blacklist" ? "blacklisted" : "skipped",
        add_company_to_blacklist: action === "blacklist",
      });
      setSelectedIds((prev) => prev.filter((id) => id !== cand.id));
      await refreshOperationalData();
      setNotice(
        action === "blacklist"
          ? `已将「${cand.company}」加入黑名单，后续拉取将自动跳过`
          : `已跳过「${cand.company} · ${cand.title}」`
      );
    } catch (err) {
      setErrorMsg(`更新候选状态失败：${formatErrorMessage(err)}`);
    }
  }

  /** 清空待处理候选岗位队列 */
  async function handleClearPendingCandidates() {
    setErrorMsg("");
    setNotice("");
    try {
      const res = await clearBossCandidates();
      await refreshOperationalData();
      setNotice(`已清理 ${res.deleted} 条待处理候选记录`);
    } catch (err) {
      setErrorMsg(`清空候选列表失败：${formatErrorMessage(err)}`);
    }
  }

  /** 运行右侧 Dry-Run 单岗位模拟评估（不写入真实投递） */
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
        city: simCity.trim(),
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

  /** 向城市/白名单/黑名单/不活跃词数组追加去重标签 */
  function appendUniqueTag(
    field: "blacklist_keywords" | "inactive_hr_patterns" | "include_keywords" | "target_cities",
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

  /** 快捷切换目标城市（「全国」与其他具体城市互斥） */
  function toggleQuickCity(city: string) {
    if (!cfg) return;
    if (city === "全国") {
      setCfg({ ...cfg, target_cities: cfg.target_cities.includes("全国") ? [] : ["全国"] });
      return;
    }
    const withoutAll = cfg.target_cities.filter((c) => c !== "全国");
    const next = withoutAll.includes(city)
      ? withoutAll.filter((c) => c !== city)
      : [...withoutAll, city];
    setCfg({ ...cfg, target_cities: next });
  }

  const deliverableCandidates = useMemo(
    () => candidates.filter(isDeliverableCandidate),
    [candidates]
  );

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
  const isWorkerBusy = Boolean(workerStatus && ACTIVE_WORKER_STATES.has(workerStatus.state));
  const loginOpen = Boolean(workerStatus?.login_window_open);
  const progressPct =
    workerStatus && workerStatus.total > 0
      ? Math.min(100, Math.round((workerStatus.current / workerStatus.total) * 100))
      : 0;
  const lookupProviderLabel = cfg.company_lookup_provider === "aiqicha" ? "爱企查" : "企查查";

  return (
    <div className="p-6 space-y-6">
      <div className="flex flex-wrap items-center justify-between gap-3">
        <div>
          <h1 className="text-xl font-bold">Boss直聘后台自动获取与工商背调投递台</h1>
          <p className="mt-1 text-xs text-slate-500">
            后台按城市与关键词拉取候选并查询企查查/爱企查工商参保，勾选后批量自动打招呼并同步至投递看板；严禁绕过人工验证。
          </p>
        </div>
        <div className="flex items-center gap-2">
          <a
            href="https://www.zhipin.com/web/geek/jobs"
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

      {/* 顶部会话状态、Chrome 扩展联动卡片与后台 Worker 调度控制栏 */}
      <section className="rounded-xl border border-slate-200 bg-white p-4 space-y-4">
        <div className="flex flex-wrap items-center justify-between gap-3">
          <div className="flex flex-wrap items-center gap-3">
            {/* Boss直聘后台会话就绪状态与扫码/Cookie入口 */}
            {/* 企查查/爱企查企业核查会话状态 */}
            <div className="flex items-center gap-2 rounded-lg border border-slate-200 bg-slate-50 px-3 py-2">
              <span
                className={`h-2.5 w-2.5 rounded-full ${
                  workerStatus?.boss_profile_ready ? "bg-emerald-500" : "bg-amber-500"
                }`}
              />
              <span className="text-xs font-semibold text-slate-700">
                Boss 后台会话：{workerStatus?.boss_profile_ready ? "已就绪" : "待首次扫码"}
              </span>
              <button
                type="button"
                disabled={isWorkerBusy || loginOpen}
                onClick={() => void handleOpenLogin("boss")}
                className="rounded border border-indigo-200 bg-white px-2 py-1 text-[11px] font-semibold text-indigo-700 hover:bg-indigo-50 disabled:opacity-50"
              >
                打开 Boss 扫码登录
              </button>
              <button
                type="button"
                disabled={isWorkerBusy || loginOpen}
                onClick={() => openCookieImportFor("boss")}
                className="rounded border border-emerald-200 bg-white px-2 py-1 text-[11px] font-semibold text-emerald-700 hover:bg-emerald-50 disabled:opacity-50"
              >
                导入 Boss Cookie
              </button>
            </div>

            {/* 企查查/爱企查企业核查会话状态 */}
            <div className="flex items-center gap-2 rounded-lg border border-slate-200 bg-slate-50 px-3 py-2">
              <span
                className={`h-2.5 w-2.5 rounded-full ${
                  workerStatus?.company_profile_ready ? "bg-emerald-500" : "bg-amber-500"
                }`}
              />
              <span className="text-xs font-semibold text-slate-700">
                {lookupProviderLabel}会话：{workerStatus?.company_profile_ready ? "已就绪" : "待登录"}
              </span>
              <button
                type="button"
                disabled={isWorkerBusy || loginOpen}
                onClick={() => void handleOpenLogin(cfg.company_lookup_provider)}
                className="rounded border border-indigo-200 bg-white px-2 py-1 text-[11px] font-semibold text-indigo-700 hover:bg-indigo-50 disabled:opacity-50"
              >
                打开{lookupProviderLabel}扫码登录
              </button>
              <button
                type="button"
                disabled={isWorkerBusy || loginOpen}
                onClick={() => openCookieImportFor(cfg.company_lookup_provider)}
                className="rounded border border-emerald-200 bg-white px-2 py-1 text-[11px] font-semibold text-emerald-700 hover:bg-emerald-50 disabled:opacity-50"
              >
                导入{lookupProviderLabel} Cookie
              </button>
            </div>

            {loginOpen && (
              <button
                type="button"
                onClick={() => void handleCloseLogin()}
                className="rounded-lg bg-amber-600 px-3 py-2 text-xs font-semibold text-white hover:bg-amber-700"
              >
                我已扫码，关闭登录窗
              </button>
            )}
          </div>

          {/* Chrome 扩展侧边栏连接状态与今日真实投递配额卡片 */}
          <div className="flex flex-wrap items-center gap-2">
            <div className="flex items-center gap-2 rounded-lg bg-slate-50 px-3 py-2 text-xs font-semibold text-slate-700">
              <span
                className={`h-2 w-2 rounded-full ${
                  cfg.extension_connected ? "bg-emerald-500" : "bg-slate-400"
                }`}
              />
              <span>
                {cfg.extension_connected
                  ? `Chrome 侧边栏已连接（v${cfg.extension_version || "0.3.0"}）`
                  : "Chrome 侧边栏未连接（后台模式可不装扩展）"}
              </span>
            </div>
            <div className="rounded-lg bg-indigo-50 px-3 py-2 text-xs font-semibold text-indigo-800">
              今日已真实投递：{cfg.daily_sent_count} / {cfg.daily_limit}
            </div>
          </div>
        </div>

        <div className="flex flex-wrap items-center justify-between gap-3 border-t border-slate-100 pt-3">
          {/* Chrome 扩展侧边栏连接状态与今日真实投递配额卡片 */}
          <div className="flex flex-wrap items-center gap-2">
            <button
              type="button"
              disabled={isWorkerBusy || loginOpen || submittingAction}
              onClick={() => void handleFetchCandidates()}
              className="rounded-lg bg-indigo-600 px-4 py-2 text-xs font-semibold text-white hover:bg-indigo-700 disabled:opacity-50"
            >
              后台获取 {cfg.batch_size} 家候选并查工商
            </button>
            <button
              type="button"
              disabled={isWorkerBusy || loginOpen || submittingAction || candidates.length === 0}
              onClick={() => void handleEnrichBatch()}
              className="rounded-lg border border-slate-300 bg-white px-3 py-2 text-xs font-semibold text-slate-700 hover:bg-slate-50 disabled:opacity-50"
            >
              补查/刷新工商信息
            </button>
            {isWorkerBusy && (
              <button
                type="button"
                onClick={() => void handleStopWorker()}
                className="rounded-lg bg-rose-600 px-3 py-2 text-xs font-semibold text-white hover:bg-rose-700"
              >
                停止当前任务
              </button>
            )}
          </div>

          <div className="text-[11px] text-slate-500">
            当前筛选：城市【{cfg.target_cities.length > 0 ? cfg.target_cities.join(" / ") : "全国"}】· 关键词【
            {cfg.include_keywords.length > 0 ? cfg.include_keywords.join(" / ") : "不限"}】· AI评估【
            {cfg.ai_match_enabled ? `开启 (≥${cfg.score_threshold}分)` : "关闭直投"}】
          </div>
        </div>

        {/* 后台 Worker 进度条、风控/登录引导横幅与最近事件日志 */}
        {workerStatus && (workerStatus.state !== "idle" || workerStatus.events.length > 0) && (
          <div className="rounded-lg border border-slate-200 bg-slate-50 p-3 space-y-2">
            <div className="flex flex-wrap items-center justify-between gap-2 text-xs">
              <span className="font-bold text-slate-800">{workerStatus.phase_message}</span>
              {workerStatus.total > 0 && (
                <span className="font-semibold text-indigo-700">
                  进度 {workerStatus.current} / {workerStatus.total}（{progressPct}%）
                </span>
              )}
            </div>
            {workerStatus.total > 0 && (
              <div className="h-1.5 w-full overflow-hidden rounded-full bg-slate-200">
                <div
                  className="h-full bg-indigo-600 transition-all"
                  style={{ width: `${progressPct}%` }}
                />
              </div>
            )}
            {(workerStatus.state === "needs_login" || workerStatus.state === "risk_paused") && (
              <div className="flex flex-wrap items-center justify-between gap-2 rounded border border-amber-300 bg-amber-50 px-3 py-2 text-xs text-amber-900">
                <span>{workerStatus.error_detail || workerStatus.phase_message}</span>
                {workerStatus.needs_login_target && (
                  <button
                    type="button"
                    disabled={loginOpen}
                    onClick={() =>
                      void handleOpenLogin(
                        workerStatus.needs_login_target as "boss" | "qichacha" | "aiqicha"
                      )
                    }
                    className="rounded bg-amber-600 px-2.5 py-1 text-[11px] font-semibold text-white hover:bg-amber-700 disabled:opacity-50"
                  >
                    立即打开窗口完成登录/验证
                  </button>
                )}
              </div>
            )}
            {workerStatus.company_lookup_warning && (
              <div className="flex flex-wrap items-center justify-between gap-2 rounded border border-amber-200 bg-amber-50 px-3 py-2 text-xs text-amber-800">
                <span>工商查询提示：{workerStatus.company_lookup_warning}</span>
                <button
                  type="button"
                  disabled={loginOpen || isWorkerBusy}
                  onClick={() => void handleOpenLogin(cfg.company_lookup_provider)}
                  className="rounded border border-amber-400 bg-white px-2.5 py-1 text-[11px] font-semibold text-amber-800"
                >
                  打开{lookupProviderLabel}处理登录/滑块
                </button>
              </div>
            )}
            {workerStatus.events.length > 0 && (
              <div className="max-h-28 overflow-y-auto space-y-0.5 border-t border-slate-200 pt-2 text-[11px] text-slate-600">
                {workerStatus.events.slice(-6).map((ev, i) => (
                  <div key={`${ev.ts}-${i}`}>
                    <span className="font-mono text-slate-400">[{ev.ts}]</span>{" "}
                    <span
                      className={
                        ev.level === "error"
                          ? "text-red-600"
                          : ev.level === "warn"
                          ? "text-amber-700"
                          : ev.level === "ok"
                          ? "text-emerald-700"
                          : ""
                      }
                    >
                      {ev.message}
                    </span>
                  </div>
                ))}
              </div>
            )}
          </div>
        )}
      </section>

      {/* 免扫码 Cookie 注入表单（可由 Chrome 扩展一键同步或手动粘贴 Request Headers） */}
      {cookiePanelOpen && (
        <form
          onSubmit={(e) => void handleImportCookies(e)}
          className="rounded-xl border-2 border-emerald-400 bg-white p-4 space-y-3 shadow-sm"
        >
          <div className="flex flex-wrap items-center justify-between gap-2">
            <div>
              <h2 className="text-sm font-bold text-emerald-900">导入浏览器 Cookie（免扫码注入后台登录态）</h2>
              <p className="text-[11px] text-slate-600 mt-0.5">
                方式一（最推荐）：加载/刷新 <code className="rounded bg-slate-100 px-1">chrome-extension/</code> 后，在 Chrome 侧边栏直接点「同步 Boss / 企查查」一键同步全部 HttpOnly 登录 Cookie；
                方式二：在已登录页面按 <code className="rounded bg-slate-100 px-1">F12</code> → <code className="rounded bg-slate-100 px-1">Network</code> 任意请求的 Request Headers 复制完整 <code className="rounded bg-slate-100 px-1">Cookie</code> 字段粘贴到下方（勿用 document.cookie，会缺少核心凭据 wt2）。
              </p>
            </div>
            <select
              aria-label="Cookie 导入目标站点"
              className="rounded-lg border border-slate-300 px-2.5 py-1.5 text-xs font-semibold"
              value={cookieTarget}
              onChange={(e) => setCookieTarget(e.target.value as "boss" | "qichacha" | "aiqicha")}
            >
              <option value="boss">Boss直聘 (zhipin.com)</option>
              <option value="qichacha">企查查 (qcc.com)</option>
              <option value="aiqicha">爱企查 (aiqicha.baidu.com)</option>
            </select>
          </div>

          <textarea
            rows={3}
            placeholder="在此粘贴整行 Cookie（如 wt2=...; zp_at=...）或 JSON Cookie 数组..."
            className="w-full rounded-lg border border-slate-300 px-3 py-2 font-mono text-[11px]"
            value={cookieHeaderText}
            onChange={(e) => setCookieHeaderText(e.target.value)}
          />

          <div className="flex justify-end gap-2">
            <button
              type="button"
              onClick={() => setCookiePanelOpen(false)}
              className="rounded-lg border border-slate-300 px-3 py-1.5 text-xs font-semibold text-slate-700"
            >
              取消导入
            </button>
            <button
              type="submit"
              disabled={importingCookies}
              className="rounded-lg bg-emerald-600 px-4 py-1.5 text-xs font-semibold text-white hover:bg-emerald-700 disabled:opacity-50"
            >
              {importingCookies ? "注入持久化会话中..." : "确认导入 Cookie"}
            </button>
          </div>
        </form>
      )}

      {/* 内嵌远程浏览器实时画面：支持直接在截图中扫码、点击切换及拖拽滑块验证 */}
      {loginOpen && workerStatus && (
        <section className="rounded-xl border-2 border-indigo-400 bg-white p-4 space-y-3 shadow-sm">
          <div className="flex flex-wrap items-center justify-between gap-3">
            <div className="space-y-0.5">
              {/* Chrome 扩展侧边栏连接状态与今日真实投递配额卡片 */}
          <div className="flex flex-wrap items-center gap-2">
                <h2 className="text-sm font-bold text-indigo-900">
                  实时扫码与人工验证互动窗口（
                  {workerStatus.login_target === "aiqicha"
                    ? "爱企查"
                    : workerStatus.login_target === "qichacha"
                    ? "企查查"
                    : "Boss直聘"}
                  ）
                </h2>
                {workerStatus.login_detected_authenticated && (
                  <span className="rounded-full bg-emerald-100 px-2.5 py-0.5 text-[11px] font-bold text-emerald-800">
                    已检测到登录生效，可关闭窗口继续
                  </span>
                )}
              </div>
              <p className="text-[11px] text-slate-500">
                直接在下方画面扫码登录、点击切换登录方式或按住鼠标拖动滑块；当前页：
                <code className="ml-1 rounded bg-slate-100 px-1">
                  {workerStatus.login_current_url || "正在加载页面..."}
                </code>
              </p>
            </div>

            {/* Chrome 扩展侧边栏连接状态与今日真实投递配额卡片 */}
          <div className="flex flex-wrap items-center gap-2">
              {workerStatus.login_target === "boss" && (
                <>
                  <button
                    type="button"
                    disabled={loginActionBusy}
                    onClick={() =>
                      void dispatchViewerAction({
                        action: "goto",
                        url: "https://www.zhipin.com/web/user/?ka=header-login",
                      })
                    }
                    className="rounded border border-slate-300 px-2.5 py-1 text-[11px] font-semibold text-slate-700 hover:bg-slate-50 disabled:opacity-50"
                  >
                    去扫码登录页
                  </button>
                  <button
                    type="button"
                    disabled={loginActionBusy}
                    onClick={() =>
                      void dispatchViewerAction({
                        action: "goto",
                        url: "https://www.zhipin.com/web/geek/jobs",
                      })
                    }
                    className="rounded border border-slate-300 px-2.5 py-1 text-[11px] font-semibold text-slate-700 hover:bg-slate-50 disabled:opacity-50"
                  >
                    去职位页(过验证)
                  </button>
                </>
              )}
              {workerStatus.login_target === "qichacha" && (
                <button
                  type="button"
                  disabled={loginActionBusy}
                  onClick={() =>
                    void dispatchViewerAction({
                      action: "goto",
                      url: "https://www.qcc.com/web/login",
                    })
                  }
                  className="rounded border border-slate-300 px-2.5 py-1 text-[11px] font-semibold text-slate-700 hover:bg-slate-50 disabled:opacity-50"
                >
                  企查查登录页
                </button>
              )}
              <button
                type="button"
                disabled={loginActionBusy}
                onClick={() => void dispatchViewerAction({ action: "reload" })}
                className="rounded border border-slate-300 px-2.5 py-1 text-[11px] font-semibold text-slate-700 hover:bg-slate-50 disabled:opacity-50"
              >
                刷新画面
              </button>
              <button
                type="button"
                onClick={() => void handleCloseLogin()}
                className="rounded bg-indigo-600 px-3 py-1 text-[11px] font-semibold text-white hover:bg-indigo-700"
              >
                完成并关闭登录窗
              </button>
            </div>
          </div>

          <div className="overflow-hidden rounded-lg border border-slate-300 bg-slate-900">
            {workerStatus.login_has_screenshot ? (
              <img
                ref={loginImgRef}
                src={`/api/boss/worker/login-screen?t=${frameTick}`}
                alt="后台浏览器实时画面"
                draggable={false}
                onDragStart={(e) => e.preventDefault()}
                onMouseDown={handleViewerMouseDown}
                onMouseUp={handleViewerMouseUp}
                className="w-full max-h-[540px] object-contain cursor-crosshair select-none mx-auto block"
              />
            ) : (
              <div className="flex h-64 items-center justify-center text-xs text-slate-300">
                正在初始化浏览器页面并捕获实时画面，请稍候 1~2 秒...
              </div>
            )}
          </div>

          {/* Chrome 扩展侧边栏连接状态与今日真实投递配额卡片 */}
          <div className="flex flex-wrap items-center gap-2">
            <input
              placeholder="如需输入手机号/账号密码/短信验证码，请先在画面点中输入框再在此发送文字"
              className="flex-1 min-w-[240px] rounded-lg border border-slate-300 px-3 py-1.5 text-xs"
              value={loginInputText}
              onChange={(e) => setLoginInputText(e.target.value)}
              onKeyDown={(e) => {
                if (e.key === "Enter" && !e.nativeEvent.isComposing && loginInputText) {
                  e.preventDefault();
                  const text = loginInputText;
                  setLoginInputText("");
                  void dispatchViewerAction({ action: "type", text });
                }
              }}
            />
            <button
              type="button"
              disabled={loginActionBusy || !loginInputText}
              onClick={() => {
                const text = loginInputText;
                setLoginInputText("");
                void dispatchViewerAction({ action: "type", text });
              }}
              className="rounded-lg bg-slate-900 px-3 py-1.5 text-xs font-semibold text-white disabled:opacity-40"
            >
              发送文字
            </button>
            <button
              type="button"
              disabled={loginActionBusy}
              onClick={() => void dispatchViewerAction({ action: "press", key: "Enter" })}
              className="rounded-lg border border-slate-300 px-2.5 py-1.5 text-xs font-semibold text-slate-700"
            >
              回车
            </button>
            <button
              type="button"
              disabled={loginActionBusy}
              onClick={() => void dispatchViewerAction({ action: "press", key: "Backspace" })}
              className="rounded-lg border border-slate-300 px-2.5 py-1.5 text-xs font-semibold text-slate-700"
            >
              退格
            </button>
          </div>
        </section>
      )}

      {/* 候选岗位企业核查审核表与批量投递面板（支持一键仅选有参保企业、微调招呼语与拉黑） */}
      <section className="rounded-xl border border-slate-200 bg-white p-5 space-y-4">
        <div className="flex flex-wrap items-center justify-between gap-3">
          <div>
            <h2 className="text-base font-bold">
              候选岗位工商背调面板（{candidates.length} 条）
            </h2>
            <p className="text-[11px] text-slate-500">
              先核对参保人数、认缴/实缴资本与成立年限，勾选意向公司后统一触发自动打招呼并同步至投递看板；在 Chrome 扩展侧边栏中抓取与投递也会实时同步到这里。
            </p>
          </div>

          {/* Chrome 扩展侧边栏连接状态与今日真实投递配额卡片 */}
          <div className="flex flex-wrap items-center gap-2">
            <button
              type="button"
              onClick={() => void refreshOperationalData()}
              className="rounded border border-indigo-200 bg-indigo-50 px-2.5 py-1.5 text-xs font-semibold text-indigo-700 hover:bg-indigo-100"
            >
              刷新候选列表
            </button>
            <button
              type="button"
              disabled={deliverableCandidates.length === 0}
              onClick={() => setSelectedIds(deliverableCandidates.map((c) => c.id))}
              className="rounded border border-slate-300 px-2.5 py-1.5 text-xs font-semibold text-slate-700 disabled:opacity-40"
            >
              全选待投
            </button>
            <button
              type="button"
              disabled={deliverableCandidates.length === 0}
              onClick={() =>
                setSelectedIds(
                  deliverableCandidates
                    .filter((c) => (c.company_profile?.insured_count_num ?? 0) > 0)
                    .map((c) => c.id)
                )
              }
              className="rounded border border-emerald-300 bg-emerald-50 px-2.5 py-1.5 text-xs font-semibold text-emerald-700 disabled:opacity-40"
            >
              仅选有参保(&gt;0人)
            </button>
            <button
              type="button"
              disabled={selectedIds.length === 0}
              onClick={() => setSelectedIds([])}
              className="rounded border border-slate-300 px-2.5 py-1.5 text-xs font-semibold text-slate-700 disabled:opacity-40"
            >
              取消全选
            </button>
            <button
              type="button"
              disabled={selectedIds.length === 0 || isWorkerBusy || loginOpen || submittingAction}
              onClick={() => void handleBatchDeliver()}
              className={`rounded-lg px-4 py-1.5 text-xs font-semibold text-white disabled:opacity-40 ${
                cfg.dry_run
                  ? "bg-amber-600 hover:bg-amber-700"
                  : "bg-emerald-600 hover:bg-emerald-700"
              }`}
            >
              {cfg.dry_run
                ? `Dry-Run 演练选中 (${selectedIds.length})`
                : `批量投递选中岗位 (${selectedIds.length})`}
            </button>
            <button
              type="button"
              disabled={candidates.length === 0 || isWorkerBusy}
              onClick={() => void handleClearPendingCandidates()}
              className="rounded border border-slate-300 px-2.5 py-1.5 text-xs text-slate-600 hover:bg-slate-50 disabled:opacity-40"
            >
              清空待处理
            </button>
          </div>
        </div>

        {candidates.length === 0 ? (
          <div className="rounded-lg border border-dashed border-slate-200 p-6 text-center text-xs text-slate-500">
            暂无待审核候选岗位。点击上方「后台获取 {cfg.batch_size} 家候选并查工商」开始自动搜索与企业工商背调。
          </div>
        ) : (
          <div className="overflow-x-auto">
            <table className="w-full text-left text-xs">
              <thead className="border-b border-slate-200 text-slate-500">
                <tr>
                  <th className="py-2 pr-2 w-8">选</th>
                  <th className="py-2 pr-3 min-w-[200px]">岗位与匹配</th>
                  <th className="py-2 pr-3 min-w-[260px]">公司工商背调（{lookupProviderLabel}）</th>
                  <th className="py-2 pr-3 min-w-[240px]">待发送招呼语（可微调）</th>
                  <th className="py-2 text-right min-w-[110px]">状态 / 操作</th>
                </tr>
              </thead>
              <tbody className="divide-y divide-slate-100 align-top">
                {candidates.map((cand) => {
                  const prof = cand.company_profile;
                  const canSelect = isDeliverableCandidate(cand);
                  const checked = selectedIds.includes(cand.id);
                  const statusMeta = CANDIDATE_STATUS_META[cand.status] ?? {
                    label: cand.status,
                    cls: "bg-slate-100 text-slate-600 border-slate-200",
                  };
                  const greetingVal = draftGreetings[cand.id] ?? cand.greeting_text;
                  const yearsText =
                    prof?.operating_years !== null && prof?.operating_years !== undefined
                      ? `${prof.operating_years} 年${prof.established_date ? `（${prof.established_date}）` : ""}`
                      : prof?.established_date || "未知";

                  return (
                    <tr key={cand.id} className={checked ? "bg-indigo-50/20" : ""}>
                      <td className="py-3 pr-2">
                        <input
                          type="checkbox"
                          aria-label={`选择 ${cand.company} ${cand.title}`}
                          disabled={!canSelect}
                          checked={checked}
                          onChange={(e) => {
                            if (e.target.checked) {
                              setSelectedIds((prev) => [...prev, cand.id]);
                            } else {
                              setSelectedIds((prev) => prev.filter((id) => id !== cand.id));
                            }
                          }}
                        />
                      </td>
                      <td className="py-3 pr-3 space-y-1">
                        <div className="font-bold text-slate-900">
                          {cand.url ? (
                            <a
                              href={cand.url}
                              target="_blank"
                              rel="noreferrer"
                              className="hover:text-indigo-600 hover:underline"
                            >
                              {cand.title} ↗
                            </a>
                          ) : (
                            cand.title
                          )}
                        </div>
                        <div className="flex flex-wrap items-center gap-1.5 text-[11px] text-slate-600">
                          {cand.salary_range && (
                            <span className="font-semibold text-rose-600">{cand.salary_range}</span>
                          )}
                          {cand.city && <span>{cand.city}</span>}
                          {(cand.hr_name || cand.hr_active_text) && (
                            <span>
                              HR：{cand.hr_name || "招聘者"}
                              {cand.hr_active_text ? ` (${cand.hr_active_text})` : ""}
                            </span>
                          )}
                        </div>
                        <div className="flex flex-wrap items-center gap-1.5">
                          <span className="rounded-full bg-indigo-50 px-2 py-0.5 text-[11px] font-semibold text-indigo-700">
                            {cand.match_score !== null ? `${cand.match_score} 分` : "免AI直投"}
                          </span>
                          {cand.missing_keywords.length > 0 && (
                            <span className="text-[11px] text-slate-500">
                              缺：{cand.missing_keywords.slice(0, 3).join("/")}
                            </span>
                          )}
                        </div>
                      </td>

                      <td className="py-3 pr-3 space-y-1.5">
                        <div className="flex flex-wrap items-center gap-1.5">
                          <span className="font-bold text-slate-900">
                            {prof?.legal_name || cand.company_full_name || cand.company}
                          </span>
                          {prof?.legal_name && prof.legal_name !== cand.company && (
                            <span className="text-[11px] text-slate-400">({cand.company})</span>
                          )}
                          {prof?.company_url && (
                            <a
                              href={prof.company_url}
                              target="_blank"
                              rel="noreferrer"
                              className="text-[11px] font-semibold text-indigo-600 hover:underline"
                            >
                              核查详情 ↗
                            </a>
                          )}
                        </div>

                        {prof ? (
                          <div className="space-y-1 text-[11px]">
                            <div className="flex flex-wrap items-center gap-1.5">
                              <span
                                className={`inline-flex rounded border px-1.5 py-0.5 font-semibold ${insuredBadgeClass(
                                  prof.insured_count_num,
                                  prof.insured_count
                                )}`}
                              >
                                参保：{prof.insured_count || "未公示"}
                              </span>
                              <span className="rounded bg-slate-100 px-1.5 py-0.5 text-slate-700">
                                成立：{yearsText}
                              </span>
                              {prof.operating_status && (
                                <span className="rounded bg-slate-100 px-1.5 py-0.5 text-slate-700">
                                  {prof.operating_status}
                                </span>
                              )}
                            </div>
                            <div className="text-slate-600">
                              认缴：{prof.registered_capital || "未知"} · 实缴：
                              {prof.paid_in_capital || "未公示"}
                            </div>
                            {prof.raw_note && (
                              <div className="text-amber-700">{prof.raw_note}</div>
                            )}
                          </div>
                        ) : (
                          <div className="text-[11px] text-slate-400">
                            尚未核查工商信息
                            <button
                              type="button"
                              disabled={isWorkerBusy || loginOpen}
                              onClick={() => void handleEnrichBatch([cand.id])}
                              className="ml-2 text-indigo-600 hover:underline disabled:opacity-40"
                            >
                              立即查这家
                            </button>
                          </div>
                        )}
                      </td>

                      <td className="py-3 pr-3">
                        <textarea
                          rows={2}
                          disabled={!canSelect}
                          className="w-full rounded-lg border border-slate-200 px-2.5 py-1.5 text-[11px] text-slate-700 disabled:bg-slate-50"
                          value={greetingVal}
                          onChange={(e) =>
                            setDraftGreetings((prev) => ({ ...prev, [cand.id]: e.target.value }))
                          }
                        />
                        {cand.error_message && (
                          <div className="mt-1 text-[11px] text-red-600">{cand.error_message}</div>
                        )}
                      </td>

                      <td className="py-3 text-right space-y-1.5">
                        <div>
                          <span
                            className={`inline-flex rounded border px-2 py-0.5 text-[11px] font-semibold ${statusMeta.cls}`}
                          >
                            {statusMeta.label}
                          </span>
                        </div>
                        {canSelect && (
                          <div className="flex justify-end gap-1.5">
                            <button
                              type="button"
                              onClick={() => void handleCandidateQuickAction(cand, "blacklist")}
                              className="rounded border border-rose-200 bg-rose-50 px-2 py-0.5 text-[11px] font-semibold text-rose-700 hover:bg-rose-100"
                            >
                              拉黑公司
                            </button>
                            <button
                              type="button"
                              onClick={() => void handleCandidateQuickAction(cand, "skip")}
                              className="rounded border border-slate-200 px-2 py-0.5 text-[11px] text-slate-600 hover:bg-slate-50"
                            >
                              跳过
                            </button>
                          </div>
                        )}
                      </td>
                    </tr>
                  );
                })}
              </tbody>
            </table>
          </div>
        )}
      </section>

      <div className="grid grid-cols-1 gap-6 lg:grid-cols-5">
        {/* 左侧（3列）：投递策略、城市/关键词过滤条件与风控配置表单 */}
        <form
          onSubmit={(e) => void handleSaveConfig(e)}
          className="lg:col-span-3 rounded-xl border border-slate-200 bg-white p-5 space-y-4"
        >
          <div className="flex items-center justify-between">
            <h2 className="text-base font-bold">投递策略、筛选条件与风控配置</h2>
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
                <option value="confirm">先审后投（拉取候选并背调后勾选发送）</option>
                <option value="auto">托管自动（侧边栏连续流模式）</option>
              </select>
            </div>
          </div>

          {/* AI 匹配评估开关与分数门槛滑块 */}
          <div className="rounded-lg border border-slate-200 bg-slate-50 p-3 space-y-2">
            <div className="flex flex-wrap items-center justify-between gap-2">
              <label className="flex items-center gap-2 text-xs font-semibold text-slate-800">
                <input
                  type="checkbox"
                  checked={cfg.ai_match_enabled}
                  onChange={(e) => setCfg({ ...cfg, ai_match_enabled: e.target.checked })}
                />
                开启 AI 匹配评估与定制招呼语生成（关闭后将按关键词与城市直投）
              </label>
              <span className="text-[11px] font-semibold text-indigo-700">
                {cfg.ai_match_enabled ? `阈值 ${cfg.score_threshold} 分` : "已关闭 AI 评分门槛"}
              </span>
            </div>
            <input
              type="range"
              min={0}
              max={100}
              disabled={!cfg.ai_match_enabled}
              aria-label="AI 匹配阈值滑块"
              className="w-full disabled:opacity-40"
              value={cfg.score_threshold}
              onChange={(e) => setCfg({ ...cfg, score_threshold: Number(e.target.value) })}
            />
          </div>

          {/* 目标城市 / 地区快捷点选与自定义标签过滤 */}
          <div>
            <label className="block text-xs font-semibold text-slate-600 mb-1">
              目标城市 / 地区过滤（留空或选「全国」表示不限城市）
            </label>
            <div className="flex flex-wrap gap-1.5 mb-2">
              {(supportedCities.length > 0
                ? supportedCities.slice(0, 12).map((c) => c.name)
                : QUICK_CITIES
              ).map((city) => {
                const active = cfg.target_cities.includes(city);
                return (
                  <button
                    key={city}
                    type="button"
                    onClick={() => toggleQuickCity(city)}
                    className={`rounded-full px-2.5 py-1 text-xs font-medium border ${
                      active
                        ? "border-indigo-500 bg-indigo-50 text-indigo-700"
                        : "border-slate-200 bg-white text-slate-600 hover:bg-slate-50"
                    }`}
                  >
                    {city}
                  </button>
                );
              })}
            </div>
            {cfg.target_cities.length > 0 && (
              <div className="flex flex-wrap gap-1.5 mb-2">
                {cfg.target_cities.map((city) => (
                  <span
                    key={city}
                    className="inline-flex items-center gap-1 rounded-full bg-indigo-50 px-2.5 py-1 text-xs font-medium text-indigo-700"
                  >
                    {city}
                    <button
                      type="button"
                      aria-label={`移除城市 ${city}`}
                      onClick={() =>
                        setCfg({
                          ...cfg,
                          target_cities: cfg.target_cities.filter((item) => item !== city),
                        })
                      }
                    >
                      ×
                    </button>
                  </span>
                ))}
              </div>
            )}
            <div className="flex gap-2">
              <input
                placeholder="输入其他城市名（如 厦门、苏州）"
                className="flex-1 rounded-lg border border-slate-300 px-3 py-1.5 text-xs"
                value={newTargetCity}
                onChange={(e) => setNewTargetCity(e.target.value)}
                onKeyDown={(e) => {
                  if (e.key === "Enter" && !e.nativeEvent.isComposing) {
                    e.preventDefault();
                    appendUniqueTag("target_cities", newTargetCity, () => setNewTargetCity(""));
                  }
                }}
              />
              <button
                type="button"
                onClick={() =>
                  appendUniqueTag("target_cities", newTargetCity, () => setNewTargetCity(""))
                }
                className="rounded-lg border border-slate-300 px-3 py-1.5 text-xs font-semibold"
              >
                添加城市
              </button>
            </div>
          </div>

          {/* 岗位关键词白名单（支持任一命中/全部命中切换） */}
          <div>
            <div className="flex items-center justify-between mb-1">
              <label className="text-xs font-semibold text-slate-600">
                岗位关键词白名单（搜索及筛选必须命中的词，如 Java、AI）
              </label>
              <select
                aria-label="关键词匹配方式"
                className="rounded border border-slate-300 px-2 py-0.5 text-[11px]"
                value={cfg.include_match_mode}
                onChange={(e) =>
                  setCfg({ ...cfg, include_match_mode: e.target.value as "any" | "all" })
                }
              >
                <option value="any">命中任一关键词即可</option>
                <option value="all">需同时命中全部关键词</option>
              </select>
            </div>
            <div className="flex flex-wrap gap-1.5 mb-2">
              {cfg.include_keywords.map((kw) => (
                <span
                  key={kw}
                  className="inline-flex items-center gap-1 rounded-full bg-emerald-50 px-2.5 py-1 text-xs font-medium text-emerald-700"
                >
                  {kw}
                  <button
                    type="button"
                    aria-label={`移除白名单 ${kw}`}
                    onClick={() =>
                      setCfg({
                        ...cfg,
                        include_keywords: cfg.include_keywords.filter((item) => item !== kw),
                      })
                    }
                    className="text-emerald-600 hover:text-emerald-900"
                  >
                    ×
                  </button>
                </span>
              ))}
            </div>
            <div className="flex gap-2">
              <input
                placeholder="新增白名单关键词（如 Java、AI、Agent）"
                className="flex-1 rounded-lg border border-slate-300 px-3 py-1.5 text-xs"
                value={newIncludeKw}
                onChange={(e) => setNewIncludeKw(e.target.value)}
                onKeyDown={(e) => {
                  if (e.key === "Enter" && !e.nativeEvent.isComposing) {
                    e.preventDefault();
                    appendUniqueTag("include_keywords", newIncludeKw, () => setNewIncludeKw(""));
                  }
                }}
              />
              <button
                type="button"
                onClick={() =>
                  appendUniqueTag("include_keywords", newIncludeKw, () => setNewIncludeKw(""))
                }
                className="rounded-lg border border-slate-300 px-3 py-1.5 text-xs font-semibold"
              >
                添加关键词
              </button>
            </div>
          </div>

          {/* 拉取批次大小、工商数据源、随机间隔与每日安全上限配置 */}
          <div className="grid grid-cols-2 gap-4 sm:grid-cols-5">
            <div>
              <label className="block text-xs font-semibold text-slate-600 mb-1">每次拉取数</label>
              <input
                type="number"
                min={1}
                max={30}
                className="w-full rounded-lg border border-slate-300 px-3 py-1.5 text-xs"
                value={cfg.batch_size}
                onChange={(e) => setCfg({ ...cfg, batch_size: Number(e.target.value) })}
              />
            </div>
            <div>
              <label className="block text-xs font-semibold text-slate-600 mb-1">工商数据源</label>
              <select
                aria-label="工商数据源"
                className="w-full rounded-lg border border-slate-300 px-2 py-1.5 text-xs"
                value={cfg.company_lookup_provider}
                onChange={(e) =>
                  setCfg({
                    ...cfg,
                    company_lookup_provider: e.target.value as "qichacha" | "aiqicha",
                  })
                }
              >
                <option value="qichacha">企查查 (qcc.com)</option>
                <option value="aiqicha">爱企查 (百度)</option>
              </select>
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

          <div className="grid grid-cols-1 gap-2 sm:grid-cols-3 text-xs text-slate-700">
            <label className="flex items-center gap-2 rounded-lg border border-slate-200 px-3 py-2">
              <input
                type="checkbox"
                checked={cfg.company_lookup_enabled}
                onChange={(e) => setCfg({ ...cfg, company_lookup_enabled: e.target.checked })}
              />
              获取时自动查工商参保
            </label>
            <label className="flex items-center gap-2 rounded-lg border border-slate-200 px-3 py-2">
              <input
                type="checkbox"
                checked={cfg.send_resume_image}
                onChange={(e) => setCfg({ ...cfg, send_resume_image: e.target.checked })}
              />
              支持时自动附发简历长图
            </label>
            <label className="flex items-center gap-2 rounded-lg border border-slate-200 px-3 py-2">
              <input
                type="checkbox"
                checked={cfg.headless_worker}
                onChange={(e) => setCfg({ ...cfg, headless_worker: e.target.checked })}
              />
              后台静默无窗运行
            </label>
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
            <label className="block text-xs font-semibold text-slate-600 mb-1">
              默认招呼语参考模板（支持变量 {"{company}"}、{"{title}"}、{"{city}"}、{"{hr_name}"}）
            </label>
            <textarea
              rows={3}
              className="w-full rounded-lg border border-slate-300 px-3 py-2 text-xs"
              value={cfg.greeting_template}
              onChange={(e) => setCfg({ ...cfg, greeting_template: e.target.value })}
            />
          </div>
        </form>

        {/* 右侧（2列）：Dry-Run 单岗位 JD 规则与招呼语演练模拟器 */}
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
                    setSimCity(picked.city || "");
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
            <div className="grid grid-cols-2 gap-2">
              <input
                placeholder="模拟城市（如 福州·鼓楼区）"
                className="rounded-lg border border-slate-300 px-3 py-1.5 text-xs"
                value={simCity}
                onChange={(e) => setSimCity(e.target.value)}
              />
              <input
                placeholder="HR 活跃状态（如 刚刚活跃 / 半年前活跃）"
                className="rounded-lg border border-slate-300 px-3 py-1.5 text-xs"
                value={simHrActive}
                onChange={(e) => setSimHrActive(e.target.value)}
              />
            </div>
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
                  {simResult.ai_skipped ? "免AI直投" : `${simResult.match_score} 分`}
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

      {/* 底部：最近投递、演练与风控审计日志表 */}
      <section className="rounded-xl border border-slate-200 bg-white p-5">
        <h2 className="mb-3 text-base font-bold">最近投递、演练与风控审计日志</h2>
        {logs.length === 0 ? (
          <div className="text-xs text-slate-500">暂无记录，使用后台获取/批量投递或上方 Dry-Run 模拟器后将自动留痕。</div>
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
