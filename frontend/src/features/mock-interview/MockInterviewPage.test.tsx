import { render, screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { MemoryRouter } from "react-router-dom";
import { describe, expect, it, vi } from "vitest";
import { MockInterviewPage } from "./MockInterviewPage";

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

describe("MockInterviewPage", () => {
  it("starts session, degrades gracefully when TTS/STT unavailable, logs <70 wrong question, and finishes", async () => {
    const baseSession = {
      id: 42,
      resume_version_id: 5,
      resume_version_name: "Java-AI后端版",
      job_posting_id: 10,
      job_title: "后端工程师",
      job_company: "字节跳动",
      focus_knowledge_item_id: null,
      focus_knowledge_title: "",
      track: "java_backend",
      mode: "mixed",
      style: "strict_bytedance",
      current_stage: "intro",
      status: "active",
      turn_count: 1,
      transcript: [
        {
          id: "t1",
          role: "interviewer",
          stage: "intro",
          content: "你好！请先做一个 1 分钟的自我介绍与项目说明。",
          duration_sec: 0,
          score: null,
          weakness_note: "",
          ideal_answer: "",
          matched_knowledge_item_id: null,
          matched_knowledge_title: "",
          created_at: "2026-11-26T10:00:00Z",
        },
      ],
      scores: {
        project_depth: 0,
        fundamentals: 0,
        system_design: 0,
        ai_engineering: 0,
        communication: 0,
      },
      overall_score: null,
      summary_md: "",
      wrong_questions: [],
      created_at: "2026-11-26T10:00:00Z",
      updated_at: "2026-11-26T10:00:00Z",
    };

    const sessionAfterTurn = {
      ...baseSession,
      current_stage: "resume_deep_dive",
      turn_count: 3,
      overall_score: 62,
      scores: {
        project_depth: 60,
        fundamentals: 62,
        system_design: 0,
        ai_engineering: 0,
        communication: 64,
      },
      transcript: [
        ...baseSession.transcript,
        {
          id: "t2",
          role: "candidate",
          stage: "intro",
          content: "我做过一点缓存。",
          duration_sec: 12,
          score: 62,
          weakness_note: "缺少高并发量化 QPS 与异常降级兜底参数",
          ideal_answer: "建议按背景-瓶颈-方案-量化结果四段式展开。",
          matched_knowledge_item_id: 1,
          matched_knowledge_title: "Redis 缓存架构",
          created_at: "2026-11-26T10:01:00Z",
        },
        {
          id: "t3",
          role: "interviewer",
          stage: "resume_deep_dive",
          content: "如果Redis超时不可用，你的架构怎么降级兜底？",
          duration_sec: 0,
          score: null,
          weakness_note: "",
          ideal_answer: "",
          matched_knowledge_item_id: null,
          matched_knowledge_title: "",
          created_at: "2026-11-26T10:01:05Z",
        },
      ],
      wrong_questions: [
        {
          id: 91,
          knowledge_item_id: 1,
          session_id: 42,
          title: "Redis 缓存架构",
          track: "java_backend",
          category: "Redis 缓存与分布式",
          question_text: "你好！请先做一个 1 分钟的自我介绍与项目说明。",
          user_answer: "我做过一点缓存。",
          ideal_answer: "建议按背景-瓶颈-方案-量化结果四段式展开。",
          weakness_note: "缺少高并发量化 QPS 与异常降级兜底参数",
          score: 62,
          review_count: 0,
          resolved: false,
          created_at: "2026-11-26T10:01:00Z",
          updated_at: "2026-11-26T10:01:00Z",
        },
      ],
    };

    const finishedSession = {
      ...sessionAfterTurn,
      current_stage: "wrap_up",
      status: "completed",
      summary_md: "## 模拟面试复盘报告（综合分：62 / 100）\n建议巩固 Redis 高可用降级。",
    };

    const fetchMock = vi.fn(async (input: RequestInfo | URL, init?: RequestInit) => {
      const url = String(input);
      const method = (init?.method ?? "GET").toUpperCase();

      if (url.endsWith("/api/resume/versions")) {
        return new Response(JSON.stringify([{ id: 5, version_name: "Java-AI后端版" }]), { status: 200 });
      }
      if (url.endsWith("/api/core/jobs")) {
        return new Response(
          JSON.stringify([
            {
              id: 10,
              source: "manual",
              external_job_id: null,
              company: "字节跳动",
              title: "后端工程师",
              salary_range: "30-45K",
              city: "北京",
              hr_name: "",
              hr_active_text: "",
              jd_text: "Java + Redis",
              track: "java_backend",
              match_score: 85,
              missing_keywords: [],
              url: "",
              created_at: "2026-11-26T09:00:00Z",
            },
          ]),
          { status: 200 }
        );
      }
      if (url.startsWith("/api/interview/knowledge")) {
        return new Response(
          JSON.stringify({
            items: [],
            total: 0,
            categories: [],
            high_star_count: 0,
            mid_star_count: 0,
            unmastered_count: 0,
            wrong_question_count: 0,
          }),
          { status: 200 }
        );
      }
      if (url.startsWith("/api/interview/sessions") && !url.includes("/42") && method === "GET") {
        return new Response(JSON.stringify([]), { status: 200 });
      }
      if (url.endsWith("/api/interview/sessions") && method === "POST") {
        return new Response(JSON.stringify(baseSession), { status: 201 });
      }
      if (url.endsWith("/api/interview/voice/tts") && method === "POST") {
        return new Response(
          JSON.stringify({ detail: "Edge-TTS 语音合成失败，已降级文字模式" }),
          { status: 503 }
        );
      }
      if (url.endsWith("/api/interview/sessions/42/turn") && method === "POST") {
        return sseResponse([
          {
            type: "evaluation",
            turn: sessionAfterTurn.transcript[1],
            scores: sessionAfterTurn.scores,
            overall_score: 62,
          },
          { type: "delta", content: "如果Redis超时不可用，你的架构怎么降级兜底？" },
          {
            type: "done",
            clean_reply: "如果Redis超时不可用，你的架构怎么降级兜底？",
            session: sessionAfterTurn,
          },
        ]);
      }
      if (url.endsWith("/api/interview/sessions/42/finish") && method === "POST") {
        return new Response(JSON.stringify(finishedSession), { status: 200 });
      }
      return new Response("{}", { status: 200 });
    });

    vi.stubGlobal("fetch", fetchMock);
    const user = userEvent.setup();

    render(
      <MemoryRouter>
        <MockInterviewPage />
      </MemoryRouter>
    );

    // 1. Start mock interview session
    await user.click(screen.getByRole("button", { name: /开启新面/ }));

    await waitFor(() => {
      expect(screen.getByText(/请先做一个 1 分钟的自我介绍与项目说明/)).toBeInTheDocument();
      // Graceful TTS fallback banner appears cleanly when /voice/tts returns 503
      expect(screen.getByText(/TTS 播报已自动降级为纯文字阅读/)).toBeInTheDocument();
    });

    // 2. Click mic button in jsdom (no Web Speech API) -> shows keyboard fallback notice cleanly
    await user.click(screen.getByRole("button", { name: /语音\/文本作答/ }));
    expect(screen.getByText(/当前浏览器不支持 Web Speech/)).toBeInTheDocument();

    // 3. Submit short answer -> receives evaluation score <70 + wrong question card + ideal answer drawer
    const draftBox = screen.getByPlaceholderText(/可语音转写或直接输入技术要点/);
    await user.type(draftBox, "我做过一点缓存。");
    await user.click(screen.getByRole("button", { name: "提交回答" }));

    await waitFor(() => {
      expect(screen.getByText("综合 62 分")).toBeInTheDocument();
      expect(screen.getByText(/本场低分自动沉淀错题（1）/)).toBeInTheDocument();
      expect(screen.getByText(/如果Redis超时不可用/)).toBeInTheDocument();
    });

    // Expand ideal answer drawer
    await user.click(screen.getByRole("button", { name: /上一轮面试官满分参考话术/ }));
    expect(screen.getByText(/建议按背景-瓶颈-方案-量化结果四段式展开/)).toBeInTheDocument();

    // 4. Finish session & verify wrap-up report
    await user.click(screen.getByRole("button", { name: /结束并生成复盘报告/ }));
    await waitFor(() => {
      expect(screen.getByText(/模拟面试复盘报告（综合分：62 \/ 100）/)).toBeInTheDocument();
    });
  });
});
