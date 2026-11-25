const API_BASE = "http://127.0.0.1:8000";
const { computeSafeDelayMs } = window.OfferPilotSelectors;

const state = {
  config: null,
  versions: [],
  scannedJobs: [],
  cursor: 0,
  running: false,
  pausedByRisk: false,
  autoTimerId: null,
  busy: false,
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

function clearAutoTimer() {
  if (state.autoTimerId !== null) {
    clearTimeout(state.autoTimerId);
    state.autoTimerId = null;
  }
}

function setActionButtonsDisabled(disabled) {
  els.startQueueBtn.disabled = disabled;
  els.sendGreetBtn.disabled = disabled;
  els.skipJobBtn.disabled = disabled;
}

function stopQueueUI() {
  clearAutoTimer();
  state.running = false;
  els.pauseQueueBtn.classList.add("hidden");
  els.startQueueBtn.disabled = state.pausedByRisk;
}

function updateActionLabels() {
  els.sendGreetBtn.textContent = els.dryRunToggle.checked
    ? "模拟演练 (不发真实消息)"
    : "发送招呼 (+ 长图)";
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

function refreshResumeImageBadge(imageReadyHint = null) {
  const selectedId = Number(els.resumeSelect.value);
  const ver = state.versions.find((v) => v.id === selectedId);
  if (!ver) {
    els.imageReadyBadge.textContent = "请先在工作台上传简历";
    els.exportPngBtn.classList.add("hidden");
    return;
  }
  const isReady = Boolean(ver.exported_image_url) || imageReadyHint === true;
  if (isReady) {
    if (imageReadyHint === true && !ver.exported_image_url) {
      ver.exported_image_url = `/api/resume/versions/${ver.id}/download/png`;
    }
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
    updateActionLabels();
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
  clearAutoTimer();
  state.running = false;
  state.pausedByRisk = true;
  els.pauseQueueBtn.classList.add("hidden");
  setActionButtonsDisabled(true);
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
  refreshResumeImageBadge(evalData?.resume_image_ready ?? null);
  updateActionLabels();
}

async function fetchResumePngPayload(versionId, imageReadyHint = false) {
  let ver = state.versions.find((v) => v.id === versionId);
  if (!ver) return null;
  if (!ver.exported_image_url && !imageReadyHint) {
    try {
      const latestVersions = await apiJson("/api/resume/versions");
      state.versions = latestVersions;
      ver = state.versions.find((v) => v.id === versionId) || ver;
      refreshResumeImageBadge(imageReadyHint);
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
    const imageReadyHint = Boolean(state.currentEval?.resume_image_ready);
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
    appendLog(`${dryRun ? "[演练] " : ""}${state.currentRawJob.company}：${execRes.detail || "已记录"}`);
    return true;
  } catch (err) {
    stopQueueUI();
    appendLog(`执行打招呼异常：${String(err)}`);
    return false;
  }
}

async function processNextJob() {
  if (!state.running || state.pausedByRisk) return;
  clearAutoTimer();

  if (state.cursor >= state.scannedJobs.length) {
    stopQueueUI();
    appendLog("当前列表岗位已处理完毕");
    return;
  }

  try {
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
        clearAutoTimer();
        state.autoTimerId = setTimeout(() => {
          state.autoTimerId = null;
          void processNextJob();
        }, 1200);
        return;
      }

      const ok = await executeCurrentGreeting();
      if (!ok || state.pausedByRisk || !state.running) return;

      const delayMs = computeSafeDelayMs(state.config?.delay_min_sec, state.config?.delay_max_sec);
      appendLog(`节流等待 ${Math.round(delayMs / 1000)}s 后处理下一岗...`);
      state.cursor += 1;
      clearAutoTimer();
      state.autoTimerId = setTimeout(() => {
        state.autoTimerId = null;
        void processNextJob();
      }, els.dryRunToggle.checked ? 1500 : delayMs);
    } else {
      stopQueueUI();
    }
  } catch (err) {
    stopQueueUI();
    appendLog(`处理岗位异常：${String(err)}`);
  }
}

els.resumeSelect.addEventListener("change", () => refreshResumeImageBadge());
els.dryRunToggle.addEventListener("change", updateActionLabels);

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
  if (state.pausedByRisk || state.busy) return;
  state.busy = true;
  els.scanBtn.disabled = true;
  try {
    await runScan();
  } finally {
    state.busy = false;
    els.scanBtn.disabled = false;
  }
});

els.startQueueBtn.addEventListener("click", async () => {
  if (state.pausedByRisk || state.busy) return;
  clearAutoTimer();
  state.busy = true;
  els.startQueueBtn.disabled = true;
  try {
    if (state.scannedJobs.length === 0 || state.cursor >= state.scannedJobs.length) {
      const scanned = await runScan();
      if (!scanned || state.pausedByRisk) {
        return;
      }
    }
    state.running = true;
    els.pauseQueueBtn.classList.remove("hidden");
    await processNextJob();
  } catch (err) {
    stopQueueUI();
    appendLog(`启动队列失败：${String(err)}`);
  } finally {
    state.busy = false;
    if (!state.running) {
      els.startQueueBtn.disabled = state.pausedByRisk;
    }
  }
});

els.pauseQueueBtn.addEventListener("click", () => {
  stopQueueUI();
  appendLog("用户手动暂停队列");
});

els.skipJobBtn.addEventListener("click", async () => {
  if (state.pausedByRisk || state.busy) return;
  state.busy = true;
  els.skipJobBtn.disabled = true;
  els.sendGreetBtn.disabled = true;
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
    state.running = true;
    els.startQueueBtn.disabled = true;
    els.pauseQueueBtn.classList.remove("hidden");
    await processNextJob();
  } catch (err) {
    stopQueueUI();
    appendLog(`跳过岗位失败：${String(err)}`);
  } finally {
    state.busy = false;
    els.skipJobBtn.disabled = state.pausedByRisk;
    els.sendGreetBtn.disabled = state.pausedByRisk;
    if (!state.running) {
      els.startQueueBtn.disabled = state.pausedByRisk;
    }
  }
});

els.sendGreetBtn.addEventListener("click", async () => {
  if (state.pausedByRisk || state.busy) return;
  state.busy = true;
  els.sendGreetBtn.disabled = true;
  els.skipJobBtn.disabled = true;
  try {
    const ok = await executeCurrentGreeting();
    if (!ok || state.pausedByRisk) {
      return;
    }
    state.cursor += 1;
    state.running = true;
    els.startQueueBtn.disabled = true;
    els.pauseQueueBtn.classList.remove("hidden");
    await processNextJob();
  } catch (err) {
    stopQueueUI();
    appendLog(`发送招呼失败：${String(err)}`);
  } finally {
    state.busy = false;
    els.sendGreetBtn.disabled = state.pausedByRisk;
    els.skipJobBtn.disabled = state.pausedByRisk;
    if (!state.running) {
      els.startQueueBtn.disabled = state.pausedByRisk;
    }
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
    els.riskBanner.classList.add("hidden");
    setActionButtonsDisabled(false);
    appendLog("人工安全验证已通过，准备恢复队列");
  } catch (err) {
    appendLog(String(err));
  } finally {
    els.resumeRiskBtn.disabled = false;
  }
});

updateActionLabels();
void loadInitialState();

setInterval(() => {
  try {
    chrome.runtime.sendMessage({ type: "PING_HEARTBEAT" })?.catch?.(() => {});
  } catch {
    // Ignore transient MV3 service worker wake-up errors.
  }
}, 45000);
