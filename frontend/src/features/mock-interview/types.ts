import type { KnowledgeTrack, WrongQuestion } from "../knowledge/types";

export type InterviewMode = "mixed" | "resume_deep_dive" | "fundamentals" | "system_design";
export type InterviewStyle = "strict_bytedance" | "system_architect" | "friendly_mentor";
export type InterviewStage = "intro" | "resume_deep_dive" | "fundamentals" | "system_design" | "wrap_up";

export interface InterviewTurn {
  id: string;
  role: "interviewer" | "candidate";
  stage: InterviewStage | string;
  content: string;
  duration_sec: number;
  score: number | null;
  weakness_note: string;
  ideal_answer: string;
  matched_knowledge_item_id: number | null;
  matched_knowledge_title: string;
  created_at: string;
}

export interface InterviewScores {
  project_depth: number;
  fundamentals: number;
  system_design: number;
  ai_engineering: number;
  communication: number;
}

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
  summary_md: string;
  wrong_questions: WrongQuestion[];
  created_at: string;
  updated_at: string;
}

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
