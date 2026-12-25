// DOM 选择器降级链与通用工具模块：同时挂载到全局对象与 CommonJS，供页面脚本、侧边栏及单元测试共用
(function initOfferPilotSelectors(globalScope) {
  /**
   * Boss 直聘页面元素多级降级选择器表
   * 每个数组按优先级从高到低排列，用于兼容搜索页、推荐页及不同改版周期的 DOM 结构
   */
  const BOSS_SELECTORS = {
    // 列表页职位卡片容器降级链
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
    // 卡片内职位名称降级链
    cardTitle: [
      ".job-name",
      "a.job-name",
      ".job-title .name",
      ".job-title",
      "a[href*='/job_detail/']"
    ],
    // 卡片内公司名称降级链（末尾兜底到 boss-name 以兼容部分无独立公司标签的卡片）
    cardCompany: [
      ".company-name a",
      ".company-name",
      ".boss-info .company-name",
      ".company-text .name",
      ".boss-info .boss-name",
      ".job-card-footer .boss-name",
      ".boss-name"
    ],
    // 卡片薪资文本降级链
    cardSalary: [
      ".job-salary",
      ".salary",
      ".job-limit .red"
    ],
    // 右侧或独立详情页内的薪资文本降级链
    detailSalary: [
      ".job-detail-box .salary",
      ".job-detail-header .salary",
      ".job-primary .salary",
      ".info-primary .salary"
    ],
    // 卡片工作城市/区域降级链
    cardCity: [
      ".company-location",
      ".job-area",
      ".job-area-wrapper"
    ],
    // 卡片内招聘者名称降级链
    cardHrName: [
      ".info-public",
      ".recruiter-name"
    ],
    // 详情区招聘者名称降级链
    detailHrName: [
      ".job-boss-info .name",
      ".job-detail-box .boss-name",
      ".boss-info-section .name",
      ".job-boss-info .boss-name"
    ],
    // 职位详情主容器降级链
    detailContainer: [
      ".job-detail-container",
      ".job-detail-box",
      ".job-detail-body",
      ".job-detail-section",
      ".detail-content-wrap"
    ],
    // 职位详情 JD 正文降级链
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
    // 招聘者在线/活跃状态标签降级链
    detailHrActive: [
      ".boss-active-time",
      ".boss-online-tag",
      ".job-boss-info .boss-online-tag",
      ".job-boss-info .active-time",
      ".job-boss-info .boss-active-time",
      ".boss-info-attr"
    ],
    // 「立即沟通 / 继续沟通」操作按钮降级链
    greetButtons: [
      ".op-btn-chat",
      "a.op-btn-chat",
      "button.op-btn-chat",
      ".job-detail-op .op-btn-chat",
      "a.btn-startchat",
      "button.btn-startchat",
      ".job-detail-box a[ka*='startchat']"
    ],
    // 聊天输入框降级链（含富文本 contenteditable 与传统 textarea）
    chatInput: [
      "div.chat-input[contenteditable='true']",
      "#chat-input[contenteditable='true']",
      ".chat-editor textarea",
      "textarea.input-area"
    ],
    // 聊天发送按钮降级链
    chatSendButton: [
      "button.btn-send",
      ".chat-op .btn-send",
      "button[type='submit'].send-btn"
    ],
    // 聊天工具栏图片上传控件降级链（用于自动附发高清长图简历）
    chatImageInputs: [
      "input[type='file'][accept*='image']",
      ".chat-tools input[type='file']",
      ".toolbar-box input[type='file']"
    ],
    // 常见人机验证/滑块风控弹窗选择器（用于触发安全熔断）
    riskPopups: [
      ".geetest_panel",
      ".geetest_wind",
      ".verify-slider",
      ".captcha-box",
      "#captcha-wrapper"
    ]
  };

  /**
   * 从 Boss 职位 URL 中解析唯一外部职位 ID，依次尝试路径段与查询参数
   */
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

  /**
   * 综合检测页面是否触发风控或登录拦截：按 URL 特征 -> 可见验证码弹窗 -> 正文风控关键词依次判定
   */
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

  /**
   * 解码 Boss 直聘自定义字体反爬的薪资数字：私有区码位 U+E031..U+E03A 映射为阿拉伯数字 0..9
   */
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

  /**
   * 计算打招呼动作之间的随机安全节流延迟（毫秒），最低不低于 3 秒
   */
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
