// Side Panel 侧边栏主控脚本：负责策略配置同步、Boss 职位批量抓取、并发工商核查、批量 AI 评分、自动投递调度及 Cookie 同步
const API_BASE = "http://127.0.0.1:8000";
// 后台工商核查标签页最大并发数（控制在 2 以内以降低企查查/爱企查风控概率）
const LOOKUP_CONCURRENCY = 2;
const { computeSafeDelayMs, decodeBossSalary: _decodeSalary } = window.OfferPilotSelectors;

/**
 * 薪资字体反爬解码封装
 */
function decodeBossSalary(raw) {
  if (typeof _decodeSalary === "function") return _decodeSalary(raw);
  if (!raw) return "";
  let out = "";
  for (const ch of String(raw)) {
    const code = ch.codePointAt(0);
    out += code >= 0xe031 && code <= 0xe03a ? String(code - 0xe031) : ch;
  }
  return out.trim();
}

/**
 * 生成用于工商池去重与合并的公司归一化 Key（统一括号、去空白、转小写）
 */
function normalizeCompanyKey(name) {
  return String(name || "")
    .replace(/（/g, "(")
    .replace(/）/g, ")")
    .replace(/\s+/g, "")
    .trim()
    .toLowerCase();
}

// 侧边栏全局运行态：管理候选池、选中集合、批量/单步任务互斥锁与风控熔断状态
const state = {
  config: null,
  versions: [],
  cities: [],
  candidates: [],
  selectedCandidateIds: new Set(),
  draftGreetings: {},
  scannedJobs: [],
  cursor: 0,
  running: false,
  batchRunning: false,
  cancelBatch: false,
  pausedByRisk: false,
  autoTimerId: null,
  busy: false,
  currentEval: null,
  currentRawJob: null,
  pendingLookupTabId: null,
};

// 缓存侧边栏 DOM 控件引用
const els = {
  backendBadge: document.getElementById("backendBadge"),
  riskBanner: document.getElementById("riskBanner"),
  riskReason: document.getElementById("riskReason"),
  resumeRiskBtn: document.getElementById("resumeRiskBtn"),
  lookupAlertBox: document.getElementById("lookupAlertBox"),
  lookupAlertText: document.getElementById("lookupAlertText"),
  openLookupTabBtn: document.getElementById("openLookupTabBtn"),
  resumeEnrichBtn: document.getElementById("resumeEnrichBtn"),
  resumeSelect: document.getElementById("resumeSelect"),
  imageReadyBadge: document.getElementById("imageReadyBadge"),
  exportPngBtn: document.getElementById("exportPngBtn"),
  sendResumeImageToggle: document.getElementById("sendResumeImageToggle"),
  cityInput: document.getElementById("cityInput"),
  includeKeywordsInput: document.getElementById("includeKeywordsInput"),
  includeMatchModeSelect: document.getElementById("includeMatchModeSelect"),
  batchSizeInput: document.getElementById("batchSizeInput"),
  lookupProviderSelect: document.getElementById("lookupProviderSelect"),
  scoreThresholdInput: document.getElementById("scoreThresholdInput"),
  aiMatchToggle: document.getElementById("aiMatchToggle"),
  companyLookupToggle: document.getElementById("companyLookupToggle"),
  modeSelect: document.getElementById("modeSelect"),
  dryRunToggle: document.getElementById("dryRunToggle"),
  useDefaultGreetingToggle: document.getElementById("useDefaultGreetingToggle"),
  quotaText: document.getElementById("quotaText"),
  thresholdText: document.getElementById("thresholdText"),
  saveStrategyBtn: document.getElementById("saveStrategyBtn"),
  fetchBatchBtn: document.getElementById("fetchBatchBtn"),
  fetchCurrentPageBtn: document.getElementById("fetchCurrentPageBtn"),
  enrichBatchBtn: document.getElementById("enrichBatchBtn"),
  stopBatchBtn: document.getElementById("stopBatchBtn"),
  batchProgressText: document.getElementById("batchProgressText"),
  candidateCountBadge: document.getElementById("candidateCountBadge"),
  refreshCandidatesBtn: document.getElementById("refreshCandidatesBtn"),
  selectAllCandidatesBtn: document.getElementById("selectAllCandidatesBtn"),
  selectInsuredCandidatesBtn: document.getElementById("selectInsuredCandidatesBtn"),
  clearSelectionBtn: document.getElementById("clearSelectionBtn"),
  clearCandidatesBtn: document.getElementById("clearCandidatesBtn"),
  batchDeliverBtn: document.getElementById("batchDeliverBtn"),
  candidateList: document.getElementById("candidateList"),
  scanBtn: document.getElementById("scanBtn"),
  startQueueBtn: document.getElementById("startQueueBtn"),
  pauseQueueBtn: document.getElementById("pauseQueueBtn"),
  currentJobCard: document.getElementById("currentJobCard"),
  jobTitle: document.getElementById("jobTitle"),
  jobMeta: document.getElementById("jobMeta"),
  scoreBadge: document.getElementById("scoreBadge"),
  blockReason: document.getElementById("blockReason"),
  missingKeywordsWrap: document.getElementById("missingKeywordsWrap"),
  greetingInput: document.getElementById("greetingInput"),
  skipJobBtn: document.getElementById("skipJobBtn"),
  sendGreetBtn: document.getElementById("sendGreetBtn"),
  logList: document.getElementById("logList"),
  syncBossCookieBtn: document.getElementById("syncBossCookieBtn"),
  syncQccCookieBtn: document.getElementById("syncQccCookieBtn"),
  syncAiqichaCookieBtn: document.getElementById("syncAiqichaCookieBtn"),
  cookieSyncStatus: document.getElementById("cookieSyncStatus"),
};

function sleepMs(ms) {
  return new Promise((resolve) => setTimeout(resolve, ms));
}

/**
 * 可中断休眠：按 400ms 分片等待，一旦用户点击停止或触发风控立即退出等待
 */
async function interruptibleSleep(ms) {
  let remaining = Math.max(0, Number(ms) || 0);
  while (remaining > 0) {
    if (state.cancelBatch || state.pausedByRisk) return;
    const step = Math.min(400, remaining);
    await sleepMs(step);
    remaining -= step;
  }
}

/**
 * 向运行日志列表顶部追加带时间戳的记录（最多保留 40 条）
 */
function appendLog(text) {
  const li = document.createElement("li");
  const ts = new Date().toLocaleTimeString("zh-CN", { hour12: false });
  li.textContent = `[${ts}] ${text}`;
  els.logList.prepend(li);
  while (els.logList.children.length > 40) {
    els.logList.removeChild(els.logList.lastChild);
  }
}

function setBatchProgress(text) {
  if (els.batchProgressText) {
    els.batchProgressText.textContent = text;
  }
}

/**
 * 风控熔断时播放轻量提示音提醒用户处理验证码
 */
function playAlertBeep() {
  try {
    const AudioCtx = window.AudioContext || window.webkitAudioContext;
    if (!AudioCtx) return;
    const ctx = new AudioCtx();
    const osc = ctx.createOscillator();
    const gain = ctx.createGain();
    osc.type = "triangle";
    osc.frequency.value = 720;
    gain.gain.value = 0.08;
    osc.connect(gain);
    gain.connect(ctx.destination);
    osc.start();
    osc.stop(ctx.currentTime + 0.25);
  } catch {
    // Audio playback may be blocked before user gesture.
  }
}

function clearAutoTimer() {
  if (state.autoTimerId !== null) {
    clearTimeout(state.autoTimerId);
    state.autoTimerId = null;
  }
}

function clearCurrentJobCard() {
  state.currentRawJob = null;
  state.currentEval = null;
  els.currentJobCard.classList.add("hidden");
}

function splitInputList(raw) {
  return String(raw || "")
    .split(/[,，、\s]+/)
    .map((s) => s.trim())
    .filter(Boolean);
}

function isDeliverable(cand) {
  return cand && cand.status !== "greeted" && cand.status !== "blacklisted";
}

function updateBatchDeliverButton() {
  if (!els.batchDeliverBtn) return;
  const count = state.candidates.filter(
    (c) => isDeliverable(c) && state.selectedCandidateIds.has(c.id)
  ).length;
  const isDry = Boolean(els.dryRunToggle?.checked);
  els.batchDeliverBtn.textContent = isDry
    ? `2. Dry-Run 演练选中 (${count})`
    : `2. 批量投递选中岗位 (${count})`;
  els.batchDeliverBtn.classList.toggle("dry", isDry);
  els.batchDeliverBtn.disabled =
    count === 0 || state.batchRunning || state.busy || state.pausedByRisk;
}

function updateActionLabels() {
  const isDryRun = els.dryRunToggle.checked;
  const isQuotaExceeded = Boolean(state.currentEval?.quota_exceeded);
  const isDuplicate = Boolean(state.currentEval?.duplicate);
  const blockedRealSend = !isDryRun && (isQuotaExceeded || isDuplicate);

  if (isDryRun) {
    els.sendGreetBtn.textContent = "模拟演练 (不发真实消息)";
  } else if (isQuotaExceeded && isDuplicate) {
    els.sendGreetBtn.textContent = "配额已满/已投重复";
  } else if (isQuotaExceeded) {
    els.sendGreetBtn.textContent = "配额已满（禁止发送）";
  } else if (isDuplicate) {
    els.sendGreetBtn.textContent = "已投重复（禁止发送）";
  } else {
    els.sendGreetBtn.textContent = "发送招呼 (+ 长图)";
  }

  const autoQueueActive = state.running && els.modeSelect.value === "auto";
  els.skipJobBtn.disabled = state.pausedByRisk || state.busy || state.batchRunning || autoQueueActive;
  els.sendGreetBtn.disabled =
    state.pausedByRisk || state.busy || state.batchRunning || autoQueueActive || blockedRealSend;
}

function syncControlsState() {
  const locked = state.pausedByRisk || state.busy || state.batchRunning;
  els.pauseQueueBtn.classList.toggle("hidden", !state.running);
  els.scanBtn.disabled = locked;
  els.startQueueBtn.disabled = locked || state.running;
  if (els.fetchBatchBtn) els.fetchBatchBtn.disabled = locked;
  if (els.fetchCurrentPageBtn) els.fetchCurrentPageBtn.disabled = locked;
  if (els.enrichBatchBtn) {
    els.enrichBatchBtn.disabled = locked || state.candidates.length === 0;
  }
  if (els.stopBatchBtn) {
    els.stopBatchBtn.classList.toggle("hidden", !state.batchRunning);
  }
  if (els.scoreThresholdInput && els.aiMatchToggle) {
    els.scoreThresholdInput.disabled = !els.aiMatchToggle.checked;
  }
  updateBatchDeliverButton();
  updateActionLabels();
}

function stopQueueUI() {
  clearAutoTimer();
  state.running = false;
  syncControlsState();
}

/**
 * 统一本地后端 JSON 请求封装，非 2xx 响应时提取 detail 抛出可读异常
 */
async function apiJson(path, init = {}) {
  const resp = await fetch(`${API_BASE}${path}`, {
    headers: { "Content-Type": "application/json", ...(init.headers || {}) },
    ...init,
  });
  if (!resp.ok) {
    let detail = "";
    try {
      const errBody = await resp.json();
      detail = errBody?.detail ? ` (${errBody.detail})` : "";
    } catch {
      // ignore parse failure
    }
    throw new Error(`HTTP ${resp.status}${detail}`);
  }
  return resp.json();
}

/**
 * 获取当前活跃或首个已打开的 Boss 直聘标签页，用于执行页面脚本操作
 */
async function getActiveBossTab() {
  const tabs = await chrome.tabs.query({ active: true, lastFocusedWindow: true });
  const tab = tabs[0];
  if (tab?.id && /^https:\/\/(www\.)?zhipin\.com\//i.test(tab.url || "")) {
    return tab;
  }
  const bossTabs = await chrome.tabs.query({ url: ["https://www.zhipin.com/*"] });
  if (bossTabs?.length && bossTabs[0]?.id) {
    return bossTabs[0];
  }
  throw new Error("请先打开任意 https://www.zhipin.com Boss直聘网页标签页并保持登录");
}

/**
 * 等待指定标签页加载至 complete 状态，并额外留出 SPA 首屏渲染缓冲
 */
async function waitForTabComplete(tabId, timeoutMs = 15000) {
  if (!chrome.tabs.get && !chrome.tabs.onUpdated) {
    await sleepMs(150);
    return;
  }
  try {
    const existing = await chrome.tabs.get?.(tabId);
    if (existing?.status === "complete") {
      await sleepMs(500);
      return;
    }
  } catch {
    // ignore
  }
  await new Promise((resolve) => {
    let done = false;
    const finish = () => {
      if (done) return;
      done = true;
      if (chrome.tabs.onUpdated?.removeListener) {
        chrome.tabs.onUpdated.removeListener(onUpdated);
      }
      resolve();
    };
    const onUpdated = (updatedId, info) => {
      if (updatedId === tabId && info?.status === "complete") {
        finish();
      }
    };
    if (chrome.tabs.onUpdated?.addListener) {
      chrome.tabs.onUpdated.addListener(onUpdated);
    }
    setTimeout(finish, timeoutMs);
  });
  await sleepMs(600);
}

/**
 * 在页面跳转或异步渲染后轮询向指定标签页发送消息，直到内容脚本就绪且满足 predicate 条件
 * 通过比对 previousUrl 避免在导航完成前误读旧页面的残留脚本响应
 */
async function waitAndSendToTab(
  tabId,
  message,
  { previousUrl = "", maxWaitMs = 9000, stepMs = 180, predicate = null } = {}
) {
  if (previousUrl) {
    await sleepMs(100);
  }
  const maxAttempts = Math.max(5, Math.ceil(maxWaitMs / stepMs));
  const deadline = Date.now() + maxWaitMs;
  let lastRes = null;

  for (let attempt = 0; attempt < maxAttempts && Date.now() < deadline; attempt += 1) {
    if (state.cancelBatch || state.pausedByRisk) return lastRes;
    try {
      const res = await chrome.tabs.sendMessage(tabId, message);
      if (previousUrl && res?.url && res.url === previousUrl && attempt < 10) {
        await sleepMs(stepMs);
        continue;
      }
      lastRes = res;
      if (!predicate || predicate(res)) {
        return res;
      }
    } catch (err) {
      const msg = String(err || "");
      const transient =
        msg.includes("Receiving end does not exist") ||
        msg.includes("Could not establish connection") ||
        msg.includes("message port closed") ||
        msg.includes("Frame with ID");
      if (!transient) throw err;
    }
    if (attempt + 1 < maxAttempts) {
      await sleepMs(stepMs);
    }
  }
  if (lastRes !== null) return lastRes;
  throw new Error("等待页面脚本响应超时，请确认网页加载正常或按 F5 刷新后再试");
}

/**
 * 向目标标签页发送单次消息并在内容脚本尚未注入就绪时自动重试
 */
async function sendToTabWithRetry(tabId, message, retries = 4) {
  for (let attempt = 0; attempt <= retries; attempt += 1) {
    try {
      return await chrome.tabs.sendMessage(tabId, message);
    } catch (err) {
      const msg = String(err || "");
      const disconnected =
        msg.includes("Receiving end does not exist") ||
        msg.includes("Could not establish connection");
      if (!disconnected) throw err;
      if (attempt < retries) {
        await sleepMs(450);
      } else {
        throw new Error("请先刷新当前 Boss/工商网页（按 F5）以重新加载扩展脚本后再试");
      }
    }
  }
  return null;
}

async function sendToActiveTab(message) {
  const tab = await getActiveBossTab();
  return sendToTabWithRetry(tab.id, message, 1);
}

function refreshResumeImageBadge(imageReadyHint = null) {
  const selectedId = Number(els.resumeSelect.value);
  const ver = state.versions.find((v) => v.id === selectedId);
  if (!ver) {
    els.imageReadyBadge.textContent = "请先在工作台上传简历";
    els.exportPngBtn.classList.add("hidden");
    return;
  }
  const matchedEvalHint =
    imageReadyHint !== null
      ? imageReadyHint
      : state.currentEval && state.currentEval.resume_version_id === selectedId
        ? state.currentEval.resume_image_ready
        : null;
  const isReady = Boolean(ver.exported_image_url) || matchedEvalHint === true;
  if (isReady) {
    if (matchedEvalHint === true && !ver.exported_image_url) {
      ver.exported_image_url = `/api/resume/versions/${ver.id}/download/png`;
    }
    els.imageReadyBadge.textContent = "高清长图已就绪";
    els.exportPngBtn.classList.add("hidden");
  } else {
    els.imageReadyBadge.textContent = "未生成 PNG 长图";
    els.exportPngBtn.classList.remove("hidden");
  }
}

function syncCityChipHighlights() {
  if (typeof document.querySelectorAll !== "function") return;
  const activeCities = splitInputList(els.cityInput?.value || "");
  document.querySelectorAll(".sp-city-chip").forEach((btn) => {
    const cityName = btn.getAttribute("data-city");
    btn.classList.toggle("active", Boolean(cityName && activeCities.includes(cityName)));
  });
}

function syncStrategyInputsFromConfig(config) {
  if (!config) return;
  els.modeSelect.value = config.mode || "confirm";
  els.dryRunToggle.checked = Boolean(config.dry_run);
  els.quotaText.textContent = `今日真实打招呼：${config.daily_sent_count} / ${config.daily_limit}`;
  const aiEnabled = config.ai_match_enabled !== false;
  els.thresholdText.textContent = aiEnabled ? `阈值 ≥ ${config.score_threshold} 分` : "免AI直投";

  if (els.cityInput) els.cityInput.value = (config.target_cities || []).join(", ");
  if (els.includeKeywordsInput) {
    els.includeKeywordsInput.value = (config.include_keywords || []).join(", ");
  }
  if (els.includeMatchModeSelect) {
    els.includeMatchModeSelect.value = config.include_match_mode || "any";
  }
  if (els.batchSizeInput) els.batchSizeInput.value = String(config.batch_size || 10);
  if (els.lookupProviderSelect) {
    els.lookupProviderSelect.value = config.company_lookup_provider || "qichacha";
  }
  if (els.scoreThresholdInput) {
    els.scoreThresholdInput.value = String(config.score_threshold ?? 75);
  }
  if (els.aiMatchToggle) els.aiMatchToggle.checked = aiEnabled;
  if (els.companyLookupToggle) {
    els.companyLookupToggle.checked = config.company_lookup_enabled !== false;
  }
  if (els.sendResumeImageToggle) {
    els.sendResumeImageToggle.checked = config.send_resume_image !== false;
  }
  syncCityChipHighlights();
}

/**
 * 将侧边栏上的策略表单配置（默认简历、模式、城市、关键词、AI 阈值、工商源等）持久化到后端
 */
async function saveStrategyFromPanel() {
  const payload = {
    default_resume_version_id: Number(els.resumeSelect.value) || null,
    clear_default_resume: !(Number(els.resumeSelect.value) > 0),
    mode: els.modeSelect.value || "confirm",
    dry_run: Boolean(els.dryRunToggle.checked),
  };
  if (els.cityInput) payload.target_cities = splitInputList(els.cityInput.value);
  if (els.includeKeywordsInput) {
    payload.include_keywords = splitInputList(els.includeKeywordsInput.value);
  }
  if (els.includeMatchModeSelect) payload.include_match_mode = els.includeMatchModeSelect.value;
  if (els.aiMatchToggle) payload.ai_match_enabled = Boolean(els.aiMatchToggle.checked);
  if (els.companyLookupToggle) {
    payload.company_lookup_enabled = Boolean(els.companyLookupToggle.checked);
  }
  if (els.lookupProviderSelect) {
    payload.company_lookup_provider = els.lookupProviderSelect.value;
  }
  if (els.sendResumeImageToggle) {
    payload.send_resume_image = Boolean(els.sendResumeImageToggle.checked);
  }
  if (els.batchSizeInput) {
    payload.batch_size = Math.max(1, Math.min(30, Number(els.batchSizeInput.value) || 10));
  }
  if (els.scoreThresholdInput) {
    payload.score_threshold = Math.max(0, Math.min(100, Number(els.scoreThresholdInput.value) || 75));
  }

  const updated = await apiJson("/api/boss/config", {
    method: "PUT",
    body: JSON.stringify(payload),
  });
  state.config = updated;
  syncStrategyInputsFromConfig(updated);
  syncControlsState();
  return updated;
}

function getInsuredPillMeta(profile) {
  if (!profile) return { text: "参保：未查", cls: "" };
  const num = profile.insured_count_num;
  const label = profile.insured_count || "未公示";
  if (num === 0) return { text: `参保：${label}`, cls: "danger" };
  if (typeof num === "number" && num > 0 && num < 20) return { text: `参保：${label}`, cls: "warn" };
  if (typeof num === "number" && num >= 20) return { text: `参保：${label}`, cls: "ok" };
  return { text: `参保：${label}`, cls: "" };
}

function getCandidateStatusMeta(status) {
  const map = {
    pending: { text: "待选", cls: "" },
    greeted: { text: "已打招呼", cls: "ok" },
    dry_run: { text: "演练完成", cls: "ok" },
    skipped: { text: "已跳过", cls: "" },
    blacklisted: { text: "已拉黑", cls: "danger" },
    failed: { text: "失败", cls: "danger" },
  };
  return map[status] || { text: status, cls: "" };
}

/**
 * 渲染待审核候选岗位卡片列表（含勾选状态、AI 匹配分数、工商参保/注册资本徽章、可编辑招呼语与快捷操作）
 */
function renderCandidatesList() {
  if (els.candidateCountBadge) {
    els.candidateCountBadge.textContent = String(state.candidates.length);
  }
  if (!els.candidateList) return;
  els.candidateList.innerHTML = "";

  if (state.candidates.length === 0) {
    const empty = document.createElement("div");
    empty.className = "sp-empty";
    empty.textContent = "暂无待审核候选岗位，点击上方「抓 10 家并查工商」开始自动获取。";
    els.candidateList.appendChild(empty);
    updateBatchDeliverButton();
    return;
  }

  state.candidates.forEach((cand) => {
    const deliverable = isDeliverable(cand);
    const checked = deliverable && state.selectedCandidateIds.has(cand.id);
    const item = document.createElement("div");
    item.className = `sp-cand-item${checked ? " selected" : ""}`;

    // Top row: checkbox + title + score + status
    const top = document.createElement("div");
    top.className = "sp-cand-top";

    const cb = document.createElement("input");
    cb.type = "checkbox";
    cb.disabled = !deliverable;
    cb.checked = checked;
    cb.setAttribute?.("data-cand-id", String(cand.id));
    cb.addEventListener("change", (ev) => {
      if (ev.target.checked) state.selectedCandidateIds.add(cand.id);
      else state.selectedCandidateIds.delete(cand.id);
      item.classList.toggle("selected", ev.target.checked);
      updateBatchDeliverButton();
    });

    const titleWrap = document.createElement("div");
    titleWrap.className = "sp-cand-title-wrap";

    const titleEl = document.createElement(cand.url ? "a" : "span");
    titleEl.className = "sp-cand-title";
    titleEl.textContent = cand.title;
    if (cand.url) {
      titleEl.href = cand.url;
      titleEl.target = "_blank";
      titleEl.rel = "noreferrer";
    }

    const metaEl = document.createElement("div");
    metaEl.className = "sp-cand-meta";
    const salaryText = decodeBossSalary(cand.salary_range || "");
    const metaParts = [cand.city, cand.hr_active_text].filter(Boolean);
    if (salaryText) {
      const salEl = document.createElement("span");
      salEl.className = "sp-cand-salary";
      salEl.textContent = salaryText;
      metaEl.appendChild(salEl);
      if (metaParts.length > 0) {
        const restEl = document.createElement("span");
        restEl.textContent = ` · ${metaParts.join(" · ")}`;
        metaEl.appendChild(restEl);
      }
    } else {
      metaEl.textContent = metaParts.join(" · ");
    }

    titleWrap.appendChild(titleEl);
    titleWrap.appendChild(metaEl);

    const statusMeta = getCandidateStatusMeta(cand.status);
    const statusPill = document.createElement("span");
    statusPill.className = `sp-pill ${statusMeta.cls}`;
    if (cand.match_score !== null && cand.match_score !== undefined) {
      statusPill.textContent = `${cand.match_score}分 · ${statusMeta.text}`;
    } else if (cand.evaluation_reason === "AI 评估排队中...") {
      statusPill.textContent = "AI评估中...";
    } else {
      statusPill.textContent = `免AI · ${statusMeta.text}`;
    }

    top.appendChild(cb);
    top.appendChild(titleWrap);
    top.appendChild(statusPill);
    item.appendChild(top);

    // Company + Qichacha/Aiqicha info
    const compBox = document.createElement("div");
    compBox.className = "sp-cand-company";
    const prof = cand.company_profile;
    const compName = document.createElement("div");
    compName.className = "sp-cand-company-name";
    compName.textContent = prof?.legal_name || cand.company_full_name || cand.company;
    if (prof?.company_url) {
      const link = document.createElement("a");
      link.href = prof.company_url;
      link.target = "_blank";
      link.rel = "noreferrer";
      link.textContent = " 核查↗";
      link.style = "color:#4f46e5;font-weight:600;text-decoration:none;";
      compName.appendChild(link);
    }
    compBox.appendChild(compName);

    const badges = document.createElement("div");
    badges.className = "sp-cand-badges";
    const insMeta = getInsuredPillMeta(prof);
    const insPill = document.createElement("span");
    insPill.className = `sp-pill ${insMeta.cls}`;
    insPill.textContent = insMeta.text;
    badges.appendChild(insPill);

    const yearPill = document.createElement("span");
    yearPill.className = "sp-pill";
    yearPill.textContent =
      prof?.operating_years !== null && prof?.operating_years !== undefined
        ? `成立：${prof.operating_years}年(${prof.established_date || ""})`
        : prof?.established_date
          ? `成立：${prof.established_date}`
          : "成立：未知";
    badges.appendChild(yearPill);

    if (prof?.operating_status) {
      const stPill = document.createElement("span");
      stPill.className = "sp-pill";
      stPill.textContent = prof.operating_status;
      badges.appendChild(stPill);
    }
    compBox.appendChild(badges);

    const capEl = document.createElement("div");
    capEl.className = "sp-cand-capital";
    capEl.textContent = prof
      ? `认缴：${prof.registered_capital || "未知"} · 实缴：${prof.paid_in_capital || "未公示"}`
      : "工商信息尚未查询（可点重查）";
    compBox.appendChild(capEl);

    if (prof?.raw_note) {
      const noteEl = document.createElement("div");
      noteEl.className = "sp-cand-note";
      noteEl.textContent = prof.raw_note;
      compBox.appendChild(noteEl);
    }
    item.appendChild(compBox);

    // Greeting textarea
    const greetBox = document.createElement("textarea");
    greetBox.className = "sp-cand-greeting";
    greetBox.rows = 2;
    greetBox.disabled = !deliverable;
    greetBox.value =
      state.draftGreetings[cand.id] !== undefined ? state.draftGreetings[cand.id] : cand.greeting_text || "";
    greetBox.addEventListener("input", (ev) => {
      state.draftGreetings[cand.id] = ev.target.value;
    });
    item.appendChild(greetBox);

    if (cand.error_message) {
      const errEl = document.createElement("div");
      errEl.className = "sp-cand-note";
      errEl.textContent = `错误：${cand.error_message}`;
      item.appendChild(errEl);
    }

    // Quick row buttons
    if (deliverable) {
      const actRow = document.createElement("div");
      actRow.className = "sp-cand-actions";

      const recheckBtn = document.createElement("button");
      recheckBtn.type = "button";
      recheckBtn.className = "sp-btn sp-btn-ghost sp-btn-xs";
      recheckBtn.textContent = "重查工商";
      recheckBtn.addEventListener("click", () => {
        if (state.batchRunning) return;
        void runEnrichCandidates([cand]);
      });

      const blBtn = document.createElement("button");
      blBtn.type = "button";
      blBtn.className = "sp-btn sp-btn-ghost sp-btn-xs";
      blBtn.textContent = "拉黑公司";
      blBtn.addEventListener("click", () => void quickUpdateCandidate(cand, "blacklist"));

      const skipBtn = document.createElement("button");
      skipBtn.type = "button";
      skipBtn.className = "sp-btn sp-btn-ghost sp-btn-xs";
      skipBtn.textContent = "跳过";
      skipBtn.addEventListener("click", () => void quickUpdateCandidate(cand, "skip"));

      actRow.appendChild(recheckBtn);
      actRow.appendChild(blBtn);
      actRow.appendChild(skipBtn);
      item.appendChild(actRow);
    }

    els.candidateList.appendChild(item);
  });

  updateBatchDeliverButton();
}

function setCandidatesData(rows, { selectAllDeliverable = false } = {}) {
  state.candidates = Array.isArray(rows) ? rows : [];
  const deliverableIds = state.candidates.filter(isDeliverable).map((c) => c.id);
  if (selectAllDeliverable) {
    state.selectedCandidateIds = new Set(deliverableIds);
  } else {
    const valid = new Set(deliverableIds);
    const kept = [...state.selectedCandidateIds].filter((id) => valid.has(id));
    state.selectedCandidateIds = new Set(kept.length > 0 ? kept : deliverableIds);
  }
  renderCandidatesList();
}

async function refreshCandidatesFromServer(opts = {}) {
  const rows = await apiJson("/api/boss/candidates?batch_id=latest&limit=50");
  setCandidatesData(rows, opts);
}

async function quickUpdateCandidate(cand, action) {
  try {
    await apiJson(`/api/boss/candidates/${cand.id}`, {
      method: "PATCH",
      body: JSON.stringify({
        status: action === "blacklist" ? "blacklisted" : "skipped",
        add_company_to_blacklist: action === "blacklist",
      }),
    });
    state.selectedCandidateIds.delete(cand.id);
    await refreshCandidatesFromServer();
    appendLog(action === "blacklist" ? `已拉黑公司「${cand.company}」` : `已跳过「${cand.company}」`);
  } catch (err) {
    appendLog(`更新候选状态失败：${String(err)}`);
  }
}

/**
 * 初始化加载侧边栏：并发拉取策略配置、简历版本、城市字典与最新候选池，并唤醒后台心跳
 */
async function loadInitialState() {
  try {
    const [config, versions, cities, candRows] = await Promise.all([
      apiJson("/api/boss/config"),
      apiJson("/api/resume/versions"),
      apiJson("/api/boss/cities").catch(() => []),
      apiJson("/api/boss/candidates?batch_id=latest&limit=50").catch(() => []),
    ]);
    state.config = config;
    state.versions = versions;
    state.cities = Array.isArray(cities) ? cities : [];

    els.backendBadge.textContent = "已连接本地工作台";
    els.backendBadge.className = "sp-status ok";

    els.resumeSelect.innerHTML = "";
    versions.forEach((v) => {
      const opt = document.createElement("option");
      opt.value = String(v.id);
      opt.textContent = v.version_name;
      els.resumeSelect.appendChild(opt);
    });
    if (config.default_resume_version_id) {
      els.resumeSelect.value = String(config.default_resume_version_id);
    }

    syncStrategyInputsFromConfig(config);
    refreshResumeImageBadge();
    setCandidatesData(candRows, { selectAllDeliverable: true });
    syncControlsState();

    if (els.useDefaultGreetingToggle && chrome.storage?.local?.get) {
      try {
        const stored = await chrome.storage.local.get("offerpilot_use_default_greeting");
        if (stored && typeof stored.offerpilot_use_default_greeting === "boolean") {
          els.useDefaultGreetingToggle.checked = stored.offerpilot_use_default_greeting;
        }
      } catch {
        // Ignore storage read errors in restricted environments.
      }
    }

    try {
      chrome.runtime.sendMessage({ type: "PING_HEARTBEAT" })?.catch?.(() => {});
    } catch {
      // Ignore transient MV3 service worker wake-up errors.
    }
  } catch (err) {
    els.backendBadge.textContent = `未连接本地后端 (${String(err)})`;
    els.backendBadge.className = "sp-status warn";
  }
}

/**
 * 触发全局风控熔断：立即终止自动队列与批量任务、锁定操作按钮、提示音告警并上报后端记录
 */
async function triggerRiskPause(reason, rawJob = null) {
  clearAutoTimer();
  state.running = false;
  state.batchRunning = false;
  state.cancelBatch = true;
  state.pausedByRisk = true;
  syncControlsState();
  els.riskReason.textContent = reason;
  els.riskBanner.classList.remove("hidden");
  setBatchProgress(`已风控暂停：${reason}`);
  playAlertBeep();
  appendLog(`风控熔断：${reason}`);
  try {
    await apiJson("/api/boss/record-action", {
      method: "POST",
      body: JSON.stringify({
        external_job_id: rawJob?.external_job_id || "",
        company: rawJob?.company || "",
        title: rawJob?.title || "",
        action: "risk_paused",
        reason,
        dry_run: els.dryRunToggle.checked,
      }),
    });
  } catch {
    // Ignore logging error during risk pause.
  }
}

function resolveCityCode(cityName) {
  const clean = String(cityName || "").replace(/市$/, "").trim();
  const hit = state.cities.find((c) => c.name === clean);
  return hit?.code || "100010000";
}

function buildLookupSearchUrl(provider, companyName) {
  const q = encodeURIComponent(String(companyName || "").trim());
  if (provider === "aiqicha") {
    return `https://aiqicha.baidu.com/s?q=${q}`;
  }
  return `https://www.qcc.com/web/search?key=${q}`;
}

/**
 * 将工商核查结果按字段级合并回所有同公司的候选岗位，避免覆盖并发 AI 评分字段
 */
function applyProfileToMatchingCandidates(companyKey, updatedCand, targetIds = []) {
  const idSet = new Set(targetIds);
  const legalKey = normalizeCompanyKey(updatedCand.company_full_name || updatedCand.company_profile?.legal_name || "");
  const shortKey = normalizeCompanyKey(updatedCand.company || "");
  let touched = false;

  state.candidates = state.candidates.map((cand) => {
    const cFull = normalizeCompanyKey(cand.company_full_name || "");
    const cShort = normalizeCompanyKey(cand.company || "");
    const keyMatched =
      idSet.has(cand.id) ||
      (companyKey && (cFull === companyKey || cShort === companyKey)) ||
      (legalKey && (cFull === legalKey || cShort === legalKey)) ||
      (shortKey && cShort === shortKey);
    if (!keyMatched) return cand;
    touched = true;
    // 采用字段级合并，防止并发 AI 评估结果被工商更新覆盖
    return {
      ...cand,
      company_profile: updatedCand.company_profile,
      company_full_name: updatedCand.company_full_name || cand.company_full_name,
    };
  });
  if (touched) {
    renderCandidatesList();
  }
}

/**
 * 创建后台并发工商核查工作池（默认 2 个静默标签页，按公司名去重排队）
 * 边抓取边入队：搜索最佳匹配企业页 -> 读取工商详情 -> 回传后端解析 -> 命中登录/滑块时保留标签页交由人工处理
 */
function createCompanyLookupPool({ provider, concurrency = LOOKUP_CONCURRENCY } = {}) {
  const workerCount = Math.max(1, Math.min(3, Number(concurrency) || LOOKUP_CONCURRENCY));
  const queue = [];
  const entriesByKey = new Map();
  const waiters = [];
  let producerDone = false;
  let pausedByLookupRisk = false;
  let completedCount = 0;

  const notifyAll = () => {
    while (waiters.length > 0) {
      const resolve = waiters.shift();
      resolve?.();
    }
  };

  const enqueue = (cand) => {
    if (!cand || pausedByLookupRisk || state.cancelBatch || state.pausedByRisk) return;
    const key = normalizeCompanyKey(cand.company_full_name || cand.company);
    if (!key) return;
    const existing = entriesByKey.get(key);
    if (existing) {
      existing.candIds.add(cand.id);
      if (existing.status === "done" && existing.updatedCand) {
        applyProfileToMatchingCandidates(key, existing.updatedCand, [cand.id]);
      }
      return;
    }
    const entry = {
      key,
      queryName: cand.company_full_name || cand.company,
      city: cand.city || "",
      repCandId: cand.id,
      candIds: new Set([cand.id]),
      status: "queued",
      updatedCand: null,
    };
    entriesByKey.set(key, entry);
    queue.push(entry);
    notifyAll();
  };

  const nextEntry = async () => {
    while (true) {
      if (state.cancelBatch || state.pausedByRisk || pausedByLookupRisk) return null;
      if (queue.length > 0) return queue.shift();
      if (producerDone) return null;
      await new Promise((resolve) => waiters.push(resolve));
    }
  };

  const runWorker = async (workerIndex) => {
    if (workerIndex > 0) {
      await interruptibleSleep(workerIndex * 450);
    }
    let workerTabId = null;
    let lastTabUrl = "";

    try {
      while (true) {
        const entry = await nextEntry();
        if (!entry) break;
        entry.status = "running";
        const searchUrl = buildLookupSearchUrl(provider, entry.queryName);
        setBatchProgress(`正在并发查工商 (${completedCount}/${entriesByKey.size})：${entry.queryName}`);

        try {
          let prevSearchNav = "";
          if (!workerTabId) {
            const created = await chrome.tabs.create({ url: searchUrl, active: false });
            workerTabId = created?.id || null;
          } else {
            prevSearchNav = lastTabUrl;
            await chrome.tabs.update(workerTabId, { url: searchUrl });
          }
          lastTabUrl = searchUrl;
          if (!workerTabId) throw new Error("无法创建后台工商查询标签页");

          const findRes = await waitAndSendToTab(
            workerTabId,
            {
              type: "COMPANY_FIND_BEST_LINK",
              payload: { queryName: entry.queryName, city: entry.city, provider },
            },
            { previousUrl: prevSearchNav, maxWaitMs: 9000, stepMs: 180 }
          );
          if (state.cancelBatch || state.pausedByRisk || pausedByLookupRisk) break;

          let submitPayload;
          if (findRes?.bestHref) {
            const prevDetailNav = findRes.url || searchUrl;
            await chrome.tabs.update(workerTabId, { url: findRes.bestHref });
            lastTabUrl = findRes.bestHref;
            const readRes = await waitAndSendToTab(
              workerTabId,
              { type: "COMPANY_READ_PAGE" },
              { previousUrl: prevDetailNav, maxWaitMs: 9000, stepMs: 180 }
            );
            submitPayload = {
              provider,
              url: readRes?.url || findRes.bestHref,
              title: readRes?.title || "",
              body_text: readRes?.bodyText || "",
              picked_name: findRes.bestName || "",
              not_found: false,
            };
          } else {
            submitPayload = {
              provider,
              url: findRes?.url || searchUrl,
              title: findRes?.title || "",
              body_text: findRes?.bodyText || "",
              picked_name: "",
              not_found: true,
            };
          }

          const updatedCand = await apiJson(`/api/boss/candidates/${entry.repCandId}/company-raw`, {
            method: "POST",
            body: JSON.stringify(submitPayload),
          });
          entry.status = "done";
          entry.updatedCand = updatedCand;
          completedCount += 1;
          applyProfileToMatchingCandidates(entry.key, updatedCand, [...entry.candIds]);

          const prof = updatedCand.company_profile;
          if (prof && (prof.status === "needs_login" || prof.status === "captcha_blocked")) {
            pausedByLookupRisk = true;
            state.pendingLookupTabId = workerTabId;
            workerTabId = null;
            notifyAll();
            if (els.lookupAlertBox && els.lookupAlertText) {
              els.lookupAlertText.textContent =
                prof.raw_note || "需要人工登录或完成安全验证，已为您保留该标签页";
              els.lookupAlertBox.classList.remove("hidden");
            }
            appendLog(`工商验证暂停：${prof.raw_note}`);
            setBatchProgress(`工商查询暂停，已保留 ${state.candidates.length} 家候选岗位`);
            break;
          }

          appendLog(
            `工商核查 (${completedCount}/${entriesByKey.size})：${prof?.legal_name || entry.queryName} · 参保 ${prof?.insured_count || "未公示"} · 实缴 ${prof?.paid_in_capital || "未公示"}`
          );
        } catch (err) {
          entry.status = "done";
          completedCount += 1;
          appendLog(`查工商 ${entry.queryName} 异常：${String(err)}`);
        }

        if (!state.cancelBatch && !pausedByLookupRisk && (!producerDone || queue.length > 0)) {
          await interruptibleSleep(500 + Math.random() * 500);
        }
      }
    } finally {
      if (workerTabId) {
        try {
          await chrome.tabs.remove?.(workerTabId);
        } catch {
          // ignore
        }
      }
    }
  };

  const done = Promise.all(Array.from({ length: workerCount }, (_, idx) => runWorker(idx)));

  const markProducerDone = () => {
    producerDone = true;
    notifyAll();
  };

  return { enqueue, markProducerDone, done };
}

async function enrichCandidatesInChromeTabs(targetCandidates) {
  if (!Array.isArray(targetCandidates) || targetCandidates.length === 0) return;
  const provider = els.lookupProviderSelect?.value || state.config?.company_lookup_provider || "qichacha";
  if (els.lookupAlertBox) els.lookupAlertBox.classList.add("hidden");
  state.pendingLookupTabId = null;

  const pool = createCompanyLookupPool({
    provider,
    concurrency: Math.min(LOOKUP_CONCURRENCY, targetCandidates.length),
  });
  for (const cand of targetCandidates) {
    pool.enqueue(cand);
  }
  pool.markProducerDone();
  await pool.done;
}

function isPreflightCityMatch(cardCityRaw, activeCityFilters) {
  if (!activeCityFilters || activeCityFilters.length === 0) return true;
  const raw = String(cardCityRaw || "").trim();
  if (!raw) return true;
  const base = raw.split(/[·\-/\s,，]+/)[0].replace(/市$/, "").trim();
  if (!base) return true;
  return activeCityFilters.some((target) => {
    const cleanTarget = String(target || "").replace(/市$/, "").trim();
    return cleanTarget && (base.includes(cleanTarget) || cleanTarget.includes(base));
  });
}

async function runEnrichCandidates(specificCandidates = null) {
  if (state.batchRunning || state.busy || state.pausedByRisk) return;
  const targets =
    specificCandidates ||
    state.candidates.filter(
      (c) =>
        isDeliverable(c) &&
        (!c.company_profile || c.company_profile.status !== "ok")
    );
  if (!targets.length) {
    appendLog("当前所有待投候选已有有效工商信息（如需单家重查可点卡片上的「重查工商」）");
    return;
  }
  state.batchRunning = true;
  state.cancelBatch = false;
  syncControlsState();
  try {
    await enrichCandidatesInChromeTabs(targets);
    if (!state.cancelBatch && !state.pendingLookupTabId) {
      setBatchProgress("工商信息补查完成");
    }
  } finally {
    state.batchRunning = false;
    syncControlsState();
  }
}

/**
 * 核心批量抓取与延迟并发评分流程：
 * 1. 按城市×关键词组合打开（或直接复用当前）Boss 列表页并滚动翻页采集目标数量岗位
 * 2. 前置过滤已知 ID、公司黑名单与非目标城市，点击读取 JD 后以 defer_ai:true 快速入池
 * 3. 若未命中工商缓存则实时推入并发查工商队列；全部入池结束后并发执行后端批量 AI 评分
 */
async function runFetchBatch({ navigateByConfig = true } = {}) {
  if (state.batchRunning || state.busy || state.pausedByRisk) return;
  clearAutoTimer();
  state.batchRunning = true;
  state.cancelBatch = false;
  state.pendingLookupTabId = null;
  if (els.lookupAlertBox) els.lookupAlertBox.classList.add("hidden");
  syncControlsState();

  let lookupPool = null;
  try {
    const cfg = await saveStrategyFromPanel();
    const preflight = await apiJson("/api/boss/preflight").catch(() => ({
      known_external_job_ids: [],
      blacklist_keywords: [],
    }));
    const batchSize = Math.max(1, Math.min(30, Number(cfg.batch_size) || 10));
    const bossTab = await getActiveBossTab();
    let currentBossUrl = bossTab.url || "";
    const resumeId = Number(els.resumeSelect.value) || cfg.default_resume_version_id || null;
    const cities = cfg.target_cities?.length ? cfg.target_cities : ["全国"];
    const activeCityFilters = cities.filter((c) => c && c !== "全国");
    const keywords = cfg.include_keywords?.length ? cfg.include_keywords : [""];
    const batchId = `batch-sp-${Date.now()}`;

    const knownExtIds = new Set(preflight?.known_external_job_ids || []);
    const blacklistKws = (
      Array.isArray(cfg.blacklist_keywords) && cfg.blacklist_keywords.length > 0
        ? cfg.blacklist_keywords
        : preflight?.blacklist_keywords || []
    )
      .map((kw) => String(kw || "").trim().toLowerCase())
      .filter(Boolean);

    const seenExtIds = new Set();
    const stagedList = [];
    const aiPendingIds = [];
    let batchListReset = false;

    const lookupEnabled = cfg.company_lookup_enabled !== false;
    if (lookupEnabled) {
      const provider = els.lookupProviderSelect?.value || cfg.company_lookup_provider || "qichacha";
      lookupPool = createCompanyLookupPool({
        provider,
        concurrency: Math.min(LOOKUP_CONCURRENCY, batchSize),
      });
    }

    const pairs = navigateByConfig
      ? cities.flatMap((c) => keywords.map((k) => ({ city: c, kw: k })))
      : [{ city: cities[0], kw: keywords[0] }];

    try {
      for (const pair of pairs) {
        if (stagedList.length >= batchSize || state.cancelBatch || state.pausedByRisk) break;
        let scanRes;
        if (navigateByConfig) {
          const cityCode = resolveCityCode(pair.city);
          let searchUrl = `https://www.zhipin.com/web/geek/jobs?city=${cityCode}`;
          if (pair.kw) searchUrl += `&query=${encodeURIComponent(pair.kw)}`;
          setBatchProgress(`正在打开 Boss 搜索：${pair.city} ${pair.kw || "默认"}...`);
          const prevBossUrl = currentBossUrl && currentBossUrl !== searchUrl ? currentBossUrl : "";
          await chrome.tabs.update(bossTab.id, { url: searchUrl });
          currentBossUrl = searchUrl;
          scanRes = await waitAndSendToTab(
            bossTab.id,
            { type: "SCAN_JOBS" },
            {
              previousUrl: prevBossUrl,
              maxWaitMs: 10000,
              stepMs: 180,
              predicate: (r) => Boolean(r?.ok || r?.riskPaused),
            }
          );
        }

        for (let round = 0; round < 4; round += 1) {
          if (stagedList.length >= batchSize || state.cancelBatch || state.pausedByRisk) break;
          if (!scanRes) {
            scanRes = await sendToTabWithRetry(bossTab.id, { type: "SCAN_JOBS" });
          }
          const roundScan = scanRes;
          scanRes = null;

          if (roundScan?.riskPaused) {
            await triggerRiskPause(roundScan.reason);
            return;
          }
          if (!roundScan?.ok) {
            appendLog(roundScan?.error || "当前页面未检测到职位列表");
            break;
          }

          let newCardsInRound = 0;
          for (const rawJob of roundScan.jobs) {
            if (stagedList.length >= batchSize || state.cancelBatch || state.pausedByRisk) break;
            const extId = String(rawJob.external_job_id || "").trim();
            if (extId && (seenExtIds.has(extId) || knownExtIds.has(extId))) continue;
            if (extId) seenExtIds.add(extId);
            newCardsInRound += 1;

            const compLower = String(rawJob.company || "").toLowerCase();
            if (blacklistKws.some((kw) => compLower.includes(kw))) {
              appendLog(`前置跳过黑名单：${rawJob.company}`);
              continue;
            }
            if (!isPreflightCityMatch(rawJob.city, activeCityFilters)) {
              appendLog(`前置跳过非目标城市：${rawJob.company}（${rawJob.city}）`);
              continue;
            }

            setBatchProgress(`抓取岗位 (${stagedList.length}/${batchSize})：${rawJob.company}·${rawJob.title}`);
            const detail = await sendToTabWithRetry(bossTab.id, {
              type: "SELECT_AND_READ_JOB",
              index: rawJob.index,
            });
            if (detail?.riskPaused) {
              await triggerRiskPause(detail.reason, rawJob);
              return;
            }
            if (!detail?.ok) continue;

            const stageRes = await apiJson("/api/boss/candidates/stage", {
              method: "POST",
              body: JSON.stringify({
                batch_id: batchId,
                external_job_id: extId,
                company: rawJob.company,
                company_full_name: detail.company_full_name || "",
                title: rawJob.title,
                salary_range: rawJob.salary_range || detail.salary_range || "",
                city: rawJob.city || "",
                hr_name: rawJob.hr_name || detail.hr_name || "",
                hr_active_text: detail.hr_active_text || "",
                jd_text: detail.jd_text,
                url: rawJob.url || "",
                resume_version_id: resumeId,
                defer_ai: true,
              }),
            });
            els.quotaText.textContent = `今日真实打招呼：${stageRes.daily_sent_count} / ${stageRes.daily_limit}`;

            if (stageRes.quota_exceeded) {
              appendLog("已达每日安全投递上限，停止抓新岗位");
              state.cancelBatch = true;
              break;
            }
            if (!stageRes.accepted || !stageRes.candidate) {
              appendLog(`跳过 ${rawJob.company}·${rawJob.title}：${stageRes.blocked_reason}`);
              continue;
            }

            if (!batchListReset) {
              state.candidates = [];
              state.selectedCandidateIds.clear();
              batchListReset = true;
            }
            stagedList.push(stageRes.candidate);
            state.candidates = [...state.candidates, stageRes.candidate];
            state.selectedCandidateIds.add(stageRes.candidate.id);
            renderCandidatesList();
            appendLog(
              `已入池 (${stagedList.length}/${batchSize})：${stageRes.candidate.company} · ${stageRes.candidate.title}`
            );
            if (stageRes.ai_pending) {
              aiPendingIds.push(stageRes.candidate.id);
            }
            if (lookupPool && !stageRes.company_lookup_cached && !stageRes.candidate.company_profile) {
              lookupPool.enqueue(stageRes.candidate);
            }
            await interruptibleSleep(80);
          }

          if (stagedList.length < batchSize && !state.cancelBatch) {
            const scrollRes = await sendToTabWithRetry(bossTab.id, { type: "SCROLL_MORE_JOBS" });
            if (scrollRes?.riskPaused) {
              await triggerRiskPause(scrollRes.reason);
              return;
            }
            if (newCardsInRound === 0) break;
          }
        }
      }
    } finally {
      lookupPool?.markProducerDone();
    }

    // 等待所有候选入池完毕后，统一并发等待查工商池收尾与后端批量 AI 评分结果回填
    const postTasks = [];
    if (lookupPool) {
      postTasks.push(lookupPool.done);
    }
    if (aiPendingIds.length > 0 && !state.cancelBatch && !state.pausedByRisk) {
      postTasks.push(
        (async () => {
          setBatchProgress(`正在并发 AI 评估 ${aiPendingIds.length} 个岗位并查工商...`);
          const evaluatedRows = await apiJson("/api/boss/candidates/batch-evaluate", {
            method: "POST",
            body: JSON.stringify({
              candidate_ids: aiPendingIds,
              resume_version_id: resumeId,
            }),
          });
          if (Array.isArray(evaluatedRows)) {
            const byId = new Map(evaluatedRows.map((r) => [r.id, r]));
            state.candidates = state.candidates.map((existing) => {
              const updated = byId.get(existing.id);
              if (!updated) return existing;
              if (updated.status === "skipped") {
                state.selectedCandidateIds.delete(updated.id);
              }
              return {
                ...existing,
                match_score: updated.match_score,
                missing_keywords: updated.missing_keywords,
                greeting_text: updated.greeting_text,
                evaluation_reason: updated.evaluation_reason,
                status: updated.status,
              };
            });
            renderCandidatesList();
          }
        })()
      );
    }
    if (postTasks.length > 0) {
      await Promise.all(postTasks);
    }

    if (!state.cancelBatch && !state.pendingLookupTabId && !state.pausedByRisk) {
      setBatchProgress(`已完成：共采集 ${state.candidates.length} 家候选岗位，请勾选后点击「批量投递选中岗位」`);
    } else if (state.cancelBatch && !state.pausedByRisk) {
      setBatchProgress(`已停止抓取，已保留 ${state.candidates.length} 家候选`);
    }
  } catch (err) {
    setBatchProgress(`抓取异常：${String(err)}`);
    appendLog(`抓取失败：${String(err)}`);
  } finally {
    lookupPool?.markProducerDone();
    state.batchRunning = false;
    syncControlsState();
  }
}

/**
 * 点击「立即沟通」后解析聊天窗口所在标签页（内联聊天框 / 当前标签跳转 / 新开 /chat 标签页）
 */
async function resolveChatTabAfterClick(bossTabId, bossTabOriginalUrl, clickRes) {
  if (clickRes?.chatInlineReady) {
    return { tabId: bossTabId, openedNewTab: false };
  }
  for (let wait = 0; wait < 12; wait += 1) {
    if (state.cancelBatch || state.pausedByRisk) return { tabId: bossTabId, openedNewTab: false };
    try {
      const currentBossTab = await chrome.tabs.get?.(bossTabId);
      if (currentBossTab?.url && currentBossTab.url !== bossTabOriginalUrl && currentBossTab.url.includes("/chat")) {
        if (currentBossTab.status === "complete") {
          await sleepMs(450);
        } else {
          await waitForTabComplete(bossTabId, 10000);
        }
        return { tabId: bossTabId, openedNewTab: false };
      }
      const chatTabs = await chrome.tabs.query({ url: ["https://www.zhipin.com/web/geek/chat*"] });
      const popupChat = chatTabs?.find((t) => t.id && t.id !== bossTabId);
      if (popupChat?.id) {
        await waitForTabComplete(popupChat.id, 10000);
        return { tabId: popupChat.id, openedNewTab: true };
      }
    } catch {
      // ignore transient query errors
    }
    await sleepMs(350);
  }
  return { tabId: bossTabId, openedNewTab: false };
}

/**
 * 批量投递勾选中的候选岗位：
 * - Dry-Run 模式下仅向后端标记演练状态，不触碰真实网页
 * - 真实模式下逐个打开职位详情 -> 点击沟通 -> 定位聊天框发送定制招呼语及简历长图 -> 同步看板状态 -> 随机安全节流等待
 */
async function runBatchDeliverSelected() {
  if (state.batchRunning || state.busy || state.pausedByRisk) return;
  const targets = state.candidates.filter(
    (c) => isDeliverable(c) && state.selectedCandidateIds.has(c.id)
  );
  if (targets.length === 0) return;

  state.batchRunning = true;
  state.cancelBatch = false;
  syncControlsState();

  try {
    const dryRun = Boolean(els.dryRunToggle.checked);
    const useDefaultGreeting = Boolean(els.useDefaultGreetingToggle?.checked);
    const resumeId = Number(els.resumeSelect.value) || state.config?.default_resume_version_id || null;
    const sendImg = Boolean(els.sendResumeImageToggle?.checked ?? state.config?.send_resume_image ?? true);
    const imagePayload =
      !dryRun && !useDefaultGreeting && sendImg && resumeId
        ? await fetchResumePngPayload(resumeId, false)
        : null;
    const bossTab = dryRun ? null : await getActiveBossTab();
    let prevTabUrl = bossTab?.url || "";

    for (let i = 0; i < targets.length; i += 1) {
      if (state.cancelBatch || state.pausedByRisk) break;
      const cand = targets[i];
      const greetingText = (
        state.draftGreetings[cand.id] !== undefined ? state.draftGreetings[cand.id] : cand.greeting_text || ""
      ).trim();
      setBatchProgress(
        `${dryRun ? "Dry-Run 演练" : useDefaultGreeting ? "Boss 默认招呼" : "自动打招呼"} (${i + 1}/${targets.length})：${cand.company}·${cand.title}`
      );

      if (dryRun) {
        const markRes = await apiJson(`/api/boss/candidates/${cand.id}/mark-delivered`, {
          method: "POST",
          body: JSON.stringify({
            action: "dry_run",
            greeting_sent: greetingText,
            image_status: "not_sent",
            resume_version_id: resumeId,
            reason: "侧边栏 Dry-Run 演练",
            dry_run: true,
          }),
        });
        cand.status = markRes.candidate.status;
        renderCandidatesList();
        appendLog(`[演练] ${cand.company}：已预演（未真实点击）`);
        await interruptibleSleep(150);
        continue;
      }

      const navPrev = prevTabUrl && prevTabUrl !== cand.url ? prevTabUrl : "";
      await chrome.tabs.update(bossTab.id, { url: cand.url });
      prevTabUrl = cand.url;

      const clickRes = await waitAndSendToTab(
        bossTab.id,
        {
          type: "CLICK_GREET_ON_JOB_PAGE",
          payload: { dryRun: false, skipAlreadyGreeted: true, useDefaultGreeting },
        },
        { previousUrl: navPrev, maxWaitMs: 12000, stepMs: 250 }
      );

      if (clickRes?.skipped) {
        const skipRes = await apiJson(`/api/boss/candidates/${cand.id}/mark-delivered`, {
          method: "POST",
          body: JSON.stringify({
            action: "skipped",
            greeting_sent: "",
            resume_version_id: resumeId,
            reason: clickRes.reason || "该岗位已沟通或已下线，已自动跳过",
            dry_run: false,
          }),
        });
        cand.status = skipRes.candidate.status;
        cand.error_message = skipRes.candidate.error_message || "";
        state.selectedCandidateIds.delete(cand.id);
        renderCandidatesList();
        appendLog(`已自动跳过：${cand.company}（${clickRes.reason || "无需重复投递"}）`);
        await interruptibleSleep(500);
        continue;
      }

      if (!clickRes?.ok) {
        if (clickRes?.riskPaused) {
          await triggerRiskPause(clickRes.reason, cand);
          return;
        }
        const failRes = await apiJson(`/api/boss/candidates/${cand.id}/mark-delivered`, {
          method: "POST",
          body: JSON.stringify({
            action: "failed",
            greeting_sent: greetingText,
            resume_version_id: resumeId,
            reason: clickRes?.reason || "点击立即沟通失败",
            dry_run: false,
          }),
        });
        cand.status = failRes.candidate.status;
        cand.error_message = failRes.candidate.error_message;
        renderCandidatesList();
        continue;
      }

      let sendRes;
      let sentGreetingPayload = greetingText;
      if (clickRes.defaultGreetingSent || useDefaultGreeting || !greetingText) {
        sendRes = {
          ok: true,
          imageStatus: "not_sent",
          detail: clickRes.detail || "已发送 Boss 默认招呼语",
        };
        sentGreetingPayload = "(Boss默认招呼语)";
      } else {
        const { tabId: chatTabId, openedNewTab } = await resolveChatTabAfterClick(
          bossTab.id,
          cand.url,
          clickRes
        );
        if (!openedNewTab && !clickRes.chatInlineReady) {
          prevTabUrl = "";
        }
        sendRes = await waitAndSendToTab(
          chatTabId,
          {
            type: "SEND_CHAT_MESSAGE",
            payload: { greetingText, imagePayload },
          },
          { maxWaitMs: 12000, stepMs: 250 }
        );
        if (openedNewTab && chatTabId !== bossTab.id) {
          try { await chrome.tabs.remove?.(chatTabId); } catch {}
        }

        if (!sendRes?.ok) {
          if (sendRes?.riskPaused) {
            await triggerRiskPause(sendRes.reason, cand);
            return;
          }
          const failSend = await apiJson(`/api/boss/candidates/${cand.id}/mark-delivered`, {
            method: "POST",
            body: JSON.stringify({
              action: "failed",
              greeting_sent: greetingText,
              resume_version_id: resumeId,
              reason: sendRes?.reason || "发送招呼语失败",
              dry_run: false,
            }),
          });
          cand.status = failSend.candidate.status;
          cand.error_message = failSend.candidate.error_message;
          renderCandidatesList();
          continue;
        }
      }

      const markRes = await apiJson(`/api/boss/candidates/${cand.id}/mark-delivered`, {
        method: "POST",
        body: JSON.stringify({
          action: "greeted",
          greeting_sent: sentGreetingPayload,
          image_status: sendRes.imageStatus || "not_sent",
          resume_version_id: resumeId,
          reason: sendRes.detail || "侧边栏自动打招呼成功",
          dry_run: false,
        }),
      });
      cand.status = markRes.candidate.status;
      state.selectedCandidateIds.delete(cand.id);
      renderCandidatesList();
      els.quotaText.textContent = `今日真实打招呼：${markRes.daily_sent_count} / ${markRes.daily_limit}`;
      appendLog(`已投递：${cand.company} · ${cand.title}（${sendRes.detail || "完成"}）`);

      if (i + 1 < targets.length && !state.cancelBatch) {
        const waitMs = computeSafeDelayMs(state.config?.delay_min_sec, state.config?.delay_max_sec);
        setBatchProgress(`节流等待 ${Math.round(waitMs / 1000)} 秒后投递下一家...`);
        await interruptibleSleep(waitMs);
      }
    }

    if (!state.cancelBatch && !state.pausedByRisk) {
      setBatchProgress("批量投递流程已完成，投递记录已同步至看板");
    }
  } catch (err) {
    setBatchProgress(`批量投递异常：${String(err)}`);
    appendLog(`批量投递异常：${String(err)}`);
  } finally {
    state.batchRunning = false;
    syncControlsState();
  }
}

/* ---------------- 以下保留旧版单步扫描/自动队列逻辑（向后兼容） ---------------- */
function renderEvaluatedJob(rawJob, evalData) {
  state.currentRawJob = rawJob;
  state.currentEval = evalData;
  els.currentJobCard.classList.remove("hidden");
  els.jobTitle.textContent = `${rawJob.title} · ${rawJob.company}`;
  els.jobMeta.textContent = [rawJob.salary_range, rawJob.city, rawJob.hr_name, rawJob.hr_active_text]
    .filter(Boolean)
    .join(" · ");
  els.scoreBadge.textContent = `${evalData.match_score} 分`;

  if (!evalData.passed && evalData.blocked_reason) {
    els.blockReason.textContent = `规则拦截：${evalData.blocked_reason}`;
    els.blockReason.classList.remove("hidden");
  } else {
    els.blockReason.classList.add("hidden");
  }

  els.missingKeywordsWrap.innerHTML = "";
  if (evalData.missing_keywords?.length) {
    els.missingKeywordsWrap.classList.remove("hidden");
    evalData.missing_keywords.forEach((kw) => {
      const span = document.createElement("span");
      span.className = "sp-chip";
      span.textContent = `缺:${kw}`;
      els.missingKeywordsWrap.appendChild(span);
    });
  } else {
    els.missingKeywordsWrap.classList.add("hidden");
  }

  els.greetingInput.value = evalData.greeting || "";
  const selectedId = Number(els.resumeSelect.value);
  const matchedImageReady =
    evalData && evalData.resume_version_id === selectedId
      ? (evalData.resume_image_ready ?? null)
      : null;
  refreshResumeImageBadge(matchedImageReady);
  syncControlsState();
}

/**
 * 通过 Service Worker 代理拉取指定版本简历的 PNG 长图 Base64 数据，供内容脚本构造文件上传
 */
async function fetchResumePngPayload(versionId, imageReadyHint = false) {
  let ver = state.versions.find((v) => v.id === versionId);
  if (!ver) return null;
  if (!ver.exported_image_url && !imageReadyHint) {
    try {
      const latestVersions = await apiJson("/api/resume/versions");
      state.versions = latestVersions;
      ver = state.versions.find((v) => v.id === versionId) || ver;
      refreshResumeImageBadge(imageReadyHint ? true : null);
    } catch {
      // Ignore transient refresh error; fallback to cached version metadata.
    }
  }
  if (!ver.exported_image_url && !imageReadyHint) return null;
  const resp = await chrome.runtime.sendMessage({
    type: "FETCH_RESUME_PNG",
    versionId,
    filename: `${ver.version_name}.png`,
  });
  return resp?.ok ? resp : null;
}

async function runScan() {
  try {
    const res = await sendToActiveTab({ type: "SCAN_JOBS" });
    if (res?.riskPaused) {
      await triggerRiskPause(res.reason);
      return false;
    }
    if (!res?.ok) {
      appendLog(res?.error || "扫描失败");
      return false;
    }
    state.scannedJobs = res.jobs;
    state.cursor = 0;
    appendLog(`成功扫描到 ${res.jobs.length} 个列表岗位`);
    return true;
  } catch (err) {
    appendLog(String(err));
    return false;
  }
}

async function executeCurrentGreeting() {
  if (!state.currentEval || !state.currentRawJob || state.pausedByRisk) return false;
  try {
    const dryRun = els.dryRunToggle.checked;
    const greetingText = els.greetingInput.value.trim();
    const resumeId = Number(els.resumeSelect.value) || null;
    const imageReadyHint = Boolean(
      state.currentEval &&
        state.currentEval.resume_version_id === resumeId &&
        state.currentEval.resume_image_ready
    );
    const imagePayload = !dryRun && resumeId ? await fetchResumePngPayload(resumeId, imageReadyHint) : null;

    const execRes = await sendToActiveTab({
      type: "EXECUTE_GREET",
      payload: { greetingText, dryRun, imagePayload },
    });

    if (!execRes?.ok) {
      const reason = execRes?.reason || execRes?.error || "执行打招呼失败，队列已安全暂停";
      await triggerRiskPause(reason, state.currentRawJob);
      return false;
    }

    const recorded = await apiJson("/api/boss/record-action", {
      method: "POST",
      body: JSON.stringify({
        job_posting_id: state.currentEval.job_posting_id,
        application_id: state.currentEval.application_id,
        external_job_id: state.currentRawJob.external_job_id,
        company: state.currentRawJob.company,
        title: state.currentRawJob.title,
        resume_version_id: resumeId,
        action: dryRun ? "dry_run" : "greeted",
        score: state.currentEval.match_score,
        greeting_sent: greetingText,
        image_status: execRes.imageStatus || "not_sent",
        reason: execRes.detail || "",
        dry_run: dryRun,
      }),
    });
    els.quotaText.textContent = `今日真实打招呼：${recorded.daily_sent_count} / ${recorded.daily_limit}`;
    const prefix = dryRun
      ? "[演练] "
      : recorded.action === "skipped"
        ? "[配额/去重拦截] "
        : "";
    appendLog(`${prefix}${state.currentRawJob.company}：${execRes.detail || "已记录"}`);
    return true;
  } catch (err) {
    stopQueueUI();
    appendLog(`执行打招呼异常：${String(err)}`);
    return false;
  }
}

/**
 * 旧版单步队列主调度循环：按游标读取职位详情 -> 调用 /api/boss/evaluate 评分 -> 确认模式停下等待人工点击，自动模式按安全延迟继续
 */
async function processNextJob() {
  if (!state.running || state.pausedByRisk || state.busy) return;
  clearAutoTimer();

  if (state.cursor >= state.scannedJobs.length) {
    stopQueueUI();
    appendLog("当前列表岗位已处理完毕");
    return;
  }

  state.busy = true;
  syncControlsState();
  try {
    while (state.running && !state.pausedByRisk) {
      if (state.cursor >= state.scannedJobs.length) {
        stopQueueUI();
        appendLog("当前列表岗位已处理完毕");
        return;
      }

      const rawJob = state.scannedJobs[state.cursor];
      appendLog(`读取岗位：${rawJob.company} - ${rawJob.title}`);
      const detail = await sendToActiveTab({ type: "SELECT_AND_READ_JOB", index: rawJob.index });
      if (!state.running || state.pausedByRisk) return;

      if (!detail?.ok) {
        if (detail?.riskPaused) {
          await triggerRiskPause(detail.reason, rawJob);
          return;
        }
        state.cursor += 1;
        continue;
      }

      const fullJob = {
        ...rawJob,
        hr_name: rawJob.hr_name || detail.hr_name || "",
        jd_text: detail.jd_text,
        hr_active_text: detail.hr_active_text,
      };
      const evalData = await apiJson("/api/boss/evaluate", {
        method: "POST",
        body: JSON.stringify({
          ...fullJob,
          resume_version_id: Number(els.resumeSelect.value) || null,
        }),
      });
      if (!state.running || state.pausedByRisk) return;

      renderEvaluatedJob(fullJob, evalData);
      els.quotaText.textContent = `今日真实打招呼：${evalData.daily_sent_count} / ${evalData.daily_limit}`;

      if (evalData.quota_exceeded) {
        stopQueueUI();
        appendLog("已达每日安全配额上限，队列自动停止");
        return;
      }

      const isAuto = els.modeSelect.value === "auto";
      if (isAuto) {
        if (!evalData.passed) {
          await apiJson("/api/boss/record-action", {
            method: "POST",
            body: JSON.stringify({
              job_posting_id: evalData.job_posting_id,
              application_id: evalData.application_id,
              external_job_id: fullJob.external_job_id,
              company: fullJob.company,
              title: fullJob.title,
              action: "skipped",
              score: evalData.match_score,
              reason: evalData.blocked_reason,
              dry_run: els.dryRunToggle.checked,
            }),
          });
          if (!state.running || state.pausedByRisk) return;
          appendLog(`自动跳过：${fullJob.company}（${evalData.blocked_reason}）`);
          state.cursor += 1;
          clearCurrentJobCard();
          if (state.cursor >= state.scannedJobs.length) {
            stopQueueUI();
            appendLog("当前列表岗位已处理完毕");
            return;
          }
          if (state.running && !state.pausedByRisk) {
            clearAutoTimer();
            state.autoTimerId = setTimeout(() => {
              state.autoTimerId = null;
              if (!state.running || state.pausedByRisk) return;
              void processNextJob();
            }, 1200);
          }
          return;
        }

        const ok = await executeCurrentGreeting();
        if (!ok || state.pausedByRisk || !state.running) return;

        state.cursor += 1;
        clearCurrentJobCard();
        if (state.cursor >= state.scannedJobs.length) {
          stopQueueUI();
          appendLog("当前列表岗位已处理完毕");
          return;
        }

        const delayMs = els.dryRunToggle.checked
          ? 1500
          : computeSafeDelayMs(state.config?.delay_min_sec, state.config?.delay_max_sec);
        appendLog(`节流等待 ${Math.round(delayMs / 1000)}s 后处理下一岗...`);
        if (state.running && !state.pausedByRisk) {
          clearAutoTimer();
          state.autoTimerId = setTimeout(() => {
            state.autoTimerId = null;
            if (!state.running || state.pausedByRisk) return;
            void processNextJob();
          }, delayMs);
        }
        return;
      }

      stopQueueUI();
      return;
    }
  } catch (err) {
    stopQueueUI();
    appendLog(`处理岗位异常：${String(err)}`);
  } finally {
    state.busy = false;
    syncControlsState();
  }
}

/* ---------------- Event Bindings ---------------- */
els.resumeSelect.addEventListener("change", () => refreshResumeImageBadge());
els.dryRunToggle.addEventListener("change", () => syncControlsState());
els.modeSelect.addEventListener("change", () => syncControlsState());
els.aiMatchToggle?.addEventListener("change", () => syncControlsState());
els.useDefaultGreetingToggle?.addEventListener("change", () => {
  try {
    chrome.storage?.local?.set?.({
      offerpilot_use_default_greeting: Boolean(els.useDefaultGreetingToggle.checked),
    });
  } catch {
    // Ignore storage write errors.
  }
});
els.cityInput?.addEventListener("input", () => syncCityChipHighlights());

if (typeof document.querySelectorAll === "function") {
  document.querySelectorAll(".sp-city-chip").forEach((btn) => {
    btn.addEventListener("click", () => {
      const city = btn.getAttribute("data-city");
      if (!city || !els.cityInput) return;
      if (city === "全国") {
        const cur = splitInputList(els.cityInput.value);
        els.cityInput.value = cur.includes("全国") ? "" : "全国";
      } else {
        const cur = splitInputList(els.cityInput.value).filter((c) => c !== "全国");
        const next = cur.includes(city) ? cur.filter((c) => c !== city) : [...cur, city];
        els.cityInput.value = next.join(", ");
      }
      syncCityChipHighlights();
    });
  });
}

els.saveStrategyBtn?.addEventListener("click", async () => {
  try {
    await saveStrategyFromPanel();
    appendLog("策略与筛选条件已保存，与工作台同步生效");
  } catch (err) {
    appendLog(`保存策略失败：${String(err)}`);
  }
});

els.fetchBatchBtn?.addEventListener("click", () => runFetchBatch({ navigateByConfig: true }));
els.fetchCurrentPageBtn?.addEventListener("click", () => runFetchBatch({ navigateByConfig: false }));
els.enrichBatchBtn?.addEventListener("click", () => runEnrichCandidates());
els.stopBatchBtn?.addEventListener("click", () => {
  state.cancelBatch = true;
  appendLog("收到停止指令，正在安全收尾...");
});

els.openLookupTabBtn?.addEventListener("click", async () => {
  if (!state.pendingLookupTabId) return;
  try {
    await chrome.tabs.update(state.pendingLookupTabId, { active: true });
  } catch (err) {
    appendLog(`未能切到验证页，可能已被关闭（${String(err)}）`);
  }
});

els.resumeEnrichBtn?.addEventListener("click", async () => {
  if (state.pendingLookupTabId) {
    try { await chrome.tabs.remove?.(state.pendingLookupTabId); } catch {}
    state.pendingLookupTabId = null;
  }
  if (els.lookupAlertBox) els.lookupAlertBox.classList.add("hidden");
  await runEnrichCandidates();
});

els.refreshCandidatesBtn?.addEventListener("click", () => {
  void refreshCandidatesFromServer().catch((err) => appendLog(`刷新失败：${String(err)}`));
});
els.selectAllCandidatesBtn?.addEventListener("click", () => {
  state.selectedCandidateIds = new Set(state.candidates.filter(isDeliverable).map((c) => c.id));
  renderCandidatesList();
});
els.selectInsuredCandidatesBtn?.addEventListener("click", () => {
  state.selectedCandidateIds = new Set(
    state.candidates
      .filter((c) => isDeliverable(c) && (c.company_profile?.insured_count_num ?? 0) > 0)
      .map((c) => c.id)
  );
  renderCandidatesList();
});
els.clearSelectionBtn?.addEventListener("click", () => {
  state.selectedCandidateIds.clear();
  renderCandidatesList();
});
els.clearCandidatesBtn?.addEventListener("click", async () => {
  try {
    const res = await apiJson("/api/boss/candidates/clear", { method: "POST" });
    await refreshCandidatesFromServer();
    appendLog(`已清空 ${res.deleted || 0} 条待处理候选`);
  } catch (err) {
    appendLog(`清空候选失败：${String(err)}`);
  }
});

els.batchDeliverBtn?.addEventListener("click", () => runBatchDeliverSelected());

els.exportPngBtn.addEventListener("click", async () => {
  const vid = Number(els.resumeSelect.value);
  if (!vid) return;
  els.exportPngBtn.disabled = true;
  try {
    await apiJson(`/api/resume/versions/${vid}/export`, {
      method: "POST",
      body: JSON.stringify({ format: "png" }),
    });
    const latestVersions = await apiJson("/api/resume/versions");
    state.versions = latestVersions;
    refreshResumeImageBadge();
    appendLog("已生成高清简历长图 PNG");
  } catch (err) {
    appendLog(`生成长图失败：${String(err)}`);
  } finally {
    els.exportPngBtn.disabled = false;
  }
});

els.scanBtn.addEventListener("click", async () => {
  clearAutoTimer();
  if (state.pausedByRisk || state.busy) return;
  if (state.running) {
    stopQueueUI();
  }
  state.busy = true;
  syncControlsState();
  try {
    const ok = await runScan();
    if (ok) {
      clearCurrentJobCard();
    }
  } finally {
    state.busy = false;
    syncControlsState();
  }
});

els.startQueueBtn.addEventListener("click", async () => {
  clearAutoTimer();
  if (state.pausedByRisk || state.busy) return;
  state.busy = true;
  syncControlsState();
  try {
    if (state.scannedJobs.length === 0 || state.cursor >= state.scannedJobs.length) {
      const scanned = await runScan();
      if (!scanned || state.pausedByRisk) {
        return;
      }
    }
    state.running = true;
    state.busy = false;
    syncControlsState();
    await processNextJob();
  } catch (err) {
    stopQueueUI();
    appendLog(`启动队列失败：${String(err)}`);
  } finally {
    state.busy = false;
    syncControlsState();
  }
});

els.pauseQueueBtn.addEventListener("click", () => {
  stopQueueUI();
  appendLog("队列已手动暂停");
});

els.skipJobBtn.addEventListener("click", async () => {
  clearAutoTimer();
  if (state.pausedByRisk || state.busy) return;
  state.busy = true;
  syncControlsState();
  try {
    if (state.currentEval && state.currentRawJob) {
      await apiJson("/api/boss/record-action", {
        method: "POST",
        body: JSON.stringify({
          job_posting_id: state.currentEval.job_posting_id,
          application_id: state.currentEval.application_id,
          external_job_id: state.currentRawJob.external_job_id,
          company: state.currentRawJob.company,
          title: state.currentRawJob.title,
          action: "skipped",
          score: state.currentEval.match_score,
          reason: "用户手动跳过",
          dry_run: els.dryRunToggle.checked,
        }),
      });
    }
    state.cursor += 1;
    clearCurrentJobCard();
    state.running = true;
    state.busy = false;
    syncControlsState();
    await processNextJob();
  } catch (err) {
    stopQueueUI();
    appendLog(`跳过岗位失败：${String(err)}`);
  } finally {
    state.busy = false;
    syncControlsState();
  }
});

els.sendGreetBtn.addEventListener("click", async () => {
  clearAutoTimer();
  if (state.pausedByRisk || state.busy) return;
  if (
    state.currentEval &&
    (state.currentEval.quota_exceeded || state.currentEval.duplicate) &&
    !els.dryRunToggle.checked
  ) {
    syncControlsState();
    appendLog("当前岗位受安全配额或去重保护限制，禁止发送真实招呼");
    return;
  }
  state.busy = true;
  syncControlsState();
  try {
    const ok = await executeCurrentGreeting();
    if (!ok || state.pausedByRisk) {
      return;
    }
    state.cursor += 1;
    clearCurrentJobCard();
    state.running = true;
    state.busy = false;
    syncControlsState();
    await processNextJob();
  } catch (err) {
    stopQueueUI();
    appendLog(`发送招呼失败：${String(err)}`);
  } finally {
    state.busy = false;
    syncControlsState();
  }
});

els.resumeRiskBtn.addEventListener("click", async () => {
  els.resumeRiskBtn.disabled = true;
  try {
    const check = await sendToActiveTab({ type: "CHECK_RISK" });
    if (check?.riskPaused) {
      els.riskReason.textContent = check.reason;
      playAlertBeep();
      return;
    }
    state.pausedByRisk = false;
    state.cancelBatch = false;
    els.riskBanner.classList.add("hidden");
    syncControlsState();
    setBatchProgress("安全验证已通过，可继续抓取或批量投递");
    appendLog("人工安全验证已通过，已解锁操作");
  } catch (err) {
    appendLog(String(err));
  } finally {
    els.resumeRiskBtn.disabled = false;
  }
});

/**
 * 从当前浏览器读取 Boss 直聘 / 企查查 / 爱企查 Cookie 并回传本地后端，供无头或后台探测复用登录态
 */
async function syncCookiesToBackend(target) {
  const domainMap = {
    boss: ["zhipin.com"],
    qichacha: ["qcc.com"],
    aiqicha: ["aiqicha.baidu.com", "baidu.com"],
  };
  const labelMap = { boss: "Boss直聘", qichacha: "企查查", aiqicha: "爱企查" };
  const domains = domainMap[target] || ["zhipin.com"];
  if (!chrome.cookies?.getAll) {
    appendLog("扩展缺少 cookies 权限，请在 chrome://extensions 点刷新扩展后再试");
    return;
  }

  if (els.cookieSyncStatus) {
    els.cookieSyncStatus.textContent = `正在读取 ${labelMap[target]} 登录凭据...`;
    els.cookieSyncStatus.className = "sp-sync-status";
  }

  try {
    const batches = await Promise.all(domains.map((domain) => chrome.cookies.getAll({ domain })));
    const rawCookies = batches.flat().map((c) => ({
      name: c.name,
      value: c.value,
      domain: c.domain,
      path: c.path || "/",
      httpOnly: Boolean(c.httpOnly),
      secure: Boolean(c.secure),
      sameSite: c.sameSite || null,
      expirationDate: typeof c.expirationDate === "number" ? c.expirationDate : null,
    }));
    if (rawCookies.length === 0) {
      const msg = `当前浏览器未找到 ${labelMap[target]} Cookie，请先在标签页登录该网站`;
      if (els.cookieSyncStatus) {
        els.cookieSyncStatus.textContent = msg;
        els.cookieSyncStatus.className = "sp-sync-status warn";
      }
      appendLog(msg);
      return;
    }

    const res = await apiJson("/api/boss/worker/import-cookies", {
      method: "POST",
      body: JSON.stringify({ target, cookies: rawCookies }),
    });
    if (els.cookieSyncStatus) {
      els.cookieSyncStatus.textContent = res.message;
      els.cookieSyncStatus.className = `sp-sync-status ${res.has_auth_cookie ? "ok" : "warn"}`;
    }
    appendLog(res.message);
  } catch (err) {
    const errText = `同步 ${labelMap[target]} Cookie 失败：${String(err)}`;
    if (els.cookieSyncStatus) {
      els.cookieSyncStatus.textContent = errText;
      els.cookieSyncStatus.className = "sp-sync-status warn";
    }
    appendLog(errText);
  }
}

els.syncBossCookieBtn?.addEventListener("click", () => syncCookiesToBackend("boss"));
els.syncQccCookieBtn?.addEventListener("click", () => syncCookiesToBackend("qichacha"));
els.syncAiqichaCookieBtn?.addEventListener("click", () => syncCookiesToBackend("aiqicha"));

// 侧边栏初始化入口：同步按钮禁用态、加载初始配置与候选池，并每 45 秒向后台发送心跳保活
syncControlsState();
void loadInitialState();

setInterval(() => {
  try {
    chrome.runtime.sendMessage({ type: "PING_HEARTBEAT" })?.catch?.(() => {});
  } catch {
    // 忽略 MV3 Service Worker 唤醒瞬间的偶发错误
  }
}, 45000);
