/**
 * 原样式简历画布（OriginalStyleCanvas）与流式对话客户端测试：覆盖 PDF 块选中与字号微调、矢量底图透明热区与脏编辑态叠加切换、鼠标拖曳框选多块、DOCX 块流视图及 SSE 流解析容错。
 *
 * Mock/Fixture 策略：
 * - 构造 OriginalLayoutDocument 静态布局数据测试画布交互与样式计算；通过 ReadableStream 与 vi.stubGlobal("fetch", ...) 测试 streamResumeAgentChat 各种边界流。
 */
import { fireEvent, render, screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { describe, expect, it, vi } from "vitest";
import { OriginalStyleCanvas } from "./OriginalStyleCanvas";
import { streamResumeAgentChat } from "./api";
import type { OriginalLayoutDocument } from "./types";

// 原样式画布与简历 Agent SSE 客户端测试集
describe("OriginalStyleCanvas & Resume Streaming", () => {
  // 验证点击 PDF 原样式段落触发选中回调，并支持字号 -0.5pt / +0.5pt 步进微调按钮
  it("selects original PDF block and supports font-size step -0.5pt / +0.5pt", async () => {
    const onSelect = vi.fn();
    const onAdjustFont = vi.fn();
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
      />
    );

    const pageEl = screen.getByTestId("pdf-page-0");
    expect(pageEl.style.backgroundImage).toContain("/api/resume/versions/1/rendered-page/0");

    await userEvent.click(screen.getByText("原始 PDF 段落内容"));
    expect(onSelect).toHaveBeenCalledWith("pdf_p0_b0", "原始 PDF 段落内容");
    expect(screen.getByText(/原样式保真编辑 · 当前字号 12pt/)).toBeInTheDocument();

    await userEvent.click(screen.getByRole("button", { name: /微调字号 -0\.5pt/ }));
    expect(onAdjustFont).toHaveBeenCalledWith("pdf_p0_b0", 11.5);

    await userEvent.click(screen.getByRole("button", { name: "+0.5pt" }));
    expect(onAdjustFont).toHaveBeenCalledWith("pdf_p0_b0", 12.5);
  });

  // 验证已提交状态仅在矢量渲染图上保留透明点击热区并支持还原原文；而编辑中（isDirty）实时叠加清洁贴片、字体样式与溢出提醒框
  it("renders committed PDF edits as transparent hitboxes over rendered-page, and live overlay only while dirty", async () => {
    const onRevertBlock = vi.fn();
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
              block_id: "pdf_p0_saved",
              text: "已保存的矢量精修段落",
              original_text: "原始文本",
              x: 26,
              y: 80,
              width: 500,
              height: 28,
              font_size: 12,
              font_family: '"Calibri", "STSong", "SimSun", serif',
              color: "#595959",
              bold: true,
              italic: true,
              line_height: 1.19,
              text_indent: 24.96,
              docx_locator: "",
              edited: true,
              single_line: false,
            },
            {
              block_id: "pdf_p0_below",
              text: "下方紧邻段落",
              x: 26,
              y: 120,
              width: 300,
              height: 14,
              font_size: 12,
              color: "#595959",
              bold: false,
              docx_locator: "",
              edited: false,
              single_line: true,
            },
          ],
        },
      ],
    };

    // 1. Committed state (isDirty=false): rendered-page shows crisp PyMuPDF vectors; DOM box stays transparent
    const { rerender } = render(
      <OriginalStyleCanvas
        versionId={7}
        layout={layout}
        selectedBlockId="pdf_p0_saved"
        selectedBlockIds={["pdf_p0_saved"]}
        isDirty={false}
        liveDraftBlockIds={[]}
        assetRevision={3}
        onSelectBlock={vi.fn()}
        onAdjustFontSize={vi.fn()}
        onRevertBlock={onRevertBlock}
      />
    );

    const pageEl = screen.getByTestId("pdf-page-0");
    expect(pageEl.style.backgroundImage).toContain("/api/resume/versions/7/rendered-page/0?r=3");
    const savedEl = screen.getByText("已保存的矢量精修段落");
    expect(savedEl.style.color).toBe("transparent");
    expect(savedEl.className).not.toContain("bg-amber-100");

    await userEvent.click(screen.getByRole("button", { name: "还原此段原文" }));
    expect(onRevertBlock).toHaveBeenCalledWith("pdf_p0_saved");

    // 2. Actively typing state (isDirty=true): renders clean patch + vector font + textIndent + subtle amber ring on real overflow
    const origScrollHeight = Object.getOwnPropertyDescriptor(HTMLElement.prototype, "scrollHeight");
    Object.defineProperty(HTMLElement.prototype, "scrollHeight", {
      configurable: true,
      get() {
        return this.textContent?.includes("已保存的矢量精修段落") ? 120 : 20;
      },
    });

    try {
      rerender(
        <OriginalStyleCanvas
          versionId={7}
          layout={layout}
          selectedBlockId="pdf_p0_saved"
          selectedBlockIds={["pdf_p0_saved"]}
          isDirty={true}
          liveDraftBlockIds={["pdf_p0_saved"]}
          assetRevision={3}
          onSelectBlock={vi.fn()}
          onAdjustFontSize={vi.fn()}
          onRevertBlock={onRevertBlock}
        />
      );

      const typingEl = screen.getByText("已保存的矢量精修段落");
      expect(typingEl.style.fontFamily).toContain("STSong");
      expect(typingEl.style.fontFamily).toContain("Calibri");
      expect(typingEl.style.fontStyle).toBe("italic");
      expect(typingEl.style.fontWeight).toBe("700");
      expect(typingEl.style.fontSize).toBe("12pt");
      expect(typingEl.style.color).toBe("rgb(89, 89, 89)");
      expect(typingEl.style.lineHeight).toBe("1.19");
      expect(typingEl.style.textIndent).toBe("24.96pt");
      expect(typingEl.style.backgroundImage).toContain("/api/resume/versions/7/page-bg/0?r=3");
      // Subtle ring only — NO opaque yellow bg-amber-100 overlay
      expect(typingEl.className).toContain("ring-amber-500");
      expect(typingEl.className).not.toContain("bg-amber-100");
      expect(
        screen.getByText(/当前编辑内容行数较多，可能与下方段落重叠/)
      ).toBeInTheDocument();
    } finally {
      if (origScrollHeight) {
        Object.defineProperty(HTMLElement.prototype, "scrollHeight", origScrollHeight);
      } else {
        delete (HTMLElement.prototype as { scrollHeight?: number }).scrollHeight;
      }
    }
  });

  // 验证鼠标按住拖曳框选画布多个块时正确命中相交区域块并回调合并后的多行文本
  it("supports free-drag marquee box selection across multiple blocks in OriginalStyleCanvas", () => {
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

    render(
      <OriginalStyleCanvas
        versionId={1}
        layout={layout}
        selectedBlockId={null}
        onSelectBlock={vi.fn()}
        onSelectBlocks={onSelectOriginalBlocks}
        onAdjustFontSize={vi.fn()}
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
  });

  // 验证 DOCX 布局渲染流式段落视图并响应块点击选中事件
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
              font_family: '"Microsoft YaHei", sans-serif',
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
      />
    );

    await userEvent.click(screen.getByText("DOCX 段落一：分布式缓存优化"));
    expect(onSelect).toHaveBeenCalledWith("docx_0", "DOCX 段落一：分布式缓存优化");
  });

  // 验证 SSE 客户端能正常解析增量与 diff_proposal、跳过损坏 JSON 行、处理末尾无换行缓冲及捕获网络请求异常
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

    vi.stubGlobal("fetch", vi.fn().mockRejectedValue(new Error("Network down")));
    await streamResumeAgentChat(
      1,
      { selected_block_id: "p1_b1", selected_text: "a", instruction: "优化" },
      { onDelta, onProposal, onDone, onError }
    );
    expect(onError).toHaveBeenCalledWith("Network down");
  });

  // 验证 SSE 返回 error 事件或流未收到终结事件提前关闭时均会触发 onError 回调并透传部分内容
  it("invokes onError on SSE error event and when stream closes without a terminal event", async () => {
    const encoder = new TextEncoder();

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
