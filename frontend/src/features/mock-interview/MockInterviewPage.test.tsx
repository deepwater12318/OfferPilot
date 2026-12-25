/**
 * AI 模拟面试页（MockInterviewPage）前端测试：覆盖开启面试会话、TTS/STT 不可用优雅降级文字模式、低分作答沉淀错题、满分参考话术展开及生成复盘报告。
 *
 * Mock/Fixture 策略：
 * - 通过 vi.stubGlobal("fetch", ...) 模拟面试会话 CRUD、503 TTS 降级响应及 SSE 评估与追问流。
 */
import { render, screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { MemoryRouter } from "react-router-dom";
import { describe, expect, it, vi } from "vitest";
import { MockInterviewPage } from "./MockInterviewPage";
import { encodeWav16kMono, SentenceStreamSplitter } from "./voiceEngine";

// 构造测试用 SSE 响应流，按序推送评估、增量文本与结束事件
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

// 模拟面试页面测试集
describe("MockInterviewPage", () => {
  // 验证开启面试后在 TTS 返回 503 与浏览器无 Web Speech API 时降级提示、提交低分回答自动记入错题卡并查看参考话术，最终结束生成复盘报告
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
            type: "answer_recorded",
            turn: { ...sessionAfterTurn.transcript[1], score: null, weakness_note: "", ideal_answer: "" },
          },
          { type: "delta", content: "如果Redis超时不可用，你的架构怎么降级兜底？" },
          {
            type: "done",
            clean_reply: "如果Redis超时不可用，你的架构怎么降级兜底？",
            session: {
              ...sessionAfterTurn,
              overall_score: null,
              wrong_questions: [],
              transcript: [
                baseSession.transcript[0],
                { ...sessionAfterTurn.transcript[1], score: null, weakness_note: "", ideal_answer: "" },
                sessionAfterTurn.transcript[2],
              ],
            },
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

    // 3. Submit short answer -> recorded immediately without interrupting interview, follow-up arrives
    const draftBox = screen.getByPlaceholderText(/可语音转写或直接输入技术要点/);
    await user.type(draftBox, "我做过一点缓存。");
    await user.click(screen.getByRole("button", { name: "提交回答" }));

    await waitFor(() => {
      expect(screen.getByText("待完场统一评分")).toBeInTheDocument();
      expect(screen.getByText(/如果Redis超时不可用/)).toBeInTheDocument();
    });

    // 4. Finish session -> batch scores, wrong questions, ideal answer drawer & wrap-up report all appear
    await user.click(screen.getByRole("button", { name: /结束并生成复盘报告/ }));
    await waitFor(() => {
      expect(screen.getByText("综合 62 分")).toBeInTheDocument();
      expect(screen.getByText(/本场低分自动沉淀错题（1）/)).toBeInTheDocument();
      expect(screen.getByText(/模拟面试复盘报告（综合分：62 \/ 100）/)).toBeInTheDocument();
    });

    // Expand ideal answer drawer after session finishes
    await user.click(screen.getByRole("button", { name: /上一轮面试官满分参考话术/ }));
    expect(screen.getByText(/建议按背景-瓶颈-方案-量化结果四段式展开/)).toBeInTheDocument();
  });

  // 验证语音连麦开关、本地 SenseVoice 就绪徽标与面试官气泡重播按钮渲染
  it("renders voice call toggle, SenseVoice ready badge, and interviewer replay button", async () => {
    const fetchMock = vi.fn(async (input: RequestInfo | URL, init?: RequestInit) => {
      const url = String(input);
      const method = (init?.method ?? "GET").toUpperCase();
      if (url.endsWith("/api/interview/voice/status")) {
        return new Response(
          JSON.stringify({
            stt_provider: "local_sherpa",
            tts_provider: "edge_tts",
            tts_voice: "zh-CN-YunxiNeural",
            local_sherpa_installed: true,
            local_sherpa_model_ready: true,
            model_dir: "data/models/sherpa-onnx",
          }),
          { status: 200 }
        );
      }
      if (url.endsWith("/api/interview/sessions") && method === "POST") {
        return new Response(
          JSON.stringify({
            id: 99,
            resume_version_id: null,
            resume_version_name: "",
            job_posting_id: null,
            job_title: "",
            job_company: "",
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
                id: "q1",
                role: "interviewer",
                stage: "intro",
                content: "请做一个简短自我介绍。",
                duration_sec: 0,
                score: null,
                weakness_note: "",
                ideal_answer: "",
                matched_knowledge_item_id: null,
                matched_knowledge_title: "",
                created_at: "2026-12-23T08:00:00Z",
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
            created_at: "2026-12-23T08:00:00Z",
            updated_at: "2026-12-23T08:00:00Z",
          }),
          { status: 201 }
        );
      }
      if (url.endsWith("/api/interview/voice/tts")) {
        expect(new Headers(init?.headers).get("Content-Type")).toBe("application/json");
        return new Response(new Uint8Array([1, 2, 3]), {
          status: 200,
          headers: { "Content-Type": "audio/mpeg" },
        });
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
      return new Response("[]", { status: 200 });
    });
    vi.stubGlobal("fetch", fetchMock);
    const user = userEvent.setup();

    render(
      <MemoryRouter>
        <MockInterviewPage />
      </MemoryRouter>
    );

    await waitFor(() => {
      expect(screen.getByText("本地 SenseVoice 就绪")).toBeInTheDocument();
      expect(screen.getByRole("button", { name: /语音连麦：开/ })).toBeInTheDocument();
    });

    await user.click(screen.getByRole("button", { name: /开启新面/ }));
    await waitFor(() => {
      expect(screen.getByRole("button", { name: /重播/ })).toBeInTheDocument();
    });
  });

  // 验证流式按句切分器与 16kHz 单声道 WAV 编码头部结构
  it("splits streaming TTS sentences and encodes valid 16kHz mono RIFF/WAVE blob", async () => {
    const splitter = new SentenceStreamSplitter(10);
    const p1 = splitter.push("你好，欢迎参加今天的 Java ");
    const p2 = splitter.push("后端技术面试。请你先谈谈 Redis 缓存");
    const p3 = splitter.push("穿透、击穿和雪崩的差异？还有");
    const tail = splitter.flush();

    expect(p1).toEqual([]);
    expect(p2).toEqual(["你好，欢迎参加今天的 Java 后端技术面试。"]);
    expect(p3).toEqual(["请你先谈谈 Redis 缓存穿透、击穿和雪崩的差异？"]);
    expect(tail).toEqual(["还有"]);

    // 48kHz 4800 帧 -> 16kHz 1600 帧 -> 44 字节头 + 3200 字节 PCM = 3244 字节
    const fake48k = new Float32Array(4800);
    fake48k.fill(0.25);
    const wav = encodeWav16kMono([fake48k], 48000);
    expect(wav.type).toBe("audio/wav");
    expect(wav.size).toBe(44 + 1600 * 2);
    const buf = await new Promise<ArrayBuffer>((resolve, reject) => {
      const reader = new FileReader();
      reader.onload = () => resolve(reader.result as ArrayBuffer);
      reader.onerror = () => reject(reader.error);
      reader.readAsArrayBuffer(wav);
    });
    const bytes = new Uint8Array(buf);
    expect(String.fromCharCode(...bytes.slice(0, 4))).toBe("RIFF");
    expect(String.fromCharCode(...bytes.slice(8, 12))).toBe("WAVE");
    const view = new DataView(bytes.buffer);
    expect(view.getUint32(24, true)).toBe(16000);
    expect(view.getUint16(22, true)).toBe(1);
    expect(view.getUint16(34, true)).toBe(16);
  });
});
