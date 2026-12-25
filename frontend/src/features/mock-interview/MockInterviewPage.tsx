/**
 * 语音模拟面试与复盘主页面。
 * 支持绑定目标简历版本、岗位 JD 与专项知识点，进行五阶段（自我介绍→项目深挖→高频八股→系统设计→复盘总结）追问：
 * - 真·语音连麦：点击开启即同步解锁浏览器音频，AI 面试官按句流式 Edge-TTS 开口播报，播完自动启动 16kHz 本地录音 + VAD 静音检测（说完停顿 1.8s 自动发送给本地 SenseVoice-Small INT8 识别并进入下一轮）；
 * - 兼容兜底：任何浏览器均可点击录音或打断 AI 重说，每条提问支持一键重播；TTS/STT 异常自动降级纯文字阅读并给出真实错误原因；
 * - 实时评估：SSE 流式消费评分与追问，驱动右侧五维雷达图、满分参考话术、低分（<70 分）自动错题沉淀及历史面试记录管理。
 */
import { useCallback, useEffect, useMemo, useRef, useState } from "react";
import { useNavigate, useSearchParams } from "react-router-dom";
import {
  ChevronDown,
  ChevronUp,
  Flag,
  Lightbulb,
  Mic,
  MicOff,
  PhoneCall,
  PhoneOff,
  Play,
  RotateCcw,
  Send,
  SkipForward,
  Trash2,
  Volume2,
  VolumeX,
} from "lucide-react";
import { apiJson, formatErrorMessage } from "../../shared/api";
import type { JobPosting } from "../../shared/types";
import { fetchKnowledgeList } from "../knowledge/api";
import type { KnowledgeItem, KnowledgeTrack } from "../knowledge/types";
import {
  createMockSession,
  deleteMockSession,
  fetchMockSession,
  fetchMockSessions,
  fetchTtsAudioBlob,
  fetchVoiceStatus,
  finishMockSession,
  streamMockTurn,
  transcribeAudioFile,
  type VoiceRuntimeStatus,
} from "./api";
import { RadarChart } from "./RadarChart";
import type {
  InterviewMode,
  InterviewStage,
  InterviewStyle,
  MockSession,
  MockSessionSummary,
} from "./types";
import {
  isLocalRecorderSupported,
  PcmWavRecorder,
  SentenceStreamSplitter,
  VoiceAudioPlayer,
} from "./voiceEngine";

/** 模拟面试五阶段进度条顺序配置 */
const STAGE_ORDER: Array<{ id: InterviewStage; label: string }> = [
  { id: "intro", label: "自我介绍" },
  { id: "resume_deep_dive", label: "项目深挖" },
  { id: "fundamentals", label: "高频八股" },
  { id: "system_design", label: "系统设计" },
  { id: "wrap_up", label: "复盘总结" },
];

interface ResumeVersionOption {
  id: number;
  version_name: string;
}

/** 浏览器 Web Speech API `SpeechRecognition` 最小实例接口声明 */
interface SpeechRecognitionInstance {
  lang: string;
  continuous: boolean;
  interimResults: boolean;
  onresult: ((ev: { results: ArrayLike<{ 0: { transcript: string }; isFinal: boolean }> }) => void) | null;
  onerror: (() => void) | null;
  onend: (() => void) | null;
  start: () => void;
  stop: () => void;
}

/** 语音模拟面试与复盘页面组件 */
export function MockInterviewPage() {
  const [searchParams] = useSearchParams();
  const navigate = useNavigate();

  const [resumeVersions, setResumeVersions] = useState<ResumeVersionOption[]>([]);
  const [jobs, setJobs] = useState<JobPosting[]>([]);
  const [knowledgeItems, setKnowledgeItems] = useState<KnowledgeItem[]>([]);
  const [sessionsList, setSessionsList] = useState<MockSessionSummary[]>([]);

  // 支持从 URL 查询参数预选简历版本、目标 JD 或专项错题知识点
  const [selectedResumeId, setSelectedResumeId] = useState<number | "">(
    searchParams.get("resumeVersionId") ? Number(searchParams.get("resumeVersionId")) : ""
  );
  const [selectedJobId, setSelectedJobId] = useState<number | "">(
    searchParams.get("jobId") ? Number(searchParams.get("jobId")) : ""
  );
  const [focusKnowledgeId, setFocusKnowledgeId] = useState<number | "">(
    searchParams.get("knowledgeId") ? Number(searchParams.get("knowledgeId")) : ""
  );
  const [track, setTrack] = useState<KnowledgeTrack>("java_backend");
  const [mode, setMode] = useState<InterviewMode>("mixed");
  const [style, setStyle] = useState<InterviewStyle>("strict_bytedance");

  const [activeSession, setActiveSession] = useState<MockSession | null>(null);
  const [streamingInterviewerText, setStreamingInterviewerText] = useState("");
  const [hintText, setHintText] = useState("");
  const [answerDraft, setAnswerDraft] = useState("");
  const [isStreaming, setIsStreaming] = useState(false);
  const [starting, setStarting] = useState(false);

  const [voiceEnabled, setVoiceEnabled] = useState(true);
  const [voiceCallMode, setVoiceCallMode] = useState(true);
  const [voiceStatus, setVoiceStatus] = useState<VoiceRuntimeStatus | null>(null);
  const [isAiSpeaking, setIsAiSpeaking] = useState(false);
  const [transcribing, setTranscribing] = useState(false);
  const [micLevel, setMicLevel] = useState(0);
  const [voiceNotice, setVoiceNotice] = useState("");
  const [recording, setRecording] = useState(false);
  const [localRecSupported] = useState(() => isLocalRecorderSupported());
  // 检测当前浏览器是否支持标准或 webkit 前缀的语音识别接口（仅作无 getUserMedia 时兜底）
  const [speechSupported] = useState(() => {
    if (typeof window === "undefined") return false;
    const w = window as unknown as Record<string, unknown>;
    return Boolean(w.SpeechRecognition || w.webkitSpeechRecognition);
  });
  const [elapsedSec, setElapsedSec] = useState(0);
  const [idealOpen, setIdealOpen] = useState(false);
  const [error, setError] = useState("");

  const recognitionRef = useRef<SpeechRecognitionInstance | null>(null);
  const recorderRef = useRef<PcmWavRecorder | null>(null);
  const playerRef = useRef<VoiceAudioPlayer | null>(null);
  const turnStartRef = useRef<number>(Date.now());
  const voiceCallModeRef = useRef(voiceCallMode);
  const voiceEnabledRef = useRef(voiceEnabled);
  const activeSessionRef = useRef(activeSession);
  const isStreamingRef = useRef(isStreaming);
  const transcribingRef = useRef(transcribing);
  const recordingRef = useRef(recording);
  const runTurnRef = useRef<
    (action: "answer" | "next_stage" | "hint", overrideText?: string, overrideDurationSec?: number) => Promise<void>
  >(async () => {});

  useEffect(() => {
    voiceCallModeRef.current = voiceCallMode;
  }, [voiceCallMode]);
  useEffect(() => {
    voiceEnabledRef.current = voiceEnabled;
  }, [voiceEnabled]);
  useEffect(() => {
    activeSessionRef.current = activeSession;
  }, [activeSession]);
  useEffect(() => {
    isStreamingRef.current = isStreaming;
  }, [isStreaming]);
  useEffect(() => {
    transcribingRef.current = transcribing;
  }, [transcribing]);
  useEffect(() => {
    recordingRef.current = recording;
  }, [recording]);

  // 组件卸载时彻底释放录音麦克风与正在播放的语音队列
  useEffect(() => {
    return () => {
      recorderRef.current?.cancel();
      recognitionRef.current?.stop();
      playerRef.current?.stop();
    };
  }, []);

  // 并行加载简历版本、岗位 JD、知识条目、历史面试记录及本地语音引擎状态（单项失败互不阻塞）
  const loadBootstrap = useCallback(async () => {
    try {
      const [rvRes, jobRes, kbRes, sessRes, voiceRes] = await Promise.allSettled([
        apiJson<ResumeVersionOption[]>("/api/resume/versions"),
        apiJson<JobPosting[]>("/api/core/jobs"),
        fetchKnowledgeList({ sort: "star" }),
        fetchMockSessions(20),
        fetchVoiceStatus(),
      ]);
      if (rvRes.status === "fulfilled") {
        setResumeVersions(rvRes.value);
        if (!selectedResumeId && rvRes.value.length > 0) {
          setSelectedResumeId(rvRes.value[0].id);
        }
      }
      if (jobRes.status === "fulfilled") {
        setJobs(jobRes.value);
      }
      if (kbRes.status === "fulfilled") {
        setKnowledgeItems(kbRes.value.items);
      }
      if (sessRes.status === "fulfilled") {
        setSessionsList(sessRes.value);
      }
      if (voiceRes.status === "fulfilled") {
        setVoiceStatus(voiceRes.value);
      }
    } catch {
      // ignore bootstrap error
    }
  }, []); // eslint-disable-line react-hooks/exhaustive-deps

  useEffect(() => {
    void loadBootstrap();
  }, [loadBootstrap]);

  // 录音计时器：每秒累加已录制秒数，用于统计候选人单轮作答耗时
  useEffect(() => {
    if (!recording) return;
    const id = window.setInterval(() => setElapsedSec((s) => s + 1), 1000);
    return () => window.clearInterval(id);
  }, [recording]);

  const startLocalRecording = useCallback(async (autoStopOnSilence: boolean) => {
    if (!isLocalRecorderSupported() || recordingRef.current || transcribingRef.current) return;
    playerRef.current?.stop();
    setVoiceNotice("");
    const rec = new PcmWavRecorder({
      autoStopOnSilence,
      silenceMs: 1800,
      onLevel: (rms) => setMicLevel(Math.min(1, rms * 10)),
      onComplete: async (wavBlob, durationSec) => {
        recorderRef.current = null;
        setRecording(false);
        setMicLevel(0);
        setTranscribing(true);
        let recognized = "";
        try {
          const curSession = activeSessionRef.current;
          const hintParts = [
            curSession?.track === "ai_app" ? "AI应用 RAG Agent FastAPI LangChain" : "Java高并发后端 SpringBoot Redis MySQL",
            curSession?.job_company || "",
            curSession?.job_title || "",
            curSession?.focus_knowledge_title || "",
          ].filter(Boolean);
          const text = await transcribeAudioFile(wavBlob, "speech.wav", hintParts.join(" "));
          recognized = text.trim();
        } catch (err) {
          setVoiceNotice(`本地语音识别失败：${formatErrorMessage(err)}`);
        } finally {
          // 识别一结束立刻结束“正在识别”状态，避免被后续评分/大模型请求耗时误导成“识别卡了十几秒”
          setTranscribing(false);
        }
        if (recognized) {
          if (voiceCallModeRef.current && autoStopOnSilence && activeSessionRef.current?.status === "active") {
            await runTurnRef.current("answer", recognized, durationSec);
          } else {
            setAnswerDraft((prev) => (prev ? `${prev} ${recognized}` : recognized));
            setVoiceNotice("");
          }
        } else {
          setVoiceNotice((prev) => prev || "未识别到清晰语音，请靠近麦克风重试或直接输入文字。");
        }
      },
      onError: (msg) => {
        recorderRef.current = null;
        setRecording(false);
        setMicLevel(0);
        setVoiceNotice(msg);
      },
    });
    try {
      await rec.start();
      recorderRef.current = rec;
      setElapsedSec(0);
      setRecording(true);
    } catch (err) {
      const detail = formatErrorMessage(err);
      setVoiceNotice(`无法打开麦克风：${detail}（请检查系统/浏览器麦克风设置与设备连接）。`);
    }
  }, []);

  // 初始化全局语音播报播放器（支持自动解锁、打断与播完自动开麦）
  const getPlayer = useCallback(() => {
    if (!playerRef.current) {
      playerRef.current = new VoiceAudioPlayer({
        onSpeakingChange: (speaking) => setIsAiSpeaking(speaking),
        onError: (err) => {
          setVoiceNotice(`TTS 播报已自动降级为纯文字阅读（${formatErrorMessage(err)}）`);
        },
        onDrain: () => {
          // 连麦模式下 AI 播报完最后一句后自动开麦收音（无需手动点击）
          if (
            voiceCallModeRef.current &&
            voiceEnabledRef.current &&
            isLocalRecorderSupported() &&
            activeSessionRef.current?.status === "active" &&
            !isStreamingRef.current &&
            !recordingRef.current &&
            !transcribingRef.current
          ) {
            void startLocalRecording(true);
          }
        },
      });
    }
    return playerRef.current;
  }, [startLocalRecording]);

  /**
   * 完整播报一段面试官文本：先清空上一轮残留音频，再按句入队 Edge-TTS 播放。
   * 用于开场首问与气泡「重播」按钮。
   */
  const speakText = useCallback(
    (text: string) => {
      if (!voiceEnabledRef.current || !text.trim()) return;
      const player = getPlayer();
      player.stop();
      setVoiceNotice("");
      const splitter = new SentenceStreamSplitter(14, true, 6);
      const chunks = [...splitter.push(text), ...splitter.flush()];
      player.setStreamOpen(true);
      for (const ch of chunks) {
        player.enqueue(ch, (sentence) => fetchTtsAudioBlob(sentence));
      }
      player.setStreamOpen(false);
    },
    [getPlayer]
  );

  /** 打断 AI 发言并立刻切回开麦收音状态 */
  const handleInterruptAndSpeak = useCallback(() => {
    getPlayer().unlock();
    getPlayer().stop();
    if (isLocalRecorderSupported()) {
      void startLocalRecording(voiceCallModeRef.current);
    }
  }, [getPlayer, startLocalRecording]);

  /** 创建并开启新一场模拟面试；在首个 await 前同步解锁浏览器音频自动播放 */
  const handleStartSession = async () => {
    getPlayer().unlock();
    getPlayer().stop();
    recorderRef.current?.cancel();
    setRecording(false);
    setStarting(true);
    setError("");
    setHintText("");
    setVoiceNotice("");
    try {
      const created = await createMockSession({
        resume_version_id: selectedResumeId ? Number(selectedResumeId) : null,
        job_posting_id: selectedJobId ? Number(selectedJobId) : null,
        focus_knowledge_item_id: focusKnowledgeId ? Number(focusKnowledgeId) : null,
        track,
        mode,
        style,
      });
      setActiveSession(created);
      turnStartRef.current = Date.now();
      const firstQ = created.transcript[0]?.content;
      if (firstQ) speakText(firstQ);
      const list = await fetchMockSessions(20);
      setSessionsList(list);
    } catch (err) {
      setError(formatErrorMessage(err));
    } finally {
      setStarting(false);
    }
  };

  /** 加载并切换到指定的历史面试会话 */
  const handleOpenSession = async (id: number) => {
    getPlayer().stop();
    recorderRef.current?.cancel();
    setRecording(false);
    setError("");
    setHintText("");
    try {
      const detail = await fetchMockSession(id);
      setActiveSession(detail);
      turnStartRef.current = Date.now();
    } catch (err) {
      setError(formatErrorMessage(err));
    }
  };

  /**
   * 执行一轮面试交互：提交回答（answer）、跳过进入下一环节（next_stage）或请求思路提示（hint）。
   * 流式接收追问时通过 `SentenceStreamSplitter` 边生成边逐句送入 TTS 队列开口播报，极大降低等待体感。
   */
  const runTurn = async (
    action: "answer" | "next_stage" | "hint",
    overrideText?: string,
    overrideDurationSec?: number
  ) => {
    const session = activeSessionRef.current;
    if (!session || isStreamingRef.current) return;
    const submittedText = (overrideText ?? answerDraft).trim();
    if (action === "answer" && !submittedText) return;

    // 注意：仅在用户真实点击事件里调 unlock()，禁止在 VAD 自动回调的 runTurn 中调用，以免非手势重置已解锁的 <audio>
    getPlayer().stop();

    if (recordingRef.current) {
      if (recorderRef.current) {
        recorderRef.current.cancel();
        recorderRef.current = null;
      }
      recognitionRef.current?.stop();
      setRecording(false);
      setMicLevel(0);
    }

    const durationSec =
      overrideDurationSec ??
      Math.max(elapsedSec, Math.round((Date.now() - turnStartRef.current) / 1000));
    if (action === "answer") {
      setAnswerDraft("");
      setElapsedSec(0);
    }
    setIsStreaming(true);
    setStreamingInterviewerText("");
    setError("");

    const canStreamSpeak = action !== "hint" && voiceEnabledRef.current;
    const splitter = new SentenceStreamSplitter(14, true, 6);
    let enqueuedAny = false;
    if (canStreamSpeak) {
      getPlayer().setStreamOpen(true);
    }

    try {
      await streamMockTurn(
        session.id,
        {
          answer_text: action === "answer" ? submittedText : "",
          duration_sec: action === "answer" ? durationSec : 0,
          action,
        },
        {
          onAnswerRecorded: (turn) => {
            // 面试进行中仅记录候选人回答（打分与错题保留到整场结束统一生成），秒速推进追问
            setActiveSession((prev) =>
              prev ? { ...prev, transcript: [...prev.transcript, turn] } : prev
            );
          },
          onEvaluation: (evt) => {
            // 收到即时评估结果后立即追加候选人轮次并刷新五维雷达图与总分
            setActiveSession((prev) =>
              prev
                ? {
                    ...prev,
                    transcript: [...prev.transcript, evt.turn],
                    scores: evt.scores,
                    overall_score: evt.overall_score,
                  }
                : prev
            );
          },
          onDelta: (delta) => {
            if (action === "hint") {
              setHintText((prev) => prev + delta);
            } else {
              setStreamingInterviewerText((prev) => prev + delta);
              if (canStreamSpeak) {
                const sentences = splitter.push(delta);
                for (const s of sentences) {
                  enqueuedAny = true;
                  getPlayer().enqueue(s, (text) => fetchTtsAudioBlob(text));
                }
              }
            }
          },
          onDone: (evt) => {
            if (evt.is_hint) {
              setHintText(evt.clean_reply);
              return;
            }
            if (evt.session) {
              setActiveSession(evt.session);
              turnStartRef.current = Date.now();
              if (canStreamSpeak) {
                const tails = splitter.flush();
                if (enqueuedAny || tails.length > 0) {
                  for (const t of tails) {
                    enqueuedAny = true;
                    getPlayer().enqueue(t, (text) => fetchTtsAudioBlob(text));
                  }
                  getPlayer().setStreamOpen(false);
                } else if (evt.clean_reply) {
                  speakText(evt.clean_reply);
                }
              }
            }
          },
          onError: (msg) => setError(msg),
        }
      );
      if (canStreamSpeak) {
        getPlayer().setStreamOpen(false);
      }
      const list = await fetchMockSessions(20);
      setSessionsList(list);
    } catch (err) {
      if (canStreamSpeak) {
        getPlayer().setStreamOpen(false);
      }
      setError(formatErrorMessage(err));
    } finally {
      setStreamingInterviewerText("");
      setIsStreaming(false);
    }
  };

  runTurnRef.current = runTurn;

  /** 手动结束本场面试并生成综合复盘报告 */
  const handleFinishSession = async () => {
    if (!activeSession || isStreaming) return;
    getPlayer().stop();
    recorderRef.current?.cancel();
    setRecording(false);
    setError("");
    try {
      const finished = await finishMockSession(activeSession.id);
      setActiveSession(finished);
      const list = await fetchMockSessions(20);
      setSessionsList(list);
    } catch (err) {
      setError(formatErrorMessage(err));
    }
  };

  /**
   * 开关麦克风语音转写：
   * - 优先走通用 `PcmWavRecorder`（16kHz WAV -> 本地 SenseVoice-Small INT8，兼容全部现代 Chromium 浏览器且免代理）；
   * - 无 `getUserMedia` 时回退浏览器原生 Web Speech API，均不可用时提示键盘输入兜底。
   */
  const toggleRecording = () => {
    getPlayer().unlock();
    if (recording) {
      if (recorderRef.current) {
        recorderRef.current.stopAndEmit();
      } else {
        recognitionRef.current?.stop();
        setRecording(false);
      }
      return;
    }

    if (isLocalRecorderSupported()) {
      void startLocalRecording(voiceCallMode);
      return;
    }

    const w = window as unknown as {
      SpeechRecognition?: new () => SpeechRecognitionInstance;
      webkitSpeechRecognition?: new () => SpeechRecognitionInstance;
    };
    const Ctor = w.SpeechRecognition || w.webkitSpeechRecognition;
    if (!Ctor) {
      setVoiceNotice("当前浏览器不支持 Web Speech 或本地麦克风录音，请直接键盘打字作答（或按下 Ctrl+Enter 快速提交）。");
      return;
    }
    const recog = new Ctor();
    recog.lang = "zh-CN";
    recog.continuous = true;
    recog.interimResults = true;
    // 保留已有草稿文本，并将后续已定稿句子（isFinal）与临时识别句（interim）实时拼接
    let finalAccum = answerDraft ? answerDraft + " " : "";
    recog.onresult = (event) => {
      let interim = "";
      for (let i = 0; i < event.results.length; i += 1) {
        const res = event.results[i];
        if (res.isFinal) {
          finalAccum += res[0].transcript;
        } else {
          interim += res[0].transcript;
        }
      }
      setAnswerDraft((finalAccum + interim).trim());
    };
    recog.onerror = () => {
      setRecording(false);
      setVoiceNotice("浏览器 Web Speech 识别受限（需连接 Google/微软语音服务），请切换 Edge 或启用本地 SenseVoice。");
    };
    recog.onend = () => setRecording(false);
    recognitionRef.current = recog;
    setElapsedSec(0);
    recog.start();
    setRecording(true);
  };

  /** 从对话记录中逆序提取最近一次已评分的候选人回答，供右侧展示满分参考话术 */
  const latestEvaluatedTurn = useMemo(() => {
    if (!activeSession) return null;
    for (let i = activeSession.transcript.length - 1; i >= 0; i -= 1) {
      const t = activeSession.transcript[i];
      if (t.role === "candidate" && t.score !== null) return t;
    }
    return null;
  }, [activeSession]);

  return (
    <div className="flex h-full flex-col gap-4 p-5">
      {/* 顶部控制台：语音播报开关、面试配置（简历/JD/技术方向/风格/专项/模式）与开面按钮 */}
      <header className="rounded-2xl border border-slate-200 bg-white px-5 py-3.5 shadow-sm">
        <div className="flex flex-wrap items-center justify-between gap-3">
          <div>
            <h1 className="text-lg font-bold text-slate-900">语音模拟面试与复盘</h1>
            <p className="text-xs text-slate-500">
              绑定目标简历与 JD · 五阶段流畅连麦追问 · 整场结束后统一评分与沉淀错题（&lt;70 分）
            </p>
          </div>
          <div className="flex flex-wrap items-center gap-2">
            {voiceStatus?.local_whisper_model_ready && (
              <span className="rounded-full border border-emerald-200 bg-emerald-50 px-2.5 py-1 text-[11px] font-semibold text-emerald-700">
                本地 Whisper 就绪
              </span>
            )}
            {voiceStatus?.local_sherpa_model_ready && (
              <span className="rounded-full border border-emerald-200 bg-emerald-50 px-2.5 py-1 text-[11px] font-semibold text-emerald-700">
                本地 SenseVoice 就绪
              </span>
            )}
            {voiceStatus?.local_sherpa_tts_ready && (
              <span className="rounded-full border border-sky-200 bg-sky-50 px-2.5 py-1 text-[11px] font-semibold text-sky-700">
                本地双语播报就绪
              </span>
            )}
            <button
              type="button"
              onClick={() => {
                getPlayer().unlock();
                setVoiceCallMode((v) => {
                  const next = !v;
                  if (!next) {
                    recorderRef.current?.cancel();
                    setRecording(false);
                  }
                  return next;
                });
              }}
              className={`inline-flex items-center gap-1.5 rounded-xl border px-3 py-1.5 text-xs font-semibold ${
                voiceCallMode
                  ? "border-emerald-300 bg-emerald-50 text-emerald-800"
                  : "border-slate-200 bg-slate-50 text-slate-600"
              }`}
            >
              {voiceCallMode ? <PhoneCall className="h-3.5 w-3.5" /> : <PhoneOff className="h-3.5 w-3.5" />}
              {voiceCallMode ? "语音连麦：开" : "语音连麦：关"}
            </button>
            <button
              type="button"
              onClick={() => {
                getPlayer().unlock();
                setVoiceEnabled((v) => {
                  if (v) getPlayer().stop();
                  return !v;
                });
              }}
              className={`inline-flex items-center gap-1.5 rounded-xl border px-3 py-1.5 text-xs font-semibold ${
                voiceEnabled
                  ? "border-indigo-200 bg-indigo-50 text-indigo-700"
                  : "border-slate-200 bg-slate-50 text-slate-600"
              }`}
            >
              {voiceEnabled ? <Volume2 className="h-3.5 w-3.5" /> : <VolumeX className="h-3.5 w-3.5" />}
              {voiceEnabled ? "面试官语音播报：开" : "纯文字静音模式"}
            </button>
            <button
              type="button"
              onClick={() => navigate("/knowledge")}
              className="rounded-xl border border-slate-200 bg-white px-3 py-1.5 text-xs font-medium text-slate-700 hover:bg-slate-50"
            >
              去知识库看错题
            </button>
          </div>
        </div>

        <div className="mt-3 grid grid-cols-2 gap-2.5 md:grid-cols-6">
          <select
            aria-label="选择简历版本"
            value={selectedResumeId}
            onChange={(e) => setSelectedResumeId(e.target.value ? Number(e.target.value) : "")}
            className="rounded-xl border border-slate-200 bg-slate-50 px-2.5 py-2 text-xs outline-none focus:border-indigo-500"
          >
            <option value="">不限简历版本</option>
            {resumeVersions.map((rv) => (
              <option key={rv.id} value={rv.id}>
                简历：{rv.version_name}
              </option>
            ))}
          </select>

          <select
            aria-label="绑定目标 JD"
            value={selectedJobId}
            onChange={(e) => setSelectedJobId(e.target.value ? Number(e.target.value) : "")}
            className="rounded-xl border border-slate-200 bg-slate-50 px-2.5 py-2 text-xs outline-none focus:border-indigo-500"
          >
            <option value="">通用岗位（不绑定 JD）</option>
            {jobs.map((j) => (
              <option key={j.id} value={j.id}>
                JD：{j.company} · {j.title}
              </option>
            ))}
          </select>

          <select
            aria-label="考察方向"
            value={track}
            onChange={(e) => setTrack(e.target.value as KnowledgeTrack)}
            className="rounded-xl border border-slate-200 bg-slate-50 px-2.5 py-2 text-xs outline-none focus:border-indigo-500"
          >
            <option value="java_backend">Java 高并发后端</option>
            <option value="ai_app">AI 应用 / RAG & Agent</option>
          </select>

          <select
            aria-label="面试风格"
            value={style}
            onChange={(e) => setStyle(e.target.value as InterviewStyle)}
            className="rounded-xl border border-slate-200 bg-slate-50 px-2.5 py-2 text-xs outline-none focus:border-indigo-500"
          >
            <option value="strict_bytedance">严格大厂压测风（字节风格）</option>
            <option value="system_architect">系统架构权衡风</option>
            <option value="friendly_mentor">引导式温和导师风</option>
          </select>

          <select
            aria-label="专题焦点"
            value={focusKnowledgeId}
            onChange={(e) => setFocusKnowledgeId(e.target.value ? Number(e.target.value) : "")}
            className="rounded-xl border border-slate-200 bg-slate-50 px-2.5 py-2 text-xs outline-none focus:border-indigo-500"
          >
            <option value="">全流程模拟 (5阶段)</option>
            {knowledgeItems.slice(0, 25).map((kb) => (
              <option key={kb.id} value={kb.id}>
                专项：{kb.title}
              </option>
            ))}
          </select>

          <div className="flex gap-1.5">
            <select
              aria-label="轮次模式"
              value={mode}
              onChange={(e) => setMode(e.target.value as InterviewMode)}
              className="w-24 rounded-xl border border-slate-200 bg-slate-50 px-2 py-2 text-xs outline-none"
            >
              <option value="mixed">混合</option>
              <option value="resume_deep_dive">项目</option>
              <option value="fundamentals">八股</option>
              <option value="system_design">设计</option>
            </select>
            <button
              type="button"
              disabled={starting}
              onClick={() => void handleStartSession()}
              className="inline-flex flex-1 items-center justify-center gap-1 rounded-xl bg-indigo-600 px-3 py-2 text-xs font-semibold text-white hover:bg-indigo-700 disabled:opacity-50"
            >
              <Play className="h-3.5 w-3.5" />
              {starting ? "准备中" : "开启新面"}
            </button>
          </div>
        </div>
      </header>

      {(voiceNotice || error) && (
        <div
          className={`flex flex-wrap items-center justify-between gap-2 rounded-xl border px-4 py-2 text-xs ${
            error
              ? "border-rose-200 bg-rose-50 text-rose-700"
              : "border-amber-200 bg-amber-50 text-amber-800"
          }`}
        >
          <span>{error || voiceNotice}</span>
          {!error && voiceNotice && activeSession && (
            <button
              type="button"
              onClick={() => {
                getPlayer().unlock();
                const lastQ = [...activeSession.transcript].reverse().find((t) => t.role === "interviewer");
                if (lastQ) speakText(lastQ.content);
              }}
              className="shrink-0 rounded-lg border border-amber-300 bg-white px-2.5 py-1 text-[11px] font-semibold text-amber-900 hover:bg-amber-100"
            >
              点击恢复语音播报
            </button>
          )}
        </div>
      )}

      {/* 主工作区：左侧 8 列实时对话舞台 + 右侧 4 列能力雷达与复盘侧栏 */}
      <div className="grid min-h-0 flex-1 grid-cols-12 gap-4">
        {/* 左侧：面试五阶段进度条、对话流水与语音/文本作答底栏 */}
        <section className="col-span-12 flex min-h-0 flex-col rounded-2xl border border-slate-200 bg-white shadow-sm lg:col-span-8">
          {/* 五阶段面试流程指示器及进行中快捷操作（要提示 / 跳下一环节 / 结束复盘） */}
          <div className="flex flex-wrap items-center justify-between gap-2 border-b border-slate-100 px-5 py-3">
            <div className="flex flex-wrap items-center gap-2">
              {STAGE_ORDER.map((st, idx) => {
                const currentIdx = STAGE_ORDER.findIndex(
                  (s) => s.id === (activeSession?.current_stage ?? "intro")
                );
                const isDone = activeSession && (activeSession.status === "completed" || idx < currentIdx);
                const isCurrent = activeSession && activeSession.status !== "completed" && idx === currentIdx;
                return (
                  <div
                    key={st.id}
                    className={`flex items-center gap-1.5 rounded-full px-2.5 py-1 text-[11px] font-semibold ${
                      isCurrent
                        ? "bg-indigo-600 text-white"
                        : isDone
                          ? "bg-emerald-50 text-emerald-700"
                          : "bg-slate-100 text-slate-500"
                    }`}
                  >
                    <span>{idx + 1}.</span>
                    <span>{st.label}</span>
                  </div>
                );
              })}
            </div>

            {activeSession && activeSession.status === "active" && (
              <div className="flex items-center gap-1.5">
                <button
                  type="button"
                  disabled={isStreaming}
                  onClick={() => void runTurn("hint")}
                  className="inline-flex items-center gap-1 rounded-lg border border-amber-200 bg-amber-50 px-2.5 py-1 text-[11px] font-semibold text-amber-800 hover:bg-amber-100"
                >
                  <Lightbulb className="h-3.5 w-3.5" />
                  要一个提示
                </button>
                <button
                  type="button"
                  disabled={isStreaming}
                  onClick={() => void runTurn("next_stage")}
                  className="inline-flex items-center gap-1 rounded-lg border border-slate-200 bg-white px-2.5 py-1 text-[11px] font-medium text-slate-700 hover:bg-slate-50"
                >
                  <SkipForward className="h-3.5 w-3.5" />
                  跳过进入下一环节
                </button>
                <button
                  type="button"
                  disabled={isStreaming}
                  onClick={() => void handleFinishSession()}
                  className="inline-flex items-center gap-1 rounded-lg border border-rose-200 bg-rose-50 px-2.5 py-1 text-[11px] font-semibold text-rose-700 hover:bg-rose-100"
                >
                  <Flag className="h-3.5 w-3.5" />
                  结束并生成复盘报告
                </button>
              </div>
            )}
          </div>

          {/* 连麦实时状态条：显示 AI 播报 / 聆听音量条 / 本地识别 / 评分思考，支持一键打断或立即发送 */}
          {activeSession && activeSession.status === "active" && (isAiSpeaking || recording || transcribing || isStreaming) && (
            <div className="flex flex-wrap items-center justify-between gap-2 border-b border-indigo-100 bg-indigo-50/70 px-5 py-2 text-xs">
              <div className="flex items-center gap-2.5 font-semibold text-indigo-900">
                {isAiSpeaking ? (
                  <>
                    <Volume2 className="h-4 w-4 animate-pulse text-indigo-600" />
                    <span>AI 面试官正在说话...</span>
                  </>
                ) : recording ? (
                  <>
                    <Mic className="h-4 w-4 animate-pulse text-rose-600" />
                    <span>
                      {voiceCallMode ? "正在聆听（说完停顿 1.8 秒自动发送）" : `正在录音 (${elapsedSec}s)`}
                    </span>
                    <div className="h-2 w-24 overflow-hidden rounded-full bg-slate-200">
                      <div
                        className="h-full bg-emerald-500 transition-all duration-75"
                        style={{ width: `${Math.max(6, Math.round(micLevel * 100))}%` }}
                      />
                    </div>
                  </>
                ) : transcribing ? (
                  <span>⏳ 正在识别中英技术语音...</span>
                ) : (
                  <span>🧠 AI 面试官正在评分与组织追问...</span>
                )}
              </div>
              <div className="flex items-center gap-2">
                {isAiSpeaking && (
                  <button
                    type="button"
                    onClick={handleInterruptAndSpeak}
                    className="rounded-lg bg-rose-600 px-2.5 py-1 text-[11px] font-semibold text-white hover:bg-rose-700"
                  >
                    打断并回答
                  </button>
                )}
                {recording && (
                  <button
                    type="button"
                    onClick={toggleRecording}
                    className="rounded-lg bg-indigo-600 px-2.5 py-1 text-[11px] font-semibold text-white hover:bg-indigo-700"
                  >
                    说完立即发送
                  </button>
                )}
              </div>
            </div>
          )}

          {/* 对话消息记录与实时流式追问气泡区 */}
          <div className="min-h-0 flex-1 space-y-3 overflow-y-auto p-5">
            {!activeSession ? (
              <div className="flex h-full flex-col items-center justify-center rounded-xl border border-dashed border-slate-200 bg-slate-50/70 p-8 text-center">
                <Mic className="h-10 w-10 text-indigo-500" />
                <h2 className="mt-3 text-base font-bold text-slate-900">选择简历版本与目标 JD，开启 1v1 模拟面试</h2>
                <p className="mt-1 max-w-md text-xs text-slate-500">
                  支持 Edge-TTS 自动朗读面试官问题、浏览器麦克风语音转文字（不支持时自动降级纯键盘输入），并在回答结束后即时生成五维雷达评分与错题沉淀。
                </p>
                <button
                  type="button"
                  disabled={starting}
                  onClick={() => void handleStartSession()}
                  className="mt-4 rounded-xl bg-indigo-600 px-5 py-2.5 text-xs font-semibold text-white hover:bg-indigo-700"
                >
                  立即开始本场模拟面试
                </button>
              </div>
            ) : (
              <>
                {activeSession.transcript.map((turn) => (
                  <div
                    key={turn.id}
                    className={`flex ${turn.role === "candidate" ? "justify-end" : "justify-start"}`}
                  >
                    <div
                      className={`max-w-[85%] rounded-2xl px-4 py-3 text-xs leading-relaxed ${
                        turn.role === "candidate"
                          ? "rounded-br-sm bg-indigo-600 text-white"
                          : "rounded-bl-sm border border-slate-200 bg-slate-50 text-slate-800"
                      }`}
                    >
                      <div className="mb-1 flex items-center justify-between gap-3 text-[10px] opacity-80">
                        <span className="font-semibold">
                          {turn.role === "interviewer" ? "AI 面试官" : "候选人回答"}
                        </span>
                        {turn.role === "interviewer" && (
                          <button
                            type="button"
                            onClick={() => {
                              getPlayer().unlock();
                              speakText(turn.content);
                            }}
                            className="inline-flex items-center gap-1 rounded px-1.5 py-0.5 text-[10px] font-semibold text-indigo-600 hover:bg-indigo-50"
                          >
                            <RotateCcw className="h-3 w-3" />
                            重播
                          </button>
                        )}
                        {turn.role === "candidate" && turn.score !== null && (
                          <span
                            className={`rounded px-1.5 py-0.5 font-bold ${
                              turn.score < 70
                                ? "bg-rose-500 text-white"
                                : "bg-emerald-500 text-white"
                            }`}
                          >
                            得分 {turn.score}
                          </span>
                        )}
                      </div>
                      <div className="whitespace-pre-wrap">{turn.content}</div>
                      {turn.role === "candidate" && turn.weakness_note && (
                        <div className="mt-2 rounded-lg bg-white/15 px-2.5 py-1.5 text-[11px]">
                          点评：{turn.weakness_note}
                        </div>
                      )}
                    </div>
                  </div>
                ))}

                {streamingInterviewerText && (
                  <div className="flex justify-start">
                    <div className="max-w-[85%] rounded-2xl rounded-bl-sm border border-indigo-200 bg-indigo-50/40 px-4 py-3 text-xs leading-relaxed text-slate-800">
                      <div className="mb-1 text-[10px] font-semibold text-indigo-600">
                        AI 面试官正在追问...
                      </div>
                      <div className="whitespace-pre-wrap">{streamingInterviewerText}</div>
                    </div>
                  </div>
                )}

                {hintText && (
                  <div className="rounded-xl border border-amber-200 bg-amber-50/80 p-3.5 text-xs text-amber-900">
                    <div className="whitespace-pre-wrap leading-relaxed">{hintText}</div>
                  </div>
                )}

                {activeSession.status === "completed" && activeSession.summary_md && (
                  <div className="rounded-2xl border border-emerald-200 bg-emerald-50/60 p-4 text-xs leading-relaxed text-slate-800">
                    <div className="whitespace-pre-wrap">{activeSession.summary_md}</div>
                  </div>
                )}
              </>
            )}
          </div>

          {/* 底部作答输入栏：麦克风语音转写按钮 + 文本输入框（Enter/Ctrl+Enter 提交） */}
          {activeSession && activeSession.status === "active" && (
            <div className="border-t border-slate-100 bg-slate-50/50 p-4">
              <div className="flex items-end gap-2.5">
                <button
                  type="button"
                  onClick={toggleRecording}
                  className={`flex h-11 shrink-0 items-center gap-1.5 rounded-xl px-4 text-xs font-semibold transition ${
                    recording
                      ? "bg-rose-600 text-white shadow-sm"
                      : "border border-slate-200 bg-white text-slate-700 hover:bg-slate-100"
                  }`}
                >
                  {recording ? <MicOff className="h-4 w-4" /> : <Mic className="h-4 w-4 text-indigo-600" />}
                  {recording
                    ? `结束录音 (${elapsedSec}s)`
                    : localRecSupported || speechSupported
                      ? "语音作答"
                      : "语音/文本作答"}
                </button>

                <textarea
                  rows={2}
                  value={answerDraft}
                  onChange={(e) => setAnswerDraft(e.target.value)}
                  onKeyDown={(e) => {
                    if (e.key === "Enter" && (e.ctrlKey || !e.shiftKey)) {
                      e.preventDefault();
                      getPlayer().unlock();
                      void runTurn("answer");
                    }
                  }}
                  placeholder="可语音转写或直接输入技术要点（Enter 提交回答）..."
                  className="flex-1 resize-none rounded-xl border border-slate-200 bg-white px-3.5 py-2 text-xs outline-none focus:border-indigo-500"
                />

                <button
                  type="button"
                  disabled={isStreaming || !answerDraft.trim()}
                  onClick={() => {
                    getPlayer().unlock();
                    void runTurn("answer");
                  }}
                  className="inline-flex h-11 shrink-0 items-center gap-1.5 rounded-xl bg-indigo-600 px-4 text-xs font-semibold text-white hover:bg-indigo-700 disabled:opacity-50"
                >
                  <Send className="h-3.5 w-3.5" />
                  提交回答
                </button>
              </div>
            </div>
          )}
        </section>

        {/* 右侧：五维能力雷达图 + 满分参考话术 + 低分错题自动沉淀 + 历史面试记录 */}
        <aside className="col-span-12 flex min-h-0 flex-col gap-3 lg:col-span-4">
          <div className="rounded-2xl border border-slate-200 bg-white p-4 shadow-sm">
            <div className="flex items-center justify-between">
              <h2 className="text-sm font-bold text-slate-900">五维能力雷达</h2>
              <span className="rounded-full bg-indigo-50 px-2.5 py-0.5 text-xs font-bold text-indigo-700">
                {activeSession?.status === "active"
                  ? "待完场统一评分"
                  : `综合 ${activeSession?.overall_score ?? "--"} 分`}
              </span>
            </div>
            {activeSession?.status === "active" ? (
              <p className="mt-2 rounded-xl bg-slate-50 px-3 py-4 text-center text-xs leading-relaxed text-slate-500">
                面试进行中不打断节奏，结束本场后将统一进行全盘评分、五维雷达分析与错题沉淀。
              </p>
            ) : (
              <RadarChart
                scores={
                  activeSession?.scores ?? {
                    project_depth: 0,
                    fundamentals: 0,
                    system_design: 0,
                    ai_engineering: 0,
                    communication: 0,
                  }
                }
              />
            )}
          </div>

          {latestEvaluatedTurn && (
            <div className="rounded-2xl border border-slate-200 bg-white p-4 text-xs shadow-sm">
              <button
                type="button"
                onClick={() => setIdealOpen((v) => !v)}
                className="flex w-full items-center justify-between font-bold text-slate-800"
              >
                <span>上一轮面试官满分参考话术（得分 {latestEvaluatedTurn.score}）</span>
                {idealOpen ? <ChevronUp className="h-4 w-4" /> : <ChevronDown className="h-4 w-4" />}
              </button>
              {idealOpen && (
                <div className="mt-2.5 whitespace-pre-wrap rounded-xl bg-slate-50 p-3 leading-relaxed text-slate-700">
                  {latestEvaluatedTurn.ideal_answer}
                </div>
              )}
            </div>
          )}

          <div className="rounded-2xl border border-slate-200 bg-white p-4 text-xs shadow-sm">
            <h3 className="font-bold text-slate-900">
              本场低分自动沉淀错题（{activeSession?.wrong_questions.length ?? 0}）
            </h3>
            {activeSession && activeSession.wrong_questions.length > 0 ? (
              <div className="mt-2 max-h-36 space-y-2 overflow-y-auto">
                {activeSession.wrong_questions.map((w) => (
                  <div key={w.id} className="rounded-lg border border-rose-200 bg-rose-50/70 p-2.5">
                    <div className="flex items-center justify-between font-semibold text-rose-900">
                      <span className="truncate">{w.title}</span>
                      <span>{w.score}分</span>
                    </div>
                    <p className="mt-1 text-[11px] text-rose-700">{w.weakness_note}</p>
                  </div>
                ))}
              </div>
            ) : (
              <p className="mt-1.5 text-[11px] text-slate-500">
                {activeSession?.status === "active"
                  ? "本场结束后将统一评估全部回答，低于 70 分的题目会自动记入错题本并下调掌握度。"
                  : "任意一轮回答低于 70 分时，会自动记入错题复习本并下调对应知识条目的掌握度。"}
              </p>
            )}
          </div>

          <div className="min-h-0 flex-1 overflow-y-auto rounded-2xl border border-slate-200 bg-white p-4 text-xs shadow-sm">
            <h3 className="mb-2 font-bold text-slate-900">历史面试记录</h3>
            <div className="space-y-1.5">
              {sessionsList.length === 0 ? (
                <div className="text-[11px] text-slate-400">暂无模拟面试历史</div>
              ) : (
                sessionsList.map((s) => (
                  <div
                    key={s.id}
                    className={`flex items-center justify-between rounded-xl border px-3 py-2 ${
                      activeSession?.id === s.id
                        ? "border-indigo-400 bg-indigo-50/60"
                        : "border-slate-200 hover:bg-slate-50"
                    }`}
                  >
                    <button
                      type="button"
                      onClick={() => void handleOpenSession(s.id)}
                      className="min-w-0 flex-1 text-left"
                    >
                      <div className="truncate font-semibold text-slate-800">
                        {s.job_label || (s.track === "ai_app" ? "AI 应用专项场" : "Java 后端模拟场")}
                      </div>
                      <div className="text-[10px] text-slate-500">
                        {s.status === "completed" ? "已完结" : "进行中"} · {s.turn_count} 轮 ·{" "}
                        {s.overall_score !== null ? `${s.overall_score}分` : "未评分"}
                      </div>
                    </button>
                    <button
                      type="button"
                      onClick={async () => {
                        await deleteMockSession(s.id);
                        if (activeSession?.id === s.id) setActiveSession(null);
                        const list = await fetchMockSessions(20);
                        setSessionsList(list);
                      }}
                      className="ml-2 rounded p-1 text-slate-400 hover:text-rose-600"
                    >
                      <Trash2 className="h-3.5 w-3.5" />
                    </button>
                  </div>
                ))
              )}
            </div>
          </div>
        </aside>
      </div>
    </div>
  );
}
