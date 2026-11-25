import assert from "node:assert/strict";
import fs from "node:fs";
import { createRequire } from "node:module";
import path from "node:path";
import test from "node:test";
import { fileURLToPath } from "node:url";
import vm from "node:vm";

const __dirname = path.dirname(fileURLToPath(import.meta.url));
const require = createRequire(import.meta.url);
const requiredSelectors = require("../selectors.js");
const {
  BOSS_SELECTORS,
  computeSafeDelayMs,
  detectRiskState,
  extractJobIdFromUrl,
} = requiredSelectors?.BOSS_SELECTORS ? requiredSelectors : globalThis.OfferPilotSelectors;

test("extractJobIdFromUrl parses zhipin job detail URLs cleanly", () => {
  assert.equal(
    extractJobIdFromUrl("https://www.zhipin.com/job_detail/abc123XYZ.html?ka=search_list"),
    "abc123XYZ"
  );
  assert.equal(
    extractJobIdFromUrl("https://www.zhipin.com/web/geek/job?jobId=job_998"),
    "job_998"
  );
  assert.equal(extractJobIdFromUrl(""), "");
});

test("detectRiskState triggers circuit-breaker on captcha URLs, modals, or login walls", () => {
  assert.deepEqual(
    detectRiskState({
      url: "https://www.zhipin.com/web/user/safe/verify-slider",
      title: "安全验证",
      bodyText: "请拖动滑块完成验证",
      visibleSelectors: [],
    }),
    { riskPaused: true, reason: "检测到 Boss 直聘安全校验或登录页面，请先在左侧原网页手动完成验证" }
  );

  assert.equal(
    detectRiskState({
      url: "https://www.zhipin.com/web/geek/job?query=Java",
      title: "Boss直聘",
      bodyText: "正常职位列表",
      visibleSelectors: [".geetest_panel"],
    }).riskPaused,
    true
  );

  assert.deepEqual(
    detectRiskState({
      url: "https://www.zhipin.com/web/geek/job?query=Java",
      title: "Java-BOSS直聘",
      bodyText: "后端开发工程师 25-40K",
      visibleSelectors: [],
    }),
    { riskPaused: false, reason: "" }
  );
});

test("computeSafeDelayMs stays bounded within [minSec, maxSec] and BOSS_SELECTORS defines image/greet selectors", () => {
  for (let i = 0; i < 20; i += 1) {
    const ms = computeSafeDelayMs(18, 42);
    assert.ok(ms >= 18000 && ms <= 42000);
  }
  assert.ok(Array.isArray(BOSS_SELECTORS.jobCards) && BOSS_SELECTORS.jobCards.length >= 2);
  assert.ok(Array.isArray(BOSS_SELECTORS.greetButtons) && BOSS_SELECTORS.greetButtons.length >= 2);
  assert.ok(Array.isArray(BOSS_SELECTORS.chatImageInputs) && BOSS_SELECTORS.chatImageInputs.length >= 2);
});

test("extractJobIdFromUrl handles encryptJobId/lid/malformed URLs and detectRiskState catches keywords", () => {
  assert.equal(
    extractJobIdFromUrl("https://www.zhipin.com/web/geek/job?encryptJobId=enc_42&lid=lid_9"),
    "enc_42"
  );
  assert.equal(
    extractJobIdFromUrl("https://www.zhipin.com/web/geek/job?lid=lid_only"),
    "lid_only"
  );
  assert.equal(extractJobIdFromUrl("not a valid :::// url"), "");
  assert.equal(
    detectRiskState({
      url: "https://www.zhipin.com/web/geek/job",
      title: "招聘",
      bodyText: "请先登录后查看完整职位信息",
      visibleSelectors: [],
    }).riskPaused,
    true
  );
});

test("manifest.json uses MV3 minimal permissions without unused scripting", () => {
  const manifestPath = path.resolve(__dirname, "../manifest.json");
  const manifest = JSON.parse(fs.readFileSync(manifestPath, "utf8"));
  assert.equal(manifest.manifest_version, 3);
  assert.ok(Array.isArray(manifest.permissions));
  assert.ok(!manifest.permissions.includes("scripting"));
  assert.deepEqual(manifest.permissions, ["sidePanel", "activeTab", "tabs", "storage"]);
  assert.ok(manifest.host_permissions.includes("https://www.zhipin.com/*"));
});

function createFakeElement(tag = "div") {
  const listeners = new Map();
  const classes = new Set();
  const el = {
    tagName: tag.toUpperCase(),
    disabled: false,
    checked: false,
    value: "",
    textContent: "",
    className: "",
    children: [],
    classList: {
      add: (...names) => names.forEach((n) => classes.add(n)),
      remove: (...names) => names.forEach((n) => classes.delete(n)),
      toggle: (name, force) => {
        if (force === undefined) {
          if (classes.has(name)) classes.delete(name);
          else classes.add(name);
        } else if (force) {
          classes.add(name);
        } else {
          classes.delete(name);
        }
      },
      contains: (name) => classes.has(name),
    },
    prepend: (child) => {
      el.children.unshift(child);
    },
    appendChild: (child) => {
      el.children.push(child);
    },
    removeChild: (child) => {
      const idx = el.children.indexOf(child);
      if (idx >= 0) el.children.splice(idx, 1);
    },
    get lastChild() {
      return el.children[el.children.length - 1] ?? null;
    },
    set innerHTML(val) {
      if (val === "") el.children = [];
    },
    addEventListener: (type, fn) => {
      if (!listeners.has(type)) listeners.set(type, []);
      listeners.get(type).push(fn);
    },
    async trigger(type) {
      const fns = listeners.get(type) || [];
      for (const fn of fns) {
        await fn({ target: el });
      }
    },
  };
  return el;
}

async function createSidepanelHarness({
  config,
  versionsBefore,
  versionsAfterExport = versionsBefore,
  jobs = [],
  evalHandler,
  tabMessageHandler,
}) {
  const elements = new Map();
  const getEl = (id) => {
    if (!elements.has(id)) {
      const el = createFakeElement();
      if (id === "dryRunToggle") el.checked = true;
      if (id === "modeSelect") el.value = "confirm";
      elements.set(id, el);
    }
    return elements.get(id);
  };

  let exported = false;
  const fetchCalls = [];
  const timers = new Map();
  let nextTimerId = 1;
  const clearedTimers = [];

  const sandbox = {
    window: { OfferPilotSelectors: { computeSafeDelayMs } },
    document: {
      getElementById: getEl,
      createElement: (tag) => createFakeElement(tag),
    },
    chrome: {
      tabs: {
        query: async () => [{ id: 101, url: "https://www.zhipin.com/web/geek/job" }],
        sendMessage: async (_tabId, msg) => {
          if (tabMessageHandler) return tabMessageHandler(msg);
          if (msg.type === "SCAN_JOBS") return { ok: true, riskPaused: false, jobs };
          if (msg.type === "SELECT_AND_READ_JOB") {
            return { ok: true, riskPaused: false, jd_text: "Java Spring Boot", hr_active_text: "刚刚活跃" };
          }
          if (msg.type === "EXECUTE_GREET") {
            return { ok: true, riskPaused: false, imageStatus: "not_sent", detail: "Dry-Run ok" };
          }
          return { ok: true };
        },
      },
      runtime: {
        sendMessage: async () => ({ ok: true }),
      },
    },
    fetch: async (url, init = {}) => {
      const method = (init.method || "GET").toUpperCase();
      fetchCalls.push({ url, method, body: init.body ? JSON.parse(init.body) : null });
      if (url.endsWith("/api/boss/config")) {
        return { ok: true, status: 200, json: async () => config };
      }
      if (url.endsWith("/api/resume/versions")) {
        return {
          ok: true,
          status: 200,
          json: async () => (exported ? versionsAfterExport : versionsBefore),
        };
      }
      if (url.includes("/export") && method === "POST") {
        exported = true;
        return { ok: true, status: 200, json: async () => ({ format: "png" }) };
      }
      if (url.endsWith("/api/boss/evaluate")) {
        const body = JSON.parse(init.body);
        return { ok: true, status: 200, json: async () => evalHandler(body) };
      }
      if (url.endsWith("/api/boss/record-action")) {
        return {
          ok: true,
          status: 200,
          json: async () => ({
            ok: true,
            action: "dry_run",
            daily_sent_count: config.daily_sent_count,
            daily_limit: config.daily_limit,
          }),
        };
      }
      throw new Error(`Unexpected fetch: ${method} ${url}`);
    },
    setTimeout: (fn, ms) => {
      const id = nextTimerId++;
      timers.set(id, { fn, ms });
      return id;
    },
    clearTimeout: (id) => {
      clearedTimers.push(id);
      timers.delete(id);
    },
    setInterval: () => 9999,
    clearInterval: () => {},
    Number,
    Boolean,
    String,
    Math,
    Date,
    JSON,
    Promise,
    Error,
  };

  const sidepanelPath = path.resolve(__dirname, "../sidepanel.js");
  const code = `${fs.readFileSync(sidepanelPath, "utf8")}\nglobalThis.__SP_INTERNALS__ = { state, els, processNextJob, refreshResumeImageBadge };`;
  vm.runInNewContext(code, sandbox, { filename: "sidepanel.js" });
  await new Promise((r) => setTimeout(r, 0));
  return {
    ...sandbox.__SP_INTERNALS__,
    fetchCalls,
    timers,
    clearedTimers,
  };
}

test("sidepanel exportPngBtn preserves unsaved controls and Minor #1 avoids cross-version imageReadyHint", async () => {
  const h = await createSidepanelHarness({
    config: {
      default_resume_version_id: 1,
      mode: "confirm",
      dry_run: true,
      score_threshold: 75,
      delay_min_sec: 18,
      delay_max_sec: 42,
      daily_limit: 60,
      daily_sent_count: 2,
    },
    versionsBefore: [
      { id: 1, version_name: "Java版", exported_image_url: "/api/resume/versions/1/download/png" },
      { id: 2, version_name: "AI版", exported_image_url: null },
    ],
    versionsAfterExport: [
      { id: 1, version_name: "Java版", exported_image_url: "/api/resume/versions/1/download/png" },
      { id: 2, version_name: "AI版", exported_image_url: "/api/resume/versions/2/download/png" },
    ],
  });

  // Simulate an evaluation done on version 1 with resume_image_ready = true
  h.state.currentEval = { resume_version_id: 1, resume_image_ready: true };
  // User changes unsaved controls: dryRun=false, mode="auto", resumeSelect="2"
  h.els.dryRunToggle.checked = false;
  h.els.modeSelect.value = "auto";
  h.els.resumeSelect.value = "2";
  await h.els.resumeSelect.trigger("change");

  // Minor #1: version 2 has no exported_image_url and must NOT inherit version 1's resume_image_ready
  assert.equal(h.els.imageReadyBadge.textContent, "未生成 PNG 长图");
  assert.equal(h.els.exportPngBtn.classList.contains("hidden"), false);

  // Export PNG for version 2 -> only fetches /api/resume/versions and preserves unsaved switches
  const configCallsBefore = h.fetchCalls.filter((c) => c.url.endsWith("/api/boss/config")).length;
  await h.els.exportPngBtn.trigger("click");
  const configCallsAfter = h.fetchCalls.filter((c) => c.url.endsWith("/api/boss/config")).length;
  assert.equal(configCallsAfter, configCallsBefore);
  assert.equal(h.els.dryRunToggle.checked, false);
  assert.equal(h.els.modeSelect.value, "auto");
  assert.equal(h.els.resumeSelect.value, "2");
  assert.equal(h.els.imageReadyBadge.textContent, "高清长图已就绪");
});

test("sidepanel auto mode clears job card during throttle wait, disables action buttons, and clears timer on scanBtn", async () => {
  const h = await createSidepanelHarness({
    config: {
      default_resume_version_id: 1,
      mode: "auto",
      dry_run: true,
      score_threshold: 75,
      delay_min_sec: 18,
      delay_max_sec: 42,
      daily_limit: 60,
      daily_sent_count: 0,
    },
    versionsBefore: [{ id: 1, version_name: "Java版", exported_image_url: "/api/resume/versions/1/download/png" }],
    jobs: [
      { index: 0, external_job_id: "j1", title: "Java", company: "字节", salary_range: "30K", city: "北京", hr_name: "李" },
      { index: 1, external_job_id: "j2", title: "AI", company: "腾讯", salary_range: "35K", city: "深圳", hr_name: "王" },
    ],
    evalHandler: () => ({
      passed: true,
      blocked_reason: "",
      duplicate: false,
      quota_exceeded: false,
      match_score: 90,
      missing_keywords: [],
      greeting: "您好",
      reason: "匹配",
      job_posting_id: 1,
      application_id: 1,
      resume_version_id: 1,
      resume_version_name: "Java版",
      resume_image_ready: true,
      daily_sent_count: 0,
      daily_limit: 60,
    }),
  });

  await h.els.startQueueBtn.trigger("click");

  // During auto throttle wait after job 0: cursor advanced to 1, current card cleared & hidden, skip/send disabled, timer pending
  assert.equal(h.state.cursor, 1);
  assert.equal(h.state.running, true);
  assert.equal(h.state.busy, false);
  assert.equal(h.state.currentRawJob, null);
  assert.equal(h.state.currentEval, null);
  assert.equal(h.els.currentJobCard.classList.contains("hidden"), true);
  assert.equal(h.els.skipJobBtn.disabled, true);
  assert.equal(h.els.sendGreetBtn.disabled, true);
  assert.equal(h.timers.size, 1);

  // Concurrent guard: calling processNextJob() while busy=true exits immediately without sending tab messages
  const msgCountBefore = h.fetchCalls.length;
  h.state.busy = true;
  await h.processNextJob();
  assert.equal(h.fetchCalls.length, msgCountBefore);
  h.state.busy = false;

  // Clicking scanBtn clears pending autoTimerId immediately and stops the running auto queue
  await h.els.scanBtn.trigger("click");
  assert.equal(h.timers.size, 0);
  assert.equal(h.state.autoTimerId, null);
  assert.equal(h.state.running, false);
});

test("sidepanel updateActionLabels disables sendGreetBtn on quota_exceeded or duplicate when dryRun is unchecked", async () => {
  const h = await createSidepanelHarness({
    config: {
      default_resume_version_id: 1,
      mode: "confirm",
      dry_run: false,
      score_threshold: 75,
      delay_min_sec: 18,
      delay_max_sec: 42,
      daily_limit: 1,
      daily_sent_count: 1,
    },
    versionsBefore: [{ id: 1, version_name: "Java版", exported_image_url: "/api/resume/versions/1/download/png" }],
    jobs: [
      { index: 0, external_job_id: "j1", title: "Java", company: "阿里", salary_range: "30K", city: "杭州", hr_name: "张" },
    ],
    evalHandler: () => ({
      passed: false,
      blocked_reason: "已达今日安全投递上限（1/1）",
      duplicate: false,
      quota_exceeded: true,
      match_score: 0,
      missing_keywords: [],
      greeting: "",
      reason: "已达今日安全投递上限（1/1）",
      job_posting_id: 10,
      application_id: 20,
      resume_version_id: 1,
      resume_version_name: "Java版",
      resume_image_ready: true,
      daily_sent_count: 1,
      daily_limit: 1,
    }),
  });

  await h.els.startQueueBtn.trigger("click");

  assert.equal(h.state.running, false);
  assert.equal(h.els.sendGreetBtn.disabled, true);
  assert.match(h.els.sendGreetBtn.textContent, /配额已满/);

  // Toggling Dry-Run ON allows simulated preview
  h.els.dryRunToggle.checked = true;
  await h.els.dryRunToggle.trigger("change");
  assert.equal(h.els.sendGreetBtn.disabled, false);
  assert.match(h.els.sendGreetBtn.textContent, /模拟演练/);

  // Toggling Dry-Run OFF again re-locks sendGreetBtn on duplicate too
  h.state.currentEval = { ...h.state.currentEval, quota_exceeded: false, duplicate: true };
  h.els.dryRunToggle.checked = false;
  await h.els.dryRunToggle.trigger("change");
  assert.equal(h.els.sendGreetBtn.disabled, true);
  assert.match(h.els.sendGreetBtn.textContent, /已投重复/);
});
