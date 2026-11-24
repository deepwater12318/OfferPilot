import { fireEvent, render, screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { describe, expect, it, vi } from "vitest";
import { OriginalStyleCanvas } from "./OriginalStyleCanvas";
import { ResumeTemplates } from "./ResumeTemplates";
import { streamResumeAgentChat } from "./api";
import type { OriginalLayoutDocument, ResumeStructuredData } from "./types";

const SAMPLE_DATA: ResumeStructuredData = {
  profile: {
    name: "林宇",
    title: "Java 后端工程师",
    phone: "13800000000",
    email: "a@b.com",
    location: "北京",
    github: "",
    summary: "3 年高并发分布式系统研发经验",
  },
  education: [
    {
      block_id: "edu1",
      school: "北京邮电大学",
      degree: "硕士",
      major: "计算机技术",
      period: "2021 - 2024",
      highlights: "GPA 3.8/4.0",
    },
  ],
  skills: [{ block_id: "s1", text: "Java / Redis / Kafka" }],
  experiences: [
    {
      block_id: "exp1",
      organization: "某互联网大厂",
      role: "Java 后端实习生",
      period: "2023.06 - 2023.09",
      tech_stack: "Spring Boot / MySQL",
      bullets: [{ block_id: "exp1_b1", text: "优化核心接口查询耗时 40%。" }],
    },
  ],
  projects: [
    {
      block_id: "p1",
      organization: "高并发秒杀系统",
      role: "后端开发",
      period: "2024",
      tech_stack: "Redis",
      bullets: [{ block_id: "p1_b1", text: "负责高并发秒杀系统后端开发，提升了系统性能。" }],
    },
  ],
  awards: [{ block_id: "aw1", text: "ACM-ICPC 区域赛银奖" }],
};

describe("ResumeTemplates & OriginalStyleCanvas", () => {
  it("selects clicked bullet block and emits blockId + text", async () => {
    const onSelect = vi.fn();
    render(
      <ResumeTemplates
        data={SAMPLE_DATA}
        templateId="minimal_dev"
        selectedBlockId={null}
        onSelectBlock={onSelect}
      />
    );
    await userEvent.click(screen.getByText("负责高并发秒杀系统后端开发，提升了系统性能。"));
    expect(onSelect).toHaveBeenCalledWith("p1_b1", "负责高并发秒杀系统后端开发，提升了系统性能。");
  });

  it("supports drag text selection (mouseUp) and renders awards across all 3 templates", () => {
    const onSelect = vi.fn();
    const { rerender, container } = render(
      <ResumeTemplates
        data={SAMPLE_DATA}
        templateId="minimal_dev"
        selectedBlockId={null}
        onSelectBlock={onSelect}
      />
    );

    expect(screen.getByText("荣誉奖项")).toBeInTheDocument();
    expect(screen.getByText("ACM-ICPC 区域赛银奖")).toBeInTheDocument();
    expect(container.querySelector(".p-8")).not.toBeNull();

    // Drag selection inside award block
    vi.spyOn(window, "getSelection").mockReturnValue({
      toString: () => "区域赛银奖",
    } as Selection);
    fireEvent.mouseUp(screen.getByText("ACM-ICPC 区域赛银奖"));
    expect(onSelect).toHaveBeenCalledWith("aw1", "ACM-ICPC 区域赛银奖");

    // Switch to compact_single
    rerender(
      <ResumeTemplates
        data={SAMPLE_DATA}
        templateId="compact_single"
        selectedBlockId="aw1"
        onSelectBlock={onSelect}
      />
    );
    expect(container.querySelector(".p-6")).not.toBeNull();
    expect(container.querySelector(".text-teal-700")).not.toBeNull();

    // Switch to dual_column_tech
    rerender(
      <ResumeTemplates
        data={SAMPLE_DATA}
        templateId="dual_column_tech"
        selectedBlockId="p1_b1"
        onSelectBlock={onSelect}
      />
    );
    expect(container.querySelector(".grid-cols-3")).not.toBeNull();
    expect(container.querySelector(".text-blue-700")).not.toBeNull();
    expect(screen.getByText("ACM-ICPC 区域赛银奖")).toBeInTheDocument();
  });

  it("displays multi-page overflow warning banner when template sheet height exceeds single A4 page", () => {
    const origScrollHeight = Object.getOwnPropertyDescriptor(HTMLElement.prototype, "scrollHeight");
    Object.defineProperty(HTMLElement.prototype, "scrollHeight", {
      configurable: true,
      get() {
        return this.className?.includes("w-[794px]") ? 1500 : 20;
      },
    });

    try {
      render(
        <ResumeTemplates
          data={SAMPLE_DATA}
          templateId="minimal_dev"
          selectedBlockId={null}
          onSelectBlock={vi.fn()}
        />
      );
      expect(
        screen.getByText("当前约 2 页 · 可使用「精简防超页」压回单页")
      ).toBeInTheDocument();
    } finally {
      if (origScrollHeight) {
        Object.defineProperty(HTMLElement.prototype, "scrollHeight", origScrollHeight);
      } else {
        delete (HTMLElement.prototype as { scrollHeight?: number }).scrollHeight;
      }
    }
  });

  it("renders original PDF blocks and exposes font-size step-down & template switch", async () => {
    const onSelect = vi.fn();
    const onAdjustFont = vi.fn();
    const onSwitchTemplate = vi.fn();
    const layout: OriginalLayoutDocument = {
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
              text: "原始 PDF 段落内容",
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
    };

    render(
      <OriginalStyleCanvas
        versionId={1}
        layout={layout}
        selectedBlockId="pdf_p0_b0"
        onSelectBlock={onSelect}
        onAdjustFontSize={onAdjustFont}
        onSwitchToTemplate={onSwitchTemplate}
      />
    );

    await userEvent.click(screen.getByText("原始 PDF 段落内容"));
    expect(onSelect).toHaveBeenCalledWith("pdf_p0_b0", "原始 PDF 段落内容");
    expect(screen.getByText(/原样式保真编辑 · 当前字号 12pt/)).toBeInTheDocument();

    await userEvent.click(screen.getByRole("button", { name: /微调字号 -0\.5pt/ }));
    expect(onAdjustFont).toHaveBeenCalledWith("pdf_p0_b0", 11.5);

    await userEvent.click(screen.getByRole("button", { name: /一键切预设模板重排/ }));
    expect(onSwitchTemplate).toHaveBeenCalledTimes(1);
  });

  it("renders edited PDF block with original fontFamily, italic, lineHeight and exposes revert button", async () => {
    const onRevertBlock = vi.fn();
    const onAdjustFont = vi.fn();
    const layout: OriginalLayoutDocument = {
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
              block_id: "pdf_p0_styled",
              text: "保持宋体与原行距的精修文本",
              original_text: "原始文本",
              x: 40,
              y: 80,
              width: 300,
              height: 16,
              font_size: 11,
              font_family: '"SimSun", serif',
              color: "#595959",
              bold: true,
              italic: true,
              line_height: 1.45,
              docx_locator: "",
              edited: true,
              single_line: true,
            },
          ],
        },
      ],
    };

    render(
      <OriginalStyleCanvas
        versionId={1}
        layout={layout}
        selectedBlockId="pdf_p0_styled"
        onSelectBlock={vi.fn()}
        onAdjustFontSize={onAdjustFont}
        onRevertBlock={onRevertBlock}
        onSwitchToTemplate={vi.fn()}
      />
    );

    const editedEl = screen.getByText("保持宋体与原行距的精修文本");
    expect(editedEl.style.fontFamily).toContain("SimSun");
    expect(editedEl.style.fontStyle).toBe("italic");
    expect(editedEl.style.fontWeight).toBe("700");
    expect(editedEl.style.fontSize).toBe("11pt");
    expect(editedEl.style.color).toBe("rgb(89, 89, 89)");
    expect(editedEl.style.lineHeight).toBe("1.45");

    await userEvent.click(screen.getByRole("button", { name: "+0.5pt" }));
    expect(onAdjustFont).toHaveBeenCalledWith("pdf_p0_styled", 11.5);

    await userEvent.click(screen.getByRole("button", { name: "还原此段原文" }));
    expect(onRevertBlock).toHaveBeenCalledWith("pdf_p0_styled");
  });

  it("never shows yellow overflow box on unedited PDF blocks, and detects overflow only on edited blocks", () => {
    const layout: OriginalLayoutDocument = {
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
              block_id: "pdf_p0_unedited",
              text: "未编辑的原始长文本块不应触发黄框",
              x: 40,
              y: 30,
              width: 120,
              height: 16,
              font_size: 11,
              color: "#0f172a",
              bold: false,
              docx_locator: "",
              edited: false,
            },
            {
              block_id: "pdf_p0_overflow",
              text: "这是一段超出原始文本框高度的长文本内容",
              x: 40,
              y: 60,
              width: 120,
              height: 16,
              font_size: 11,
              color: "#0f172a",
              bold: false,
              docx_locator: "",
              edited: true,
            },
          ],
        },
      ],
    };

    const origScrollHeight = Object.getOwnPropertyDescriptor(HTMLElement.prototype, "scrollHeight");
    const origClientHeight = Object.getOwnPropertyDescriptor(HTMLElement.prototype, "clientHeight");

    Object.defineProperty(HTMLElement.prototype, "scrollHeight", {
      configurable: true,
      get() {
        return this.textContent?.includes("超出原始文本框高度") ||
          this.textContent?.includes("未编辑的原始长文本块")
          ? 60
          : 20;
      },
    });
    Object.defineProperty(HTMLElement.prototype, "clientHeight", {
      configurable: true,
      get() {
        return 20;
      },
    });

    try {
      render(
        <OriginalStyleCanvas
          versionId={1}
          layout={layout}
          selectedBlockId="pdf_p0_overflow"
          onSelectBlock={vi.fn()}
          onAdjustFontSize={vi.fn()}
          onSwitchToTemplate={vi.fn()}
        />
      );

      // Page background uses pixel-faithful orig-page image
      const pageEl = screen.getByTestId("pdf-page-0");
      expect(pageEl.style.backgroundImage).toContain("/api/resume/versions/1/orig-page/0");

      // Unedited block stays transparent with zero yellow warning box
      const uneditedEl = screen.getByText("未编辑的原始长文本块不应触发黄框");
      expect(uneditedEl.className).not.toContain("bg-amber-100");
      expect(uneditedEl.style.color).toBe("transparent");

      // Edited block detects overflow and uses clean page-bg patch
      expect(screen.getByText("⚠ 当前原样式文本框内容已溢出边界")).toBeInTheDocument();
      const editedEl = screen.getByText("这是一段超出原始文本框高度的长文本内容");
      expect(editedEl.className).toContain("bg-amber-100/90");
      expect(editedEl.style.backgroundImage).toContain("/api/resume/versions/1/page-bg/0");
    } finally {
      if (origScrollHeight) {
        Object.defineProperty(HTMLElement.prototype, "scrollHeight", origScrollHeight);
      } else {
        delete (HTMLElement.prototype as { scrollHeight?: number }).scrollHeight;
      }
      if (origClientHeight) {
        Object.defineProperty(HTMLElement.prototype, "clientHeight", origClientHeight);
      } else {
        delete (HTMLElement.prototype as { clientHeight?: number }).clientHeight;
      }
    }
  });

  it("supports free-drag marquee box selection across multiple blocks in both OriginalStyleCanvas and ResumeTemplates", () => {
    const onSelectOriginalBlocks = vi.fn();
    const layout: OriginalLayoutDocument = {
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
              text: "第一行实习要点",
              x: 40,
              y: 100,
              width: 300,
              height: 16,
              font_size: 11,
              color: "#0f172a",
              bold: false,
              docx_locator: "",
              edited: false,
            },
            {
              block_id: "pdf_p0_b1",
              text: "第二行实习要点",
              x: 40,
              y: 130,
              width: 300,
              height: 16,
              font_size: 11,
              color: "#0f172a",
              bold: false,
              docx_locator: "",
              edited: false,
            },
            {
              block_id: "pdf_p0_b2",
              text: "底部未框选要点",
              x: 40,
              y: 400,
              width: 300,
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
    };

    const { unmount } = render(
      <OriginalStyleCanvas
        versionId={1}
        layout={layout}
        selectedBlockId={null}
        onSelectBlock={vi.fn()}
        onSelectBlocks={onSelectOriginalBlocks}
        onAdjustFontSize={vi.fn()}
        onSwitchToTemplate={vi.fn()}
      />
    );

    const canvasArea = screen.getByTestId("original-canvas-area");
    vi.spyOn(canvasArea, "getBoundingClientRect").mockReturnValue(new DOMRect(0, 0, 600, 850));
    vi.spyOn(screen.getByText("第一行实习要点"), "getBoundingClientRect").mockReturnValue(
      new DOMRect(40, 100, 300, 20)
    );
    vi.spyOn(screen.getByText("第二行实习要点"), "getBoundingClientRect").mockReturnValue(
      new DOMRect(40, 130, 300, 20)
    );
    vi.spyOn(screen.getByText("底部未框选要点"), "getBoundingClientRect").mockReturnValue(
      new DOMRect(40, 400, 300, 20)
    );

    fireEvent.mouseDown(canvasArea, { button: 0, clientX: 30, clientY: 90 });
    fireEvent.mouseMove(window, { clientX: 360, clientY: 160 });
    expect(screen.getByTestId("marquee-box")).toBeInTheDocument();

    fireEvent.mouseUp(window, { clientX: 360, clientY: 160 });
    expect(screen.queryByTestId("marquee-box")).not.toBeInTheDocument();
    expect(onSelectOriginalBlocks).toHaveBeenCalledWith(
      ["pdf_p0_b0", "pdf_p0_b1"],
      "第一行实习要点\n第二行实习要点"
    );
    unmount();

    // Also verify marquee box selection on ResumeTemplates
    const onSelectTemplateBlocks = vi.fn();
    render(
      <ResumeTemplates
        data={SAMPLE_DATA}
        templateId="minimal_dev"
        selectedBlockId={null}
        onSelectBlock={vi.fn()}
        onSelectBlocks={onSelectTemplateBlocks}
      />
    );
    const tplArea = screen.getByTestId("template-canvas-area");
    vi.spyOn(tplArea, "getBoundingClientRect").mockReturnValue(new DOMRect(0, 0, 794, 1000));
    vi.spyOn(screen.getByText("Java / Redis / Kafka"), "getBoundingClientRect").mockReturnValue(
      new DOMRect(40, 200, 400, 24)
    );
    vi.spyOn(screen.getByText("优化核心接口查询耗时 40%。"), "getBoundingClientRect").mockReturnValue(
      new DOMRect(40, 240, 400, 24)
    );

    fireEvent.mouseDown(tplArea, { button: 0, clientX: 20, clientY: 190 });
    fireEvent.mouseMove(window, { clientX: 460, clientY: 280 });
    expect(screen.getByTestId("marquee-box")).toBeInTheDocument();
    fireEvent.mouseUp(window, { clientX: 460, clientY: 280 });

    expect(onSelectTemplateBlocks).toHaveBeenCalledWith(
      ["s1", "exp1_b1"],
      "Java / Redis / Kafka\n优化核心接口查询耗时 40%。"
    );
  });

  it("renders DOCX block flow view and handles block click", async () => {
    const onSelect = vi.fn();
    const layout: OriginalLayoutDocument = {
      source_type: "docx",
      pages: [
        {
          page_index: 0,
          width: 595,
          height: 842,
          background_image: "",
          blocks: [
            {
              block_id: "docx_0",
              text: "DOCX 段落一：分布式缓存优化",
              x: 0,
              y: 0,
              width: 500,
              height: 20,
              font_size: 11,
              color: "#1e293b",
              bold: true,
              docx_locator: "p:0",
            },
          ],
        },
      ],
    };

    render(
      <OriginalStyleCanvas
        versionId={2}
        layout={layout}
        selectedBlockId={null}
        onSelectBlock={onSelect}
        onAdjustFontSize={vi.fn()}
        onSwitchToTemplate={vi.fn()}
      />
    );

    await userEvent.click(screen.getByText("DOCX 段落一：分布式缓存优化"));
    expect(onSelect).toHaveBeenCalledWith("docx_0", "DOCX 段落一：分布式缓存优化");
  });

  it("handles SSE stream events, malformed JSON lines, trailing buffer, and network errors", async () => {
    const encoder = new TextEncoder();
    const stream = new ReadableStream<Uint8Array>({
      start(controller) {
        controller.enqueue(
          encoder.encode(
            'data: {"type":"delta","content":"建议补充"}\n\n' +
              "data: {broken_json\n\n" +
              'data: {"type":"diff_proposal","proposal":{"block_id":"p1_b1","original_text":"a","proposed_text":"b","reason":"量化"}}\n\n'
          )
        );
        // Trailing buffer without trailing newline
        controller.enqueue(encoder.encode('data: {"type":"done","clean_reply":"建议补充指标"}'));
        controller.close();
      },
    });

    vi.stubGlobal(
      "fetch",
      vi.fn().mockResolvedValue({
        ok: true,
        status: 200,
        body: stream,
      })
    );

    const onDelta = vi.fn();
    const onProposal = vi.fn();
    const onDone = vi.fn();
    const onError = vi.fn();

    await streamResumeAgentChat(
      1,
      { selected_block_id: "p1_b1", selected_text: "a", instruction: "优化" },
      { onDelta, onProposal, onDone, onError }
    );

    expect(onDelta).toHaveBeenCalledWith("建议补充");
    expect(onProposal).toHaveBeenCalledWith({
      block_id: "p1_b1",
      original_text: "a",
      proposed_text: "b",
      reason: "量化",
    });
    expect(onDone).toHaveBeenCalledWith("建议补充指标");
    expect(onError).not.toHaveBeenCalled();

    // Network failure case
    vi.stubGlobal("fetch", vi.fn().mockRejectedValue(new Error("Network down")));
    await streamResumeAgentChat(
      1,
      { selected_block_id: "p1_b1", selected_text: "a", instruction: "优化" },
      { onDelta, onProposal, onDone, onError }
    );
    expect(onError).toHaveBeenCalledWith("Network down");
  });

  it("invokes onError on SSE error event and when stream closes without a terminal event", async () => {
    const encoder = new TextEncoder();

    // 1. Server sends explicit error SSE event
    const errorEventStream = new ReadableStream<Uint8Array>({
      start(controller) {
        controller.enqueue(
          encoder.encode(
            'data: {"type":"error","message":"模型配额不足","partial_content":"部分内容"}\n\n'
          )
        );
        controller.close();
      },
    });
    vi.stubGlobal(
      "fetch",
      vi.fn().mockResolvedValue({ ok: true, status: 200, body: errorEventStream })
    );

    const onErrorEvent = vi.fn();
    await streamResumeAgentChat(
      1,
      { selected_block_id: "p1_b1", selected_text: "a", instruction: "优化" },
      { onDelta: vi.fn(), onProposal: vi.fn(), onDone: vi.fn(), onError: onErrorEvent }
    );
    expect(onErrorEvent).toHaveBeenCalledTimes(1);
    expect(onErrorEvent).toHaveBeenCalledWith("模型配额不足", "部分内容");

    // 2. Stream closes prematurely after delta without done/error terminal event
    const truncatedStream = new ReadableStream<Uint8Array>({
      start(controller) {
        controller.enqueue(encoder.encode('data: {"type":"delta","content":"输出一半"}\n\n'));
        controller.close();
      },
    });
    vi.stubGlobal(
      "fetch",
      vi.fn().mockResolvedValue({ ok: true, status: 200, body: truncatedStream })
    );

    const onDeltaTruncated = vi.fn();
    const onDoneTruncated = vi.fn();
    const onErrorTruncated = vi.fn();
    await streamResumeAgentChat(
      1,
      { selected_block_id: "p1_b1", selected_text: "a", instruction: "优化" },
      {
        onDelta: onDeltaTruncated,
        onProposal: vi.fn(),
        onDone: onDoneTruncated,
        onError: onErrorTruncated,
      }
    );
    expect(onDeltaTruncated).toHaveBeenCalledWith("输出一半");
    expect(onDoneTruncated).not.toHaveBeenCalled();
    expect(onErrorTruncated).toHaveBeenCalledTimes(1);
    expect(onErrorTruncated).toHaveBeenCalledWith("流式连接意外中断，请重试");
  });
});
