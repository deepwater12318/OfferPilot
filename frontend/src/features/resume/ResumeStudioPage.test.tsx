import { afterEach, describe, expect, it, vi } from "vitest";
import { cleanup, fireEvent, render, screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { MemoryRouter } from "react-router-dom";
import { ResumeStudioPage } from "./ResumeStudioPage";
import type { ResumeVersion } from "./types";

const MOCK_VERSION: ResumeVersion = {
  id: 1,
  resume_id: 1,
  title: "林宇简历",
  track: "java_backend",
  source_file_type: "pdf",
  version_name: "Java后端开发_v1",
  render_mode: "template",
  template_id: "minimal_dev",
  bound_job_id: null,
  structured_data: {
    profile: {
      name: "林宇",
      title: "Java 后端工程师",
      phone: "",
      email: "",
      location: "",
      github: "",
      summary: "三年后端高并发系统研发经验",
    },
    education: [],
    skills: [{ block_id: "s1", text: "Java / Redis" }],
    experiences: [],
    projects: [
      {
        block_id: "p1",
        organization: "秒杀系统",
        role: "后端",
        period: "2024",
        tech_stack: "Redis",
        bullets: [{ block_id: "p1_b1", text: "负责秒杀后端开发，提升了性能。" }],
      },
    ],
    awards: [],
  },
  original_layout: null,
  missing_keywords: ["Kafka", "RAG"],
  exported_pdf_url: null,
  exported_image_url: null,
  updated_at: "2026-11-21T00:00:00Z",
};

afterEach(() => {
  cleanup();
  vi.unstubAllGlobals();
  vi.restoreAllMocks();
});

describe("ResumeStudioPage 3-pane workflow", () => {
  it("syncs manual edit live, streams STAR diff proposal, and accepts with create_snapshot=true", async () => {
    const encoder = new TextEncoder();
    const ssePayload = [
      `data: ${JSON.stringify({ type: "delta", content: "已按 STAR 法则补充量化指标。" })}\n\n`,
      `data: ${JSON.stringify({
        type: "diff_proposal",
        proposal: {
          block_id: "p1_b1",
          original_text: "负责秒杀后端开发，提升了性能（手动微调）。",
          proposed_text: "主导秒杀链路重构，基于 Redis Lua 峰值 QPS 提升至 8500。",
          reason: "量化并发指标",
        },
      })}\n\n`,
      `data: ${JSON.stringify({ type: "done", clean_reply: "已按 STAR 法则补充量化指标。" })}\n\n`,
    ].join("");

    let patchBody: Record<string, unknown> | null = null;
    let snapshotListCalls = 0;

    const fetchMock = vi.fn(async (input: RequestInfo | URL, init?: RequestInit) => {
      const url = String(input);
      if (url.endsWith("/api/resume/versions")) {
        return new Response(JSON.stringify([MOCK_VERSION]), { status: 200 });
      }
      if (url.endsWith("/api/core/jobs")) {
        return new Response(JSON.stringify([]), { status: 200 });
      }
      if (url.endsWith("/snapshots")) {
        snapshotListCalls += 1;
        const rows =
          snapshotListCalls > 1
            ? [
                {
                  id: 10,
                  version_id: 1,
                  change_summary: "采纳 Agent 建议：量化并发指标",
                  created_at: "2026-11-21T01:00:00Z",
                },
              ]
            : [];
        return new Response(JSON.stringify(rows), { status: 200 });
      }
      if (url.endsWith("/agent/chat")) {
        const stream = new ReadableStream({
          start(controller) {
            controller.enqueue(encoder.encode(ssePayload));
            controller.close();
          },
        });
        return new Response(stream, { status: 200, headers: { "Content-Type": "text/event-stream" } });
      }
      if (url.endsWith("/block") && init?.method === "PATCH") {
        patchBody = JSON.parse(String(init.body)) as Record<string, unknown>;
        const next = structuredClone(MOCK_VERSION);
        next.structured_data.projects[0].bullets[0].text = String(patchBody.new_text);
        return new Response(JSON.stringify(next), { status: 200 });
      }
      return new Response("{}", { status: 200 });
    });
    vi.stubGlobal("fetch", fetchMock);

    render(
      <MemoryRouter>
        <ResumeStudioPage />
      </MemoryRouter>
    );

    await waitFor(() =>
      expect(screen.getByText("负责秒杀后端开发，提升了性能。")).toBeInTheDocument()
    );

    // 1. Click bullet block in left canvas -> right top editor opens
    await userEvent.click(screen.getByText("负责秒杀后端开发，提升了性能。"));
    const editor = screen.getByLabelText("选中段落实时编辑框") as HTMLTextAreaElement;
    expect(editor.value).toBe("负责秒杀后端开发，提升了性能。");

    // 2. Manual edit updates left canvas in real time
    await userEvent.clear(editor);
    await userEvent.type(editor, "负责秒杀后端开发，提升了性能（手动微调）。");
    expect(
      screen.getByText("负责秒杀后端开发，提升了性能（手动微调）。", { selector: "li" })
    ).toBeInTheDocument();

    // 3. Click STAR quick action -> streams reply and shows red/green diff
    await userEvent.click(screen.getByRole("button", { name: "STAR法则量化" }));
    await waitFor(() =>
      expect(screen.getByText(/主导秒杀链路重构，基于 Redis Lua 峰值 QPS 提升至 8500/)).toBeInTheDocument()
    );
    expect(screen.getByText(/改写要点：量化并发指标/)).toBeInTheDocument();
    expect(screen.getByText(/^- 负责秒杀后端开发/)).toBeInTheDocument();
    expect(screen.getByText(/^\+ 主导秒杀链路重构/)).toBeInTheDocument();

    // 4. Click "一键采纳" -> PATCH /block with create_snapshot: true and refreshes canvas + snapshots
    await userEvent.click(screen.getByRole("button", { name: "一键采纳" }));
    await waitFor(() =>
      expect(screen.getAllByText(/8500/).length).toBeGreaterThan(0)
    );
    expect(patchBody).toMatchObject({
      block_id: "p1_b1",
      new_text: "主导秒杀链路重构，基于 Redis Lua 峰值 QPS 提升至 8500。",
      mode: "template",
      create_snapshot: true,
    });
    await waitFor(() =>
      expect(screen.getByRole("button", { name: "快照 (1)" })).toBeInTheDocument()
    );
  });

  it("supports profile.summary live edit, moving proposal to editor with live sync, and snapshot restore", async () => {
    const encoder = new TextEncoder();
    const restoredVersion = structuredClone(MOCK_VERSION);
    restoredVersion.structured_data.projects[0].bullets[0].text = "回滚后的秒杀旧文案";

    const fetchMock = vi.fn(async (input: RequestInfo | URL, init?: RequestInit) => {
      const url = String(input);
      if (url.endsWith("/api/resume/versions")) {
        return new Response(JSON.stringify([MOCK_VERSION]), { status: 200 });
      }
      if (url.endsWith("/api/core/jobs")) {
        return new Response(JSON.stringify([]), { status: 200 });
      }
      if (url.endsWith("/snapshots")) {
        return new Response(
          JSON.stringify([
            {
              id: 7,
              version_id: 1,
              change_summary: "手动精修保存",
              created_at: "2026-11-21T02:00:00Z",
            },
          ]),
          { status: 200 }
        );
      }
      if (url.endsWith("/agent/chat")) {
        const sse = [
          `data: ${JSON.stringify({ type: "delta", content: "建议如下" })}\n\n`,
          `data: ${JSON.stringify({
            type: "diff_proposal",
            proposal: {
              block_id: "profile.summary",
              original_text: "三年后端高并发系统研发经验（实时同步）",
              proposed_text: "四年 Java 高并发分布式架构与调优经验",
              reason: "突出核心年限与方向",
            },
          })}\n\n`,
          `data: ${JSON.stringify({ type: "done", clean_reply: "建议如下" })}\n\n`,
        ].join("");
        return new Response(
          new ReadableStream({
            start(c) {
              c.enqueue(encoder.encode(sse));
              c.close();
            },
          }),
          { status: 200 }
        );
      }
      if (url.endsWith("/snapshots/7/restore") && init?.method === "POST") {
        return new Response(JSON.stringify(restoredVersion), { status: 200 });
      }
      return new Response("{}", { status: 200 });
    });
    vi.stubGlobal("fetch", fetchMock);

    render(
      <MemoryRouter>
        <ResumeStudioPage />
      </MemoryRouter>
    );

    await waitFor(() =>
      expect(screen.getByText("三年后端高并发系统研发经验")).toBeInTheDocument()
    );

    // Edit profile.summary and verify live sync
    await userEvent.click(screen.getByText("三年后端高并发系统研发经验"));
    const editor = screen.getByLabelText("选中段落实时编辑框");
    await userEvent.clear(editor);
    await userEvent.type(editor, "三年后端高并发系统研发经验（实时同步）");
    expect(
      screen.getByText("三年后端高并发系统研发经验（实时同步）", { selector: "div" })
    ).toBeInTheDocument();

    // Generate proposal then move to editor -> left canvas should reflect proposed_text immediately
    await userEvent.click(screen.getByRole("button", { name: "STAR法则量化" }));
    await waitFor(() =>
      expect(screen.getByRole("button", { name: "带入编辑框微调" })).toBeInTheDocument()
    );
    await userEvent.click(screen.getByRole("button", { name: "带入编辑框微调" }));
    expect((screen.getByLabelText("选中段落实时编辑框") as HTMLTextAreaElement).value).toBe(
      "四年 Java 高并发分布式架构与调优经验"
    );
    expect(
      screen.getByText("四年 Java 高并发分布式架构与调优经验", { selector: "div" })
    ).toBeInTheDocument();

    // Open snapshot popover and restore
    await userEvent.click(screen.getByRole("button", { name: "快照 (1)" }));
    expect(screen.getByText("手动精修保存")).toBeInTheDocument();
    await userEvent.click(screen.getByRole("button", { name: "回滚" }));

    await waitFor(() =>
      expect(screen.getByText("回滚后的秒杀旧文案")).toBeInTheDocument()
    );
    expect(screen.getByText("已回滚到历史快照")).toBeInTheDocument();
  });

  it("preserves partial streamed content on interruption and surfaces async errors", async () => {
    const encoder = new TextEncoder();
    const fetchMock = vi.fn(async (input: RequestInfo | URL, init?: RequestInit) => {
      const url = String(input);
      if (url.endsWith("/api/resume/versions")) {
        return new Response(JSON.stringify([MOCK_VERSION]), { status: 200 });
      }
      if (url.endsWith("/api/core/jobs")) {
        return new Response(JSON.stringify([]), { status: 200 });
      }
      if (url.endsWith("/snapshots")) {
        return new Response(JSON.stringify([]), { status: 200 });
      }
      if (url.endsWith("/agent/chat")) {
        // Stream emits partial delta then closes without terminal done/error
        return new Response(
          new ReadableStream({
            start(c) {
              c.enqueue(encoder.encode(`data: ${JSON.stringify({ type: "delta", content: "已生成前半段分析" })}\n\n`));
              c.close();
            },
          }),
          { status: 200 }
        );
      }
      if (url.endsWith("/block") && init?.method === "PATCH") {
        return new Response(JSON.stringify({ detail: "数据库写入失败" }), { status: 500 });
      }
      if (url.endsWith("/export") && init?.method === "POST") {
        return new Response(
          JSON.stringify({
            format: "pdf",
            download_url: "/api/resume/versions/1/download/pdf",
            file_path: "/tmp/resume.pdf",
            engine_used: "weasyprint",
            fallback_used: false,
            notice: "PDF 导出成功",
          }),
          { status: 200 }
        );
      }
      return new Response("{}", { status: 200 });
    });
    vi.stubGlobal("fetch", fetchMock);
    const openSpy = vi.spyOn(window, "open").mockImplementation(() => null);

    render(
      <MemoryRouter>
        <ResumeStudioPage />
      </MemoryRouter>
    );

    await waitFor(() =>
      expect(screen.getByText("负责秒杀后端开发，提升了性能。")).toBeInTheDocument()
    );
    await userEvent.click(screen.getByText("负责秒杀后端开发，提升了性能。"));

    // Stream interruption keeps accumulated partial content
    await userEvent.click(screen.getByRole("button", { name: "精简防超页" }));
    await waitFor(() =>
      expect(screen.getByText(/流式中断：/)).toBeInTheDocument()
    );
    expect(screen.getByText(/已生成前半段分析/)).toBeInTheDocument();

    // Save failure shows Chinese error alert rather than unhandled rejection
    await userEvent.click(screen.getByRole("button", { name: "保存并留快照" }));
    await waitFor(() =>
      expect(screen.getByRole("alert")).toHaveTextContent(/保存失败：.*数据库写入失败/)
    );

    // Export succeeds and opens download URL
    await userEvent.click(screen.getByRole("button", { name: "导出 PDF" }));
    await waitFor(() => expect(screen.getByText("PDF 导出成功")).toBeInTheDocument());
    expect(openSpy).toHaveBeenCalledWith("/api/resume/versions/1/download/pdf", "_blank");
  });

  it("shows clear Chinese error when initial load fails and resets file input after upload", async () => {
    const fetchMock = vi.fn(async (input: RequestInfo | URL) => {
      const url = String(input);
      if (url.endsWith("/api/resume/versions")) {
        return new Response(JSON.stringify({ detail: "后端服务不可用" }), { status: 503 });
      }
      if (url.endsWith("/api/core/jobs")) {
        return new Response(JSON.stringify([]), { status: 200 });
      }
      if (url.endsWith("/api/resume/upload")) {
        return new Response(JSON.stringify(MOCK_VERSION), { status: 200 });
      }
      if (url.endsWith("/snapshots")) {
        return new Response(JSON.stringify([]), { status: 200 });
      }
      return new Response("{}", { status: 200 });
    });
    vi.stubGlobal("fetch", fetchMock);

    render(
      <MemoryRouter>
        <ResumeStudioPage />
      </MemoryRouter>
    );

    await waitFor(() =>
      expect(screen.getByRole("alert")).toHaveTextContent(/加载简历工作台失败：.*后端服务不可用/)
    );

    const fileInput = screen.getByLabelText("选择 PDF / Word 文件") as HTMLInputElement;
    const file = new File(["dummy"], "resume.pdf", { type: "application/pdf" });
    fireEvent.change(fileInput, { target: { files: [file] } });

    await waitFor(() =>
      expect(screen.getByText("已导入并解析：Java后端开发_v1")).toBeInTheDocument()
    );
    // Input value reset so the same filename can be re-uploaded
    expect(fileInput.value).toBe("");
  });
});
