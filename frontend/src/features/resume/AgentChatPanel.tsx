/**
 * 简历 Agent 流式对话面板（右侧下方蓝色面板）。
 * 自动携带当前选中段落、完整简历上下文与关联 JD，通过 SSE 流式输出 AI 分析，
 * 并在收到 `diff_proposal` 事件时通知父组件弹出红绿对比改写提案。
 */
import { useEffect, useRef, useState } from "react";
import { streamResumeAgentChat } from "./api";
import type { DiffProposal } from "./types";

interface Message {
  role: "user" | "assistant";
  content: string;
}

type QuickActionId = "star_quantify" | "match_jd" | "concise_one_page" | "interviewer_critique";

/** 一键快捷改写指令预设 */
const QUICK_ACTIONS: ReadonlyArray<{ id: QuickActionId; label: string; prompt: string }> = [
  { id: "star_quantify", label: "STAR法则量化", prompt: "请按 STAR 法则量化改写选中段落，突出核心技术方案与可量化收益。" },
  { id: "match_jd", label: "贴合JD补关键词", prompt: "请结合当前绑定的目标 JD，自然补齐缺失的关键技术关键词。" },
  { id: "concise_one_page", label: "精简防超页", prompt: "请在不丢失技术深度的前提下压缩字数，防止简历超出单页。" },
  { id: "interviewer_critique", label: "面试官视角挑刺", prompt: "请用大厂资深面试官视角指出这段的薄弱点，并给出更具工程说服力的改写版。" },
];

interface Props {
  versionId: number;
  selectedBlockId: string | null;
  selectedText: string;
  boundJobId: number | null;
  onProposalReceived: (proposal: DiffProposal) => void;
}

/** 简历精修 Agent 对话面板组件 */
export function AgentChatPanel({
  versionId,
  selectedBlockId,
  selectedText,
  boundJobId,
  onProposalReceived,
}: Props) {
  const [messages, setMessages] = useState<Message[]>([]);
  const [input, setInput] = useState("");
  const [streaming, setStreaming] = useState(false);

  // 请求序号与 AbortController 用于在切换段落或组件卸载时中止过期的 SSE 请求，防止串流覆盖 UI
  const requestSeqRef = useRef(0);
  const activeBlockRef = useRef<string | null>(selectedBlockId);
  const abortControllerRef = useRef<AbortController | null>(null);

  useEffect(() => {
    activeBlockRef.current = selectedBlockId;
    requestSeqRef.current += 1;
    if (abortControllerRef.current) {
      abortControllerRef.current.abort();
      abortControllerRef.current = null;
    }
    setStreaming(false);

    return () => {
      requestSeqRef.current += 1;
      if (abortControllerRef.current) {
        abortControllerRef.current.abort();
        abortControllerRef.current = null;
      }
    };
  }, [selectedBlockId]);

  /** 发送自定义或快捷指令，并消费后端 SSE 增量文本与 Diff 提案 */
  async function sendInstruction(instruction: string, quickAction?: QuickActionId) {
    if (!selectedBlockId || !selectedText.trim() || !instruction.trim() || streaming) return;
    const reqSeq = ++requestSeqRef.current;
    const reqBlockId = selectedBlockId;
    const controller = new AbortController();
    abortControllerRef.current = controller;

    // 校验当前回调是否仍属于最新发起且同段落的请求
    const isStale = () => reqSeq !== requestSeqRef.current || activeBlockRef.current !== reqBlockId;

    setMessages((prev) => [...prev, { role: "user", content: instruction }, { role: "assistant", content: "" }]);
    setInput("");
    setStreaming(true);

    let acc = "";
    try {
      await streamResumeAgentChat(
        versionId,
        {
          selected_block_id: reqBlockId,
          selected_text: selectedText,
          instruction,
          quick_action: quickAction,
          job_posting_id: boundJobId,
        },
        {
          onDelta: (chunk) => {
            if (isStale()) return;
            acc += chunk;
            setMessages((prev) => {
              const copy = [...prev];
              copy[copy.length - 1] = { role: "assistant", content: acc };
              return copy;
            });
          },
          onProposal: (proposal) => {
            if (isStale()) return;
            // 将结构化改写提案上抛给工作台，驱动上方 Diff 面板弹出红绿对比视图
            onProposalReceived(proposal);
          },
          onDone: (cleanReply) => {
            if (isStale()) return;
            setMessages((prev) => {
              const copy = [...prev];
              copy[copy.length - 1] = { role: "assistant", content: cleanReply || acc };
              return copy;
            });
            setStreaming(false);
          },
          onError: (message, partial) => {
            if (isStale()) return;
            // 若发生异常中断，尽量保留已生成的部分内容并给出友好提示
            const kept = partial && partial.length > acc.length ? partial : acc || partial || "";
            setMessages((prev) => {
              const copy = [...prev];
              copy[copy.length - 1] = {
                role: "assistant",
                content: `${kept ? kept + "\n\n" : ""}⚠ 流式中断：${message}（已保留部分生成内容，可重试或前往设置页切换模型）`,
              };
              return copy;
            });
            setStreaming(false);
          },
        },
        { signal: controller.signal }
      );
    } finally {
      if (reqSeq === requestSeqRef.current) {
        setStreaming(false);
        if (abortControllerRef.current === controller) {
          abortControllerRef.current = null;
        }
      }
    }
  }

  return (
    <section className="flex flex-col overflow-hidden rounded-xl border-2 border-sky-300 bg-white">
      {/* 顶部标题与上下文说明 */}
      <div className="flex items-center justify-between border-b border-sky-100 bg-sky-50/70 px-4 py-2.5">
        <span className="rounded-md bg-sky-500 px-2.5 py-0.5 text-xs font-bold text-white">
          简历 Agent 对话
        </span>
        <span className="text-xs text-slate-500">自动附带选中段落 + 全文 + 关联 JD</span>
      </div>

      {/* 快捷改写指令按钮区 */}
      <div className="flex flex-wrap gap-1.5 border-b border-slate-100 px-3 py-2">
        {QUICK_ACTIONS.map((qa) => (
          <button
            key={qa.id}
            type="button"
            disabled={!selectedBlockId || streaming}
            onClick={() => void sendInstruction(qa.prompt, qa.id)}
            className="rounded-md border border-indigo-200 bg-indigo-50/70 px-2.5 py-1 text-xs font-semibold text-indigo-700 hover:bg-indigo-100 disabled:opacity-40"
          >
            {qa.label}
          </button>
        ))}
      </div>

      {/* 对话消息流列表 */}
      <div className="flex-1 space-y-2.5 overflow-auto p-3 text-sm">
        {messages.length === 0 ? (
          <div className="text-xs text-slate-400">
            选中左侧段落后，点击上方快捷指令或在下方输入修改需求即可生成 Diff 提案。
          </div>
        ) : (
          messages.map((m, idx) => (
            <div
              key={idx}
              className={`max-w-[90%] whitespace-pre-wrap rounded-xl px-3 py-2 text-xs leading-relaxed ${
                m.role === "user"
                  ? "ml-auto bg-indigo-600 text-white"
                  : "border border-slate-200 bg-slate-100 text-slate-800"
              }`}
            >
              {m.content || (streaming ? "正在思考并生成 Diff 提案..." : "")}
            </div>
          ))
        )}
      </div>

      {/* 底部自由提问输入框 */}
      <form
        onSubmit={(e) => {
          e.preventDefault();
          void sendInstruction(input);
        }}
        className="flex gap-2 border-t border-slate-100 bg-slate-50 p-2.5"
      >
        <input
          value={input}
          onChange={(e) => setInput(e.target.value)}
          disabled={!selectedBlockId || streaming}
          placeholder={selectedBlockId ? "输入修改要求，如：突出高并发数据..." : "先在左侧选中一段文字"}
          className="flex-1 rounded-lg border border-slate-300 bg-white px-3 py-1.5 text-xs focus:border-indigo-500 focus:outline-none"
        />
        <button
          type="submit"
          disabled={!selectedBlockId || streaming || !input.trim()}
          className="rounded-lg bg-sky-600 px-3.5 py-1.5 text-xs font-bold text-white hover:bg-sky-700 disabled:opacity-40"
        >
          发送
        </button>
      </form>
    </section>
  );
}
