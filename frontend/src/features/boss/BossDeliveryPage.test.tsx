/**
 * Boss 自动投递控制台前端测试：覆盖策略配置加载保存、黑名单与不活跃 HR 标签管理、Dry-Run 演练、候选池挑岗批量投递、嵌入式扫码/风控交互窗及手动 Cookie 导入。
 *
 * Mock/Fixture 策略：
 * - 通过 vi.stubGlobal("fetch", ...) 拦截所有后端 Boss/简历/JD 接口，使用 MemoryRouter 包裹页面组件。
 */
import { render, screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { MemoryRouter } from "react-router-dom";
import { describe, expect, it, vi } from "vitest";
import { BossDeliveryPage } from "./BossDeliveryPage";

const INITIAL_CONFIG = {
  default_resume_version_id: 5,
  mode: "confirm",
  dry_run: true,
  score_threshold: 75,
  delay_min_sec: 18,
  delay_max_sec: 42,
  daily_limit: 60,
  blacklist_keywords: ["外包", "驻场"],
  inactive_hr_patterns: ["半年前活跃"],
  greeting_template: "您好，我有高并发 Java 与 AI 工程经验。",
  ai_match_enabled: true,
  include_keywords: [],
  include_match_mode: "any",
  target_cities: [],
  batch_size: 10,
  company_lookup_enabled: true,
  company_lookup_provider: "qichacha",
  send_resume_image: true,
  headless_worker: true,
  extension_connected: false,
  extension_last_seen_at: null,
  extension_version: "",
  extension_active_url: "",
  daily_sent_count: 3,
};

const IDLE_WORKER_STATUS = {
  state: "idle",
  phase_message: "后台助手待命",
  current: 0,
  total: 0,
  active_batch_id: "",
  needs_login_target: "",
  company_lookup_warning: "",
  error_detail: "",
  login_window_open: false,
  boss_profile_ready: true,
  company_profile_ready: false,
  events: [],
};

const VERSIONS = [
  {
    id: 5,
    resume_id: 1,
    title: "林宇简历",
    track: "java_backend",
    source_file_type: "pdf",
    version_name: "Java 高并发版",
    render_mode: "original_style",
    template_id: "minimal_dev",
    bound_job_id: null,
    structured_data: { profile: {}, education: [], skills: [], experiences: [], projects: [], awards: [] },
    original_layout: null,
    missing_keywords: [],
    exported_pdf_url: null,
    exported_image_url: "/api/resume/versions/5/download/png",
    updated_at: "2026-11-24T10:00:00Z",
  },
];

// Boss 自动投递页面交互测试集
describe("BossDeliveryPage", () => {
  // 验证加载投递策略与插件状态、增删黑名单与不活跃过滤词、保存配置，以及运行 Dry-Run JD 演练评估展示打分与缺失词
  it("loads strategy config, updates blacklist/inactive filters, saves, and runs Dry-Run JD evaluation", async () => {
    const putBodies: Array<Record<string, unknown>> = [];
    const evalBodies: Array<Record<string, unknown>> = [];

    const fetchMock = vi.fn(async (input: RequestInfo | URL, init?: RequestInit) => {
      const url = String(input);
      const method = (init?.method ?? "GET").toUpperCase();
      if (url.endsWith("/api/boss/config") && method === "GET") {
        return new Response(JSON.stringify(INITIAL_CONFIG), { status: 200 });
      }
      if (url.endsWith("/api/boss/config") && method === "PUT") {
        const parsed = JSON.parse(init?.body as string) as Record<string, unknown>;
        putBodies.push(parsed);
        return new Response(JSON.stringify({ ...INITIAL_CONFIG, ...parsed }), { status: 200 });
      }
      if (url.startsWith("/api/boss/logs")) {
        return new Response(
          JSON.stringify([
            {
              id: 1,
              job_posting_id: 10,
              application_id: 20,
              external_job_id: "boss-1",
              company: "字节跳动",
              title: "Java 后端",
              action: "dry_run",
              score: 86,
              reason: "Dry-Run 演练",
              greeting_text: "您好！",
              created_at: "2026-11-24T12:00:00Z",
            },
          ]),
          { status: 200 }
        );
      }
      if (url.endsWith("/api/resume/versions")) {
        return new Response(JSON.stringify(VERSIONS), { status: 200 });
      }
      if (url.endsWith("/api/core/jobs")) {
        return new Response(JSON.stringify([]), { status: 200 });
      }
      if (url.includes("/api/boss/candidates")) {
        return new Response(JSON.stringify([]), { status: 200 });
      }
      if (url.endsWith("/api/boss/worker/status")) {
        return new Response(JSON.stringify(IDLE_WORKER_STATUS), { status: 200 });
      }
      if (url.endsWith("/api/boss/cities")) {
        return new Response(JSON.stringify([{ name: "全国", code: "100010000" }, { name: "福州", code: "101230100" }]), { status: 200 });
      }
      if (url.endsWith("/api/boss/evaluate") && method === "POST") {
        const parsed = JSON.parse(init?.body as string) as Record<string, unknown>;
        evalBodies.push(parsed);
        return new Response(
          JSON.stringify({
            passed: true,
            blocked_reason: "",
            duplicate: false,
            quota_exceeded: false,
            match_score: 91,
            missing_keywords: ["Kafka"],
            greeting: "您好，我有高并发秒杀与 RAG 项目经历，欢迎约聊！",
            reason: "核心后端技术栈高度契合",
            job_posting_id: null,
            application_id: null,
            resume_version_id: 5,
            resume_version_name: "Java 高并发版",
            resume_image_ready: true,
            daily_sent_count: 3,
            daily_limit: 60,
            used_fallback: false,
          }),
          { status: 200 }
        );
      }
      return new Response("{}", { status: 200 });
    });
    vi.stubGlobal("fetch", fetchMock);

    render(
      <MemoryRouter>
        <BossDeliveryPage />
      </MemoryRouter>
    );

    await waitFor(() =>
      expect(screen.getByText(/Chrome 侧边栏未连接/)).toBeInTheDocument()
    );
    expect(screen.getByText(/今日已真实投递：3 \/ 60/)).toBeInTheDocument();

    // Add and remove blacklist keywords, plus add and remove inactive HR patterns
    await userEvent.type(screen.getByPlaceholderText(/新增黑名单词/), "培训机构");
    await userEvent.click(screen.getByRole("button", { name: "添加" }));
    expect(screen.getByText("培训机构")).toBeInTheDocument();

    await userEvent.click(screen.getByRole("button", { name: "移除 驻场" }));
    expect(screen.queryByRole("button", { name: "移除 驻场" })).not.toBeInTheDocument();

    await userEvent.type(screen.getByPlaceholderText(/新增不活跃过滤词/), "3月前活跃");
    await userEvent.click(screen.getByRole("button", { name: "添加过滤" }));
    expect(screen.getByText("3月前活跃")).toBeInTheDocument();

    await userEvent.click(screen.getByRole("button", { name: "移除不活跃过滤 半年前活跃" }));
    expect(screen.queryByRole("button", { name: "移除不活跃过滤 半年前活跃" })).not.toBeInTheDocument();

    await userEvent.click(screen.getByRole("button", { name: "保存投递策略" }));
    await waitFor(() => expect(screen.getByText(/策略已保存/)).toBeInTheDocument());
    expect(putBodies[0].blacklist_keywords).toEqual(["外包", "培训机构"]);
    expect(putBodies[0].inactive_hr_patterns).toEqual(["3月前活跃"]);

    // Run Dry-Run JD Simulator
    await userEvent.type(screen.getByPlaceholderText(/模拟公司名称/), "美团");
    await userEvent.type(screen.getByPlaceholderText(/模拟岗位名称/), "Java 高并发工程师");
    await userEvent.type(screen.getByPlaceholderText(/粘贴或输入测试 JD/), "熟悉 Spring Boot、Redis、Kafka");
    await userEvent.click(screen.getByRole("button", { name: "运行 Dry-Run 演练评估" }));

    await waitFor(() => expect(screen.getByText("91 分")).toBeInTheDocument());
    expect(screen.getByText(/欢迎约聊/)).toBeInTheDocument();
    expect(screen.getByText(/缺失关键词：Kafka/)).toBeInTheDocument();
    expect(evalBodies[0]).toMatchObject({
      company: "美团",
      title: "Java 高并发工程师",
      persist: false,
    });
  });

  // 验证加载失败支持重试恢复、参数校验失败（422）与演练未配置模型（400）均展示清晰中文报错
  it("displays clear Chinese error messages on load, save, and Dry-Run evaluation failures", async () => {
    let configCalls = 0;
    const fetchMock = vi.fn(async (input: RequestInfo | URL, init?: RequestInit) => {
      const url = String(input);
      const method = (init?.method ?? "GET").toUpperCase();
      if (url.endsWith("/api/boss/config") && method === "GET") {
        configCalls += 1;
        if (configCalls === 1) {
          return new Response(JSON.stringify({ detail: "Boss 配置服务不可用" }), { status: 500 });
        }
        return new Response(JSON.stringify(INITIAL_CONFIG), { status: 200 });
      }
      if (url.endsWith("/api/boss/config") && method === "PUT") {
        return new Response(JSON.stringify({ detail: "delay_min_sec 不能大于 delay_max_sec" }), {
          status: 422,
        });
      }
      if (url.startsWith("/api/boss/logs")) {
        return new Response(JSON.stringify([]), { status: 200 });
      }
      if (url.endsWith("/api/resume/versions")) {
        return new Response(JSON.stringify(VERSIONS), { status: 200 });
      }
      if (url.endsWith("/api/core/jobs")) {
        return new Response(JSON.stringify([]), { status: 200 });
      }
      if (url.includes("/api/boss/candidates")) {
        return new Response(JSON.stringify([]), { status: 200 });
      }
      if (url.endsWith("/api/boss/worker/status")) {
        return new Response(JSON.stringify(IDLE_WORKER_STATUS), { status: 200 });
      }
      if (url.endsWith("/api/boss/cities")) {
        return new Response(JSON.stringify([{ name: "全国", code: "100010000" }, { name: "福州", code: "101230100" }]), { status: 200 });
      }
      if (url.endsWith("/api/boss/evaluate") && method === "POST") {
        return new Response(JSON.stringify({ detail: "未配置可用的 AI 模型" }), { status: 400 });
      }
      return new Response("{}", { status: 200 });
    });
    vi.stubGlobal("fetch", fetchMock);

    render(
      <MemoryRouter>
        <BossDeliveryPage />
      </MemoryRouter>
    );

    await waitFor(() =>
      expect(screen.getByText(/加载 Boss 投递控制台失败：Boss 配置服务不可用/)).toBeInTheDocument()
    );

    await userEvent.click(screen.getByRole("button", { name: "重试加载" }));
    await waitFor(() =>
      expect(screen.getByText(/Chrome 侧边栏未连接/)).toBeInTheDocument()
    );

    await userEvent.click(screen.getByRole("button", { name: "保存投递策略" }));
    await waitFor(() =>
      expect(screen.getByText(/保存策略失败：delay_min_sec 不能大于 delay_max_sec/)).toBeInTheDocument()
    );

    await userEvent.type(screen.getByPlaceholderText(/模拟公司名称/), "阿里");
    await userEvent.type(screen.getByPlaceholderText(/模拟岗位名称/), "架构师");
    await userEvent.type(screen.getByPlaceholderText(/粘贴或输入测试 JD/), "高并发架构");
    await userEvent.click(screen.getByRole("button", { name: "运行 Dry-Run 演练评估" }));

    await waitFor(() =>
      expect(screen.getByText(/演练评估失败：未配置可用的 AI 模型/)).toBeInTheDocument()
    );
  });

  // 验证切换未保存的简历版本导出高清 PNG 后保持选中态不丢失，且演练报错时会自动清除旧的成功提示条
  it("preserves unsaved version selection on PNG export and clears stale notice on simulator failure", async () => {
    let exported = false;
    const versionsBefore = [
      ...VERSIONS,
      {
        ...VERSIONS[0],
        id: 8,
        version_name: "AI 应用工程师版",
        exported_image_url: null,
      },
    ];
    const versionsAfter = [
      ...VERSIONS,
      {
        ...VERSIONS[0],
        id: 8,
        version_name: "AI 应用工程师版",
        exported_image_url: "/api/resume/versions/8/download/png",
      },
    ];

    const fetchMock = vi.fn(async (input: RequestInfo | URL, init?: RequestInit) => {
      const url = String(input);
      const method = (init?.method ?? "GET").toUpperCase();
      if (url.endsWith("/api/boss/config") && method === "GET") {
        return new Response(JSON.stringify(INITIAL_CONFIG), { status: 200 });
      }
      if (url.startsWith("/api/boss/logs")) {
        return new Response(JSON.stringify([]), { status: 200 });
      }
      if (url.endsWith("/api/resume/versions") && method === "GET") {
        return new Response(JSON.stringify(exported ? versionsAfter : versionsBefore), { status: 200 });
      }
      if (url.endsWith("/api/resume/versions/8/export") && method === "POST") {
        exported = true;
        return new Response(
          JSON.stringify({
            format: "png",
            download_url: "/api/resume/versions/8/download/png",
            file_path: "data/exports/8.png",
            engine_used: "playwright",
            fallback_used: false,
            notice: "",
          }),
          { status: 200 }
        );
      }
      if (url.endsWith("/api/core/jobs")) {
        return new Response(
          JSON.stringify([
            {
              id: 30,
              source: "manual",
              external_job_id: null,
              company: "腾讯",
              title: "AI Agent 工程师",
              salary_range: "40-60K",
              city: "深圳",
              hr_name: "张女士",
              hr_active_text: "今日活跃",
              jd_text: "负责 LLM Agent 编排系统",
              track: "ai_app",
              match_score: null,
              missing_keywords: [],
              url: "",
              created_at: "2026-11-24T10:00:00Z",
            },
          ]),
          { status: 200 }
        );
      }
      if (url.endsWith("/api/boss/evaluate") && method === "POST") {
        return new Response(JSON.stringify({ detail: "演练服务暂时不可用" }), { status: 503 });
      }
      if (url.includes("/api/boss/candidates")) {
        return new Response(JSON.stringify([]), { status: 200 });
      }
      if (url.endsWith("/api/boss/worker/status")) {
        return new Response(JSON.stringify(IDLE_WORKER_STATUS), { status: 200 });
      }
      if (url.endsWith("/api/boss/cities")) {
        return new Response(JSON.stringify([]), { status: 200 });
      }
      return new Response("{}", { status: 200 });
    });
    vi.stubGlobal("fetch", fetchMock);

    render(
      <MemoryRouter>
        <BossDeliveryPage />
      </MemoryRouter>
    );

    await waitFor(() =>
      expect(screen.getByText(/AI 应用工程师版 \(未导出PNG\)/)).toBeInTheDocument()
    );

    const versionSelect = screen.getByDisplayValue(/Java 高并发版/) as HTMLSelectElement;
    await userEvent.selectOptions(versionSelect, "8");
    expect(versionSelect.value).toBe("8");

    await userEvent.click(screen.getByRole("button", { name: "生成PNG" }));
    await waitFor(() =>
      expect(screen.getByText(/已为当前默认简历生成高清 PNG 长图/)).toBeInTheDocument()
    );
    expect(versionSelect.value).toBe("8");
    expect(screen.getByText(/AI 应用工程师版 \(长图就绪\)/)).toBeInTheDocument();

    // Load job from JD pool (syncs hr_active_text) and trigger simulator error while notice is visible
    const jdPoolSelect = screen.getByDisplayValue("从 JD 池载入...") as HTMLSelectElement;
    await userEvent.selectOptions(jdPoolSelect, "30");
    expect(screen.getByPlaceholderText(/HR 活跃状态/)).toHaveValue("今日活跃");

    await userEvent.click(screen.getByRole("button", { name: "运行 Dry-Run 演练评估" }));
    await waitFor(() =>
      expect(screen.getByText(/演练评估失败：演练服务暂时不可用/)).toBeInTheDocument()
    );
    expect(screen.queryByText(/已为当前默认简历生成高清 PNG 长图/)).not.toBeInTheDocument();
  });

  // 验证输入框按回车仅添加过滤标签而不误触提交表单，且纯空白演练表单输入会被前端拦截提示
  it("adds tags on Enter without submitting strategy form and rejects whitespace-only simulator fields", async () => {
    let putCalls = 0;
    let evalCalls = 0;
    const fetchMock = vi.fn(async (input: RequestInfo | URL, init?: RequestInit) => {
      const url = String(input);
      const method = (init?.method ?? "GET").toUpperCase();
      if (url.endsWith("/api/boss/config") && method === "GET") {
        return new Response(JSON.stringify(INITIAL_CONFIG), { status: 200 });
      }
      if (url.endsWith("/api/boss/config") && method === "PUT") {
        putCalls += 1;
        return new Response(JSON.stringify(INITIAL_CONFIG), { status: 200 });
      }
      if (url.startsWith("/api/boss/logs")) {
        return new Response(JSON.stringify([]), { status: 200 });
      }
      if (url.endsWith("/api/resume/versions")) {
        return new Response(JSON.stringify(VERSIONS), { status: 200 });
      }
      if (url.endsWith("/api/core/jobs")) {
        return new Response(JSON.stringify([]), { status: 200 });
      }
      if (url.includes("/api/boss/candidates")) {
        return new Response(JSON.stringify([]), { status: 200 });
      }
      if (url.endsWith("/api/boss/worker/status")) {
        return new Response(JSON.stringify(IDLE_WORKER_STATUS), { status: 200 });
      }
      if (url.endsWith("/api/boss/cities")) {
        return new Response(JSON.stringify([{ name: "全国", code: "100010000" }, { name: "福州", code: "101230100" }]), { status: 200 });
      }
      if (url.endsWith("/api/boss/evaluate") && method === "POST") {
        evalCalls += 1;
        return new Response(JSON.stringify({}), { status: 200 });
      }
      return new Response("{}", { status: 200 });
    });
    vi.stubGlobal("fetch", fetchMock);

    render(
      <MemoryRouter>
        <BossDeliveryPage />
      </MemoryRouter>
    );

    await waitFor(() =>
      expect(screen.getByText(/Chrome 侧边栏未连接/)).toBeInTheDocument()
    );

    await userEvent.type(screen.getByPlaceholderText(/新增黑名单词/), "劳务派遣{enter}");
    expect(screen.getByText("劳务派遣")).toBeInTheDocument();

    await userEvent.type(screen.getByPlaceholderText(/新增不活跃过滤词/), "1月前活跃{enter}");
    expect(screen.getByText("1月前活跃")).toBeInTheDocument();
    expect(putCalls).toBe(0);

    await userEvent.type(screen.getByPlaceholderText(/模拟公司名称/), "   ");
    await userEvent.type(screen.getByPlaceholderText(/模拟岗位名称/), "   ");
    await userEvent.type(screen.getByPlaceholderText(/粘贴或输入测试 JD/), "   ");
    await userEvent.click(screen.getByRole("button", { name: "运行 Dry-Run 演练评估" }));

    expect(screen.getByText(/请填写有效的模拟公司名称、岗位名称和 JD 正文/)).toBeInTheDocument();
    expect(evalCalls).toBe(0);
  });

  // 验证候选池按参保人数一键筛选、拉黑空壳公司、批量真实投递选中岗位，以及保存免 AI、城市、关键词与工商数据源设置
  it("saves AI match toggle, target cities, include keywords, and executes selective batch delivery with company lookup panel", async () => {
    const putBodies: Array<Record<string, unknown>> = [];
    const deliverBodies: Array<Record<string, unknown>> = [];
    const patchBodies: Array<Record<string, unknown>> = [];

    let currentCandidates = [
      {
        id: 101,
        batch_id: "batch-1",
        job_posting_id: 1,
        application_id: 1,
        company_profile_id: 1,
        external_job_id: "job-101",
        company: "星耀数科",
        company_full_name: "福州星耀数科有限公司",
        title: "Java + AI 研发工程师",
        salary_range: "12-20K",
        city: "福州·鼓楼区",
        hr_name: "林女士",
        hr_active_text: "刚刚活跃",
        jd_text: "Java Spring Boot + RAG",
        url: "https://www.zhipin.com/job_detail/job-101.html",
        match_score: null,
        missing_keywords: [],
        greeting_text: "您好，我对星耀数科很感兴趣！",
        evaluation_reason: "免AI直投",
        status: "pending",
        error_message: "",
        created_at: "2026-11-25T10:00:00Z",
        company_profile: {
          id: 1,
          query_name: "福州星耀数科有限公司",
          legal_name: "福州星耀数科有限公司",
          source: "qichacha",
          status: "ok",
          insured_count: "48人",
          insured_count_num: 48,
          registered_capital: "1000万元",
          paid_in_capital: "500万元",
          established_date: "2018-06-01",
          operating_years: 8.5,
          operating_status: "存续",
          company_url: "https://www.qcc.com/firm/star.html",
          raw_note: "",
          fetched_at: "2026-11-25T10:00:00Z",
        },
      },
      {
        id: 102,
        batch_id: "batch-1",
        job_posting_id: 2,
        application_id: 2,
        company_profile_id: 2,
        external_job_id: "job-102",
        company: "空壳咨询",
        company_full_name: "某空壳咨询有限公司",
        title: "Java 外包顾问",
        salary_range: "8-12K",
        city: "福州",
        hr_name: "张先生",
        hr_active_text: "今日活跃",
        jd_text: "Java",
        url: "https://www.zhipin.com/job_detail/job-102.html",
        match_score: null,
        missing_keywords: [],
        greeting_text: "您好",
        evaluation_reason: "免AI直投",
        status: "pending",
        error_message: "",
        created_at: "2026-11-25T10:00:00Z",
        company_profile: {
          id: 2,
          query_name: "某空壳咨询有限公司",
          legal_name: "某空壳咨询有限公司",
          source: "qichacha",
          status: "ok",
          insured_count: "0人",
          insured_count_num: 0,
          registered_capital: "100万元",
          paid_in_capital: "0万元",
          established_date: "2025-01-01",
          operating_years: 1.9,
          operating_status: "存续",
          company_url: "https://www.qcc.com/firm/shell.html",
          raw_note: "",
          fetched_at: "2026-11-25T10:00:00Z",
        },
      },
    ];

    const liveConfig = { ...INITIAL_CONFIG, dry_run: false };

    const fetchMock = vi.fn(async (input: RequestInfo | URL, init?: RequestInit) => {
      const url = String(input);
      const method = (init?.method ?? "GET").toUpperCase();
      if (url.endsWith("/api/boss/config") && method === "GET") {
        return new Response(JSON.stringify(liveConfig), { status: 200 });
      }
      if (url.endsWith("/api/boss/config") && method === "PUT") {
        const parsed = JSON.parse(init?.body as string) as Record<string, unknown>;
        putBodies.push(parsed);
        Object.assign(liveConfig, parsed);
        return new Response(JSON.stringify(liveConfig), { status: 200 });
      }
      if (url.startsWith("/api/boss/logs")) {
        return new Response(JSON.stringify([]), { status: 200 });
      }
      if (url.endsWith("/api/resume/versions")) {
        return new Response(JSON.stringify(VERSIONS), { status: 200 });
      }
      if (url.endsWith("/api/core/jobs")) {
        return new Response(JSON.stringify([]), { status: 200 });
      }
      if (url.endsWith("/api/boss/cities")) {
        return new Response(
          JSON.stringify([
            { name: "全国", code: "100010000" },
            { name: "福州", code: "101230100" },
            { name: "杭州", code: "101210100" },
          ]),
          { status: 200 }
        );
      }
      if (url.endsWith("/api/boss/worker/status")) {
        return new Response(JSON.stringify(IDLE_WORKER_STATUS), { status: 200 });
      }
      if (url.includes("/api/boss/candidates") && method === "GET") {
        return new Response(JSON.stringify(currentCandidates), { status: 200 });
      }
      if (url.endsWith("/api/boss/candidates/102") && method === "PATCH") {
        const parsed = JSON.parse(init?.body as string) as Record<string, unknown>;
        patchBodies.push(parsed);
        currentCandidates = currentCandidates.map((c) =>
          c.id === 102 ? { ...c, status: "blacklisted" } : c
        );
        return new Response(JSON.stringify(currentCandidates[1]), { status: 200 });
      }
      if (url.endsWith("/api/boss/candidates/batch-deliver") && method === "POST") {
        const parsed = JSON.parse(init?.body as string) as Record<string, unknown>;
        deliverBodies.push(parsed);
        return new Response(
          JSON.stringify({
            ...IDLE_WORKER_STATUS,
            state: "delivering",
            phase_message: "正在执行真实批量打招呼",
            current: 0,
            total: 1,
          }),
          { status: 200 }
        );
      }
      return new Response("{}", { status: 200 });
    });
    vi.stubGlobal("fetch", fetchMock);

    render(
      <MemoryRouter>
        <BossDeliveryPage />
      </MemoryRouter>
    );

    await waitFor(() =>
      expect(screen.getByText("福州星耀数科有限公司")).toBeInTheDocument()
    );
    expect(screen.getByText(/参保：48人/)).toBeInTheDocument();
    expect(screen.getByText(/认缴：1000万元 · 实缴：500万元/)).toBeInTheDocument();
    expect(screen.getByText(/参保：0人/)).toBeInTheDocument();

    // Filter to >0 insured only -> selects only id 101
    await userEvent.click(screen.getByRole("button", { name: /仅选有参保/ }));
    expect(screen.getByRole("button", { name: "批量投递选中岗位 (1)" })).toBeInTheDocument();

    // Blacklist shell company 102
    const blButtons = screen.getAllByRole("button", { name: "拉黑公司" });
    await userEvent.click(blButtons[1]);
    await waitFor(() => expect(patchBodies.length).toBe(1));
    expect(patchBodies[0]).toMatchObject({ add_company_to_blacklist: true, status: "blacklisted" });

    // Deliver selected candidate 101
    await userEvent.click(screen.getByRole("button", { name: "批量投递选中岗位 (1)" }));
    await waitFor(() => expect(deliverBodies.length).toBe(1));
    expect(deliverBodies[0]).toMatchObject({ candidate_ids: [101], dry_run: false });

    // Turn off AI match, select city 福州, add include keyword Java, switch lookup to aiqicha, save
    await userEvent.click(screen.getByLabelText(/开启 AI 匹配评估/));
    await userEvent.click(screen.getByRole("button", { name: "福州" }));
    await userEvent.type(screen.getByPlaceholderText(/新增白名单关键词/), "Java");
    await userEvent.click(screen.getByRole("button", { name: "添加关键词" }));
    await userEvent.selectOptions(screen.getByLabelText("工商数据源"), "aiqicha");
    await userEvent.click(screen.getByRole("button", { name: "保存投递策略" }));

    await waitFor(() => expect(putBodies.length).toBe(1));
    expect(putBodies[0]).toMatchObject({
      ai_match_enabled: false,
      target_cities: ["福州"],
      include_keywords: ["Java"],
      company_lookup_provider: "aiqicha",
    });
  });

  // 验证登录/风控窗开启时渲染嵌入式实时画面并下发刷新与输入交互指令
  it("renders embedded live login/verification viewer when login_window_open is true and dispatches keyboard/navigation actions", async () => {
    const actionBodies: Array<Record<string, unknown>> = [];
    const liveViewerStatus = {
      ...IDLE_WORKER_STATUS,
      state: "risk_paused",
      phase_message: "检测到 Boss 直聘安全校验或滑块弹窗",
      needs_login_target: "boss",
      login_window_open: true,
      login_target: "boss",
      login_current_url: "https://www.zhipin.com/web/user/?ka=header-login",
      login_has_screenshot: true,
      login_viewport_width: 1280,
      login_viewport_height: 760,
      login_detected_authenticated: false,
    };

    const fetchMock = vi.fn(async (input: RequestInfo | URL, init?: RequestInit) => {
      const url = String(input);
      const method = (init?.method ?? "GET").toUpperCase();
      if (url.endsWith("/api/boss/config")) {
        return new Response(JSON.stringify(INITIAL_CONFIG), { status: 200 });
      }
      if (url.startsWith("/api/boss/logs")) {
        return new Response(JSON.stringify([]), { status: 200 });
      }
      if (url.endsWith("/api/resume/versions")) {
        return new Response(JSON.stringify(VERSIONS), { status: 200 });
      }
      if (url.endsWith("/api/core/jobs")) {
        return new Response(JSON.stringify([]), { status: 200 });
      }
      if (url.endsWith("/api/boss/cities")) {
        return new Response(JSON.stringify([{ name: "全国", code: "100010000" }]), { status: 200 });
      }
      if (url.endsWith("/api/boss/worker/status")) {
        return new Response(JSON.stringify(liveViewerStatus), { status: 200 });
      }
      if (url.includes("/api/boss/candidates")) {
        return new Response(JSON.stringify([]), { status: 200 });
      }
      if (url.endsWith("/api/boss/worker/login-action") && method === "POST") {
        const parsed = JSON.parse(init?.body as string) as Record<string, unknown>;
        actionBodies.push(parsed);
        return new Response(JSON.stringify(liveViewerStatus), { status: 200 });
      }
      return new Response("{}", { status: 200 });
    });
    vi.stubGlobal("fetch", fetchMock);

    render(
      <MemoryRouter>
        <BossDeliveryPage />
      </MemoryRouter>
    );

    await waitFor(() =>
      expect(screen.getByText(/实时扫码与人工验证互动窗口/)).toBeInTheDocument()
    );
    const img = screen.getByAltText("后台浏览器实时画面") as HTMLImageElement;
    expect(img.getAttribute("src")).toContain("/api/boss/worker/login-screen");

    await userEvent.click(screen.getByRole("button", { name: "刷新画面" }));
    await waitFor(() => expect(actionBodies.length).toBe(1));
    expect(actionBodies[0]).toMatchObject({ action: "reload" });

    await userEvent.type(screen.getByPlaceholderText(/如需输入手机号/), "13800138000");
    await userEvent.click(screen.getByRole("button", { name: "发送文字" }));
    await waitFor(() => expect(actionBodies.length).toBe(2));
    expect(actionBodies[1]).toMatchObject({ action: "type", text: "13800138000" });
  });

  // 验证打开手动导入 Cookie 面板并提交 Cookie 请求头后，提示登录凭据就绪
  it("opens manual Cookie import panel and submits parsed cookie header", async () => {
    const importBodies: Array<Record<string, unknown>> = [];
    const fetchMock = vi.fn(async (input: RequestInfo | URL, init?: RequestInit) => {
      const url = String(input);
      const method = (init?.method ?? "GET").toUpperCase();
      if (url.endsWith("/api/boss/config")) {
        return new Response(JSON.stringify(INITIAL_CONFIG), { status: 200 });
      }
      if (url.startsWith("/api/boss/logs")) {
        return new Response(JSON.stringify([]), { status: 200 });
      }
      if (url.endsWith("/api/resume/versions")) {
        return new Response(JSON.stringify(VERSIONS), { status: 200 });
      }
      if (url.endsWith("/api/core/jobs")) {
        return new Response(JSON.stringify([]), { status: 200 });
      }
      if (url.endsWith("/api/boss/cities")) {
        return new Response(JSON.stringify([]), { status: 200 });
      }
      if (url.endsWith("/api/boss/worker/status")) {
        return new Response(JSON.stringify(IDLE_WORKER_STATUS), { status: 200 });
      }
      if (url.includes("/api/boss/candidates")) {
        return new Response(JSON.stringify([]), { status: 200 });
      }
      if (url.endsWith("/api/boss/worker/import-cookies") && method === "POST") {
        const parsed = JSON.parse(init?.body as string) as Record<string, unknown>;
        importBodies.push(parsed);
        return new Response(
          JSON.stringify({
            ok: true,
            target: parsed.target,
            imported_count: 2,
            has_auth_cookie: true,
            message: "已成功导入 2 条 Boss直聘 Cookie（含登录凭据），后台会话已就绪",
            worker_status: { ...IDLE_WORKER_STATUS, boss_profile_ready: true },
          }),
          { status: 200 }
        );
      }
      return new Response("{}", { status: 200 });
    });
    vi.stubGlobal("fetch", fetchMock);

    render(
      <MemoryRouter>
        <BossDeliveryPage />
      </MemoryRouter>
    );

    await waitFor(() =>
      expect(screen.getByRole("button", { name: "导入 Boss Cookie" })).toBeInTheDocument()
    );
    await userEvent.click(screen.getByRole("button", { name: "导入 Boss Cookie" }));
    await userEvent.type(
      screen.getByPlaceholderText(/在此粘贴整行 Cookie/),
      "Cookie: wt2=real-token; zp_at=123"
    );
    await userEvent.click(screen.getByRole("button", { name: "确认导入 Cookie" }));

    await waitFor(() => expect(importBodies.length).toBe(1));
    expect(importBodies[0]).toEqual({
      target: "boss",
      cookie_header: "Cookie: wt2=real-token; zp_at=123",
    });
    expect(screen.getByText(/含登录凭据/)).toBeInTheDocument();
  });
});
