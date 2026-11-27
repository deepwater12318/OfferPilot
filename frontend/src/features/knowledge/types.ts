export type KnowledgeTrack = "java_backend" | "ai_app" | "general";
export type MasteryLevel = "unmastered" | "fuzzy" | "mastered";

export interface KnowledgeChunk {
  id: number;
  knowledge_item_id: number;
  chunk_index: number;
  heading_path: string;
  child_text: string;
  parent_text: string;
}

export interface KnowledgeItem {
  id: number;
  title: string;
  track: KnowledgeTrack;
  category: string;
  source_type: "curated" | "github_repo" | "nowcoder" | "local_file";
  source_ref: string;
  company_tag: string;
  summary: string;
  base_weight: number;
  recent_freq: number;
  computed_star: number;
  manual_star_override: number | null;
  display_star: number;
  mastery: MasteryLevel;
  review_count: number;
  chunk_count: number;
  created_at: string;
  updated_at: string;
}

export interface KnowledgeItemDetail extends KnowledgeItem {
  content_md: string;
  chunks: KnowledgeChunk[];
}

export interface KnowledgeCategoryCount {
  category: string;
  track: string;
  count: number;
}

export interface KnowledgeSourceCount {
  source: string;
  count: number;
}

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

export interface RepoPreset {
  id: string;
  name: string;
  repo_url: string;
  mirror_url: string;
  track: KnowledgeTrack;
  default_category: string;
  description: string;
}

export interface RepoSyncResult {
  ok: boolean;
  created_count: number;
  updated_count: number;
  chunk_count: number;
  message: string;
}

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

export interface NowcoderImportItemResult {
  knowledge_item_id: number;
  title: string;
  category: string;
  merged: boolean;
  similarity: number;
  recent_freq: number;
  display_star: number;
}

export interface NowcoderImportResult {
  created_count: number;
  merged_count: number;
  items: NowcoderImportItemResult[];
}

export interface SeedStarterResult {
  created_count: number;
  total_count: number;
  chunk_count: number;
}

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

export interface RagStatus {
  embedding_engine: string;
  embedding_model: string;
  embedding_dim: number;
  rerank_enabled: boolean;
  rerank_engine: string;
  rerank_model: string;
  chunk_count: number;
}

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

export interface RagChatMessage {
  id: string;
  role: "user" | "assistant";
  content: string;
  citations: RagChunkHit[];
  usedFallback?: boolean;
}
