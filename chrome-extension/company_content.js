// 工商查询页面（企查查 / 爱企查）内容脚本：负责搜索结果匹配、风控/登录识别及企业详情正文抓取
(() => {
  function sleep(ms) {
    return new Promise((resolve) => setTimeout(resolve, ms));
  }

  /**
   * 提取当前页面可见文本（可选截断最大长度）
   */
  function getBodyText(maxLen) {
    const raw = document.body?.innerText || document.body?.textContent || "";
    return typeof maxLen === "number" ? raw.slice(0, maxLen) : raw;
  }

  /**
   * 规范化企业名称：统一全角括号与空白符，便于精确或包含比对
   */
  function normalizeCompanyName(name) {
    return String(name || "")
      .replace(/（/g, "(")
      .replace(/）/g, ")")
      .replace(/\s+/g, " ")
      .trim();
  }

  /**
   * 检测企查查/爱企查页面是否触发人机验证或未登录拦截
   */
  function hasRiskOrLoginText(text, url) {
    const lowerUrl = String(url || "").toLowerCase();
    const head = String(text || "").slice(0, 3000);
    if (
      lowerUrl.includes("/verify") ||
      lowerUrl.includes("/captcha") ||
      lowerUrl.includes("wappass.baidu.com") ||
      lowerUrl.includes("user/login") ||
      lowerUrl.includes("passport.baidu.com") ||
      lowerUrl.includes("/weblogin")
    ) {
      return true;
    }
    const markers = ["拖动滑块", "完成安全验证", "请按顺序点击", "点击完成验证", "请登录后查看", "微信扫码登录", "百度账号登录"];
    return markers.some((m) => head.includes(m));
  }

  /**
   * 对候选企业链接打分并择优：完全同名(+100) > 包含名称(+45) + 城市匹配(+15) + 存续/在业(+5) - 注销/吊销(-10)
   */
  function pickBestCompanyLink(links, queryName, city) {
    const target = normalizeCompanyName(queryName);
    const cleanCity = String(city || "").split(/[·\-/\s,，]+/)[0].replace(/市$/, "").trim();
    let best = null;
    let bestScore = -999;

    for (const item of links) {
      const href = (item.href || "").trim();
      const text = normalizeCompanyName(item.text || "");
      const rowText = normalizeCompanyName(item.rowText || text);
      if (!href || !text) continue;
      let score = 0;
      if (text === target) score += 100;
      else if (target && text.includes(target)) score += 45;
      if (cleanCity && rowText.includes(cleanCity)) score += 15;
      if (rowText.includes("存续") || rowText.includes("在业")) score += 5;
      if (rowText.includes("注销") || rowText.includes("吊销")) score -= 10;
      if (score > bestScore) {
        bestScore = score;
        best = { href, text };
      }
    }
    return best;
  }

  /**
   * 在工商搜索结果页轮询等待结果加载，提取前 12 个去重后的企业详情链接并选出最佳匹配
   */
  async function findBestLink({ queryName = "", city = "", provider = "qichacha" } = {}) {
    const sel =
      provider === "aiqicha"
        ? "a[href*='/company_detail_'], a[href*='company_detail']"
        : "a[href*='/firm/'], a[href*='qcc.com/firm/']";
    const emptyMarkers = ["没有找到相关企业", "暂无相关数据", "抱歉，没有找到", "未找到相关企业"];

    let anchors = [];
    // 最多轮询 24 次（约 2.88 秒），若中途命中风控/登录页或空结果提示则提前返回
    for (let wait = 0; wait < 24; wait += 1) {
      const bodyNow = getBodyText();
      if (hasRiskOrLoginText(bodyNow, window.location.href)) {
        return {
          ok: true,
          url: window.location.href,
          title: document.title || "",
          bodyText: bodyNow.slice(0, 4000),
          bestHref: "",
          bestName: "",
        };
      }
      anchors = Array.from(document.querySelectorAll(sel));
      if (anchors.length > 0 || emptyMarkers.some((m) => bodyNow.includes(m))) {
        break;
      }
      await sleep(120);
    }

    const seen = new Set();
    const candidates = [];
    for (const a of anchors) {
      const rawHref = a.getAttribute("href") || "";
      if (!rawHref) continue;
      let absHref = rawHref;
      try {
        absHref = new URL(rawHref, window.location.origin).toString();
      } catch {
        // 保留原始链接作为兜底
      }
      if (seen.has(absHref)) continue;
      seen.add(absHref);
      const row = a.closest?.("tr, li, .search-item, .company-card, .card") || a.parentElement;
      candidates.push({
        href: absHref,
        text: (a.innerText || a.textContent || "").trim(),
        rowText: (row?.innerText || row?.textContent || "").trim().slice(0, 300),
      });
      if (candidates.length >= 12) break;
    }

    const picked = pickBestCompanyLink(candidates, queryName, city);
    const bodyText = getBodyText(4000);
    return {
      ok: true,
      url: window.location.href,
      title: document.title || "",
      bodyText,
      bestHref: picked?.href || "",
      bestName: picked?.text || "",
    };
  }

  /**
   * 在企业详情页等待工商核心字段（如参保人数、统一社会信用代码、注册资本等）渲染后抓取全文（最多 12000 字符）
   */
  async function readCompanyPage() {
    for (let wait = 0; wait < 24; wait += 1) {
      const bodyNow = getBodyText();
      if (hasRiskOrLoginText(bodyNow, window.location.href) || bodyNow.includes("参保人数")) {
        break;
      }
      // 等待至少 10 轮后，若核心工商字段已出现也可结束轮询（部分企业年报未公示参保人数）
      if (
        wait >= 10 &&
        (bodyNow.includes("统一社会信用代码") ||
          bodyNow.includes("注册资本") ||
          bodyNow.includes("成立日期"))
      ) {
        break;
      }
      await sleep(120);
    }
    return {
      ok: true,
      url: window.location.href,
      title: document.title || "",
      bodyText: getBodyText(12000),
    };
  }

  // 监听来自 Side Panel 并发查工商池的指令
  if (typeof chrome !== "undefined" && chrome.runtime?.onMessage) {
    chrome.runtime.onMessage.addListener((msg, _sender, sendResponse) => {
      if (msg?.type === "COMPANY_FIND_BEST_LINK") {
        void findBestLink(msg.payload || {}).then(sendResponse);
        return true;
      }
      if (msg?.type === "COMPANY_READ_PAGE") {
        void readCompanyPage().then(sendResponse);
        return true;
      }
      return false;
    });
  }
})();
