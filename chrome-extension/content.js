(() => {
  const {
    BOSS_SELECTORS,
    detectRiskState,
    extractJobIdFromUrl,
    decodeBossSalary: _decodeSalary,
  } = window.OfferPilotSelectors;

  function decodeSalary(raw) {
    if (typeof _decodeSalary === "function") return _decodeSalary(raw);
    if (!raw) return "";
    let out = "";
    for (const ch of String(raw)) {
      const code = ch.codePointAt(0);
      out += code >= 0xe031 && code <= 0xe03a ? String(code - 0xe031) : ch;
    }
    return out.trim();
  }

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
    const baseRisk = detectRiskState({
      url: window.location.href,
      title: document.title,
      bodyText,
      visibleSelectors,
    });
    if (baseRisk.riskPaused) return baseRisk;

    const headText = `${document.title}\n${bodyText}`.slice(0, 4000);
    if (headText.includes("今日沟通人数已达上限") || headText.includes("打招呼人数已达上限")) {
      return {
        riskPaused: true,
        reason: "检测到 Boss 直聘「今日沟通/打招呼人数已达上限」，队列已安全暂停",
      };
    }
    return baseRisk;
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
        salary_range: decodeSalary(salaryEl?.textContent || ""),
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

  function extractCompanyFullName(detailBox) {
    const companyEl =
      queryFirst(detailBox, [
        ".company-info-box a[href*='/gongsi/']",
        ".sider-company .company-info a",
        ".sider-company a[href*='/gongsi/']",
        ".job-detail-company .company-name",
        ".sider-company .company-name",
      ]) ||
      queryFirst(document, [
        ".company-info-box a[href*='/gongsi/']",
        ".sider-company .company-info a",
        ".job-detail-company .company-name",
      ]);
    const direct = (companyEl?.textContent || "").replace(/\s+/g, " ").trim();
    if (direct && /(?:有限公司|股份有限公司|有限责任公司|集团|研究院|中心|工作室)$/.test(direct)) {
      return direct;
    }
    const rawDetailText = (detailBox?.innerText || detailBox?.textContent || "").slice(0, 3000);
    const matched = rawDetailText.match(
      /(?:公司全称|企业名称|公司名称|工商名称)\s*[:：]?\s*([^\n\r|]{4,64}(?:有限公司|股份有限公司|有限责任公司|集团|研究院|中心|工作室))/
    );
    return matched ? matched[1].replace(/\s+/g, " ").trim() : "";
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

    const detailSalaryEl =
      queryFirst(detailBox, BOSS_SELECTORS.detailSalary || []) ||
      queryFirst(document, BOSS_SELECTORS.detailSalary || []);
    const salaryRange = decodeSalary(detailSalaryEl?.textContent || "");
    const detailTitleEl = queryFirst(detailBox, [".job-name", ".job-detail-header .name", "h1", ".title"]);
    const detailTitle = (detailTitleEl?.textContent || "").replace(/\s+/g, " ").trim();

    return {
      jd_text: jdText,
      hr_active_text: hrActiveText,
      hr_name: cleanHrName(rawHrName, hrActiveText),
      company_full_name: extractCompanyFullName(detailBox),
      salary_range: salaryRange,
      detail_title: detailTitle,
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
    card.scrollIntoView({ behavior: "auto", block: "nearest" });
    card.click();

    let elapsed = 0;
    let meta = prevMeta;
    const minWait = index === 0 && prevMeta.jd_text ? 80 : 140;
    await sleep(minWait);
    elapsed += minWait;
    meta = readJdAndMeta();

    while (elapsed < 1600) {
      const riskDuring = inspectRisk();
      if (riskDuring.riskPaused) {
        return { ok: false, ...riskDuring };
      }
      const readyFirst = index === 0 && meta.jd_text;
      const refreshedNext =
        index > 0 &&
        meta.jd_text &&
        (meta.jd_text !== prevMeta.jd_text ||
          (meta.detail_title && meta.detail_title !== prevMeta.detail_title) ||
          elapsed >= 650);
      if (readyFirst || refreshedNext) {
        break;
      }
      await sleep(80);
      elapsed += 80;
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
      company_full_name: meta.company_full_name || "",
      salary_range: meta.salary_range || "",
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

  async function scrollMoreJobs() {
    const risk = inspectRisk();
    if (risk.riskPaused) return { ok: false, ...risk };
    const listWrap = queryFirst(document, [".rec-job-list", ".job-list-box", ".search-job-result"]);
    if (listWrap && typeof listWrap.scrollBy === "function") {
      listWrap.scrollBy({ top: 1200, behavior: "smooth" });
    }
    window.scrollBy?.({ top: 1200, behavior: "smooth" });
    await sleep(1100);
    return { ok: true, riskPaused: false, count: findJobCards().length };
  }

  function findVisibleButtonByText(root, texts) {
    if (!root || typeof root.querySelectorAll !== "function") return null;
    return Array.from(root.querySelectorAll("a, button")).find((el) => {
      const txt = (el.textContent || "").replace(/\s+/g, " ").trim();
      return texts.some((target) => txt === target || txt.includes(target)) && isElementVisible(el);
    }) || null;
  }

  function findVisibleChatInput() {
    const sels = [
      ...(BOSS_SELECTORS.chatInput || []),
      ".chat-editor [contenteditable='true']",
      "div[contenteditable='true'][class*='chat']",
      "div[contenteditable='true'][class*='input']",
      "textarea[class*='input']",
    ];
    for (const sel of sels) {
      const candidates = Array.from(document.querySelectorAll(sel));
      const vis = candidates.find(isElementVisible);
      if (vis) return vis;
    }
    return null;
  }

  function findEnabledSendButton() {
    const isSendButtonEnabled = (el) => {
      if (!el || !isElementVisible(el) || el.disabled) return false;
      if (el.getAttribute?.("aria-disabled") === "true") return false;
      const cls = String((typeof el.getAttribute === "function" ? el.getAttribute("class") : "") || el.className || "");
      return !/\b(btn-disabled|disabled|is-disabled)\b/i.test(cls);
    };
    const sels = [
      ...(BOSS_SELECTORS.chatSendButton || []),
      "button.btn-send",
      ".chat-op .btn-send",
      ".send-btn",
      "span.btn-send",
      "div.btn-send",
    ];
    for (const sel of sels) {
      const candidates = Array.from(document.querySelectorAll(sel));
      const vis = candidates.find(isSendButtonEnabled);
      if (vis) return vis;
    }
    const byText = findVisibleButtonByText(document, ["发送"]);
    return isSendButtonEnabled(byText) ? byText : null;
  }

  function fillChatInputText(chatBox, greetingText) {
    if (!chatBox) return;
    chatBox.click?.();
    chatBox.focus?.();
    if (chatBox.tagName === "TEXTAREA" || chatBox.tagName === "INPUT") {
      try {
        const proto = chatBox.tagName === "TEXTAREA" ? HTMLTextAreaElement?.prototype : HTMLInputElement?.prototype;
        const setter = proto && Object.getOwnPropertyDescriptor(proto, "value")?.set;
        if (setter) setter.call(chatBox, greetingText);
        else chatBox.value = greetingText;
      } catch {
        chatBox.value = greetingText;
      }
      chatBox.dispatchEvent(new Event("input", { bubbles: true }));
      chatBox.dispatchEvent(new Event("change", { bubbles: true }));
      return;
    }

    if (typeof window?.getSelection === "function" && typeof document?.createRange === "function") {
      try {
        const range = document.createRange();
        range.selectNodeContents(chatBox);
        const sel = window.getSelection();
        if (sel) {
          sel.removeAllRanges();
          sel.addRange(range);
        }
      } catch {
        // ignore selection failures in restricted contexts
      }
    }

    chatBox.textContent = "";
    let inserted = false;
    try {
      if (typeof document.execCommand === "function") {
        inserted = Boolean(document.execCommand("insertText", false, greetingText));
      }
    } catch {
      inserted = false;
    }
    if (!inserted || !(chatBox.textContent || "").trim()) {
      chatBox.textContent = greetingText;
      if (typeof window?.getSelection === "function" && typeof document?.createRange === "function") {
        try {
          const range = document.createRange();
          range.selectNodeContents(chatBox);
          range.collapse(false);
          const sel = window.getSelection();
          if (sel) {
            sel.removeAllRanges();
            sel.addRange(range);
          }
        } catch {
          // ignore
        }
      }
    }

    if (typeof CompositionEvent === "function") {
      chatBox.dispatchEvent(new CompositionEvent("compositionend", { bubbles: true, data: greetingText }));
    }
    if (typeof InputEvent === "function") {
      chatBox.dispatchEvent(
        new InputEvent("input", { bubbles: true, data: greetingText, inputType: "insertText" })
      );
    } else {
      chatBox.dispatchEvent(new Event("input", { bubbles: true }));
    }
    if (typeof KeyboardEvent === "function") {
      chatBox.dispatchEvent(new KeyboardEvent("keyup", { bubbles: true, key: " " }));
    }
  }

  function readChatInputText(chatBox) {
    if (!chatBox) return "";
    if (chatBox.tagName === "TEXTAREA" || chatBox.tagName === "INPUT") {
      return String(chatBox.value || "").trim();
    }
    return String(chatBox.innerText || chatBox.textContent || "").trim();
  }

  function didMessageAppearInHistory(snippet) {
    if (!snippet || typeof document?.querySelectorAll !== "function") return false;
    const nodes = document.querySelectorAll(".chat-message, .message-list, .chat-record, .item-myself, .message-content");
    return Array.from(nodes).some((el) => (el.innerText || el.textContent || "").includes(snippet));
  }

  function findGreetButtonOnPage(detailBox) {
    return (
      queryFirst(detailBox, BOSS_SELECTORS.greetButtons) ||
      queryFirst(document, [
        ...(BOSS_SELECTORS.greetButtons || []),
        ".btn-startchat",
        "a[ka*='startchat']",
        ".btn-container a",
        ".job-op a",
      ]) ||
      findVisibleButtonByText(detailBox, ["立即沟通", "继续沟通"]) ||
      findVisibleButtonByText(document, ["立即沟通", "继续沟通"])
    );
  }

  async function clickGreetOnJobPage({
    dryRun = false,
    skipAlreadyGreeted = true,
    useDefaultGreeting = false,
  } = {}) {
    const risk = inspectRisk();
    if (risk.riskPaused) {
      return { ok: false, ...risk };
    }
    if (dryRun) {
      return {
        ok: true,
        dryRun: true,
        riskPaused: false,
        chatInlineReady: true,
        clickedText: "Dry-Run",
      };
    }

    const closedMarkers = ["该职位已关闭", "职位已关闭", "停止招聘", "岗位已下线", "已暂停招聘", "已停止招聘"];
    let detailBox = queryFirst(document, BOSS_SELECTORS.detailContainer) || document;
    let greetBtn = null;

    for (let wait = 0; wait < 24; wait += 1) {
      const riskDuring = inspectRisk();
      if (riskDuring.riskPaused) {
        return { ok: false, ...riskDuring };
      }
      detailBox = queryFirst(document, BOSS_SELECTORS.detailContainer) || document;
      greetBtn = findGreetButtonOnPage(detailBox);
      if (greetBtn && isElementVisible(greetBtn)) {
        break;
      }
      if (findVisibleChatInput()) {
        if (useDefaultGreeting) {
          return {
            ok: true,
            riskPaused: false,
            defaultGreetingSent: true,
            chatInlineReady: false,
            clickedText: "聊天框已就绪",
            currentUrl: window.location.href,
            detail: "已发送 Boss 默认招呼语",
          };
        }
        return {
          ok: true,
          riskPaused: false,
          chatInlineReady: true,
          clickedText: "聊天框已就绪",
          currentUrl: window.location.href,
        };
      }
      const pageSnippet = `${detailBox?.innerText || detailBox?.textContent || ""}\n${document.body?.innerText || ""}`.slice(0, 3000);
      if (closedMarkers.some((m) => pageSnippet.includes(m))) {
        return {
          ok: false,
          riskPaused: false,
          skipped: true,
          reason: "该岗位已关闭或停止招聘，已自动跳过",
        };
      }
      if (wait < 23) await sleep(250);
    }

    if (!greetBtn || !isElementVisible(greetBtn)) {
      return {
        ok: false,
        riskPaused: false,
        reason: "未检测到可见的「立即沟通」或「继续沟通」按钮（页面可能未加载完或岗位不可投递）",
      };
    }

    const clickedText = (greetBtn.textContent || "").replace(/\s+/g, " ").trim();
    if (skipAlreadyGreeted && clickedText.includes("继续沟通")) {
      return {
        ok: false,
        riskPaused: false,
        skipped: true,
        alreadyGreeted: true,
        reason: "该岗位页面已显示「继续沟通」（此前已打过招呼），已自动跳过",
      };
    }

    greetBtn.click();

    let clickedFlipButton = false;
    for (let wait = 0; wait < 20; wait += 1) {
      await sleep(180);
      const riskAfter = inspectRisk();
      if (riskAfter.riskPaused) {
        return { ok: false, ...riskAfter };
      }

      if (window.location.href.includes("/chat")) {
        if (useDefaultGreeting) {
          return {
            ok: true,
            dryRun: false,
            riskPaused: false,
            defaultGreetingSent: true,
            chatInlineReady: false,
            clickedText,
            currentUrl: window.location.href,
            detail: "已发送 Boss 默认招呼语",
          };
        }
        return {
          ok: true,
          dryRun: false,
          riskPaused: false,
          chatInlineReady: Boolean(findVisibleChatInput()),
          clickedText,
          currentUrl: window.location.href,
        };
      }

      const dialogRoot =
        queryFirst(document, [".greet-boss-dialog", ".dialog-container", ".boss-popup-wrapper", ".boss-dialog", ".dialog-con"]) ||
        document;
      let dialogConfirm = findVisibleButtonByText(dialogRoot, ["继续沟通", "去聊天"]);
      if (dialogConfirm === greetBtn) {
        dialogConfirm =
          Array.from(document.querySelectorAll("a, button")).find((el) => {
            if (el === greetBtn || !isElementVisible(el)) return false;
            const txt = (el.textContent || "").replace(/\s+/g, " ").trim();
            return txt === "继续沟通" || txt === "去聊天";
          }) || null;
      }
      const stayBtn = findVisibleButtonByText(dialogRoot, ["留在此页", "我知道了", "关闭"]);
      const nowBtnText = (greetBtn.textContent || "").replace(/\s+/g, " ").trim();

      if (useDefaultGreeting) {
        if (dialogConfirm || stayBtn || nowBtnText.includes("继续沟通")) {
          if (stayBtn) stayBtn.click();
          return {
            ok: true,
            dryRun: false,
            riskPaused: false,
            defaultGreetingSent: true,
            chatInlineReady: false,
            clickedText,
            currentUrl: window.location.href,
            detail: "已发送 Boss 默认招呼语（未进聊天页）",
          };
        }
        continue;
      }

      if (dialogConfirm) {
        dialogConfirm.click();
        await sleep(450);
        const riskModal = inspectRisk();
        if (riskModal.riskPaused) return { ok: false, ...riskModal };
        return {
          ok: true,
          dryRun: false,
          riskPaused: false,
          chatInlineReady: Boolean(findVisibleChatInput()),
          clickedText,
          currentUrl: window.location.href,
        };
      }

      if (findVisibleChatInput()) {
        return {
          ok: true,
          dryRun: false,
          riskPaused: false,
          chatInlineReady: true,
          clickedText,
          currentUrl: window.location.href,
        };
      }

      if (!clickedFlipButton && wait >= 8 && nowBtnText.includes("继续沟通")) {
        clickedFlipButton = true;
        greetBtn.click();
        await sleep(450);
        const riskFlip = inspectRisk();
        if (riskFlip.riskPaused) return { ok: false, ...riskFlip };
        return {
          ok: true,
          dryRun: false,
          riskPaused: false,
          chatInlineReady: Boolean(findVisibleChatInput()),
          clickedText,
          currentUrl: window.location.href,
        };
      }
    }

    if (useDefaultGreeting) {
      return {
        ok: true,
        dryRun: false,
        riskPaused: false,
        defaultGreetingSent: true,
        chatInlineReady: false,
        clickedText,
        currentUrl: window.location.href,
        detail: "已点击立即沟通（Boss 默认招呼）",
      };
    }

    return {
      ok: true,
      dryRun: false,
      riskPaused: false,
      chatInlineReady: Boolean(findVisibleChatInput()),
      clickedText,
      currentUrl: window.location.href,
    };
  }

  async function sendChatMessage({ greetingText = "", imagePayload = null } = {}) {
    let chatBox = null;
    for (let wait = 0; wait < 22; wait += 1) {
      const riskDuring = inspectRisk();
      if (riskDuring.riskPaused) {
        return { ok: false, ...riskDuring };
      }
      chatBox = findVisibleChatInput();
      if (chatBox) break;
      await sleep(250);
    }

    if (!chatBox) {
      return {
        ok: false,
        riskPaused: false,
        reason: "未能打开或定位 Boss 聊天输入框，本次投递失败",
      };
    }

    const trimmed = String(greetingText || "").trim();
    if (trimmed) {
      const snippet = trimmed.slice(0, 12);
      const dispatchEnterKey = () => {
        const enterOpts = { key: "Enter", code: "Enter", keyCode: 13, which: 13, bubbles: true };
        chatBox.dispatchEvent(new KeyboardEvent("keydown", enterOpts));
        chatBox.dispatchEvent(new KeyboardEvent("keypress", enterOpts));
        chatBox.dispatchEvent(new KeyboardEvent("keyup", enterOpts));
      };
      let verifiedSent = false;

      for (let attempt = 0; attempt < 2 && !verifiedSent; attempt += 1) {
        fillChatInputText(chatBox, trimmed);
        let sendBtn = null;
        for (let bw = 0; bw < 8; bw += 1) {
          sendBtn = findEnabledSendButton();
          if (sendBtn) break;
          await sleep(150);
        }

        if (sendBtn) {
          sendBtn.click();
          if (attempt === 1) {
            await sleep(300);
            if (readChatInputText(chatBox) && !didMessageAppearInHistory(snippet)) {
              dispatchEnterKey();
            }
          }
        } else {
          dispatchEnterKey();
        }

        for (let vw = 0; vw < 6; vw += 1) {
          await sleep(200);
          const riskDuringSend = inspectRisk();
          if (riskDuringSend.riskPaused) {
            return { ok: false, ...riskDuringSend };
          }
          if (!readChatInputText(chatBox) || didMessageAppearInHistory(snippet)) {
            verifiedSent = true;
            break;
          }
        }
      }

      if (!verifiedSent) {
        return {
          ok: false,
          riskPaused: false,
          reason: "招呼语未能成功发送（输入框内容未清空且未检测到已发消息），请核查该会话",
        };
      }
    }

    const imgResult = imagePayload
      ? await attachImageIfAvailable(imagePayload)
      : { imageStatus: "not_sent", detail: "" };
    return {
      ok: true,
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
    if (msg?.type === "SCROLL_MORE_JOBS") {
      void scrollMoreJobs().then(sendResponse);
      return true;
    }
    if (msg?.type === "SELECT_AND_READ_JOB") {
      void selectAndReadJob(msg.index).then(sendResponse);
      return true;
    }
    if (msg?.type === "CLICK_GREET_ON_JOB_PAGE") {
      void clickGreetOnJobPage(msg.payload || {}).then(sendResponse);
      return true;
    }
    if (msg?.type === "SEND_CHAT_MESSAGE") {
      void sendChatMessage(msg.payload || {}).then(sendResponse);
      return true;
    }
    if (msg?.type === "EXECUTE_GREET") {
      void executeGreet(msg.payload || {}).then(sendResponse);
      return true;
    }
    return false;
  });
})();
