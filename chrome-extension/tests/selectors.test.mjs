import assert from "node:assert/strict";
import fs from "node:fs";
import { createRequire } from "node:module";
import path from "node:path";
import test from "node:test";
import { fileURLToPath } from "node:url";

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
