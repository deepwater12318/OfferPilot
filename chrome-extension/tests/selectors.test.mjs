import assert from "node:assert/strict";
import { createRequire } from "node:module";
import test from "node:test";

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
