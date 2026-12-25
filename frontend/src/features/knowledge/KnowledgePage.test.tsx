/**
 * 知识库与 RAG 复习页（KnowledgePage）前端测试：覆盖一键导入 Top 200 八股题库、批量勾选删除、阅读器弹窗 5★ 置顶与掌握度切换、流式 RAG 问答引用溯源及错题复习本切换。
 *
 * Mock/Fixture 策略：
 * - 通过 vi.stubGlobal("fetch", ...) 模拟知识库增删改查、RAG 状态接口及 ReadableStream SSE 流式响应。
 */
import { render, screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { MemoryRouter } from "react-router-dom";
import { describe, expect, it, vi } from "vitest";
import { KnowledgePage } from "./KnowledgePage";
import type { KnowledgeItem } from "./types";

// 构造测试用 SSE 响应流，按序推送事件块
function sseResponse(events: Array<Record<string, unknown>>) {
  const encoder = new TextEncoder();
  const stream = new ReadableStream({
    start(controller) {
      for (const evt of events) {
        controller.enqueue(encoder.encode(`data: ${JSON.stringify(evt)}\n\n`));
      }
      controller.close();
    },
  });
  return new Response(stream, {
    status: 200,
    headers: { "Content-Type": "text/event-stream" },
  });
}

const SAMPLE_ITEM: KnowledgeItem = {
  id: 1,
  title: "Redis 分布式锁 WatchDog 续期机制与主从切换脑裂丢锁如何处理？",
  track: "java_backend",
  category: "Redis 缓存与分布式",
  source_type: "curated",
  source_ref: "curated://redis-redlock-watchdog",
  company_tag: "美团 / 字节高频",
  summary: "Redisson WatchDog 每 10s 自动续期至 30s，主从同步丢锁风险与 RedLock 权衡。",
  base_weight: 4.5,
  recent_freq: 9,
  computed_star: 4.0,
  manual_star_override: null,
  display_star: 4.0,
  mastery: "unmastered",
  review_count: 0,
  chunk_count: 1,
  created_at: "2026-11-26T10:00:00Z",
  updated_at: "2026-11-26T10:00:00Z",
};

const EXTRA_NOISE_ITEM: KnowledgeItem = {
  ...SAMPLE_ITEM,
  id: 2,
  title: "待删除的历史杂文示例条目",
  source_type: "github_repo",
  source_ref: "repo://javaguide/about",
  display_star: 3.2,
};

// 知识库与 RAG 复习页面测试集
describe("KnowledgePage", () => {
  // 验证空状态一键导入 Top 200 题库、勾选杂文批量删除、弹窗设置 5★ 置顶/已掌握/自测遮盖、RAG 提问可点击 [1] 溯源弹窗及切换错题复习本
  it("seeds Top 200 items, updates star/mastery, supports batch delete, streams RAG [ref], and toggles wrong book", async () => {
    let itemsList: KnowledgeItem[] = [];
    let batchDeletedIds: number[] = [];
    const wrongQuestions = [
      {
        id: 77,
        knowledge_item_id: 1,
        session_id: null,
        title: SAMPLE_ITEM.title,
        track: "java_backend",
        category: "Redis 缓存与分布式",
        question_text: "WatchDog 默认多久续期一次？",
        user_answer: "忘记了",
        ideal_answer: "默认 leaseTime=-1 时每隔 internalLockLeaseTime/3 (10s) 续期至 30s。",
        weakness_note: "未说出 Lua 原子判断持锁线程续期",
        score: 52,
        review_count: 0,
        resolved: false,
        created_at: "2026-11-26T10:05:00Z",
        updated_at: "2026-11-26T10:05:00Z",
      },
    ];

    const fetchMock = vi.fn(async (input: RequestInfo | URL, init?: RequestInit) => {
      const url = String(input);
      const method = (init?.method ?? "GET").toUpperCase();

      if (url.includes("/api/interview/knowledge/seed-starter") && method === "POST") {
        itemsList = [structuredClone(SAMPLE_ITEM), structuredClone(EXTRA_NOISE_ITEM)];
        return new Response(
          JSON.stringify({ created_count: 200, total_count: 200, chunk_count: 350 }),
          { status: 200 }
        );
      }
      if (url.endsWith("/api/interview/knowledge/batch-delete") && method === "POST") {
        const body = JSON.parse(init?.body as string) as { ids: number[] };
        batchDeletedIds = body.ids;
        itemsList = itemsList.filter((i) => !body.ids.includes(i.id));
        return new Response(JSON.stringify({ deleted_count: body.ids.length }), { status: 200 });
      }
      if (url.match(/\/api\/interview\/knowledge\/(\d+)$/) && method === "GET") {
        const idNum = Number(url.match(/\/api\/interview\/knowledge\/(\d+)$/)![1]);
        const target = itemsList.find((i) => i.id === idNum) ?? itemsList[0] ?? SAMPLE_ITEM;
        return new Response(
          JSON.stringify({
            ...target,
            content_md: "## WatchDog 机制\n默认每隔 10 秒通过 Lua 脚本续期。",
            chunks: [],
          }),
          { status: 200 }
        );
      }
      if (url.match(/\/api\/interview\/knowledge\/(\d+)$/) && method === "PATCH") {
        const idNum = Number(url.match(/\/api\/interview\/knowledge\/(\d+)$/)![1]);
        const body = JSON.parse(init?.body as string) as Record<string, unknown>;
        itemsList = itemsList.map((it) =>
          it.id === idNum
            ? {
                ...it,
                ...(body.mastery ? { mastery: body.mastery as KnowledgeItem["mastery"] } : {}),
                ...(body.manual_star_override !== undefined
                  ? {
                      manual_star_override: body.manual_star_override as number | null,
                      display_star: Number(body.manual_star_override),
                    }
                  : {}),
              }
            : it
        );
        const updated = itemsList.find((i) => i.id === idNum) ?? SAMPLE_ITEM;
        return new Response(
          JSON.stringify({
            ...updated,
            content_md: "## WatchDog 机制\n默认每隔 10 秒通过 Lua 脚本续期。",
            chunks: [],
          }),
          { status: 200 }
        );
      }
      if (url.startsWith("/api/interview/rag/status") && method === "GET") {
        return new Response(
          JSON.stringify({
            embedding_engine: "fastembed_onnx",
            embedding_model: "BAAI/bge-small-zh-v1.5",
            embedding_dim: 512,
            rerank_enabled: true,
            rerank_engine: "fastembed_cross_encoder",
            rerank_model: "BAAI/bge-reranker-v2-m3-int8",
          }),
          { status: 200 }
        );
      }
      if (url.startsWith("/api/interview/knowledge")) {
        return new Response(
          JSON.stringify({
            items: itemsList,
            total: itemsList.length,
            categories:
              itemsList.length > 0
                ? [{ category: "Redis 缓存与分布式", track: "java_backend", count: itemsList.length }]
                : [],
            high_star_count: itemsList.filter((i) => i.display_star >= 4.6).length,
            mid_star_count: itemsList.filter((i) => i.display_star >= 3.8 && i.display_star < 4.6).length,
            unmastered_count: itemsList.filter((i) => i.mastery === "unmastered").length,
            wrong_question_count: wrongQuestions.length,
          }),
          { status: 200 }
        );
      }
      if (url.startsWith("/api/interview/wrong-questions") && method === "GET") {
        return new Response(JSON.stringify(wrongQuestions), { status: 200 });
      }
      if (url.endsWith("/api/interview/rag/chat") && method === "POST") {
        const active = itemsList[0] ?? SAMPLE_ITEM;
        const hit = {
          chunk_id: 101,
          knowledge_item_id: active.id,
          title: active.title,
          category: active.category,
          track: active.track,
          heading_path: "WatchDog 自动续期",
          child_text: "每隔 10s 检查持锁状态并通过 Lua 脚本续期至 30s。",
          parent_text: "## WatchDog 自动续期\n每隔 10s 检查持锁状态并通过 Lua 脚本续期至 30s。",
          display_star: active.display_star,
          mastery: active.mastery,
          vector_rank: 1,
          fts_rank: 1,
          rerank_score: 2.13,
          rrf_score: 0.032,
        };
        return sseResponse([
          { type: "citations", citations: [hit] },
          { type: "delta", content: "WatchDog 每 10 秒自动续期 [1]" },
          {
            type: "done",
            clean_reply: "WatchDog 每 10 秒自动续期 [1]",
            citations: [hit],
            used_fallback: false,
          },
        ]);
      }
      return new Response("{}", { status: 200 });
    });

    vi.stubGlobal("fetch", fetchMock);
    const user = userEvent.setup();

    render(
      <MemoryRouter>
        <KnowledgePage />
      </MemoryRouter>
    );

    // 1. Empty state -> seed Top 200 curated items
    const seedBtn = await screen.findByRole("button", { name: /一键导入 Top 200 高频面试题库/ });
    await user.click(seedBtn);

    await waitFor(() => {
      expect(screen.getAllByText(SAMPLE_ITEM.title).length).toBeGreaterThanOrEqual(1);
      expect(screen.getByText(EXTRA_NOISE_ITEM.title)).toBeInTheDocument();
    });

    // 2. Check multi-select & batch delete removes noise item cleanly
    const noiseCheckbox = screen.getByRole("checkbox", { name: `选择 ${EXTRA_NOISE_ITEM.title}` });
    await user.click(noiseCheckbox);
    const batchDelBtn = await screen.findByRole("button", { name: /批量删除 \(1\)/ });
    await user.click(batchDelBtn);
    await waitFor(() => {
      expect(batchDeletedIds).toEqual([2]);
      expect(screen.queryByText(EXTRA_NOISE_ITEM.title)).not.toBeInTheDocument();
    });

    // 3. Click card title -> opens spacious Reader Modal with 5★ override, mastery & self-test mask
    expect(screen.queryByRole("dialog")).not.toBeInTheDocument();
    await user.click(screen.getByText(SAMPLE_ITEM.title));
    const dialog = await screen.findByRole("dialog");
    expect(dialog).toBeInTheDocument();

    await user.click(screen.getByRole("button", { name: "5★" }));
    await waitFor(() => {
      expect(screen.getByText("置顶")).toBeInTheDocument();
    });

    await user.click(screen.getByRole("button", { name: "已掌握" }));
    await waitFor(() => {
      expect(itemsList[0]?.mastery).toBe("mastered");
    });

    await user.click(screen.getByRole("button", { name: /自测遮盖/ }));
    expect(screen.getByRole("button", { name: /揭晓答案/ })).toBeInTheDocument();
    await user.click(screen.getByRole("button", { name: "关闭弹窗" }));
    expect(screen.queryByRole("dialog")).not.toBeInTheDocument();

    // 4. Submit RAG question & verify clickable [1] pill & collapsible citations + modal reopen
    const ragInput = screen.getByPlaceholderText(/提问八股原理/);
    await user.type(ragInput, "WatchDog 怎么续期？");
    await user.click(screen.getByRole("button", { name: "提问" }));

    const pillBtn = await screen.findByRole("button", { name: "[1]" });
    expect(screen.getByRole("button", { name: /查看 1 处溯源依据/ })).toBeInTheDocument();
    await user.click(pillBtn);
    expect(await screen.findByRole("dialog")).toBeInTheDocument();
    await user.click(screen.getByRole("button", { name: "关闭弹窗" }));

    // 4. Switch to Wrong Question Book
    await user.click(screen.getByRole("button", { name: /我的错题复习本/ }));
    await waitFor(() => {
      expect(screen.getByText(/WatchDog 默认多久续期一次？/)).toBeInTheDocument();
      expect(screen.getByText(/52分/)).toBeInTheDocument();
    });
  });
});
