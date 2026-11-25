(() => {
  const { BOSS_SELECTORS, detectRiskState, extractJobIdFromUrl } = window.OfferPilotSelectors;

  function queryFirst(root, selectors) {
    if (!root) return null;
    for (const sel of selectors) {
      const el = root.querySelector(sel);
      if (el) return el;
    }
    return null;
  }

  function queryAllFirstMatch(selectors) {
    for (const sel of selectors) {
      const list = Array.from(document.querySelectorAll(sel));
      if (list.length > 0) return list;
    }
    return [];
  }

  function findJobCards() {
    const matched = queryAllFirstMatch(BOSS_SELECTORS.jobCards);
    if (matched.length > 0) return matched;

    const anchors = Array.from(document.querySelectorAll("a[href*='/job_detail/'], .job-name"));
    const seen = new Set();
    const fallbackCards = [];
    for (const anchor of anchors) {
      if (anchor.closest?.(".job-detail-box, .job-detail-container")) {
        continue;
      }
      const card =
        anchor.closest?.("li, [class*='job-card'], [class*='card-box'], [class*='card-wrap']") ||
        anchor.parentElement;
      if (card && !seen.has(card)) {
        seen.add(card);
        fallbackCards.push(card);
      }
    }
    return fallbackCards;
  }

  function isElementVisible(el) {
    if (!el) return false;
    const style = window.getComputedStyle(el);
    if (style.display === "none" || style.visibility === "hidden" || Number(style.opacity) === 0) {
      return false;
    }
    const rect = el.getBoundingClientRect();
    return rect.width > 0 && rect.height > 0;
  }

  function inspectRisk() {
    const visibleSelectors = BOSS_SELECTORS.riskPopups.filter((sel) =>
      Array.from(document.querySelectorAll(sel)).some(isElementVisible)
    );
    const bodyText = document.body?.innerText || "";
    return detectRiskState({
      url: window.location.href,
      title: document.title,
      bodyText,
      visibleSelectors,
    });
  }

  function sleep(ms) {
    return new Promise((resolve) => setTimeout(resolve, ms));
  }

  function scanJobs() {
    const risk = inspectRisk();
    if (risk.riskPaused) {
      return { ok: false, ...risk, jobs: [] };
    }
    const cards = findJobCards();
    if (cards.length === 0) {
      return {
        ok: false,
        riskPaused: false,
        jobs: [],
        error: "未检测到 Boss 职位列表卡片，请确认当前停留在职位搜索/推荐列表页",
      };
    }

    const jobs = cards.map((card, index) => {
      const titleEl = queryFirst(card, BOSS_SELECTORS.cardTitle);
      const companyEl = queryFirst(card, BOSS_SELECTORS.cardCompany);
      const salaryEl = queryFirst(card, BOSS_SELECTORS.cardSalary);
      const cityEl = queryFirst(card, BOSS_SELECTORS.cardCity);
      const hrEl = queryFirst(card, BOSS_SELECTORS.cardHrName);
      const linkEl = card.querySelector("a[href*='/job_detail/']") || titleEl;
      const href = (linkEl?.getAttribute("href") || "").trim();
      let cardUrl = "";
      if (href) {
        try {
          cardUrl = new URL(href, window.location.origin).toString();
        } catch {
          cardUrl = "";
        }
      }
      const url = cardUrl || window.location.href;
      const title = (titleEl?.textContent || "").trim() || "未命名岗位";
      const company = (companyEl?.textContent || "").trim() || "未知公司";
      const externalJobId = (
        (cardUrl ? extractJobIdFromUrl(cardUrl) : "") ||
        card.getAttribute("data-jobid") ||
        card.getAttribute("data-jid") ||
        card.getAttribute("ka") ||
        `boss-card-${index}-${company}`
      ).trim();

      return {
        index,
        external_job_id: externalJobId,
        title,
        company,
        salary_range: (salaryEl?.textContent || "").trim(),
        city: (cityEl?.textContent || "").trim(),
        hr_name: (hrEl?.textContent || "").trim(),
        url,
      };
    });

    return { ok: true, riskPaused: false, jobs };
  }

  function cleanHrName(rawText, hrActiveText) {
    let text = (rawText || "").replace(/\s+/g, " ").trim();
    if (!text) return "";
    if (hrActiveText && text.includes(hrActiveText)) {
      text = text.replace(hrActiveText, "").trim();
    }
    text = text.replace(/\s*(在线|刚刚活跃|今日活跃|昨日活跃|3日内活跃|本周活跃|本月活跃)\s*$/g, "").trim();
    return text;
  }

  function readJdAndMeta() {
    const detailBox = queryFirst(document, BOSS_SELECTORS.detailContainer) || document;
    const jdEl =
      queryFirst(detailBox, BOSS_SELECTORS.detailJdText) ||
      queryFirst(document, BOSS_SELECTORS.detailJdText);
    let jdText = (jdEl?.textContent || "").trim();

    if (!jdText && typeof detailBox.querySelectorAll === "function") {
      const headings = Array.from(detailBox.querySelectorAll("h1, h2, h3, h4, .title, .job-detail-title"));
      const jdHeading = headings.find((h) => (h.textContent || "").includes("职位描述"));
      if (jdHeading) {
        const siblingText = (jdHeading.nextElementSibling?.textContent || "").trim();
        if (siblingText) {
          jdText = siblingText;
        } else {
          const parentText = (jdHeading.parentElement?.textContent || "").replace("职位描述", "").trim();
          if (parentText) jdText = parentText;
        }
      }
    }

    const hrActiveEl =
      queryFirst(detailBox, BOSS_SELECTORS.detailHrActive) ||
      queryFirst(document, BOSS_SELECTORS.detailHrActive);
    const hrActiveText = (hrActiveEl?.textContent || "").trim();

    const hrNameSelectors = BOSS_SELECTORS.detailHrName || [];
    const hrNameEl =
      queryFirst(detailBox, hrNameSelectors) ||
      queryFirst(document, hrNameSelectors);
    let rawHrName = "";
    if (hrNameEl) {
      if (typeof hrNameEl.cloneNode === "function") {
        const cloned = hrNameEl.cloneNode(true);
        cloned.querySelectorAll?.(".boss-online-tag, .boss-active-time, span[class*='online'], i")
          ?.forEach((node) => node.remove());
        rawHrName = cloned.textContent || "";
      } else {
        rawHrName = hrNameEl.textContent || "";
      }
    }

    return {
      jd_text: jdText,
      hr_active_text: hrActiveText,
      hr_name: cleanHrName(rawHrName, hrActiveText),
    };
  }

  async function selectAndReadJob(index) {
    const riskBefore = inspectRisk();
    if (riskBefore.riskPaused) {
      return { ok: false, ...riskBefore };
    }

    const cards = findJobCards();
    const card = cards[index];
    if (!card) {
      return {
        ok: false,
        riskPaused: true,
        reason: `关键选择器缺失：未找到第 ${index + 1} 个职位卡片，可能页面已跳转或 DOM 结构变化`,
      };
    }

    const prevMeta = readJdAndMeta();
    card.scrollIntoView({ behavior: "smooth", block: "center" });
    card.click();

    let elapsed = 0;
    let meta = prevMeta;
    const minWait = index === 0 && prevMeta.jd_text ? 200 : 400;
    await sleep(minWait);
    elapsed += minWait;
    meta = readJdAndMeta();

    while (elapsed < 2400) {
      const riskDuring = inspectRisk();
      if (riskDuring.riskPaused) {
        return { ok: false, ...riskDuring };
      }
      const readyFirst = index === 0 && meta.jd_text;
      const refreshedNext = index > 0 && meta.jd_text && (meta.jd_text !== prevMeta.jd_text || elapsed >= 1000);
      if (readyFirst || refreshedNext) {
        break;
      }
      await sleep(200);
      elapsed += 200;
      meta = readJdAndMeta();
    }

    const riskAfter = inspectRisk();
    if (riskAfter.riskPaused) {
      return { ok: false, ...riskAfter };
    }

    if (!meta.jd_text) {
      return {
        ok: false,
        riskPaused: true,
        reason: "关键选择器缺失：未能读取右侧职位详情 JD 正文，请检查左侧页面是否触发验证或已切换视图",
      };
    }

    return {
      ok: true,
      riskPaused: false,
      jd_text: meta.jd_text,
      hr_active_text: meta.hr_active_text,
      hr_name: meta.hr_name,
    };
  }

  async function attachImageIfAvailable(imagePayload) {
    if (!imagePayload?.base64) {
      return { imageStatus: "not_sent", detail: "未附带图片文件" };
    }
    const input = queryFirst(document, BOSS_SELECTORS.chatImageInputs);
    if (!input || input.disabled) {
      return {
        imageStatus: "pending_hr_reply",
        detail: "当前聊天工具栏未开放图片发送权限，已标记为「待 HR 回复后补发」",
      };
    }

    const binary = atob(imagePayload.base64);
    const bytes = new Uint8Array(binary.length);
    for (let i = 0; i < binary.length; i += 1) {
      bytes[i] = binary.charCodeAt(i);
    }
    const file = new File([bytes], imagePayload.filename || "resume.png", { type: "image/png" });
    const dt = new DataTransfer();
    dt.items.add(file);
    input.files = dt.files;
    input.dispatchEvent(new Event("change", { bubbles: true }));
    await sleep(600);

    return { imageStatus: "sent", detail: "高清长图简历已自动附发" };
  }

  async function executeGreet({ greetingText, dryRun, imagePayload }) {
    const risk = inspectRisk();
    if (risk.riskPaused) {
      return { ok: false, ...risk };
    }

    if (dryRun) {
      return {
        ok: true,
        dryRun: true,
        riskPaused: false,
        imageStatus: "not_sent",
        detail: "Dry-Run 演练模式拦截了真实点击：仅做打招呼与长图策略预演",
      };
    }

    const detailBox = queryFirst(document, BOSS_SELECTORS.detailContainer) || document;
    let greetBtn =
      queryFirst(detailBox, BOSS_SELECTORS.greetButtons) ||
      queryFirst(document, BOSS_SELECTORS.greetButtons);
    if (!greetBtn && typeof detailBox.querySelectorAll === "function") {
      greetBtn = Array.from(detailBox.querySelectorAll("a, button")).find((el) => {
        const txt = (el.textContent || "").trim();
        return (txt === "立即沟通" || txt === "继续沟通") && isElementVisible(el);
      }) || null;
    }
    if (!greetBtn || !isElementVisible(greetBtn)) {
      return {
        ok: false,
        riskPaused: true,
        reason: "关键选择器缺失：未检测到可见的「立即沟通」按钮，队列已安全暂停",
      };
    }

    const btnText = (greetBtn.textContent || "").trim();
    greetBtn.click();
    await sleep(1100);

    const riskAfterClick = inspectRisk();
    if (riskAfterClick.riskPaused) {
      return { ok: false, ...riskAfterClick };
    }

    const chatBox = queryFirst(document, BOSS_SELECTORS.chatInput);
    const sendBtn = queryFirst(document, BOSS_SELECTORS.chatSendButton);
    if (greetingText) {
      if (!chatBox || !sendBtn) {
        return {
          ok: false,
          riskPaused: true,
          reason: "未能打开或定位聊天输入框/发送按钮，为防误记状态已暂停，请检查左侧 Boss 聊天窗口",
        };
      }
      if (chatBox.tagName === "TEXTAREA" || chatBox.tagName === "INPUT") {
        chatBox.value = greetingText;
      } else {
        chatBox.textContent = greetingText;
      }
      chatBox.dispatchEvent(new Event("input", { bubbles: true }));
      await sleep(250);
      if (sendBtn.disabled) {
        return {
          ok: false,
          riskPaused: true,
          reason: "未能打开或定位聊天输入框/发送按钮，为防误记状态已暂停，请检查左侧 Boss 聊天窗口",
        };
      }
      sendBtn.click();
      await sleep(800);
    } else if (!btnText.includes("继续沟通") && !btnText.includes("立即沟通")) {
      return {
        ok: false,
        riskPaused: true,
        reason: "未能打开或定位聊天发送框，请人工核查 Boss 页面状态",
      };
    }

    const imgResult = imagePayload ? await attachImageIfAvailable(imagePayload) : { imageStatus: "not_sent", detail: "" };
    return {
      ok: true,
      dryRun: false,
      riskPaused: false,
      imageStatus: imgResult.imageStatus,
      detail: imgResult.detail || "已发送定制招呼语",
    };
  }

  chrome.runtime.onMessage.addListener((msg, _sender, sendResponse) => {
    if (msg?.type === "CHECK_RISK") {
      sendResponse(inspectRisk());
      return false;
    }
    if (msg?.type === "SCAN_JOBS") {
      sendResponse(scanJobs());
      return false;
    }
    if (msg?.type === "SELECT_AND_READ_JOB") {
      void selectAndReadJob(msg.index).then(sendResponse);
      return true;
    }
    if (msg?.type === "EXECUTE_GREET") {
      void executeGreet(msg.payload || {}).then(sendResponse);
      return true;
    }
    return false;
  });
})();
