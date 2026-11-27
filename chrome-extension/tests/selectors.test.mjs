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
  decodeBossSalary,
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
  assert.ok(BOSS_SELECTORS.jobCards.some((s) => s.includes("job-card-box")));
  assert.ok(BOSS_SELECTORS.detailJdText.some((s) => s.includes("desc")));
  assert.ok(BOSS_SELECTORS.greetButtons.some((s) => s.includes("op-btn-chat")));
  assert.ok(Array.isArray(BOSS_SELECTORS.detailHrName) && BOSS_SELECTORS.detailHrName.length >= 1);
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

test("manifest.json uses MV3 minimal permissions without unused scripting and document_end injection", () => {
  const manifestPath = path.resolve(__dirname, "../manifest.json");
  const manifest = JSON.parse(fs.readFileSync(manifestPath, "utf8"));
  assert.equal(manifest.manifest_version, 3);
  assert.ok(Array.isArray(manifest.permissions));
  assert.ok(!manifest.permissions.includes("scripting"));
  assert.deepEqual(manifest.permissions, ["sidePanel", "activeTab", "tabs", "storage", "cookies"]);
  assert.ok(manifest.host_permissions.includes("https://www.zhipin.com/*"));
  assert.ok(manifest.host_permissions.includes("https://www.qcc.com/*"));
  assert.ok(manifest.host_permissions.includes("https://aiqicha.baidu.com/*"));
  assert.ok(Array.isArray(manifest.content_scripts));
  assert.ok(manifest.content_scripts.every((s) => s.run_at === "document_end"));
});

function createFakeElement(tag = "div") {
  const listeners = new Map();
  const classes = new Set();
  const attrs = {};
  const el = {
    tagName: tag.toUpperCase(),
    disabled: false,
    checked: false,
    value: "",
    textContent: "",
    className: "",
    style: "",
    children: [],
    setAttribute: (k, v) => {
      attrs[k] = String(v);
    },
    getAttribute: (k) => (Object.prototype.hasOwnProperty.call(attrs, k) ? attrs[k] : null),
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
  cookieItems = [],
  importCookiesHandler,
  extraFetchHandler,
  autoRunShortTimers = false,
  tabCreateHandler,
  tabUpdateHandler,
  tabRemoveHandler,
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
  const tabCalls = [];
  const tabUrls = new Map([[101, "https://www.zhipin.com/web/geek/job"]]);
  let nextCreatedTabId = 200;

  const sandbox = {
    window: { OfferPilotSelectors: { computeSafeDelayMs, decodeBossSalary } },
    document: {
      getElementById: getEl,
      createElement: (tag) => createFakeElement(tag),
      querySelectorAll: () => [],
    },
    chrome: {
      tabs: {
        query: async () => [{ id: 101, url: tabUrls.get(101) }],
        get: async (tabId) => ({
          id: tabId,
          status: "complete",
          url: tabUrls.get(tabId) || "https://www.zhipin.com/web/geek/jobs",
        }),
        create: async (opts) => {
          const id = nextCreatedTabId++;
          tabUrls.set(id, opts.url);
          const t = { id, status: "complete", url: opts.url };
          tabCalls.push({ op: "create", opts, tab: t });
          if (tabCreateHandler) return tabCreateHandler(opts, t);
          return t;
        },
        update: async (tabId, opts) => {
          if (opts?.url) tabUrls.set(tabId, opts.url);
          tabCalls.push({ op: "update", tabId, opts });
          if (tabUpdateHandler) return tabUpdateHandler(tabId, opts);
          return { id: tabId, status: "complete", url: tabUrls.get(tabId) };
        },
        remove: async (tabId) => {
          tabUrls.delete(tabId);
          tabCalls.push({ op: "remove", tabId });
          if (tabRemoveHandler) return tabRemoveHandler(tabId);
        },
        sendMessage: async (tabId, msg) => {
          const curUrl = tabUrls.get(tabId) || "";
          if (tabMessageHandler) return tabMessageHandler(msg, tabId, curUrl);
          if (msg.type === "SCAN_JOBS") return { ok: true, riskPaused: false, jobs };
          if (msg.type === "SELECT_AND_READ_JOB") {
            return { ok: true, riskPaused: false, jd_text: "Java Spring Boot", hr_active_text: "刚刚活跃", company_full_name: "" };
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
      cookies: {
        getAll: async ({ domain }) => cookieItems.filter((c) => (c.domain || "").includes(domain)),
      },
    },
    fetch: async (url, init = {}) => {
      const method = (init.method || "GET").toUpperCase();
      const body = init.body ? JSON.parse(init.body) : null;
      fetchCalls.push({ url, method, body });
      if (extraFetchHandler) {
        const custom = await extraFetchHandler(url, method, body);
        if (custom) return custom;
      }
      if (url.endsWith("/api/boss/config") && method === "GET") {
        return { ok: true, status: 200, json: async () => config };
      }
      if (url.endsWith("/api/boss/config") && method === "PUT") {
        return { ok: true, status: 200, json: async () => ({ ...config, ...body }) };
      }
      if (url.endsWith("/api/boss/cities")) {
        return {
          ok: true,
          status: 200,
          json: async () => [
            { name: "全国", code: "100010000" },
            { name: "福州", code: "101230100" },
            { name: "杭州", code: "101210100" },
          ],
        };
      }
      if (url.endsWith("/api/boss/preflight")) {
        return {
          ok: true,
          status: 200,
          json: async () => ({
            known_external_job_ids: [],
            blacklist_keywords: config?.blacklist_keywords || [],
            daily_sent_count: config?.daily_sent_count || 0,
            daily_limit: config?.daily_limit || 60,
          }),
        };
      }
      if (url.endsWith("/api/boss/candidates/batch-evaluate") && method === "POST") {
        return { ok: true, status: 200, json: async () => [] };
      }
      if (url.includes("/api/boss/candidates?") || url.endsWith("/api/boss/candidates")) {
        return { ok: true, status: 200, json: async () => [] };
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
      if (url.endsWith("/api/boss/worker/import-cookies")) {
        return {
          ok: true,
          status: 200,
          json: async () =>
            importCookiesHandler
              ? importCookiesHandler(body)
              : { ok: true, target: body.target, imported_count: body.cookies.length, has_auth_cookie: true, message: "已导入 Cookie" },
        };
      }
      throw new Error(`Unexpected fetch: ${method} ${url}`);
    },
    setTimeout: (fn, ms) => {
      if (autoRunShortTimers || Number(ms) < 1200) {
        Promise.resolve().then(() => fn());
        return 1;
      }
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
    Set,
    Array,
    encodeURIComponent,
  };

  const sidepanelPath = path.resolve(__dirname, "../sidepanel.js");
  const code = `${fs.readFileSync(sidepanelPath, "utf8")}\nglobalThis.__SP_INTERNALS__ = { state, els, processNextJob, refreshResumeImageBadge, runFetchBatch, runBatchDeliverSelected };`;
  vm.runInNewContext(code, sandbox, { filename: "sidepanel.js" });
  await new Promise((r) => setTimeout(r, 0));
  return {
    ...sandbox.__SP_INTERNALS__,
    fetchCalls,
    timers,
    clearedTimers,
    tabCalls,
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

function makeDomNode({ tag = "div", text = "", attrs = {}, children = [] } = {}) {
  const node = {
    tagName: tag.toUpperCase(),
    textContent: text,
    attrs: { ...attrs },
    children: [],
    parentElement: null,
    style: {},
    scrollIntoView: () => {},
    click: () => {},
    getAttribute(name) {
      return Object.prototype.hasOwnProperty.call(this.attrs, name) ? this.attrs[name] : null;
    },
    getBoundingClientRect() {
      return { width: 120, height: 32 };
    },
    get nextElementSibling() {
      if (!this.parentElement) return null;
      const idx = this.parentElement.children.indexOf(this);
      return idx >= 0 ? (this.parentElement.children[idx + 1] ?? null) : null;
    },
    _hasClass(cls) {
      return (this.attrs.class || "").split(/\s+/).filter(Boolean).includes(cls);
    },
    _matchesSimple(part) {
      let rest = part.trim();
      if (!rest) return false;
      const attrMatch = rest.match(/\[([^\]*=]+)\*?=['"]?([^'"\]]+)['"]?\]/);
      if (attrMatch) {
        const val = this.getAttribute(attrMatch[1]) || "";
        if (!val.includes(attrMatch[2])) return false;
        rest = rest.replace(attrMatch[0], "");
      }
      if (rest.includes("#")) {
        const [tagPart, idPart] = rest.split("#");
        if (tagPart && this.tagName.toLowerCase() !== tagPart.toLowerCase()) return false;
        if ((this.attrs.id || "") !== idPart) return false;
        return true;
      }
      const dots = rest.split(".").filter(Boolean);
      const firstTag = rest.startsWith(".") ? "" : dots.shift();
      if (firstTag && this.tagName.toLowerCase() !== firstTag.toLowerCase()) return false;
      return dots.every((cls) => this._hasClass(cls));
    },
    matches(selector) {
      return selector.split(",").some((group) => {
        const parts = group.trim().split(/\s+/);
        let cur = this;
        for (let i = parts.length - 1; i >= 0; i -= 1) {
          if (i === parts.length - 1) {
            if (!cur._matchesSimple(parts[i])) return false;
          } else {
            let p = cur.parentElement;
            while (p && !p._matchesSimple(parts[i])) {
              p = p.parentElement;
            }
            if (!p) return false;
            cur = p;
          }
        }
        return true;
      });
    },
    closest(selector) {
      let cur = this;
      while (cur && typeof cur.matches === "function") {
        if (cur.matches(selector)) return cur;
        cur = cur.parentElement;
      }
      return null;
    },
    querySelectorAll(selector) {
      const results = [];
      const walk = (root) => {
        for (const child of root.children) {
          if (child.matches(selector)) results.push(child);
          walk(child);
        }
      };
      walk(this);
      return results;
    },
    querySelector(selector) {
      return this.querySelectorAll(selector)[0] ?? null;
    },
  };
  for (const child of children) {
    child.parentElement = node;
    node.children.push(child);
  }
  return node;
}

test("content.js scans new zhipin /web/geek/jobs split-pane cards, reads detail JD & HR name, and supports structural fallback", async () => {
  const buildDocument = ({ useLegacyFallbackClasses = false } = {}) => {
    const jdNode = makeDomNode({
      tag: "p",
      attrs: { class: useLegacyFallbackClasses ? "unrecognized-jd" : "desc" },
      text: "1. 负责核心 Java 后端服务研发；2. 熟悉 Spring Boot 与 Redis。",
    });
    const jdSection = makeDomNode({
      tag: "div",
      attrs: { class: "job-detail-body" },
      children: [
        makeDomNode({ tag: "h3", text: "职位描述" }),
        jdNode,
      ],
    });
    const detailPane = makeDomNode({
      tag: "div",
      attrs: { class: "job-detail-box" },
      children: [
        makeDomNode({
          tag: "a",
          attrs: { class: "op-btn-chat", href: "javascript:;" },
          text: "立即沟通",
        }),
        jdSection,
        makeDomNode({
          tag: "div",
          attrs: { class: "job-boss-info" },
          children: [
            makeDomNode({
              tag: "h2",
              attrs: { class: "name" },
              text: "邓女士 在线",
            }),
            makeDomNode({
              tag: "span",
              attrs: { class: "boss-online-tag" },
              text: "在线",
            }),
          ],
        }),
      ],
    });

    const card1 = makeDomNode({
      tag: "li",
      attrs: { class: useLegacyFallbackClasses ? "x-row-item" : "job-card-box", "data-jobid": "job_new_101" },
      children: [
        makeDomNode({
          tag: "a",
          attrs: { class: "job-name", href: "/job_detail/encNew101.html?ka=search_list_1" },
          text: "全栈工程师",
        }),
        makeDomNode({ tag: "span", attrs: { class: "job-salary" }, text: "6-10K" }),
        makeDomNode({
          tag: "div",
          attrs: { class: "boss-info" },
          children: [
            makeDomNode({ tag: "span", attrs: { class: "boss-name" }, text: "伊特公司" }),
            makeDomNode({ tag: "span", attrs: { class: "company-location" }, text: "福州·鼓楼区" }),
          ],
        }),
      ],
    });
    const card2 = makeDomNode({
      tag: "li",
      attrs: { class: useLegacyFallbackClasses ? "x-row-item" : "job-card-box" },
      children: [
        makeDomNode({
          tag: "a",
          attrs: { class: "job-name", href: "/job_detail/encNew102.html" },
          text: "Java 后端",
        }),
        makeDomNode({ tag: "span", attrs: { class: "job-salary" }, text: "10-13K" }),
        makeDomNode({
          tag: "div",
          attrs: { class: "boss-info" },
          children: [
            makeDomNode({ tag: "span", attrs: { class: "boss-name" }, text: "长亮科技" }),
            makeDomNode({ tag: "span", attrs: { class: "company-location" }, text: "福州" }),
          ],
        }),
      ],
    });
    const listWrap = makeDomNode({
      tag: "ul",
      attrs: { class: useLegacyFallbackClasses ? "unknown-list" : "rec-job-list" },
      children: [card1, card2],
    });
    const body = makeDomNode({ tag: "body", text: "全栈工程师 6-10K 福州", children: [listWrap, detailPane] });
    return { body, detailPane, jdNode };
  };

  for (const useFallback of [false, true]) {
    const dom = buildDocument({ useLegacyFallbackClasses: useFallback });
    let listener = null;
    const sandbox = {
      window: {
        OfferPilotSelectors: { BOSS_SELECTORS, detectRiskState, extractJobIdFromUrl },
        location: {
          href: "https://www.zhipin.com/web/geek/jobs?city=101230100&query=java",
          origin: "https://www.zhipin.com",
        },
        getComputedStyle: () => ({ display: "block", visibility: "visible", opacity: "1" }),
      },
      document: {
        title: "【福州Java招聘】-BOSS直聘",
        body: dom.body,
        querySelector: (s) => dom.body.querySelector(s),
        querySelectorAll: (s) => dom.body.querySelectorAll(s),
      },
      chrome: {
        runtime: {
          onMessage: { addListener: (fn) => { listener = fn; } },
        },
      },
      URL,
      setTimeout,
      clearTimeout,
      Promise,
      Array,
      Set,
      Number,
      String,
      Boolean,
    };

    const contentPath = path.resolve(__dirname, "../content.js");
    vm.runInNewContext(fs.readFileSync(contentPath, "utf8"), sandbox, { filename: "content.js" });
    assert.equal(typeof listener, "function");

    let scanRes = null;
    listener({ type: "SCAN_JOBS" }, {}, (res) => { scanRes = res; });
    assert.equal(scanRes.ok, true);
    assert.equal(scanRes.jobs.length, 2);
    assert.equal(scanRes.jobs[0].external_job_id, "encNew101");
    assert.equal(scanRes.jobs[0].title, "全栈工程师");
    assert.equal(scanRes.jobs[0].company, "伊特公司");
    assert.equal(scanRes.jobs[0].salary_range, "6-10K");
    assert.equal(scanRes.jobs[0].city, "福州·鼓楼区");
    assert.equal(scanRes.jobs[0].hr_name, "");

    const detailRes = await new Promise((resolve) => {
      listener({ type: "SELECT_AND_READ_JOB", index: 0 }, {}, resolve);
    });
    assert.equal(detailRes.ok, true);
    assert.match(detailRes.jd_text, /Spring Boot 与 Redis/);
    assert.equal(detailRes.hr_active_text, "在线");
    assert.equal(detailRes.hr_name, "邓女士");
  }
});

test("sidepanel shows F5 refresh guidance when content script is disconnected and merges detail.hr_name", async () => {
  const h = await createSidepanelHarness({
    config: {
      default_resume_version_id: 1,
      mode: "confirm",
      dry_run: true,
      score_threshold: 75,
      delay_min_sec: 18,
      delay_max_sec: 42,
      daily_limit: 60,
      daily_sent_count: 0,
    },
    versionsBefore: [{ id: 1, version_name: "Java版", exported_image_url: "/api/resume/versions/1/download/png" }],
    jobs: [
      { index: 0, external_job_id: "encNew101", title: "全栈工程师", company: "伊特公司", salary_range: "6-10K", city: "福州", hr_name: "" },
    ],
    tabMessageHandler: async (msg) => {
      if (msg.type === "SCAN_JOBS") {
        throw new Error("Could not establish connection. Receiving end does not exist.");
      }
      if (msg.type === "SELECT_AND_READ_JOB") {
        return { ok: true, riskPaused: false, jd_text: "Spring Boot + Redis", hr_active_text: "在线", hr_name: "邓女士" };
      }
      return { ok: true };
    },
    evalHandler: () => ({
      passed: true,
      blocked_reason: "",
      duplicate: false,
      quota_exceeded: false,
      match_score: 88,
      missing_keywords: [],
      greeting: "您好，非常匹配！",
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

  await h.els.scanBtn.trigger("click");
  const latestLog = h.els.logList.children[0]?.textContent || "";
  assert.match(latestLog, /F5/);

  // Inject scannedJobs manually and run processNextJob to confirm detail.hr_name merges into evaluate body
  h.state.scannedJobs = [
    { index: 0, external_job_id: "encNew101", title: "全栈工程师", company: "伊特公司", salary_range: "6-10K", city: "福州", hr_name: "" },
  ];
  h.state.cursor = 0;
  h.state.running = true;
  await h.processNextJob();
  const evalReq = h.fetchCalls.find((c) => c.url.endsWith("/api/boss/evaluate"));
  assert.equal(evalReq.body.hr_name, "邓女士");
});

test("sidepanel syncBossCookieBtn reads Chrome cookies including HttpOnly wt2 and posts to /api/boss/worker/import-cookies", async () => {
  const h = await createSidepanelHarness({
    config: {
      default_resume_version_id: 1,
      mode: "confirm",
      dry_run: true,
      score_threshold: 75,
      delay_min_sec: 18,
      delay_max_sec: 42,
      daily_limit: 60,
      daily_sent_count: 0,
    },
    versionsBefore: [{ id: 1, version_name: "Java版", exported_image_url: null }],
    cookieItems: [
      {
        name: "wt2",
        value: "secret-wt2-token",
        domain: ".zhipin.com",
        path: "/",
        httpOnly: true,
        secure: true,
        sameSite: "no_restriction",
        expirationDate: 1900000000,
      },
      {
        name: "zp_at",
        value: "at-val",
        domain: ".zhipin.com",
        path: "/",
        httpOnly: false,
        secure: true,
      },
    ],
  });

  await h.els.syncBossCookieBtn.trigger("click");
  const importReq = h.fetchCalls.find((c) => c.url.endsWith("/api/boss/worker/import-cookies"));
  assert.ok(importReq);
  assert.equal(importReq.body.target, "boss");
  assert.equal(importReq.body.cookies.length, 2);
  assert.equal(importReq.body.cookies[0].name, "wt2");
  assert.equal(importReq.body.cookies[0].httpOnly, true);
  assert.match(h.els.cookieSyncStatus.textContent, /已导入 Cookie/);
});

test("company_content.js picks exact company firm link on Qichacha search and reads company detail page", async () => {
  const rowOther = makeDomNode({
    tag: "tr",
    text: "福州云端科技咨询 吊销 福州",
    children: [
      makeDomNode({ tag: "a", attrs: { href: "/firm/other.html" }, text: "福州云端科技咨询有限公司" }),
    ],
  });
  const rowExact = makeDomNode({
    tag: "tr",
    text: "福州云端智能科技有限公司 存续 福州",
    children: [
      makeDomNode({ tag: "a", attrs: { href: "/firm/exact123.html" }, text: "福州云端智能科技有限公司" }),
    ],
  });
  const body = makeDomNode({
    tag: "body",
    text: "统一社会信用代码 91350100MA123 参保人数 64",
    children: [rowOther, rowExact],
  });
  let listener = null;
  const sandbox = {
    window: { location: { href: "https://www.qcc.com/web/search?key=云端智能", origin: "https://www.qcc.com" } },
    document: {
      title: "企业搜索 - 企查查",
      body,
      querySelectorAll: (s) => body.querySelectorAll(s),
    },
    chrome: {
      runtime: { onMessage: { addListener: (fn) => { listener = fn; } } },
    },
    URL,
    Set,
    Promise,
    setTimeout,
    String,
  };
  vm.runInNewContext(fs.readFileSync(path.resolve(__dirname, "../company_content.js"), "utf8"), sandbox);
  assert.equal(typeof listener, "function");

  const linkRes = await new Promise((resolve) => {
    listener({ type: "COMPANY_FIND_BEST_LINK", payload: { queryName: "福州云端智能科技有限公司", city: "福州", provider: "qichacha" } }, {}, resolve);
  });
  assert.equal(linkRes.bestHref, "https://www.qcc.com/firm/exact123.html");
  assert.equal(linkRes.bestName, "福州云端智能科技有限公司");

  const readRes = await new Promise((resolve) => {
    listener({ type: "COMPANY_READ_PAGE" }, {}, resolve);
  });
  assert.match(readRes.bodyText, /参保人数 64/);
});

test("content.js handles CLICK_GREET_ON_JOB_PAGE modal dialog and SEND_CHAT_MESSAGE via execCommand", async () => {
  const clicked = [];
  const execCalls = [];
  const greetBtn = makeDomNode({ tag: "a", attrs: { class: "op-btn-chat" }, text: "立即沟通" });
  greetBtn.click = () => clicked.push("greetBtn");
  const modalBtn = makeDomNode({ tag: "a", attrs: { class: "confirm-btn" }, text: "继续沟通" });
  modalBtn.click = () => clicked.push("modalBtn");
  const modalBox = makeDomNode({ tag: "div", attrs: { class: "dialog-container" }, children: [modalBtn] });
  const chatInput = makeDomNode({ tag: "div", attrs: { class: "chat-input", contenteditable: "true" }, text: "" });
  chatInput.focus = () => clicked.push("focusChat");
  chatInput.dispatchEvent = (ev) => clicked.push(`event:${ev.type}`);
  const sendBtn = makeDomNode({ tag: "button", attrs: { class: "btn-send" }, text: "发送" });
  sendBtn.disabled = false;
  sendBtn.click = () => {
    clicked.push("sendBtn");
    chatInput.textContent = "";
  };

  const detailBox = makeDomNode({ tag: "div", attrs: { class: "job-detail-box" }, children: [greetBtn] });
  const body = makeDomNode({ tag: "body", text: "Java 开发", children: [detailBox, modalBox, chatInput, sendBtn] });

  let listener = null;
  const sandbox = {
    window: {
      OfferPilotSelectors: { BOSS_SELECTORS, detectRiskState, extractJobIdFromUrl },
      location: { href: "https://www.zhipin.com/job_detail/abc.html", origin: "https://www.zhipin.com" },
      getComputedStyle: () => ({ display: "block", visibility: "visible", opacity: "1" }),
    },
    document: {
      title: "Java开发-BOSS直聘",
      body,
      execCommand: (cmd, _ui, val) => {
        execCalls.push({ cmd, val });
        chatInput.textContent = val;
        return true;
      },
      querySelector: (s) => body.querySelector(s),
      querySelectorAll: (s) => body.querySelectorAll(s),
    },
    chrome: { runtime: { onMessage: { addListener: (fn) => { listener = fn; } } } },
    Event: class { constructor(type) { this.type = type; } },
    InputEvent: class { constructor(type) { this.type = type; } },
    KeyboardEvent: class { constructor(type) { this.type = type; } },
    URL,
    setTimeout,
    Promise,
    Array,
    Set,
    Number,
    String,
    Boolean,
  };
  vm.runInNewContext(fs.readFileSync(path.resolve(__dirname, "../content.js"), "utf8"), sandbox);

  const clickRes = await new Promise((resolve) => {
    listener({ type: "CLICK_GREET_ON_JOB_PAGE", payload: { dryRun: false } }, {}, resolve);
  });
  assert.equal(clickRes.ok, true);
  assert.equal(clickRes.chatInlineReady, true);
  assert.deepEqual(clicked.slice(0, 2), ["greetBtn", "modalBtn"]);

  const sendRes = await new Promise((resolve) => {
    listener({ type: "SEND_CHAT_MESSAGE", payload: { greetingText: "您好，我有Java与AI经验！" } }, {}, resolve);
  });
  assert.equal(sendRes.ok, true);
  assert.equal(execCalls[0].cmd, "insertText");
  assert.equal(execCalls[0].val, "您好，我有Java与AI经验！");
  assert.ok(clicked.includes("sendBtn"));
});

test("sidepanel batch workflow fetches candidates, looks up company in background Chrome tab, and batch-delivers real greeting", async () => {
  const stagedCandidates = [];
  const h = await createSidepanelHarness({
    autoRunShortTimers: true,
    config: {
      default_resume_version_id: 1,
      mode: "confirm",
      dry_run: false,
      score_threshold: 75,
      delay_min_sec: 3,
      delay_max_sec: 3,
      daily_limit: 60,
      daily_sent_count: 0,
      ai_match_enabled: false,
      include_keywords: ["Java"],
      include_match_mode: "any",
      target_cities: ["福州"],
      batch_size: 1,
      company_lookup_enabled: true,
      company_lookup_provider: "qichacha",
      send_resume_image: false,
    },
    versionsBefore: [{ id: 1, version_name: "Java版", exported_image_url: null }],
    jobs: [
      { index: 0, external_job_id: "fz1", title: "Java 开发", company: "星耀数科", salary_range: "12-20K", city: "福州·鼓楼", hr_name: "林", url: "https://www.zhipin.com/job_detail/fz1.html" },
    ],
    tabMessageHandler: async (msg) => {
      if (msg.type === "SCAN_JOBS") {
        return {
          ok: true,
          riskPaused: false,
          jobs: [{ index: 0, external_job_id: "fz1", title: "Java 开发", company: "星耀数科", salary_range: "12-20K", city: "福州·鼓楼", hr_name: "林", url: "https://www.zhipin.com/job_detail/fz1.html" }],
        };
      }
      if (msg.type === "SELECT_AND_READ_JOB") {
        return { ok: true, riskPaused: false, jd_text: "Java + AI", hr_active_text: "刚刚活跃", company_full_name: "福州星耀数科有限公司" };
      }
      if (msg.type === "COMPANY_FIND_BEST_LINK") {
        return { ok: true, url: "https://www.qcc.com/web/search?key=star", title: "搜索", bodyText: "福州星耀", bestHref: "https://www.qcc.com/firm/star.html", bestName: "福州星耀数科有限公司" };
      }
      if (msg.type === "COMPANY_READ_PAGE") {
        return { ok: true, url: "https://www.qcc.com/firm/star.html", title: "福州星耀数科有限公司 - 企查查", bodyText: "参保人数 48" };
      }
      if (msg.type === "CLICK_GREET_ON_JOB_PAGE") {
        return { ok: true, riskPaused: false, chatInlineReady: true };
      }
      if (msg.type === "SEND_CHAT_MESSAGE") {
        return { ok: true, riskPaused: false, imageStatus: "not_sent", detail: "已发送定制招呼语" };
      }
      return { ok: true };
    },
    extraFetchHandler: async (url, method, body) => {
      if (url.endsWith("/api/boss/candidates/stage") && method === "POST") {
        const cand = {
          id: 501,
          batch_id: body.batch_id,
          external_job_id: body.external_job_id,
          company: body.company,
          company_full_name: body.company_full_name,
          title: body.title,
          salary_range: body.salary_range,
          city: body.city,
          hr_active_text: body.hr_active_text,
          url: body.url,
          match_score: null,
          greeting_text: "您好，我对星耀数科Java岗位很感兴趣！",
          status: "pending",
          error_message: "",
          company_profile: null,
        };
        stagedCandidates.push(cand);
        return {
          ok: true,
          status: 200,
          json: async () => ({
            accepted: true,
            blocked_reason: "",
            duplicate: false,
            quota_exceeded: false,
            candidate: cand,
            company_lookup_cached: false,
            company_search_url: "https://www.qcc.com/web/search?key=star",
            daily_sent_count: 0,
            daily_limit: 60,
          }),
        };
      }
      if (url.endsWith("/api/boss/candidates/501/company-raw") && method === "POST") {
        stagedCandidates[0].company_profile = {
          legal_name: "福州星耀数科有限公司",
          insured_count: "48人",
          insured_count_num: 48,
          registered_capital: "1000万元",
          paid_in_capital: "500万元",
          established_date: "2019-01-01",
          operating_years: 7.9,
          operating_status: "存续",
          status: "ok",
        };
        return { ok: true, status: 200, json: async () => stagedCandidates[0] };
      }
      if (url.endsWith("/api/boss/candidates/501/mark-delivered") && method === "POST") {
        stagedCandidates[0].status = "greeted";
        return {
          ok: true,
          status: 200,
          json: async () => ({
            candidate: stagedCandidates[0],
            action: "greeted",
            daily_sent_count: 1,
            daily_limit: 60,
          }),
        };
      }
      return null;
    },
  });

  h.els.dryRunToggle.checked = false;
  await h.runFetchBatch({ navigateByConfig: true });

  // Verify Boss search navigation, staging, background QCC tab lookup & cleanup
  assert.ok(h.tabCalls.some((c) => c.op === "update" && c.opts.url.includes("city=101230100") && c.opts.url.includes("query=Java")));
  assert.ok(h.tabCalls.some((c) => c.op === "create" && c.opts.active === false && c.opts.url.includes("qcc.com")));
  assert.ok(h.tabCalls.some((c) => c.op === "remove"));
  assert.equal(h.state.candidates.length, 1);
  assert.equal(h.state.candidates[0].company_profile.insured_count, "48人");

  // Trigger batch real delivery for selected candidate 501
  await h.runBatchDeliverSelected();
  const markReq = h.fetchCalls.find((c) => c.url.endsWith("/api/boss/candidates/501/mark-delivered"));
  assert.ok(markReq);
  assert.equal(markReq.body.action, "greeted");
  assert.equal(markReq.body.dry_run, false);
  assert.equal(h.els.quotaText.textContent, "今日真实打招呼：1 / 60");
});

test("decodeBossSalary decodes Boss PUA Unicode salary strings cleanly", () => {
  assert.equal(decodeBossSalary("\ue032\ue031-\ue032\ue034K"), "10-13K");
  assert.equal(decodeBossSalary("\ue038-\ue032\ue031K·\ue032\ue034薪"), "7-10K·13薪");
  assert.equal(decodeBossSalary("\ue03a-\ue032\ue035K"), "9-14K");
  assert.equal(decodeBossSalary("面议"), "面议");
});

test("sidepanel pipelined fetch skips preflight hits, dedupes company lookups across reusable tabs, and merges concurrent AI results + decoded salary", async () => {
  const clickedIndices = [];
  const companyQueries = [];
  let nextCid = 700;
  const stagedMap = new Map();

  const h = await createSidepanelHarness({
    autoRunShortTimers: true,
    config: {
      default_resume_version_id: 1,
      mode: "confirm",
      dry_run: true,
      score_threshold: 75,
      delay_min_sec: 3,
      delay_max_sec: 3,
      daily_limit: 60,
      daily_sent_count: 0,
      ai_match_enabled: true,
      include_keywords: ["Java"],
      include_match_mode: "any",
      target_cities: ["福州"],
      batch_size: 3,
      company_lookup_enabled: true,
      company_lookup_provider: "qichacha",
      blacklist_keywords: ["外包公司"],
    },
    versionsBefore: [{ id: 1, version_name: "Java版", exported_image_url: null }],
    tabMessageHandler: async (msg, _tabId, curUrl) => {
      if (msg.type === "SCAN_JOBS") {
        return {
          ok: true,
          riskPaused: false,
          url: curUrl,
          jobs: [
            { index: 0, external_job_id: "already_sent_1", title: "已投Java", company: "旧公司", salary_range: "10-15K", city: "福州", url: "https://www.zhipin.com/job_detail/already_sent_1.html" },
            { index: 1, external_job_id: "bl_1", title: "Java外包", company: "某某外包公司", salary_range: "10-15K", city: "福州", url: "https://www.zhipin.com/job_detail/bl_1.html" },
            { index: 2, external_job_id: "city_sh_1", title: "Java上海", company: "沪企", salary_range: "20-30K", city: "上海·浦东", url: "https://www.zhipin.com/job_detail/city_sh_1.html" },
            { index: 3, external_job_id: "ok_same_1", title: "Java 后端 A", company: "长亮", salary_range: "\ue032\ue031-\ue032\ue034K", city: "福州·台江", hr_name: "王", url: "https://www.zhipin.com/job_detail/ok_same_1.html" },
            { index: 4, external_job_id: "ok_same_2", title: "Java Agent B", company: "长亮", salary_range: "\ue032\ue032-\ue032\ue036K", city: "福州·台江", hr_name: "李", url: "https://www.zhipin.com/job_detail/ok_same_2.html" },
            { index: 5, external_job_id: "ok_star_3", title: "低分前端", company: "星耀数科", salary_range: "8-12K", city: "福州·鼓楼", hr_name: "林", url: "https://www.zhipin.com/job_detail/ok_star_3.html" },
          ],
        };
      }
      if (msg.type === "SELECT_AND_READ_JOB") {
        clickedIndices.push(msg.index);
        return {
          ok: true,
          riskPaused: false,
          jd_text: "Java Spring Boot",
          hr_active_text: "刚刚活跃",
          company_full_name: msg.index === 5 ? "福州星耀数科有限公司" : "深圳市长亮科技股份有限公司",
        };
      }
      if (msg.type === "COMPANY_FIND_BEST_LINK") {
        companyQueries.push(msg.payload.queryName);
        return {
          ok: true,
          url: curUrl,
          title: "企查查搜索",
          bodyText: msg.payload.queryName,
          bestHref: `https://www.qcc.com/firm/${encodeURIComponent(msg.payload.queryName)}.html`,
          bestName: msg.payload.queryName,
        };
      }
      if (msg.type === "COMPANY_READ_PAGE") {
        const isStar = curUrl.includes(encodeURIComponent("福州星耀数科有限公司"));
        return {
          ok: true,
          url: curUrl,
          title: "企查查详情",
          bodyText: isStar ? "参保人数 48" : "参保人数 500",
        };
      }
      return { ok: true };
    },
    extraFetchHandler: async (url, method, body) => {
      if (url.endsWith("/api/boss/preflight")) {
        return {
          ok: true,
          status: 200,
          json: async () => ({
            known_external_job_ids: ["already_sent_1"],
            blacklist_keywords: ["外包公司"],
            daily_sent_count: 0,
            daily_limit: 60,
          }),
        };
      }
      if (url.endsWith("/api/boss/candidates/stage") && method === "POST") {
        assert.equal(body.defer_ai, true);
        const id = nextCid++;
        const cand = {
          id,
          batch_id: body.batch_id,
          external_job_id: body.external_job_id,
          company: body.company,
          company_full_name: body.company_full_name,
          title: body.title,
          salary_range: decodeBossSalary(body.salary_range),
          city: body.city,
          hr_active_text: body.hr_active_text,
          url: body.url,
          match_score: null,
          missing_keywords: [],
          greeting_text: "模板招呼语",
          evaluation_reason: "AI 评估排队中...",
          status: "pending",
          error_message: "",
          company_profile: null,
        };
        stagedMap.set(id, cand);
        return {
          ok: true,
          status: 200,
          json: async () => ({
            accepted: true,
            blocked_reason: "",
            duplicate: false,
            quota_exceeded: false,
            candidate: cand,
            company_lookup_cached: false,
            company_search_url: "https://www.qcc.com/web/search",
            daily_sent_count: 0,
            daily_limit: 60,
            ai_pending: true,
          }),
        };
      }
      if (url.includes("/company-raw") && method === "POST") {
        const cid = Number(url.match(/candidates\/(\d+)\/company-raw/)?.[1]);
        const target = stagedMap.get(cid);
        const isStar = target.company_full_name.includes("星耀");
        const prof = {
          legal_name: target.company_full_name,
          insured_count: isStar ? "48人" : "500人",
          insured_count_num: isStar ? 48 : 500,
          registered_capital: "1000万元",
          paid_in_capital: "1000万元",
          established_date: "2015-01-01",
          operating_years: 11.9,
          operating_status: "存续",
          status: "ok",
        };
        target.company_profile = prof;
        return { ok: true, status: 200, json: async () => ({ ...target }) };
      }
      if (url.endsWith("/api/boss/candidates/batch-evaluate") && method === "POST") {
        const rows = body.candidate_ids.map((cid) => {
          const c = stagedMap.get(cid);
          const high = c.title.includes("Java");
          return {
            ...c,
            match_score: high ? 90 : 40,
            greeting_text: high ? "AI 高匹配招呼语" : "低匹配招呼语",
            evaluation_reason: high ? "匹配" : "匹配分 40 低于设定阈值 75",
            status: high ? "pending" : "skipped",
          };
        });
        return { ok: true, status: 200, json: async () => rows };
      }
      return null;
    },
  });

  await h.runFetchBatch({ navigateByConfig: true });

  // 1. Preflight skipped indices 0, 1, 2 -> only clicked indices 3, 4, 5
  assert.deepEqual(clickedIndices, [3, 4, 5]);
  // 2. Deduplicated company lookup: 3 candidates but only 2 unique companies
  assert.equal(companyQueries.length, 2);
  // 3. Reused worker tabs (at most 2 tabs created, both cleaned up via remove)
  const createdTabs = h.tabCalls.filter((c) => c.op === "create");
  assert.ok(createdTabs.length <= 2 && createdTabs.length >= 1);
  assert.equal(h.tabCalls.filter((c) => c.op === "remove").length, createdTabs.length);
  // 4. Field-level merge preserved both AI results AND company_profile across all 3 candidates
  assert.equal(h.state.candidates.length, 3);
  assert.equal(h.state.candidates[0].match_score, 90);
  assert.equal(h.state.candidates[0].company_profile.insured_count, "500人");
  assert.equal(h.state.candidates[1].company_profile.insured_count, "500人");
  assert.equal(h.state.candidates[2].status, "skipped");
  assert.equal(h.state.candidates[2].company_profile.insured_count, "48人");
  assert.equal(h.state.selectedCandidateIds.has(h.state.candidates[2].id), false);
  // 5. Decoded salary span (.sp-cand-salary) rendered cleanly in sidepanel DOM
  const findSalarySpan = (node) => {
    if (!node) return null;
    if (node.className === "sp-cand-salary") return node;
    for (const child of node.children || []) {
      const hit = findSalarySpan(child);
      if (hit) return hit;
    }
    return null;
  };
  const firstSal = findSalarySpan(h.els.candidateList.children[0]);
  assert.equal(firstSal?.textContent, "10-13K");
});

test("content.js CLICK_GREET_ON_JOB_PAGE auto-skips already greeted or closed jobs and supports default greeting", async () => {
  const buildSandbox = ({ btnText = "立即沟通", bodyText = "Java 开发", modalStay = false } = {}) => {
    const clicked = [];
    const greetBtn = makeDomNode({ tag: "a", attrs: { class: "op-btn-chat" }, text: btnText });
    greetBtn.click = () => clicked.push(`greet:${btnText}`);
    const modalChildren = [];
    if (modalStay) {
      const stayBtn = makeDomNode({ tag: "a", attrs: { class: "btn-stay" }, text: "留在此页" });
      stayBtn.click = () => clicked.push("stayBtn");
      modalChildren.push(stayBtn);
    }
    const modalBox = makeDomNode({ tag: "div", attrs: { class: "greet-boss-dialog" }, children: modalChildren });
    const detailBox = makeDomNode({
      tag: "div",
      attrs: { class: "job-detail-box" },
      text: bodyText,
      children: btnText ? [greetBtn] : [],
    });
    const body = makeDomNode({ tag: "body", text: bodyText, children: [detailBox, modalBox] });

    let listener = null;
    const sandbox = {
      window: {
        OfferPilotSelectors: { BOSS_SELECTORS, detectRiskState, extractJobIdFromUrl },
        location: { href: "https://www.zhipin.com/job_detail/xyz.html", origin: "https://www.zhipin.com" },
        getComputedStyle: () => ({ display: "block", visibility: "visible", opacity: "1" }),
      },
      document: {
        title: "Java-BOSS直聘",
        body,
        querySelector: (s) => body.querySelector(s),
        querySelectorAll: (s) => body.querySelectorAll(s),
      },
      chrome: { runtime: { onMessage: { addListener: (fn) => { listener = fn; } } } },
      Event: class { constructor(type) { this.type = type; } },
      InputEvent: class { constructor(type) { this.type = type; } },
      KeyboardEvent: class { constructor(type) { this.type = type; } },
      URL,
      setTimeout,
      Promise,
      Array,
      Set,
      Number,
      String,
      Boolean,
    };
    vm.runInNewContext(fs.readFileSync(path.resolve(__dirname, "../content.js"), "utf8"), sandbox);
    return { listener, clicked };
  };

  // 1. Auto-skips when page already shows 「继续沟通」
  {
    const { listener, clicked } = buildSandbox({ btnText: "继续沟通" });
    const res = await new Promise((resolve) => {
      listener(
        { type: "CLICK_GREET_ON_JOB_PAGE", payload: { dryRun: false, skipAlreadyGreeted: true } },
        {},
        resolve
      );
    });
    assert.equal(res.ok, false);
    assert.equal(res.skipped, true);
    assert.equal(res.alreadyGreeted, true);
    assert.equal(clicked.length, 0);
  }

  // 2. Auto-skips closed/offline job cleanly without riskPaused
  {
    const { listener } = buildSandbox({ btnText: "", bodyText: "该职位已关闭，欢迎浏览其他职位" });
    const res = await new Promise((resolve) => {
      listener({ type: "CLICK_GREET_ON_JOB_PAGE", payload: { dryRun: false } }, {}, resolve);
    });
    assert.equal(res.ok, false);
    assert.equal(res.riskPaused, false);
    assert.equal(res.skipped, true);
  }

  // 3. useDefaultGreeting=true clicks 「立即沟通」, clicks 「留在此页」, and skips chat page
  {
    const { listener, clicked } = buildSandbox({ btnText: "立即沟通", modalStay: true });
    const res = await new Promise((resolve) => {
      listener(
        { type: "CLICK_GREET_ON_JOB_PAGE", payload: { dryRun: false, useDefaultGreeting: true } },
        {},
        resolve
      );
    });
    assert.equal(res.ok, true);
    assert.equal(res.defaultGreetingSent, true);
    assert.deepEqual(clicked, ["greet:立即沟通", "stayBtn"]);
  }
});

test("content.js SEND_CHAT_MESSAGE ignores .btn-disabled and returns ok:false if input does not clear", async () => {
  const clicked = [];
  const chatInput = makeDomNode({ tag: "div", attrs: { class: "chat-input", contenteditable: "true" }, text: "" });
  chatInput.focus = () => {};
  chatInput.click = () => {};
  chatInput.dispatchEvent = (ev) => clicked.push(`key:${ev.type}`);
  // .btn-send.btn-disabled must NOT be clicked!
  const disabledSendBtn = makeDomNode({ tag: "button", attrs: { class: "btn-send btn-disabled" }, text: "发送" });
  disabledSendBtn.disabled = false;
  disabledSendBtn.click = () => clicked.push("disabledSendBtnClicked");

  const body = makeDomNode({ tag: "body", text: "沟通", children: [chatInput, disabledSendBtn] });
  let listener = null;
  const sandbox = {
    window: {
      OfferPilotSelectors: { BOSS_SELECTORS, detectRiskState, extractJobIdFromUrl },
      location: { href: "https://www.zhipin.com/web/geek/chat", origin: "https://www.zhipin.com" },
      getComputedStyle: () => ({ display: "block", visibility: "visible", opacity: "1" }),
    },
    document: {
      title: "聊天-BOSS直聘",
      body,
      execCommand: (_cmd, _ui, val) => {
        chatInput.textContent = val;
        return true;
      },
      querySelector: (s) => body.querySelector(s),
      querySelectorAll: (s) => body.querySelectorAll(s),
    },
    chrome: { runtime: { onMessage: { addListener: (fn) => { listener = fn; } } } },
    Event: class { constructor(type) { this.type = type; } },
    InputEvent: class { constructor(type) { this.type = type; } },
    KeyboardEvent: class { constructor(type) { this.type = type; } },
    URL,
    setTimeout: (fn) => { Promise.resolve().then(() => fn()); return 1; },
    Promise,
    Array,
    Set,
    Number,
    String,
    Boolean,
  };
  vm.runInNewContext(fs.readFileSync(path.resolve(__dirname, "../content.js"), "utf8"), sandbox);

  const res = await new Promise((resolve) => {
    listener({ type: "SEND_CHAT_MESSAGE", payload: { greetingText: "您好，我对Java岗感兴趣" } }, {}, resolve);
  });
  assert.equal(res.ok, false);
  assert.equal(res.riskPaused, false);
  assert.ok(!clicked.includes("disabledSendBtnClicked"));
  assert.match(res.reason, /未能成功发送/);
});

test("sidepanel runBatchDeliverSelected handles skipped jobs and defaultGreetingSent without entering chat", async () => {
  const sendMessages = [];
  const candidates = [
    {
      id: 801,
      batch_id: "b1",
      external_job_id: "j801",
      company: "已聊公司",
      company_full_name: "已聊有限公司",
      title: "Java A",
      salary_range: "12-18K",
      city: "福州",
      hr_active_text: "在线",
      url: "https://www.zhipin.com/job_detail/j801.html",
      match_score: 85,
      greeting_text: "定制招呼1",
      status: "pending",
      error_message: "",
      company_profile: null,
    },
    {
      id: 802,
      batch_id: "b1",
      external_job_id: "j802",
      company: "新公司",
      company_full_name: "新有限公司",
      title: "Java B",
      salary_range: "15-20K",
      city: "福州",
      hr_active_text: "刚刚活跃",
      url: "https://www.zhipin.com/job_detail/j802.html",
      match_score: 90,
      greeting_text: "定制招呼2",
      status: "pending",
      error_message: "",
      company_profile: null,
    },
  ];
  const h = await createSidepanelHarness({
    autoRunShortTimers: true,
    config: {
      default_resume_version_id: 1,
      mode: "confirm",
      dry_run: false,
      score_threshold: 75,
      delay_min_sec: 3,
      delay_max_sec: 3,
      daily_limit: 60,
      daily_sent_count: 0,
      send_resume_image: false,
    },
    versionsBefore: [{ id: 1, version_name: "Java版", exported_image_url: null }],
    tabMessageHandler: async (msg, _tabId, curUrl) => {
      sendMessages.push(msg.type);
      if (msg.type === "CLICK_GREET_ON_JOB_PAGE") {
        if (curUrl.includes("j801")) {
          return { ok: false, riskPaused: false, skipped: true, alreadyGreeted: true, reason: "此前已打过招呼" };
        }
        return { ok: true, riskPaused: false, defaultGreetingSent: true, detail: "已发送 Boss 默认招呼语（未进聊天页）" };
      }
      return { ok: true };
    },
    extraFetchHandler: async (url, method, body) => {
      const m = url.match(/candidates\/(\d+)\/mark-delivered$/);
      if (m && method === "POST") {
        const cid = Number(m[1]);
        const c = candidates.find((x) => x.id === cid);
        c.status = body.action === "greeted" ? "greeted" : "skipped";
        return {
          ok: true,
          status: 200,
          json: async () => ({
            candidate: c,
            action: c.status,
            daily_sent_count: body.action === "greeted" ? 1 : 0,
            daily_limit: 60,
          }),
        };
      }
      return null;
    },
  });

  h.els.dryRunToggle.checked = false;
  h.els.useDefaultGreetingToggle.checked = true;
  h.state.candidates = candidates;
  h.state.selectedCandidateIds = new Set([801, 802]);

  await h.runBatchDeliverSelected();

  assert.ok(!sendMessages.includes("SEND_CHAT_MESSAGE"));
  const markCalls = h.fetchCalls.filter((c) => c.url.endsWith("/mark-delivered"));
  assert.equal(markCalls.length, 2);
  assert.equal(markCalls[0].body.action, "skipped");
  assert.equal(markCalls[1].body.action, "greeted");
  assert.equal(markCalls[1].body.greeting_sent, "(Boss默认招呼语)");
  assert.equal(h.state.candidates[0].status, "skipped");
  assert.equal(h.state.candidates[1].status, "greeted");
});
