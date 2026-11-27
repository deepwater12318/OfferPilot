import { useEffect, useState } from "react";
import {
  BookmarkPlus,
  ChevronDown,
  ChevronUp,
  Cpu,
  MessageSquare,
  Mic,
  Send,
  Sparkles,
  Square,
} from "lucide-react";
import { formatErrorMessage } from "../../shared/api";
import { createWrongQuestion, fetchRagStatus, streamRagChat } from "./api";
import { MarkdownView } from "./MarkdownView";
import type { KnowledgeTrack, RagChatMessage, RagChunkHit, RagStatus } from "./types";

interface RagChatPanelProps {
  trackFilter: "all" | KnowledgeTrack;
  onJumpToKnowledgeItem: (knowledgeItemId: number) => void;
  onStartMockWithItem: (knowledgeItemId: number | null) => void;
  onWrongQuestionAdded: () => void;
  onNotify: (msg: string) => void;
}

export function RagChatPanel({
  trackFilter,
  onJumpToKnowledgeItem,
  onStartMockWithItem,
  onWrongQuestionAdded,
  onNotify,
}: RagChatPanelProps) {
  const [messages, setMessages] = useState<RagChatMessage[]>([]);
  const [input, setInput] = useState("");
  const [streaming, setStreaming] = useState(false);
  const [abortCtrl, setAbortCtrl] = useState<AbortController | null>(null);
  const [openCitationMsgIds, setOpenCitationMsgIds] = useState<Record<string, boolean>>({});
  const [expandedHitIds, setExpandedHitIds] = useState<Record<number, boolean>>({});
  const [ragStatus, setRagStatus] = useState<RagStatus | null>(null);
  const [error, setError] = useState("");

  useEffect(() => {
    fetchRagStatus()
      .then((s) => setRagStatus(s))
      .catch(() => {
        // optional status badge
      });
  }, []);

  const sendQuery = async (customQuery?: string) => {
    const query = (customQuery ?? input).trim();
    if (!query || streaming) return;
    setError("");
    if (!customQuery) setInput("");

    const userMsg: RagChatMessage = {
      id: `u-${Date.now()}`,
      role: "user",
      content: query,
      citations: [],
    };
    const assistantId = `a-${Date.now()}`;
    const historyPayload = messages.slice(-6).map((m) => ({ role: m.role, content: m.content }));

    setMessages((prev) => [
      ...prev,
      userMsg,
      { id: assistantId, role: "assistant", content: "", citations: [] },
    ]);
    setStreaming(true);

    const ctrl = new AbortController();
    setAbortCtrl(ctrl);
    let latestCitations: RagChunkHit[] = [];

    try {
      await streamRagChat(
        {
          query,
          track: trackFilter,
          history: historyPayload,
          top_k: 5,
        },
        {
          onCitations: (citations) => {
            latestCitations = citations;
            setMessages((prev) =>
              prev.map((m) => (m.id === assistantId ? { ...m, citations } : m))
            );
          },
          onDelta: (delta) => {
            setMessages((prev) =>
              prev.map((m) => (m.id === assistantId ? { ...m, content: m.content + delta } : m))
            );
          },
          onDone: (evt) => {
            setMessages((prev) =>
              prev.map((m) =>
                m.id === assistantId
                  ? {
                      ...m,
                      content: evt.clean_reply || m.content,
                      citations: evt.citations.length > 0 ? evt.citations : latestCitations,
                      usedFallback: evt.used_fallback,
                    }
                  : m
              )
            );
          },
          onError: (msg) => setError(msg),
        },
        ctrl.signal
      );
    } catch (err) {
      if ((err as Error).name !== "AbortError") {
        setError(formatErrorMessage(err));
      }
    } finally {
      setStreaming(false);
      setAbortCtrl(null);
    }
  };

  const handleSaveWrongQuestion = async (msg: RagChatMessage, queryHint: string) => {
    const firstHit = msg.citations[0];
    try {
      await createWrongQuestion({
        knowledge_item_id: firstHit?.knowledge_item_id ?? null,
        title: firstHit?.title || queryHint.slice(0, 60) || "RAG 重点追问沉淀",
        track:
          (firstHit?.track as KnowledgeTrack) ||
          (trackFilter === "all" ? "java_backend" : trackFilter),
        category: firstHit?.category || "RAG 问答薄弱点",
        question_text: queryHint || firstHit?.title || "技术知识点复盘",
        ideal_answer: msg.content.slice(0, 1200),
        weakness_note: "从知识库 RAG 问答主动收入错题复习本",
      });
      onWrongQuestionAdded();
      onNotify("已收入错题复习本");
    } catch (err) {
      setError(formatErrorMessage(err));
    }
  };

  const shortEmbModel = ragStatus?.embedding_model.split("/").pop() ?? "bge-small-zh-v1.5";
  const engineLabel = ragStatus
    ? `${ragStatus.embedding_engine === "openai_api" ? "API" : "ONNX"} · ${shortEmbModel}${
        ragStatus.rerank_enabled ? " + Rerank" : ""
      }`
    : "LanceDB + FTS5 + Cross-Encoder Rerank";

  return (
    <aside className="flex h-full flex-col rounded-2xl border border-slate-200 bg-white shadow-sm">
      <div className="flex items-center justify-between gap-2 border-b border-slate-100 px-4 py-3">
        <div className="min-w-0">
          <div className="flex items-center gap-1.5 text-sm font-bold text-slate-900">
            <Sparkles className="h-4 w-4 shrink-0 text-indigo-600" />
            知识库 RAG 精准问答
          </div>
          <p className="mt-0.5 flex items-center gap-1 truncate text-[11px] text-slate-500" title={engineLabel}>
            <Cpu className="h-3 w-3 shrink-0 text-emerald-600" />
            <span className="truncate">{engineLabel}</span>
          </p>
        </div>
        <span className="shrink-0 rounded-full bg-indigo-50 px-2.5 py-0.5 text-[11px] font-semibold text-indigo-700">
          {trackFilter === "all" ? "全库" : trackFilter === "ai_app" ? "AI/RAG" : "Java后端"}
        </span>
      </div>

      <div className="flex-1 space-y-4 overflow-y-auto p-4">
        {messages.length === 0 ? (
          <div className="rounded-xl border border-dashed border-slate-200 bg-gradient-to-br from-slate-50 to-indigo-50/40 p-4 text-xs text-slate-600">
            <div className="font-bold text-slate-800">直接提问，直出标准答案（语义向量 + BM25 + Cross-Encoder 重排）：</div>
            <div className="mt-2.5 flex flex-wrap gap-2">
              {[
                "Redis 分布式锁 WatchDog 怎么续期，主从切换丢锁怎么办？",
                "MySQL MVCC ReadView 与间隙锁如何防止幻读？",
                "RAG Hybrid 检索 + RRF 融合和 Parent-Child 怎么做？",
              ].map((sample) => (
                <button
                  key={sample}
                  type="button"
                  onClick={() => void sendQuery(sample)}
                  className="rounded-xl border border-slate-200 bg-white px-3 py-2 text-left text-[11px] font-medium text-slate-700 shadow-sm transition hover:border-indigo-300 hover:bg-indigo-50/50"
                >
                  {sample}
                </button>
              ))}
            </div>
          </div>
        ) : (
          messages.map((msg, idx) => {
            const prevUser = idx > 0 ? messages[idx - 1]?.content : "";
            const citationsOpen = Boolean(openCitationMsgIds[msg.id]);
            return (
              <div key={msg.id} className={msg.role === "user" ? "flex justify-end" : "space-y-2"}>
                {msg.role === "user" ? (
                  <div className="max-w-[88%] rounded-2xl rounded-br-sm bg-indigo-600 px-3.5 py-2.5 text-xs leading-relaxed text-white shadow-sm">
                    {msg.content}
                  </div>
                ) : (
                  <div className="rounded-2xl border border-slate-200 bg-white p-4 text-xs leading-relaxed text-slate-800 shadow-sm">
                    <div className="mb-2 flex items-center justify-between border-b border-slate-100 pb-2 text-[11px]">
                      <span className="flex items-center gap-1.5 font-bold text-indigo-700">
                        <MessageSquare className="h-3.5 w-3.5" />
                        标准答案精讲
                      </span>
                      {msg.usedFallback && (
                        <span className="rounded-full bg-slate-100 px-2 py-0.5 text-[10px] font-medium text-slate-600">
                          大模型未连接 · 本地高准标准答案
                        </span>
                      )}
                    </div>

                    {msg.content ? (
                      <MarkdownView
                        content={msg.content}
                        compact
                        onCitationClick={(num) => {
                          const target = msg.citations[num - 1];
                          if (target) {
                            onJumpToKnowledgeItem(target.knowledge_item_id);
                          }
                        }}
                      />
                    ) : (
                      <div className="py-2 text-xs text-slate-500">
                        正在执行 ONNX 语义向量 + FTS5 混合检索并经 Cross-Encoder 精排...
                      </div>
                    )}

                    {msg.citations.length > 0 && (
                      <div className="mt-3 border-t border-slate-100 pt-2">
                        <button
                          type="button"
                          onClick={() =>
                            setOpenCitationMsgIds((prev) => ({
                              ...prev,
                              [msg.id]: !prev[msg.id],
                            }))
                          }
                          className="inline-flex items-center gap-1 rounded-lg bg-slate-50 px-2.5 py-1 text-[11px] font-semibold text-slate-600 hover:bg-slate-100 hover:text-indigo-700"
                        >
                          {citationsOpen ? (
                            <ChevronUp className="h-3.5 w-3.5" />
                          ) : (
                            <ChevronDown className="h-3.5 w-3.5" />
                          )}
                          {citationsOpen
                            ? "收起溯源依据"
                            : `查看 ${msg.citations.length} 处溯源依据${
                                msg.citations[0]?.rerank_score !== null &&
                                msg.citations[0]?.rerank_score !== undefined
                                  ? "（已 Rerank 精排）"
                                  : ""
                              }`}
                        </button>

                        {citationsOpen && (
                          <div className="mt-2 space-y-1.5">
                            {msg.citations.map((hit, hitIdx) => {
                              const expanded = Boolean(expandedHitIds[hit.chunk_id]);
                              return (
                                <div
                                  key={hit.chunk_id}
                                  className="rounded-lg border border-slate-200 bg-slate-50/70 px-2.5 py-2"
                                >
                                  <div className="flex items-center justify-between gap-2">
                                    <button
                                      type="button"
                                      onClick={() => onJumpToKnowledgeItem(hit.knowledge_item_id)}
                                      className="truncate text-left text-[11px] font-semibold text-indigo-700 hover:underline"
                                    >
                                      [{hitIdx + 1}] {hit.title} · {hit.heading_path}
                                    </button>
                                    <div className="flex shrink-0 items-center gap-1.5 text-[10px]">
                                      {hit.rerank_score !== null && hit.rerank_score !== undefined && (
                                        <span className="rounded bg-emerald-100 px-1.5 py-0.5 font-medium text-emerald-700">
                                          Rerank {hit.rerank_score.toFixed(2)}
                                        </span>
                                      )}
                                      <span className="font-semibold text-amber-600">
                                        {hit.display_star.toFixed(1)}★
                                      </span>
                                    </div>
                                  </div>
                                  <p className="mt-1 line-clamp-2 text-[11px] text-slate-600">
                                    {expanded ? hit.parent_text : hit.child_text}
                                  </p>
                                  <button
                                    type="button"
                                    onClick={() =>
                                      setExpandedHitIds((prev) => ({
                                        ...prev,
                                        [hit.chunk_id]: !prev[hit.chunk_id],
                                      }))
                                    }
                                    className="mt-1 text-[10px] font-medium text-indigo-600 hover:underline"
                                  >
                                    {expanded ? "收起父级段落" : "展开完整父段落"}
                                  </button>
                                </div>
                              );
                            })}
                          </div>
                        )}
                      </div>
                    )}

                    {msg.content && !streaming && (
                      <div className="mt-3 flex flex-wrap gap-2 border-t border-slate-100 pt-2.5">
                        <button
                          type="button"
                          onClick={() => void handleSaveWrongQuestion(msg, prevUser)}
                          className="inline-flex items-center gap-1 rounded-lg border border-slate-200 bg-white px-2.5 py-1 text-[11px] font-medium text-slate-700 hover:bg-slate-50"
                        >
                          <BookmarkPlus className="h-3.5 w-3.5 text-amber-600" />
                          收入错题本
                        </button>
                        <button
                          type="button"
                          onClick={() =>
                            onStartMockWithItem(msg.citations[0]?.knowledge_item_id ?? null)
                          }
                          className="inline-flex items-center gap-1 rounded-lg border border-indigo-200 bg-indigo-50 px-2.5 py-1 text-[11px] font-semibold text-indigo-700 hover:bg-indigo-100"
                        >
                          <Mic className="h-3.5 w-3.5" />
                          用此题开启模拟追问
                        </button>
                      </div>
                    )}
                  </div>
                )}
              </div>
            );
          })
        )}
      </div>

      {error && (
        <div className="mx-4 mb-2 rounded-lg border border-rose-200 bg-rose-50 px-3 py-1.5 text-xs text-rose-700">
          {error}
        </div>
      )}

      <div className="border-t border-slate-100 p-3">
        <form
          onSubmit={(e) => {
            e.preventDefault();
            void sendQuery();
          }}
          className="flex items-end gap-2"
        >
          <textarea
            rows={2}
            value={input}
            onChange={(e) => setInput(e.target.value)}
            onKeyDown={(e) => {
              if (e.key === "Enter" && !e.shiftKey) {
                e.preventDefault();
                void sendQuery();
              }
            }}
            placeholder="提问八股原理 / 高并发兜底 / RAG 调优（Enter 发送）"
            className="flex-1 resize-none rounded-xl border border-slate-200 px-3 py-2 text-xs outline-none focus:border-indigo-500"
          />
          {streaming ? (
            <button
              type="button"
              onClick={() => abortCtrl?.abort()}
              className="inline-flex h-9 items-center gap-1 rounded-xl bg-rose-600 px-3 text-xs font-semibold text-white hover:bg-rose-700"
            >
              <Square className="h-3.5 w-3.5" />
              停止
            </button>
          ) : (
            <button
              type="submit"
              disabled={!input.trim()}
              className="inline-flex h-9 items-center gap-1 rounded-xl bg-indigo-600 px-3.5 text-xs font-semibold text-white hover:bg-indigo-700 disabled:opacity-50"
            >
              <Send className="h-3.5 w-3.5" />
              提问
            </button>
          )}
        </form>
      </div>
    </aside>
  );
}
