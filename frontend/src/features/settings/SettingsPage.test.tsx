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

describe("SettingsPage", () => {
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
});
