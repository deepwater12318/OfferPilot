(function initOfferPilotSelectors(globalScope) {
  const BOSS_SELECTORS = {
    jobCards: [
      ".rec-job-list .job-card-box",
      ".job-card-box",
      ".card-area .job-card-wrap",
      ".job-card-wrap",
      ".job-card-wrapper",
      ".job-list-box .job-card-body",
      ".recommend-job-card",
      "li.job-card-wrapper",
      "li.job-card-box"
    ],
    cardTitle: [
      ".job-name",
      "a.job-name",
      ".job-title .name",
      ".job-title",
      "a[href*='/job_detail/']"
    ],
    cardCompany: [
      ".company-name a",
      ".company-name",
      ".boss-info .company-name",
      ".company-text .name",
      ".boss-info .boss-name",
      ".job-card-footer .boss-name",
      ".boss-name"
    ],
    cardSalary: [
      ".job-salary",
      ".salary",
      ".job-limit .red"
    ],
    detailSalary: [
      ".job-detail-box .salary",
      ".job-detail-header .salary",
      ".job-primary .salary",
      ".info-primary .salary"
    ],
    cardCity: [
      ".company-location",
      ".job-area",
      ".job-area-wrapper"
    ],
    cardHrName: [
      ".info-public",
      ".recruiter-name"
    ],
    detailHrName: [
      ".job-boss-info .name",
      ".job-detail-box .boss-name",
      ".boss-info-section .name",
      ".job-boss-info .boss-name"
    ],
    detailContainer: [
      ".job-detail-container",
      ".job-detail-box",
      ".job-detail-body",
      ".job-detail-section",
      ".detail-content-wrap"
    ],
    detailJdText: [
      ".job-detail-body .desc",
      ".job-detail-box .desc",
      ".job-detail-container .desc",
      ".job-detail-body .job-sec-text",
      ".job-detail-box .job-sec-text",
      ".job-sec-text",
      ".job-detail-section .desc",
      "p.desc"
    ],
    detailHrActive: [
      ".boss-active-time",
      ".boss-online-tag",
      ".job-boss-info .boss-online-tag",
      ".job-boss-info .active-time",
      ".job-boss-info .boss-active-time",
      ".boss-info-attr"
    ],
    greetButtons: [
      ".op-btn-chat",
      "a.op-btn-chat",
      "button.op-btn-chat",
      ".job-detail-op .op-btn-chat",
      "a.btn-startchat",
      "button.btn-startchat",
      ".job-detail-box a[ka*='startchat']"
    ],
    chatInput: [
      "div.chat-input[contenteditable='true']",
      "#chat-input[contenteditable='true']",
      ".chat-editor textarea",
      "textarea.input-area"
    ],
    chatSendButton: [
      "button.btn-send",
      ".chat-op .btn-send",
      "button[type='submit'].send-btn"
    ],
    chatImageInputs: [
      "input[type='file'][accept*='image']",
      ".chat-tools input[type='file']",
      ".toolbar-box input[type='file']"
    ],
    riskPopups: [
      ".geetest_panel",
      ".geetest_wind",
      ".verify-slider",
      ".captcha-box",
      "#captcha-wrapper"
    ]
  };

  function extractJobIdFromUrl(url) {
    if (!url || typeof url !== "string") {
      return "";
    }
    const detailMatch = url.match(/\/job_detail\/([A-Za-z0-9_~-]+)(?:\.html)?/);
    if (detailMatch) {
      return detailMatch[1];
    }
    try {
      const parsed = new URL(url, "https://www.zhipin.com");
      return (
        parsed.searchParams.get("jobId") ||
        parsed.searchParams.get("encryptJobId") ||
        parsed.searchParams.get("lid") ||
        ""
      );
    } catch {
      return "";
    }
  }

  function detectRiskState({ url = "", title = "", bodyText = "", visibleSelectors = [] } = {}) {
    const lowerUrl = String(url).toLowerCase();
    const textBlob = `${title}\n${bodyText}`.slice(0, 4000);
    if (
      lowerUrl.includes("/safe/verify") ||
      lowerUrl.includes("/verify-slider") ||
      lowerUrl.includes("/web/user/login") ||
      lowerUrl.includes("/captcha")
    ) {
      return {
        riskPaused: true,
        reason: "检测到 Boss 直聘安全校验或登录页面，请先在左侧原网页手动完成验证",
      };
    }

    if (Array.isArray(visibleSelectors) && visibleSelectors.length > 0) {
      return {
        riskPaused: true,
        reason: `检测到可见人机验证弹窗（${visibleSelectors[0]}），队列已安全熔断暂停`,
      };
    }

    const riskKeywords = ["拖动滑块", "完成安全验证", "异常访问", "请先登录后查看"];
    for (const kw of riskKeywords) {
      if (textBlob.includes(kw)) {
        return {
          riskPaused: true,
          reason: `页面出现风控提示「${kw}」，队列已安全熔断暂停`,
        };
      }
    }

    return { riskPaused: false, reason: "" };
  }

  function decodeBossSalary(raw) {
    if (!raw) {
      return "";
    }
    let out = "";
    for (const ch of String(raw)) {
      const code = ch.codePointAt(0);
      if (code >= 0xe031 && code <= 0xe03a) {
        out += String(code - 0xe031);
      } else {
        out += ch;
      }
    }
    return out.trim();
  }

  function computeSafeDelayMs(minSec = 18, maxSec = 42) {
    const lo = Math.max(3, Number(minSec) || 18);
    const hi = Math.max(lo, Number(maxSec) || 42);
    const sec = lo + Math.random() * (hi - lo);
    return Math.round(sec * 1000);
  }

  const exported = {
    BOSS_SELECTORS,
    extractJobIdFromUrl,
    detectRiskState,
    decodeBossSalary,
    computeSafeDelayMs,
  };

  globalScope.OfferPilotSelectors = exported;
  if (typeof module !== "undefined" && module.exports) {
    module.exports = exported;
  }
})(typeof globalThis !== "undefined" ? globalThis : window);
