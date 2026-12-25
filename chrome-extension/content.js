// Boss 直聘页面内容脚本：负责职位卡片扫描、详情 JD 抓取、风控熔断检测，以及自动打招呼与长图简历附发
(() => {
  const {
    BOSS_SELECTORS,
    detectRiskState,
    extractJobIdFromUrl,
    decodeBossSalary: _decodeSalary,
  } = window.OfferPilotSelectors;

  /**
   * 薪资解码封装：优先复用 selectors.js 的解码器，缺失时内置私有区码位转换兜底
   */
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

  /**
   * 按选择器降级链依次查找，返回第一个命中的 DOM 元素
   */
  function queryFirst(root, selectors) {
    if (!root) return null;
    for (const sel of selectors) {
      const el = root.querySelector(sel);
      if (el) return el;
    }
    return null;
  }

  /**
   * 按选择器降级链依次查找，返回第一个非空节点集合
   */
  function queryAllFirstMatch(selectors) {
    for (const sel of selectors) {
      const list = Array.from(document.querySelectorAll(sel));
      if (list.length > 0) return list;
    }
    return [];
  }

  /**
   * 定位当前页面中的所有职位卡片：优先走标准降级链，未命中时从职位详情链接向上回溯卡片容器（排除右侧详情区）
   */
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

  /**
   * 判断元素在页面上是否实际可见（排除隐藏、零透明度或零尺寸占位节点）
   */
  function isElementVisible(el) {
    if (!el) return false;
    const style = window.getComputedStyle(el);
    if (style.display === "none" || style.visibility === "hidden" || Number(style.opacity) === 0) {
      return false;
    }
    const rect = el.getBoundingClientRect();
    return rect.width > 0 && rect.height > 0;
  }

  /**
   * 实时风控检查：结合 URL/弹窗/关键词检测，并额外拦截 Boss 每日沟通人数上限提示
   */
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

  /**
   * 扫描当前列表页所有职位卡片，提取基础元数据（标题、公司、薪资、城市、HR、唯一 ID 与链接）
   */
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
      // 外部岗位 ID 优先级：URL 解析 > data-jobid > data-jid > ka 属性 > 索引兜底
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

  /**
   * 清洗 HR 名称文本，剔除混入其中的在线状态/活跃时间标签
   */
  function cleanHrName(rawText, hrActiveText) {
    let text = (rawText || "").replace(/\s+/g, " ").trim();
    if (!text) return "";
    if (hrActiveText && text.includes(hrActiveText)) {
      text = text.replace(hrActiveText, "").trim();
    }
    text = text.replace(/\s*(在线|刚刚活跃|今日活跃|昨日活跃|3日内活跃|本周活跃|本月活跃)\s*$/g, "").trim();
    return text;
  }

  /**
   * 从详情面板或工商链接区域提取公司工商全称（供后续企查查/爱企查精准核验）
   */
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

  /**
   * 读取当前右侧职位详情面板的 JD 正文、HR 活跃度、HR 姓名、公司全称与薪资范围
   */
  function readJdAndMeta() {
    const detailBox = queryFirst(document, BOSS_SELECTORS.detailContainer) || document;
    const jdEl =
      queryFirst(detailBox, BOSS_SELECTORS.detailJdText) ||
      queryFirst(document, BOSS_SELECTORS.detailJdText);
    let jdText = (jdEl?.textContent || "").trim();

    // 兜底方案：若标准 JD 选择器未命中，按「职位描述」标题节点向相邻/父节点提取正文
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
        // 克隆节点后移除内部的在线徽章子元素，避免污染 HR 姓名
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

  /**
   * 点击指定索引的职位卡片并等待右侧详情刷新完成（最长等待 1.6s），返回完整 JD 与元信息
   */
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

    // 轮询等待详情区切换：通过对比前后 JD/标题变化判断新职位详情已渲染完毕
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

  /**
   * 将 Base64 PNG 长图解码为 File 对象并通过 DataTransfer 注入图片上传 input 触发自动发送
   */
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

  /**
   * 兼容旧版单步队列的整合打招呼流程：点击沟通 -> 填充招呼语并发送 -> 可选附发长图（支持 Dry-Run 拦截）
   */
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

  /**
   * 向下滚动职位列表容器与窗口，触发 Boss 无限加载更多卡片
   */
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

  /**
   * 在指定根节点下按文本内容匹配可见按钮或链接（用于选择器失效时的语义兜底）
   */
  function findVisibleButtonByText(root, texts) {
    if (!root || typeof root.querySelectorAll !== "function") return null;
    return Array.from(root.querySelectorAll("a, button")).find((el) => {
      const txt = (el.textContent || "").replace(/\s+/g, " ").trim();
      return texts.some((target) => txt === target || txt.includes(target)) && isElementVisible(el);
    }) || null;
  }

  /**
   * 查找当前可见的聊天输入框（依次尝试选择器降级链及常见 contenteditable/textarea 兜底）
   */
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

  /**
   * 查找当前可见且处于可点击状态的「发送」按钮
   */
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

  /**
   * 向聊天框填充招呼语文本，兼容原生受控表单控件（React/Vue setter）及 contenteditable 富文本编辑区
   */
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

    // 选中 contenteditable 全文以便 execCommand 完整替换现有内容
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
        // 受限上下文中忽略选区异常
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

    // 补发输入法、Input 与键盘事件，确保前端框架监听到内容变化并激活发送按钮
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

  /**
   * 检查消息片段是否已出现在聊天历史区，用于二次确认发送是否真正落盘
   */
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

  /**
   * 在独立职位详情页点击「立即沟通」：处理停招跳过、已沟通跳过、弹窗确认、默认招呼语及跳转/内联聊天框就绪判定
   */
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

  /**
   * 在聊天窗口内等待输入框出现，写入并发送定制招呼语（最多重试 2 轮，含 Enter 键兜底与历史记录校验），随后按需附发简历长图
   */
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

      // 最多尝试两轮发送，确认输入框已清空或消息片段已进入聊天记录区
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

  // 注册与 Side Panel 之间的消息监听器：同步操作直接返回，异步操作返回 true 保持消息通道打开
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
