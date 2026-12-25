/**
 * 系统与 AI 模型设置页（SettingsPage）前端测试：覆盖预设切换与配置保存、错误提示、失焦自动拉取可用模型列表、筛选与推荐选用、未保存测试连通性及手动刷新报错。
 *
 * Mock/Fixture 策略：
 * - 通过 vi.stubGlobal("fetch", ...) 拦截 /api/core/ai-config、/models、/test、/health 与 /backup 请求，验证表单状态与请求体。
 */
import { render, screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { MemoryRouter } from "react-router-dom";
import { describe, expect, it, vi } from "vitest";
import { SettingsPage } from "./SettingsPage";

const BASE_CONFIG = {
  preset_name: "deepseek",
  base_url: "https://api.deepseek.com/v1",
  has_api_key: true,
  api_key_masked: "sk-••••••••9988",
  primary_model: "deepseek-chat",
  fast_model: "deepseek-chat",
  embedding_mode: "local",
  embedding_model: "BAAI/bge-small-zh-v1.5",
  embedding_base_url: "",
  has_embedding_api_key: false,
  stt_provider: "web_speech",
  tts_provider: "edge_tts",
  tts_voice: "zh-CN-YunxiNeural",
};

// 系统与 AI 设置页面测试集
describe("SettingsPage", () => {
  // 验证加载配置与健康检查项、切换 Ollama 本地预设保存（含嵌入和语音配置）并测试连通性返回延迟
  it("loads AI config, switches preset to Ollama, displays embedding/voice config, saves and tests connectivity", async () => {
    const putBodies: Array<Record<string, unknown>> = [];
    const fetchMock = vi.fn(async (input: RequestInfo | URL, init?: RequestInit) => {
      const url = String(input);
      const method = (init?.method ?? "GET").toUpperCase();
      if (url.endsWith("/api/core/ai-config") && method === "GET") {
        return new Response(JSON.stringify(BASE_CONFIG), { status: 200 });
      }
      if (url.endsWith("/api/core/health")) {
        return new Response(
          JSON.stringify({
            overall: "ok",
            checks: [
              { name: "sqlite", label: "SQLite 结构化数据库", status: "ok", detail: "WAL 模式正常" },
            ],
          }),
          { status: 200 }
        );
      }
      if (url.endsWith("/api/core/ai-config") && init?.method === "PUT") {
        const parsed = JSON.parse(init.body as string) as Record<string, unknown>;
        putBodies.push(parsed);
        return new Response(
          JSON.stringify({
            ...BASE_CONFIG,
            ...parsed,
            has_api_key: true,
            api_key_masked: "sk-••••••••9988",
            has_embedding_api_key: Boolean(parsed.embedding_api_key) || BASE_CONFIG.has_embedding_api_key,
          }),
          { status: 200 }
        );
      }
      if (url.endsWith("/api/core/ai-config/test") && init?.method === "POST") {
        return new Response(
          JSON.stringify({ ok: true, latency_ms: 128, model: "qwen2.5:14b", message: "ok" }),
          { status: 200 }
        );
      }
      return new Response("{}", { status: 200 });
    });
    vi.stubGlobal("fetch", fetchMock);

    render(
      <MemoryRouter>
        <SettingsPage />
      </MemoryRouter>
    );

    await waitFor(() =>
      expect(screen.getByDisplayValue("https://api.deepseek.com/v1")).toBeInTheDocument()
    );
    expect(screen.getByText("SQLite 结构化数据库")).toBeInTheDocument();
    expect(screen.getByDisplayValue("BAAI/bge-small-zh-v1.5")).toBeInTheDocument();
    expect(screen.getByDisplayValue("zh-CN-YunxiNeural")).toBeInTheDocument();

    await userEvent.click(screen.getByRole("button", { name: /Ollama 本地离线/ }));
    expect(screen.getByDisplayValue("http://127.0.0.1:11434/v1")).toBeInTheDocument();

    await userEvent.click(screen.getByRole("button", { name: "保存配置" }));
    await waitFor(() =>
      expect(screen.getByText("配置已保存到本地加密库")).toBeInTheDocument()
    );
    expect(putBodies[0]).toMatchObject({
      preset_name: "ollama",
      base_url: "http://127.0.0.1:11434/v1",
      embedding_mode: "local",
      embedding_model: "BAAI/bge-small-zh-v1.5",
      stt_provider: "web_speech",
      tts_provider: "edge_tts",
      tts_voice: "zh-CN-YunxiNeural",
    });

    await userEvent.click(screen.getByRole("button", { name: "测试连通性" }));
    await waitFor(() =>
      expect(screen.getByText(/连接成功（延迟 128ms）/)).toBeInTheDocument()
    );
  });

  // 验证初始加载 AI 配置返回 500 时页面展示明确中文加载失败提示
  it("shows clear Chinese error messages when loading, saving, testing, or backup fails", async () => {
    const fetchMock = vi.fn(async (input: RequestInfo | URL, init?: RequestInit) => {
      const url = String(input);
      const method = (init?.method ?? "GET").toUpperCase();
      if (url.endsWith("/api/core/ai-config") && method === "GET") {
        return new Response(JSON.stringify({ detail: "后端配置读取失败" }), { status: 500 });
      }
      if (url.endsWith("/api/core/health")) {
        return new Response("health failed", { status: 500 });
      }
      return new Response("{}", { status: 500 });
    });
    vi.stubGlobal("fetch", fetchMock);

    render(
      <MemoryRouter>
        <SettingsPage />
      </MemoryRouter>
    );

    await waitFor(() =>
      expect(screen.getByText(/加载本地配置失败/)).toBeInTheDocument()
    );
  });

  // 验证保存配置、测试连通性与一键备份打包接口均失败时各自展示对应错误且不产生未捕获异常
  it("handles save, test, and backup errors gracefully without unhandled rejections", async () => {
    const fetchMock = vi.fn(async (input: RequestInfo | URL, init?: RequestInit) => {
      const url = String(input);
      const method = (init?.method ?? "GET").toUpperCase();
      if (url.endsWith("/api/core/ai-config") && method === "GET") {
        return new Response(JSON.stringify(BASE_CONFIG), { status: 200 });
      }
      if (url.endsWith("/api/core/health")) {
        return new Response(JSON.stringify({ overall: "ok", checks: [] }), { status: 200 });
      }
      if (url.endsWith("/api/core/ai-config") && init?.method === "PUT") {
        return new Response(JSON.stringify({ detail: "密钥写入异常" }), { status: 500 });
      }
      if (url.endsWith("/api/core/ai-config/test") && init?.method === "POST") {
        return new Response("服务不可用", { status: 502 });
      }
      if (url.endsWith("/api/core/backup") && init?.method === "POST") {
        return new Response("备份失败", { status: 500 });
      }
      return new Response("{}", { status: 200 });
    });
    vi.stubGlobal("fetch", fetchMock);

    render(
      <MemoryRouter>
        <SettingsPage />
      </MemoryRouter>
    );

    await waitFor(() =>
      expect(screen.getByDisplayValue("https://api.deepseek.com/v1")).toBeInTheDocument()
    );

    await userEvent.click(screen.getByRole("button", { name: "保存配置" }));
    await waitFor(() => expect(screen.getByText(/保存配置失败/)).toBeInTheDocument());

    await userEvent.click(screen.getByRole("button", { name: "测试连通性" }));
    await waitFor(() => expect(screen.getByText(/测试连通性失败/)).toBeInTheDocument());

    await userEvent.click(screen.getByRole("button", { name: /一键备份 data\// }));
    await waitFor(() => expect(screen.getByText(/备份下载失败/)).toBeInTheDocument());
  });

  // 验证填写 API Key 失焦后自动拉取可用模型、提示不在列表内的默认模型、关键字筛选与推荐选用，以及不保存直接用表单参数测连通性
  it("auto-fetches models on API key blur, allows selecting primary/fast models from dropdowns, and tests unsaved config", async () => {
    const modelsBodies: Array<Record<string, unknown>> = [];
    const testBodies: Array<Record<string, unknown>> = [];

    const fetchMock = vi.fn(async (input: RequestInfo | URL, init?: RequestInit) => {
      const url = String(input);
      const method = (init?.method ?? "GET").toUpperCase();
      if (url.endsWith("/api/core/ai-config") && method === "GET") {
        return new Response(
          JSON.stringify({
            ...BASE_CONFIG,
            has_api_key: false,
            api_key_masked: "",
          }),
          { status: 200 }
        );
      }
      if (url.endsWith("/api/core/health")) {
        return new Response(JSON.stringify({ overall: "ok", checks: [] }), { status: 200 });
      }
      if (url.endsWith("/api/core/ai-config/models") && method === "POST") {
        const parsed = JSON.parse(init?.body as string) as Record<string, unknown>;
        modelsBodies.push(parsed);
        return new Response(
          JSON.stringify({
            ok: true,
            models: ["claude-3-7-sonnet", "gpt-4o-mini", "qwen-max"],
            message: "成功获取 3 个可用模型",
          }),
          { status: 200 }
        );
      }
      if (url.endsWith("/api/core/ai-config/test") && method === "POST") {
        const parsed = JSON.parse(init?.body as string) as Record<string, unknown>;
        testBodies.push(parsed);
        return new Response(
          JSON.stringify({
            ok: true,
            latency_ms: 88,
            model: String(parsed.fast_model ?? ""),
            message: "连接成功",
          }),
          { status: 200 }
        );
      }
      return new Response("{}", { status: 200 });
    });
    vi.stubGlobal("fetch", fetchMock);

    render(
      <MemoryRouter>
        <SettingsPage />
      </MemoryRouter>
    );

    await waitFor(() =>
      expect(screen.getByDisplayValue("https://api.deepseek.com/v1")).toBeInTheDocument()
    );

    const baseUrlInput = screen.getByDisplayValue("https://api.deepseek.com/v1");
    await userEvent.clear(baseUrlInput);
    await userEvent.type(baseUrlInput, "http://127.0.0.1:3065/v1");

    const apiKeyInput = screen.getByPlaceholderText(/输入新的 API Key/);
    await userEvent.type(apiKeyInput, "sk-unsaved-relay-key");
    // Blur API key input to trigger automatic model list fetch
    await userEvent.tab();

    await waitFor(() =>
      expect(screen.getByText(/成功获取 3 个可用模型/)).toBeInTheDocument()
    );
    expect(modelsBodies[0]).toEqual({
      base_url: "http://127.0.0.1:3065/v1",
      api_key: "sk-unsaved-relay-key",
    });

    // Current default model "deepseek-chat" is not in the fetched relay list -> mismatch warning & recommendation shown
    expect(screen.getAllByText(/不在中转站列表内/).length).toBeGreaterThanOrEqual(2);

    // Keyword filter narrows available options
    const filterInput = screen.getByLabelText("筛选可用模型");
    await userEvent.type(filterInput, "gpt");
    expect(screen.getByText("1/3")).toBeInTheDocument();
    await userEvent.clear(filterInput);
    expect(screen.getByText("3/3")).toBeInTheDocument();

    // One-click recommended fast model works
    await userEvent.click(screen.getByRole("button", { name: /一键选用推荐：gpt-4o-mini/ }));
    expect(screen.getByLabelText(/^轻量快模型/)).toHaveValue("gpt-4o-mini");

    // Switch primary and fast models via dropdown selects
    const primarySelect = screen.getByLabelText("选择主力强模型");
    const fastSelect = screen.getByLabelText("选择轻量快模型");
    await userEvent.selectOptions(primarySelect, "claude-3-7-sonnet");
    await userEvent.selectOptions(fastSelect, "gpt-4o-mini");

    expect(primarySelect).toHaveValue("claude-3-7-sonnet");
    expect(fastSelect).toHaveValue("gpt-4o-mini");
    expect(screen.getByLabelText(/^主力强模型/)).toHaveValue("claude-3-7-sonnet");
    expect(screen.getByLabelText(/^轻量快模型/)).toHaveValue("gpt-4o-mini");
    expect(screen.queryByText(/不在中转站列表内/)).not.toBeInTheDocument();

    // Test connectivity WITHOUT saving first -> must pass current unsaved form fields
    await userEvent.click(screen.getByRole("button", { name: "测试连通性" }));

    await waitFor(() =>
      expect(screen.getByText(/连接成功（延迟 88ms）/)).toBeInTheDocument()
    );
    expect(testBodies[0]).toEqual({
      base_url: "http://127.0.0.1:3065/v1",
      api_key: "sk-unsaved-relay-key",
      primary_model: "claude-3-7-sonnet",
      fast_model: "gpt-4o-mini",
    });
    expect(screen.getByText(/请点击右上角「保存配置」/)).toBeInTheDocument();
  });

  // 验证手动点击“获取可用模型”先遇 401 报错提示、再次点击成功拉取并填充下拉选项
  it("supports manual fetch models button and surfaces relay model fetch errors", async () => {
    let callCount = 0;
    const fetchMock = vi.fn(async (input: RequestInfo | URL, init?: RequestInit) => {
      const url = String(input);
      const method = (init?.method ?? "GET").toUpperCase();
      if (url.endsWith("/api/core/ai-config") && method === "GET") {
        return new Response(JSON.stringify(BASE_CONFIG), { status: 200 });
      }
      if (url.endsWith("/api/core/health")) {
        return new Response(JSON.stringify({ overall: "ok", checks: [] }), { status: 200 });
      }
      if (url.endsWith("/api/core/ai-config/models") && method === "POST") {
        callCount += 1;
        if (callCount === 1) {
          return new Response(
            JSON.stringify({
              ok: false,
              models: [],
              message: "获取模型列表失败: HTTP 401 (Invalid API key)",
            }),
            { status: 200 }
          );
        }
        return new Response(
          JSON.stringify({
            ok: true,
            models: ["deepseek-chat", "deepseek-reasoner"],
            message: "成功获取 2 个可用模型",
          }),
          { status: 200 }
        );
      }
      return new Response("{}", { status: 200 });
    });
    vi.stubGlobal("fetch", fetchMock);

    render(
      <MemoryRouter>
        <SettingsPage />
      </MemoryRouter>
    );

    await waitFor(() =>
      expect(screen.getByDisplayValue("https://api.deepseek.com/v1")).toBeInTheDocument()
    );

    const fetchBtn = screen.getByRole("button", { name: "获取可用模型" });
    await userEvent.click(fetchBtn);
    await waitFor(() =>
      expect(screen.getByText(/HTTP 401 \(Invalid API key\)/)).toBeInTheDocument()
    );

    await userEvent.click(fetchBtn);
    await waitFor(() =>
      expect(screen.getByText(/成功获取 2 个可用模型/)).toBeInTheDocument()
    );
    expect(screen.getByLabelText("选择主力强模型")).toHaveValue("deepseek-chat");
  });
});
