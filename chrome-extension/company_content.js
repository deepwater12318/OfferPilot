(() => {
  function sleep(ms) {
    return new Promise((resolve) => setTimeout(resolve, ms));
  }

  function getBodyText(maxLen) {
    const raw = document.body?.innerText || document.body?.textContent || "";
    return typeof maxLen === "number" ? raw.slice(0, maxLen) : raw;
  }

  function normalizeCompanyName(name) {
    return String(name || "")
      .replace(/（/g, "(")
      .replace(/）/g, ")")
      .replace(/\s+/g, " ")
      .trim();
  }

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

  async function findBestLink({ queryName = "", city = "", provider = "qichacha" } = {}) {
    const sel =
      provider === "aiqicha"
        ? "a[href*='/company_detail_'], a[href*='company_detail']"
        : "a[href*='/firm/'], a[href*='qcc.com/firm/']";
    const emptyMarkers = ["没有找到相关企业", "暂无相关数据", "抱歉，没有找到", "未找到相关企业"];

    let anchors = [];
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
        // keep rawHref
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

  async function readCompanyPage() {
    for (let wait = 0; wait < 24; wait += 1) {
      const bodyNow = getBodyText();
      if (hasRiskOrLoginText(bodyNow, window.location.href) || bodyNow.includes("参保人数")) {
        break;
      }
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
