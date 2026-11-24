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

  it("clears selected block and diff proposal when switching render_mode", async () => {
    const encoder = new TextEncoder();
    const versionWithLayout: ResumeVersion = {
      ...structuredClone(MOCK_VERSION),
      original_layout: {
        source_type: "pdf",
        pages: [
          {
            page_index: 0,
            width: 595,
            height: 842,
            background_image: "page_0.png",
            blocks: [
              {
                block_id: "pdf_p0_b0",
                text: "原样式 PDF 段落",
                x: 40,
                y: 60,
                width: 300,
                height: 20,
                font_size: 12,
                color: "#0f172a",
                bold: false,
                docx_locator: "",
              },
            ],
          },
        ],
      },
    };

    const fetchMock = vi.fn(async (input: RequestInfo | URL, init?: RequestInit) => {
      const url = String(input);
      if (url.endsWith("/api/resume/versions")) {
        return new Response(JSON.stringify([versionWithLayout]), { status: 200 });
      }
      if (url.endsWith("/api/core/jobs")) {
        return new Response(JSON.stringify([]), { status: 200 });
      }
      if (url.endsWith("/snapshots")) {
        return new Response(JSON.stringify([]), { status: 200 });
      }
      if (url.endsWith("/agent/chat")) {
        const sse = [
          `data: ${JSON.stringify({ type: "delta", content: "建议改写" })}\n\n`,
          `data: ${JSON.stringify({
            type: "diff_proposal",
            proposal: {
              block_id: "p1_b1",
              original_text: "负责秒杀后端开发，提升了性能。",
              proposed_text: "重构秒杀链路，吞吐量提升 3 倍。",
              reason: "量化结果",
            },
          })}\n\n`,
          `data: ${JSON.stringify({ type: "done", clean_reply: "建议改写" })}\n\n`,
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
      if (url.endsWith("/api/resume/versions/1") && init?.method === "PATCH") {
        const body = JSON.parse(String(init.body)) as { render_mode?: "template" | "original_style" };
        const next = structuredClone(versionWithLayout);
        if (body.render_mode) next.render_mode = body.render_mode;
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

    // Select template block and get diff proposal
    await userEvent.click(screen.getByText("负责秒杀后端开发，提升了性能。"));
    expect(screen.getByText("块 ID: p1_b1")).toBeInTheDocument();
    await userEvent.click(screen.getByRole("button", { name: "STAR法则量化" }));
    await waitFor(() => expect(screen.getByRole("button", { name: "一键采纳" })).toBeInTheDocument());

    // Switch render_mode to original_style -> selected block and proposal must be cleared
    await userEvent.click(screen.getByRole("button", { name: "原样式编辑" }));
    await waitFor(() => expect(screen.getByText("原样式 PDF 段落")).toBeInTheDocument());
    expect(screen.getByText("请在左侧点击或框选任意段落")).toBeInTheDocument();
    expect(screen.queryByText("块 ID: p1_b1")).not.toBeInTheDocument();
    expect(screen.queryByRole("button", { name: "一键采纳" })).not.toBeInTheDocument();

    // Select original block then switch back via OriginalStyleCanvas button -> selection cleared too
    await userEvent.click(screen.getByText("原样式 PDF 段落"));
    expect(screen.getByText("块 ID: pdf_p0_b0")).toBeInTheDocument();
    await userEvent.click(screen.getByRole("button", { name: "一键切预设模板重排" }));
    await waitFor(() =>
      expect(screen.getByText("负责秒杀后端开发，提升了性能。")).toBeInTheDocument()
    );
    expect(screen.getByText("请在左侧点击或框选任意段落")).toBeInTheDocument();
  });

  it("ignores stale stream callbacks after switching blocks and passes explicit block_id on font size adjustment", async () => {
    const encoder = new TextEncoder();
    const streamControllerRef: { current: ReadableStreamDefaultController<Uint8Array> | null } = {
      current: null,
    };
    const patchCalls: Array<Record<string, unknown>> = [];

    const versionWithLayout: ResumeVersion = {
      ...structuredClone(MOCK_VERSION),
      original_layout: {
        source_type: "pdf",
        pages: [
          {
            page_index: 0,
            width: 595,
            height: 842,
            background_image: "page_0.png",
            blocks: [
              {
                block_id: "pdf_p0_b0",
                text: "PDF 段落 A",
                x: 40,
                y: 60,
                width: 300,
                height: 20,
                font_size: 12,
                color: "#0f172a",
                bold: false,
                docx_locator: "",
              },
            ],
          },
        ],
      },
    };

    const fetchMock = vi.fn(async (input: RequestInfo | URL, init?: RequestInit) => {
      const url = String(input);
      if (url.endsWith("/api/resume/versions")) {
        return new Response(JSON.stringify([versionWithLayout]), { status: 200 });
      }
      if (url.endsWith("/api/core/jobs")) {
        return new Response(JSON.stringify([]), { status: 200 });
      }
      if (url.endsWith("/snapshots")) {
        return new Response(JSON.stringify([]), { status: 200 });
      }
      if (url.endsWith("/agent/chat")) {
        return new Response(
          new ReadableStream<Uint8Array>({
            start(controller) {
              streamControllerRef.current = controller;
              controller.enqueue(
                encoder.encode(`data: ${JSON.stringify({ type: "delta", content: "旧段落流式输出..." })}\n\n`)
              );
            },
          }),
          { status: 200 }
        );
      }
      if (url.endsWith("/api/resume/versions/1") && init?.method === "PATCH") {
        const next = structuredClone(versionWithLayout);
        next.render_mode = "original_style";
        return new Response(JSON.stringify(next), { status: 200 });
      }
      if (url.endsWith("/block") && init?.method === "PATCH") {
        const body = JSON.parse(String(init.body)) as Record<string, unknown>;
        patchCalls.push(body);
        const next = structuredClone(versionWithLayout);
        next.render_mode = "original_style";
        next.original_layout!.pages[0].blocks[0].font_size = Number(body.font_size ?? 12);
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

    // 1. Start streaming on block p1_b1, then immediately switch to block s1
    await userEvent.click(screen.getByText("负责秒杀后端开发，提升了性能。"));
    await userEvent.click(screen.getByRole("button", { name: "STAR法则量化" }));
    await waitFor(() => expect(screen.getByText("旧段落流式输出...")).toBeInTheDocument());

    await userEvent.click(screen.getByText("Java / Redis"));
    expect(screen.getByText("块 ID: s1")).toBeInTheDocument();

    // Flush delayed diff_proposal belonging to old block p1_b1
    streamControllerRef.current?.enqueue(
      encoder.encode(
        `data: ${JSON.stringify({
          type: "diff_proposal",
          proposal: {
            block_id: "p1_b1",
            original_text: "负责秒杀后端开发，提升了性能。",
            proposed_text: "过期的旧块建议，不应污染当前块",
            reason: "过期建议",
          },
        })}\n\n` +
          `data: ${JSON.stringify({ type: "done", clean_reply: "旧段落完成" })}\n\n`
      )
    );
    streamControllerRef.current?.close();

    // Wait a tick and verify stale proposal never appeared on s1
    await waitFor(() =>
      expect((screen.getByLabelText("选中段落实时编辑框") as HTMLTextAreaElement).value).toBe("Java / Redis")
    );
    expect(screen.queryByText(/过期的旧块建议/)).not.toBeInTheDocument();
    expect(screen.queryByText("旧段落完成")).not.toBeInTheDocument();

    // 2. Switch to original_style and adjust font size -> explicit block_id pdf_p0_b0 sent
    await userEvent.click(screen.getByRole("button", { name: "原样式编辑" }));
    await waitFor(() => expect(screen.getByText("PDF 段落 A")).toBeInTheDocument());
    await userEvent.click(screen.getByText("PDF 段落 A"));
    await userEvent.click(screen.getByRole("button", { name: /微调字号 -0\.5pt/ }));

    await waitFor(() =>
      expect(patchCalls).toContainEqual(
        expect.objectContaining({
          block_id: "pdf_p0_b0",
          font_size: 11.5,
          mode: "original_style",
        })
      )
    );
  });

  it("persists dirty draft before switching template so unsaved edits are never lost or desynced", async () => {
    const callOrder: string[] = [];
    let currentText = "负责秒杀后端开发，提升了性能。";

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
      if (url.endsWith("/block") && init?.method === "PATCH") {
        callOrder.push("PATCH_BLOCK");
        const body = JSON.parse(String(init.body)) as { new_text: string };
        currentText = body.new_text;
        const next = structuredClone(MOCK_VERSION);
        next.structured_data.projects[0].bullets[0].text = currentText;
        return new Response(JSON.stringify(next), { status: 200 });
      }
      if (url.endsWith("/api/resume/versions/1") && init?.method === "PATCH") {
        callOrder.push("PATCH_META");
        const body = JSON.parse(String(init.body)) as { template_id?: ResumeVersion["template_id"] };
        const next = structuredClone(MOCK_VERSION);
        if (body.template_id) next.template_id = body.template_id;
        next.structured_data.projects[0].bullets[0].text = currentText;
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

    await userEvent.click(screen.getByText("负责秒杀后端开发，提升了性能。"));
    const editor = screen.getByLabelText("选中段落实时编辑框");
    await userEvent.clear(editor);
    await userEvent.type(editor, "未保存的秒杀改动");

    // Switch template without manually clicking "保存并留快照"
    await userEvent.selectOptions(screen.getByLabelText("选择预设模板"), "compact_single");

    await waitFor(() => expect(callOrder).toEqual(["PATCH_BLOCK", "PATCH_META"]));
    expect(screen.getByText("未保存的秒杀改动", { selector: "li" })).toBeInTheDocument();
    expect((screen.getByLabelText("选中段落实时编辑框") as HTMLTextAreaElement).value).toBe(
      "未保存的秒杀改动"
    );
  });

  it("still displays existing resume and surfaces error banner when URL jobId is invalid", async () => {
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
      if (url.endsWith("/api/resume/versions/1") && init?.method === "PATCH") {
        return new Response(JSON.stringify({ detail: "目标职位不存在" }), { status: 404 });
      }
      return new Response("{}", { status: 200 });
    });
    vi.stubGlobal("fetch", fetchMock);

    render(
      <MemoryRouter initialEntries={["/resume?jobId=999"]}>
        <ResumeStudioPage />
      </MemoryRouter>
    );

    await waitFor(() =>
      expect(screen.getByRole("alert")).toHaveTextContent(/自动绑定目标 JD 失败：.*目标职位不存在/)
    );
    // Resume content must still be displayed rather than hidden behind upload empty state
    expect(screen.getByText("林宇")).toBeInTheDocument();
    expect(screen.getByText("负责秒杀后端开发，提升了性能。")).toBeInTheDocument();
  });

  it("marquee-selects multiple original-style PDF blocks and commits merged edit via PATCH /blocks", async () => {
    let regionPatchBody: Record<string, unknown> | null = null;
    const origPdfVersion: ResumeVersion = {
      ...structuredClone(MOCK_VERSION),
      render_mode: "original_style",
      original_layout: {
        source_type: "pdf",
        pages: [
          {
            page_index: 0,
            width: 595,
            height: 842,
            background_image: "page_0.png",
            original_image: "orig_page_0.png",
            blocks: [
              {
                block_id: "pdf_p0_b0",
                text: "实习要点一：开发后端接口",
                x: 40,
                y: 120,
                width: 400,
                height: 16,
                font_size: 11,
                color: "#0f172a",
                bold: false,
                docx_locator: "",
                edited: false,
              },
              {
                block_id: "pdf_p0_b1",
                text: "实习要点二：优化数据库查询",
                x: 40,
                y: 145,
                width: 400,
                height: 16,
                font_size: 11,
                color: "#0f172a",
                bold: false,
                docx_locator: "",
                edited: false,
              },
            ],
          },
        ],
      },
    };

    const fetchMock = vi.fn(async (input: RequestInfo | URL, init?: RequestInit) => {
      const url = String(input);
      if (url.endsWith("/api/resume/versions")) {
        return new Response(JSON.stringify([origPdfVersion]), { status: 200 });
      }
      if (url.endsWith("/api/core/jobs")) {
        return new Response(JSON.stringify([]), { status: 200 });
      }
      if (url.endsWith("/snapshots")) {
        return new Response(JSON.stringify([]), { status: 200 });
      }
      if (url.endsWith("/blocks") && init?.method === "PATCH") {
        regionPatchBody = JSON.parse(String(init.body)) as Record<string, unknown>;
        const next = structuredClone(origPdfVersion);
        next.original_layout!.pages[0].blocks[0].text = String(regionPatchBody.new_text);
        next.original_layout!.pages[0].blocks[0].edited = true;
        next.original_layout!.pages[0].blocks[1].hidden = true;
        next.original_layout!.pages[0].blocks[1].edited = true;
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
      expect(screen.getByText("实习要点一：开发后端接口")).toBeInTheDocument()
    );

    const canvasArea = screen.getByTestId("original-canvas-area");
    vi.spyOn(canvasArea, "getBoundingClientRect").mockReturnValue(new DOMRect(0, 0, 600, 850));
    vi.spyOn(screen.getByText("实习要点一：开发后端接口"), "getBoundingClientRect").mockReturnValue(
      new DOMRect(40, 120, 400, 20)
    );
    vi.spyOn(screen.getByText("实习要点二：优化数据库查询"), "getBoundingClientRect").mockReturnValue(
      new DOMRect(40, 145, 400, 20)
    );

    fireEvent.mouseDown(canvasArea, { button: 0, clientX: 30, clientY: 110 });
    fireEvent.mouseMove(window, { clientX: 460, clientY: 175 });
    expect(screen.getByTestId("marquee-box")).toBeInTheDocument();
    fireEvent.mouseUp(window, { clientX: 460, clientY: 175 });

    expect(screen.getByText("已框选 2 个区域块")).toBeInTheDocument();
    const editor = screen.getByLabelText("选中段落实时编辑框") as HTMLTextAreaElement;
    expect(editor.value).toBe("实习要点一：开发后端接口\n实习要点二：优化数据库查询");

    await userEvent.clear(editor);
    await userEvent.type(editor, "主导核心后端接口与 SQL 索引重构，整体响应耗时下降 55%。");
    await userEvent.click(screen.getByRole("button", { name: "保存并留快照" }));

    await waitFor(() =>
      expect(regionPatchBody).toMatchObject({
        block_ids: ["pdf_p0_b0", "pdf_p0_b1"],
        new_text: "主导核心后端接口与 SQL 索引重构，整体响应耗时下降 55%。",
        mode: "original_style",
        create_snapshot: true,
      })
    );
  });

  it("clicks AI reparse button, displays parse_warning when degraded, and clears warning on success", async () => {
    let reparseAttempt = 0;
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
      if (url.endsWith("/reparse") && init?.method === "POST") {
        reparseAttempt += 1;
        if (reparseAttempt === 1) {
          return new Response(
            JSON.stringify({
              ...structuredClone(MOCK_VERSION),
              parse_warning: "AI 解析失败（HTTP 401），已降级为纯文本结构，请在 AI 设置页配置正确密钥后点击「AI 重新解析」。",
            }),
            { status: 200 }
          );
        }
        const upgraded = structuredClone(MOCK_VERSION);
        upgraded.structured_data.profile.title = "高级 Java / AI 应用架构师";
        upgraded.parse_warning = "";
        return new Response(JSON.stringify(upgraded), { status: 200 });
      }
      return new Response("{}", { status: 200 });
    });
    vi.stubGlobal("fetch", fetchMock);

    render(
      <MemoryRouter>
        <ResumeStudioPage />
      </MemoryRouter>
    );

    await waitFor(() => expect(screen.getByRole("button", { name: "AI 重新解析" })).toBeInTheDocument());

    // First reparse returns degraded parse_warning -> banner shown
    await userEvent.click(screen.getByRole("button", { name: "AI 重新解析" }));
    await waitFor(() =>
      expect(screen.getByTestId("parse-warning-banner")).toHaveTextContent(/HTTP 401.*AI 重新解析/)
    );

    // Second reparse succeeds -> warning clears and freshly parsed title renders
    await userEvent.click(screen.getByRole("button", { name: "AI 重新解析" }));
    await waitFor(() =>
      expect(screen.getByText("高级 Java / AI 应用架构师")).toBeInTheDocument()
    );
    expect(screen.queryByTestId("parse-warning-banner")).not.toBeInTheDocument();
  });

  it("supports discarding dirty draft, step-by-step undo button & Ctrl+Z, and deleting resume version", async () => {
    const versionTwo = structuredClone(MOCK_VERSION);
    versionTwo.id = 2;
    versionTwo.version_name = "备用版本_v2";
    versionTwo.structured_data.profile.name = "备用候选人";

    let undoCount = 0;
    const savedBodies: Array<Record<string, unknown>> = [];
    const undoSnapList = [
      {
        id: 21,
        version_id: 1,
        change_summary: "手动精修保存",
        created_at: "2026-11-24T01:00:00Z",
      },
    ];

    const fetchMock = vi.fn(async (input: RequestInfo | URL, init?: RequestInit) => {
      const url = String(input);
      if (url.endsWith("/api/resume/versions") && (!init?.method || init.method === "GET")) {
        return new Response(JSON.stringify([MOCK_VERSION, versionTwo]), { status: 200 });
      }
      if (url.endsWith("/api/core/jobs")) {
        return new Response(JSON.stringify([]), { status: 200 });
      }
      if (url.endsWith("/versions/1/snapshots")) {
        return new Response(JSON.stringify(undoCount === 0 ? undoSnapList : []), { status: 200 });
      }
      if (url.endsWith("/versions/2/snapshots")) {
        return new Response(JSON.stringify([]), { status: 200 });
      }
      if (url.endsWith("/block") && init?.method === "PATCH") {
        savedBodies.push(JSON.parse(String(init.body)) as Record<string, unknown>);
        return new Response(JSON.stringify(MOCK_VERSION), { status: 200 });
      }
      if (url.endsWith("/versions/1/undo") && init?.method === "POST") {
        undoCount += 1;
        const undone = structuredClone(MOCK_VERSION);
        undone.structured_data.projects[0].bullets[0].text = "撤回后的旧秒杀文案";
        return new Response(JSON.stringify(undone), { status: 200 });
      }
      if (url.endsWith("/versions/1") && init?.method === "DELETE") {
        return new Response(null, { status: 204 });
      }
      return new Response("{}", { status: 200 });
    });
    vi.stubGlobal("fetch", fetchMock);
    vi.spyOn(window, "confirm").mockReturnValue(true);

    render(
      <MemoryRouter>
        <ResumeStudioPage />
      </MemoryRouter>
    );

    await waitFor(() =>
      expect(screen.getByText("负责秒杀后端开发，提升了性能。")).toBeInTheDocument()
    );

    // 1. Typing makes draft dirty -> "撤回" (and "放弃修改") reverts local draft without calling /undo
    await userEvent.click(screen.getByText("负责秒杀后端开发，提升了性能。"));
    const editor = screen.getByLabelText("选中段落实时编辑框") as HTMLTextAreaElement;
    await userEvent.clear(editor);
    await userEvent.type(editor, "尚未保存的临时文案");
    expect(screen.getByText("尚未保存的临时文案", { selector: "li" })).toBeInTheDocument();

    // Pressing Ctrl+Z inside <textarea> must NOT call handleUndo
    fireEvent.keyDown(editor, { key: "z", ctrlKey: true });
    expect(undoCount).toBe(0);

    await userEvent.click(screen.getByRole("button", { name: "撤回" }));
    expect(editor.value).toBe("负责秒杀后端开发，提升了性能。");
    expect(undoCount).toBe(0);

    // 2. Switching block while dirty auto-saves with create_snapshot=true
    await userEvent.clear(editor);
    await userEvent.type(editor, "切换前应留快照的改动");
    await userEvent.click(screen.getByText("Java / Redis"));
    await waitFor(() =>
      expect(savedBodies).toContainEqual(
        expect.objectContaining({
          block_id: "p1_b1",
          new_text: "切换前应留快照的改动",
          create_snapshot: true,
        })
      )
    );

    // 3. Global Ctrl+Z outside input triggers server POST /undo
    fireEvent.keyDown(document.body, { key: "z", ctrlKey: true });
    await waitFor(() => expect(undoCount).toBe(1));
    expect(screen.getByText("撤回后的旧秒杀文案")).toBeInTheDocument();

    // 4. Deleting version switches active version to remaining version
    await userEvent.click(screen.getByRole("button", { name: "删除版本" }));
    await waitFor(() => expect(screen.getByText("备用候选人")).toBeInTheDocument());
    expect(screen.getByText("已删除简历版本")).toBeInTheDocument();
  });
});
