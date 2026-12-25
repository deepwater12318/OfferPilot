/**
 * 语音模拟面试模块类型定义。
 * 涵盖面试模式/风格/五阶段枚举、对话轮次评估、五维能力评分、会话详情与历史摘要。
 */
import type { KnowledgeTrack, WrongQuestion } from "../knowledge/types";

/** 面试考察模式：综合混合 / 项目深挖 / 高频八股 / 系统设计 */
export type InterviewMode = "mixed" | "resume_deep_dive" | "fundamentals" | "system_design";
/** AI 面试官提问风格 */
export type InterviewStyle = "strict_bytedance" | "system_architect" | "friendly_mentor";
/** 模拟面试五阶段流程标识 */
export type InterviewStage = "intro" | "resume_deep_dive" | "fundamentals" | "system_design" | "wrap_up";

/** 模拟面试中的单轮对话记录（包含候选人回答的评分、点评与满分参考话术） */
export interface InterviewTurn {
  id: string;
  role: "interviewer" | "candidate";
  stage: InterviewStage | string;
  content: string;
  duration_sec: number;
  /** 仅候选人轮次有评分（0-100），低于 70 分会自动沉淀到错题本 */
  score: number | null;
  weakness_note: string;
  ideal_answer: string;
  matched_knowledge_item_id: number | null;
  matched_knowledge_title: string;
  created_at: string;
}

/** 实时五维能力雷达图分值（每项 0-100） */
export interface InterviewScores {
  project_depth: number;
  fundamentals: number;
  system_design: number;
  ai_engineering: number;
  communication: number;
}

/** 模拟面试会话完整详情 */
export interface MockSession {
  id: number;
  resume_version_id: number | null;
  resume_version_name: string;
  job_posting_id: number | null;
  job_title: string;
  job_company: string;
  focus_knowledge_item_id: number | null;
  focus_knowledge_title: string;
  track: KnowledgeTrack;
  mode: InterviewMode;
  style: InterviewStyle;
  current_stage: InterviewStage;
  status: "active" | "completed";
  turn_count: number;
  transcript: InterviewTurn[];
  scores: InterviewScores;
  overall_score: number | null;
  /** 面试结束生成的 Markdown 复盘总结 */
  summary_md: string;
  /** 本场低于 70 分自动沉淀的错题列表 */
  wrong_questions: WrongQuestion[];
  created_at: string;
  updated_at: string;
}

/** 左侧/右侧历史面试列表展示用的轻量会话摘要 */
export interface MockSessionSummary {
  id: number;
  resume_version_name: string;
  job_label: string;
  track: string;
  mode: string;
  style: string;
  current_stage: string;
  status: string;
  turn_count: number;
  overall_score: number | null;
  created_at: string;
  updated_at: string;
}
