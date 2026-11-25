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
  extension_connected: false,
  extension_last_seen_at: null,
  extension_version: "",
  extension_active_url: "",
  daily_sent_count: 3,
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

describe("BossDeliveryPage", () => {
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
});
