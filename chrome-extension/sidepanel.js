const API_BASE = "http://127.0.0.1:8000";
const { computeSafeDelayMs } = window.OfferPilotSelectors;

const state = {
  config: null,
  versions: [],
  scannedJobs: [],
  cursor: 0,
  running: false,
  pausedByRisk: false,
  currentEval: null,
  currentRawJob: null,
};

const els = {
  backendBadge: document.getElementById("backendBadge"),
  riskBanner: document.getElementById("riskBanner"),
  riskReason: document.getElementById("riskReason"),
  resumeRiskBtn: document.getElementById("resumeRiskBtn"),
  resumeSelect: document.getElementById("resumeSelect"),
  imageReadyBadge: document.getElementById("imageReadyBadge"),
  exportPngBtn: document.getElementById("exportPngBtn"),
  modeSelect: document.getElementById("modeSelect"),
  dryRunToggle: document.getElementById("dryRunToggle"),
  quotaText: document.getElementById("quotaText"),
  thresholdText: document.getElementById("thresholdText"),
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
};

function appendLog(text) {
  const li = document.createElement("li");
  const ts = new Date().toLocaleTimeString("zh-CN", { hour12: false });
  li.textContent = `[${ts}] ${text}`;
  els.logList.prepend(li);
  while (els.logList.children.length > 30) {
    els.logList.removeChild(els.logList.lastChild);
  }
}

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

async function apiJson(path, init = {}) {
  const resp = await fetch(`${API_BASE}${path}`, {
    headers: { "Content-Type": "application/json", ...(init.headers || {}) },
    ...init,
  });
  if (!resp.ok) {
    throw new Error(`HTTP ${resp.status}`);
  }
  return resp.json();
}

async function getActiveBossTab() {
  const tabs = await chrome.tabs.query({ active: true, lastFocusedWindow: true });
  const tab = tabs[0];
  if (!tab?.id || !tab.url?.startsWith("https://www.zhipin.com")) {
    throw new Error("请先切换到已打开的 https://www.zhipin.com 标签页");
  }
  return tab;
}

async function sendToActiveTab(message) {
  const tab = await getActiveBossTab();
  return chrome.tabs.sendMessage(tab.id, message);
}

function refreshResumeImageBadge() {
  const selectedId = Number(els.resumeSelect.value);
  const ver = state.versions.find((v) => v.id === selectedId);
  if (!ver) {
    els.imageReadyBadge.textContent = "请先在工作台上传简历";
    els.exportPngBtn.classList.add("hidden");
    return;
  }
  if (ver.exported_image_url) {
    els.imageReadyBadge.textContent = "高清长图已就绪";
    els.exportPngBtn.classList.add("hidden");
  } else {
    els.imageReadyBadge.textContent = "未生成 PNG 长图";
    els.exportPngBtn.classList.remove("hidden");
  }
}

async function loadInitialState() {
  try {
    const [config, versions] = await Promise.all([
      apiJson("/api/boss/config"),
      apiJson("/api/resume/versions"),
    ]);
    state.config = config;
    state.versions = versions;

    els.backendBadge.textContent = "已连接本地工作台";
    els.backendBadge.className = "sp-status ok";

    els.modeSelect.value = config.mode;
    els.dryRunToggle.checked = Boolean(config.dry_run);
    els.quotaText.textContent = `今日真实打招呼：${config.daily_sent_count} / ${config.daily_limit}`;
    els.thresholdText.textContent = `阈值 ≥ ${config.score_threshold} 分`;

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
    refreshResumeImageBadge();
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

async function triggerRiskPause(reason, rawJob = null) {
  state.running = false;
  state.pausedByRisk = true;
  els.pauseQueueBtn.classList.add("hidden");
  els.startQueueBtn.disabled = false;
  els.riskReason.textContent = reason;
  els.riskBanner.classList.remove("hidden");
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
  els.sendGreetBtn.textContent = els.dryRunToggle.checked ? "模拟演练 (不发真实消息)" : "发送招呼 (+ 长图)";
}

async function fetchResumePngPayload(versionId) {
  const ver = state.versions.find((v) => v.id === versionId);
  if (!ver?.exported_image_url) return null;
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

async function processNextJob() {
  if (!state.running || state.pausedByRisk) return;
  if (state.cursor >= state.scannedJobs.length) {
    state.running = false;
    els.pauseQueueBtn.classList.add("hidden");
    els.startQueueBtn.disabled = false;
    appendLog("当前列表岗位已处理完毕");
    return;
  }

  const rawJob = state.scannedJobs[state.cursor];
  appendLog(`读取岗位：${rawJob.company} - ${rawJob.title}`);
  const detail = await sendToActiveTab({ type: "SELECT_AND_READ_JOB", index: rawJob.index });
  if (!detail?.ok) {
    if (detail?.riskPaused) {
      await triggerRiskPause(detail.reason, rawJob);
      return;
    }
    state.cursor += 1;
    await processNextJob();
    return;
  }

  const fullJob = { ...rawJob, jd_text: detail.jd_text, hr_active_text: detail.hr_active_text };
  const evalData = await apiJson("/api/boss/evaluate", {
    method: "POST",
    body: JSON.stringify({
      ...fullJob,
      resume_version_id: Number(els.resumeSelect.value) || null,
    }),
  });
  renderEvaluatedJob(fullJob, evalData);
  els.quotaText.textContent = `今日真实打招呼：${evalData.daily_sent_count} / ${evalData.daily_limit}`;

  if (evalData.quota_exceeded) {
    state.running = false;
    els.pauseQueueBtn.classList.add("hidden");
    els.startQueueBtn.disabled = false;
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
      appendLog(`自动跳过：${fullJob.company}（${evalData.blocked_reason}）`);
      state.cursor += 1;
      setTimeout(() => void processNextJob(), 1200);
      return;
    }

    await executeCurrentGreeting();
    const delayMs = computeSafeDelayMs(state.config?.delay_min_sec, state.config?.delay_max_sec);
    appendLog(`节流等待 ${Math.round(delayMs / 1000)}s 后处理下一岗...`);
    state.cursor += 1;
    setTimeout(() => void processNextJob(), els.dryRunToggle.checked ? 1500 : delayMs);
  } else {
    state.running = false;
    els.pauseQueueBtn.classList.add("hidden");
    els.startQueueBtn.disabled = false;
  }
}

async function executeCurrentGreeting() {
  if (!state.currentEval || !state.currentRawJob) return;
  const dryRun = els.dryRunToggle.checked;
  const greetingText = els.greetingInput.value.trim();
  const resumeId = Number(els.resumeSelect.value) || null;
  const imagePayload = !dryRun && resumeId ? await fetchResumePngPayload(resumeId) : null;

  const execRes = await sendToActiveTab({
    type: "EXECUTE_GREET",
    payload: { greetingText, dryRun, imagePayload },
  });

  if (!execRes?.ok && execRes?.riskPaused) {
    await triggerRiskPause(execRes.reason, state.currentRawJob);
    return;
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
      image_status: execRes?.imageStatus || "not_sent",
      reason: execRes?.detail || "",
      dry_run: dryRun,
    }),
  });
  els.quotaText.textContent = `今日真实打招呼：${recorded.daily_sent_count} / ${recorded.daily_limit}`;
  appendLog(`${dryRun ? "[演练] " : ""}${state.currentRawJob.company}：${execRes?.detail || "已记录"}`);
}

els.resumeSelect.addEventListener("change", refreshResumeImageBadge);

els.exportPngBtn.addEventListener("click", async () => {
  const vid = Number(els.resumeSelect.value);
  if (!vid) return;
  els.exportPngBtn.disabled = true;
  try {
    await apiJson(`/api/resume/versions/${vid}/export`, {
      method: "POST",
      body: JSON.stringify({ format: "png" }),
    });
    await loadInitialState();
    appendLog("已生成高清简历长图 PNG");
  } catch (err) {
    appendLog(`生成长图失败：${String(err)}`);
  } finally {
    els.exportPngBtn.disabled = false;
  }
});

els.scanBtn.addEventListener("click", async () => {
  await runScan();
});

els.startQueueBtn.addEventListener("click", async () => {
  if (state.scannedJobs.length === 0) {
    const scanned = await runScan();
    if (!scanned) return;
  }
  state.running = true;
  state.pausedByRisk = false;
  els.startQueueBtn.disabled = true;
  els.pauseQueueBtn.classList.remove("hidden");
  await processNextJob();
});

els.pauseQueueBtn.addEventListener("click", () => {
  state.running = false;
  els.pauseQueueBtn.classList.add("hidden");
  els.startQueueBtn.disabled = false;
  appendLog("用户手动暂停队列");
});

els.skipJobBtn.addEventListener("click", async () => {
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
  state.running = true;
  await processNextJob();
});

els.sendGreetBtn.addEventListener("click", async () => {
  await executeCurrentGreeting();
  state.cursor += 1;
  state.running = true;
  await processNextJob();
});

els.resumeRiskBtn.addEventListener("click", async () => {
  try {
    const check = await sendToActiveTab({ type: "CHECK_RISK" });
    if (check?.riskPaused) {
      els.riskReason.textContent = check.reason;
      playAlertBeep();
      return;
    }
    state.pausedByRisk = false;
    els.riskBanner.classList.add("hidden");
    appendLog("人工安全验证已通过，准备恢复队列");
  } catch (err) {
    appendLog(String(err));
  }
});

void loadInitialState();

setInterval(() => {
  try {
    chrome.runtime.sendMessage({ type: "PING_HEARTBEAT" })?.catch?.(() => {});
  } catch {
    // Ignore transient MV3 service worker wake-up errors.
  }
}, 45000);
