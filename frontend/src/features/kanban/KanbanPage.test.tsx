/**
 * 投递进展看板页（KanbanPage）前端测试：覆盖转化漏斗渲染、阶段流转、待补发长图标记、手动录入官网/内推投递、弹窗删除确认及各类接口错误兜底。
 *
 * Mock/Fixture 策略：
 * - 通过 vi.stubGlobal("fetch", ...) 维护内存级 boardState 模拟看板增删改查，使用 MemoryRouter 校验深链跳转地址。
 */
import { render, screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { MemoryRouter } from "react-router-dom";
import { afterEach, describe, expect, it, vi } from "vitest";
import { KanbanPage } from "./KanbanPage";

const INITIAL_BOARD = {
  funnel: {
    total: 2,
    to_filter: 0,
    greeted: 1,
    chatting: 0,
    interviewing: 1,
    offer: 0,
    reply_rate: 50.0,
    interview_rate: 50.0,
    offer_rate: 0.0,
  },
  items: [
    {
      id: 101,
      job_posting_id: 11,
      resume_version_id: 5,
      resume_version_name: "Java 高并发版",
      stage: "greeted",
      greeting_sent: "您好，期待沟通",
      image_status: "pending_hr_reply",
      interview_time: "",
      review_notes: "",
      updated_at: "2026-11-24T12:00:00Z",
      source: "boss",
      external_job_id: "boss-101",
      company: "字节跳动",
      title: "Java 后端工程师",
      salary_range: "30-50K",
      city: "北京",
      hr_name: "张女士",
      hr_active_text: "刚刚活跃",
      jd_text: "精通 Java 与 Redis",
      track: "java_backend",
      match_score: 88,
      missing_keywords: ["Kafka"],
      url: "",
    },
    {
      id: 102,
      job_posting_id: 12,
      resume_version_id: 5,
      resume_version_name: "Java 高并发版",
      stage: "interviewing",
      greeting_sent: "",
      image_status: "sent",
      interview_time: "2026-11-28 15:00",
      review_notes: "一面重点复盘",
      updated_at: "2026-11-24T13:00:00Z",
      source: "referral",
      external_job_id: null,
      company: "蚂蚁集团",
      title: "AI 应用工程师",
      salary_range: "35-55K",
      city: "杭州",
      hr_name: "",
      hr_active_text: "",
      jd_text: "RAG + Agent",
      track: "ai_app",
      match_score: 92,
      missing_keywords: [],
      url: "",
    },
  ],
};

afterEach(() => {
  vi.unstubAllGlobals();
});

// 投递看板页面测试集
describe("KanbanPage", () => {
  // 验证漏斗指标、定向改简历与模拟面深链、下拉切换阶段、标为已补发长图及手动录入新投递卡片全流程
  it("renders conversion funnel, moves stage, marks pending image sent, and creates manual official referral", async () => {
    let boardState = structuredClone(INITIAL_BOARD);

    const fetchMock = vi.fn(async (input: RequestInfo | URL, init?: RequestInit) => {
      const url = String(input);
      const method = (init?.method ?? "GET").toUpperCase();
      if (url.startsWith("/api/kanban/board") && method === "GET") {
        return new Response(JSON.stringify(boardState), { status: 200 });
      }
      if (url.endsWith("/api/resume/versions")) {
        return new Response(JSON.stringify([{ id: 5, version_name: "Java 高并发版" }]), { status: 200 });
      }
      if (url.endsWith("/api/kanban/applications/101") && method === "PATCH") {
        const body = JSON.parse(init?.body as string) as Record<string, unknown>;
        boardState = {
          ...boardState,
          items: boardState.items.map((item) =>
            item.id === 101 ? { ...item, ...body } : item
          ),
        };
        return new Response(JSON.stringify(boardState.items[0]), { status: 200 });
      }
      if (url.endsWith("/api/kanban/applications") && method === "POST") {
        const body = JSON.parse(init?.body as string) as Record<string, unknown>;
        const created = {
          ...INITIAL_BOARD.items[0],
          id: 103,
          job_posting_id: 13,
          source: String(body.source ?? "official"),
          company: String(body.company ?? ""),
          title: String(body.title ?? ""),
          stage: String(body.stage ?? "greeted"),
        };
        boardState = { ...boardState, items: [created, ...boardState.items] };
        return new Response(JSON.stringify(created), { status: 201 });
      }
      return new Response("{}", { status: 200 });
    });
    vi.stubGlobal("fetch", fetchMock);

    render(
      <MemoryRouter>
        <KanbanPage />
      </MemoryRouter>
    );

    await waitFor(() => expect(screen.getByText("字节跳动")).toBeInTheDocument());
    expect(screen.getByText("蚂蚁集团")).toBeInTheDocument();
    expect(screen.getByText("回复率 50%")).toBeInTheDocument();
    expect(screen.getByText("待HR回复补发")).toBeInTheDocument();

    // Verify deep links to Resume Studio & Interview
    expect(screen.getAllByRole("link", { name: "定向改简历" })[0]).toHaveAttribute(
      "href",
      "/resume?jobId=11"
    );
    expect(screen.getAllByRole("link", { name: "发起模拟面" })[0]).toHaveAttribute(
      "href",
      "/interview?jobId=11"
    );

    // Move stage via accessible stage selector
    await userEvent.selectOptions(screen.getByLabelText("切换阶段 字节跳动"), "chatting");
    await waitFor(() =>
      expect(screen.getByLabelText("切换阶段 字节跳动")).toHaveValue("chatting")
    );

    // Mark pending HR reply image as sent
    await userEvent.click(screen.getByRole("button", { name: "标为已补发长图" }));
    await waitFor(() =>
      expect(screen.queryByRole("button", { name: "标为已补发长图" })).not.toBeInTheDocument()
    );

    // Add manual official application via modal
    await userEvent.click(screen.getByRole("button", { name: "+ 手动录入官网/内推" }));
    await userEvent.type(screen.getByPlaceholderText(/公司名称/), "腾讯云");
    await userEvent.type(screen.getByPlaceholderText(/岗位名称/), "后端研发");
    await userEvent.click(screen.getByRole("button", { name: "保存到看板" }));

    await waitFor(() => expect(screen.getByText("腾讯云")).toBeInTheDocument());
  });

  // 验证移动阶段、创建投递及编辑弹窗内二次确认删除失败时展示错误提示且不崩溃，重试删除可正常移除卡片
  it("deletes an application via modal confirmation and surfaces move/modal errors without unhandled rejections", async () => {
    let boardState = structuredClone(INITIAL_BOARD);
    let failNextPatch = true;
    let failNextDelete = true;
    let failNextCreate = true;

    const fetchMock = vi.fn(async (input: RequestInfo | URL, init?: RequestInit) => {
      const url = String(input);
      const method = (init?.method ?? "GET").toUpperCase();
      if (url.startsWith("/api/kanban/board") && method === "GET") {
        return new Response(JSON.stringify(boardState), { status: 200 });
      }
      if (url.endsWith("/api/resume/versions")) {
        return new Response(JSON.stringify([{ id: 5, version_name: "Java 高并发版" }]), { status: 200 });
      }
      if (url.endsWith("/api/kanban/applications/101") && method === "PATCH") {
        if (failNextPatch) {
          failNextPatch = false;
          return new Response(JSON.stringify({ detail: "阶段变更服务暂不可用" }), { status: 500 });
        }
        return new Response(JSON.stringify(boardState.items[0]), { status: 200 });
      }
      if (url.endsWith("/api/kanban/applications") && method === "POST") {
        if (failNextCreate) {
          failNextCreate = false;
          return new Response(JSON.stringify({ detail: "公司与岗位不能为空" }), { status: 422 });
        }
        return new Response(JSON.stringify(boardState.items[0]), { status: 201 });
      }
      if (url.endsWith("/api/kanban/applications/102") && method === "DELETE") {
        if (failNextDelete) {
          failNextDelete = false;
          return new Response(JSON.stringify({ detail: "删除权限受限" }), { status: 403 });
        }
        boardState = {
          ...boardState,
          items: boardState.items.filter((item) => item.id !== 102),
        };
        return new Response(null, { status: 204 });
      }
      return new Response("{}", { status: 200 });
    });
    vi.stubGlobal("fetch", fetchMock);

    render(
      <MemoryRouter>
        <KanbanPage />
      </MemoryRouter>
    );

    await waitFor(() => expect(screen.getByText("字节跳动")).toBeInTheDocument());

    // Stage move failure displays banner
    await userEvent.selectOptions(screen.getByLabelText("切换阶段 字节跳动"), "offer");
    await waitFor(() =>
      expect(screen.getByText(/移动阶段失败：阶段变更服务暂不可用/)).toBeInTheDocument()
    );

    // Create failure keeps modal open and shows error inside modal
    await userEvent.click(screen.getByRole("button", { name: "+ 手动录入官网/内推" }));
    await userEvent.type(screen.getByPlaceholderText(/公司名称/), "美团");
    await userEvent.type(screen.getByPlaceholderText(/岗位名称/), "服务端开发");
    await userEvent.click(screen.getByRole("button", { name: "保存到看板" }));
    await waitFor(() =>
      expect(screen.getByText(/保存失败：公司与岗位不能为空/)).toBeInTheDocument()
    );
    await userEvent.click(screen.getByRole("button", { name: "取消" }));

    // Edit modal: delete failure shows error, then retry delete removes card
    const editButtons = screen.getAllByRole("button", { name: "编辑笔记" });
    await userEvent.click(editButtons[1]);
    await waitFor(() =>
      expect(screen.getByText(/编辑投递档案 · 蚂蚁集团/)).toBeInTheDocument()
    );

    await userEvent.click(screen.getByRole("button", { name: "删除记录" }));
    await userEvent.click(screen.getByRole("button", { name: "确认删除" }));
    await waitFor(() =>
      expect(screen.getByText(/删除失败：删除权限受限/)).toBeInTheDocument()
    );
    expect(screen.getByText("蚂蚁集团")).toBeInTheDocument();

    // Retry delete succeeds and closes modal
    await userEvent.click(screen.getByRole("button", { name: "删除记录" }));
    await userEvent.click(screen.getByRole("button", { name: "确认删除" }));
    await waitFor(() => expect(screen.queryByText("蚂蚁集团")).not.toBeInTheDocument());
  });
});
