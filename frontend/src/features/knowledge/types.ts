/**
 * @file 面试星级知识库与 RAG 问答模块的 TypeScript 类型定义
 * 包含知识点条目、Parent-Child 检索切片、多仓库同步结果、牛客面经导入、错题本及 RAG 流式问答消息等结构。
 */

/** 技术方向分类：Java 后端、AI 应用或通用基础 */
export type KnowledgeTrack = "java_backend" | "ai_app" | "general";

/** 知识点掌握度等级：待巩固 / 半懂待复习 / 已掌握 */
export type MasteryLevel = "unmastered" | "fuzzy" | "mastered";

/** 知识库文档的 Parent-Child 检索切片结构 */
export interface KnowledgeChunk {
  id: number;
  knowledge_item_id: number;
  chunk_index: number;
  heading_path: string;
  /** 精细子切片文本，用于向量与全文检索匹配 */
  child_text: string;
  /** 完整父段落文本，召回后作为上下文注入 LLM 或展示给用户 */
  parent_text: string;
}

/** 知识库列表页展示的知识点摘要条目 */
export interface KnowledgeItem {
  id: number;
  title: string;
  track: KnowledgeTrack;
  category: string;
  source_type: "curated" | "github_repo" | "nowcoder" | "local_file";
  source_ref: string;
  company_tag: string;
  summary: string;
  /** 基础考频权重 */
  base_weight: number;
  /** 近期面经命中频次 */
  recent_freq: number;
  /** 算法自动计算出的星级 */
  computed_star: number;
  /** 用户手动置顶覆盖的星级（为 null 时采用 computed_star） */
  manual_star_override: number | null;
  /** 最终展示星级 */
  display_star: number;
  mastery: MasteryLevel;
  review_count: number;
  chunk_count: number;
  created_at: string;
  updated_at: string;
}

/** 知识点详情结构（含完整 Markdown 正文与切片列表） */
export interface KnowledgeItemDetail extends KnowledgeItem {
  content_md: string;
  chunks: KnowledgeChunk[];
}

/** 各分类目录的知识点统计 */
export interface KnowledgeCategoryCount {
  category: string;
  track: string;
  count: number;
}

/** 各来源平台的知识点统计 */
export interface KnowledgeSourceCount {
  source: string;
  count: number;
}

/** 知识库列表查询接口返回体，包含条目、统计维度与错题总数 */
export interface KnowledgeListResponse {
  items: KnowledgeItem[];
  total: number;
  categories: KnowledgeCategoryCount[];
  sources?: KnowledgeSourceCount[];
  high_star_count: number;
  mid_star_count: number;
  unmastered_count: number;
  wrong_question_count: number;
}

/** 预置开源八股仓库配置项 */
export interface RepoPreset {
  id: string;
  name: string;
  repo_url: string;
  mirror_url: string;
  track: KnowledgeTrack;
  default_category: string;
  description: string;
}

/** 单个仓库或本地目录同步结果 */
export interface RepoSyncResult {
  ok: boolean;
  created_count: number;
  updated_count: number;
  chunk_count: number;
  message: string;
}

/** 一键全量同步所有预置仓库的汇总结果 */
export interface RepoBatchSyncResult {
  ok: boolean;
  repos_synced: number;
  created_count: number;
  updated_count: number;
  chunk_count: number;
  details: Array<{
    preset_id: string;
    name: string;
    ok: boolean;
    created_count: number;
    updated_count: number;
    chunk_count: number;
    message: string;
  }>;
  message: string;
}

/** 牛客面经拆题单条入库/去重结果 */
export interface NowcoderImportItemResult {
  knowledge_item_id: number;
  title: string;
  category: string;
  /** 是否与已有考点语义合并（合并后会提升 recent_freq 与星级） */
  merged: boolean;
  similarity: number;
  recent_freq: number;
  display_star: number;
}

/** 牛客面经拆题导入汇总结果 */
export interface NowcoderImportResult {
  created_count: number;
  merged_count: number;
  items: NowcoderImportItemResult[];
}

/** 一键导入内置 Top 200 高频题库的返回结果 */
export interface SeedStarterResult {
  created_count: number;
  total_count: number;
  chunk_count: number;
}

/** RAG 混合检索召回的单条引用命中（含 RRF 融合分与 Cross-Encoder 精排分） */
export interface RagChunkHit {
  chunk_id: number;
  knowledge_item_id: number;
  title: string;
  category: string;
  track: string;
  heading_path: string;
  child_text: string;
  parent_text: string;
  display_star: number;
  mastery: string;
  vector_rank: number | null;
  fts_rank: number | null;
  rrf_score: number;
  rerank_score?: number | null;
}

/** 当前 RAG 检索引擎状态（向量模型、维度、Rerank 开关及切片总量） */
export interface RagStatus {
  embedding_engine: string;
  embedding_model: string;
  embedding_dim: number;
  rerank_enabled: boolean;
  rerank_engine: string;
  rerank_model: string;
  chunk_count: number;
}

/** 错题复习本记录结构 */
export interface WrongQuestion {
  id: number;
  knowledge_item_id: number | null;
  session_id: number | null;
  title: string;
  track: string;
  category: string;
  question_text: string;
  user_answer: string;
  ideal_answer: string;
  weakness_note: string;
  score: number | null;
  review_count: number;
  resolved: boolean;
  created_at: string;
  updated_at: string;
}

/** RAG 对话面板中的单条消息 */
export interface RagChatMessage {
  id: string;
  role: "user" | "assistant";
  content: string;
  citations: RagChunkHit[];
  /** 是否触发了本地降级回答（如大模型未连接时直出高匹配标准答案） */
  usedFallback?: boolean;
}
