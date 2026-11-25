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
