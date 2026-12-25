/**
 * 简历工作台领域类型定义。
 * 涵盖结构化简历数据、原样式保真排版块（PDF/DOCX）、Agent Diff 改写提案、版本与快照模型。
 */

/** 简历中的单条要点文本，关联原始或结构化块 ID */
export interface ResumeBullet {
  block_id: string;
  text: string;
}

/** 简历顶部个人信息 */
export interface ResumeProfile {
  name: string;
  title: string;
  phone: string;
  email: string;
  location: string;
  github: string;
  summary: string;
}

/** 教育经历条目 */
export interface EducationItem {
  block_id: string;
  school: string;
  degree: string;
  major: string;
  period: string;
  highlights: string;
}

/** 工作/项目经历条目 */
export interface ExperienceItem {
  block_id: string;
  organization: string;
  role: string;
  period: string;
  tech_stack: string;
  bullets: ResumeBullet[];
}

/** AI 解析后的结构化简历数据 */
export interface ResumeStructuredData {
  profile: ResumeProfile;
  education: EducationItem[];
  skills: ResumeBullet[];
  experiences: ExperienceItem[];
  projects: ExperienceItem[];
  awards: ResumeBullet[];
}

/**
 * 原样式保真层中的单个排版文本块。
 * 坐标与尺寸均使用排版点（pt）为单位，供透明矢量叠加层与局部重绘使用。
 */
export interface OriginalBlock {
  block_id: string;
  text: string;
  x: number;
  y: number;
  width: number;
  height: number;
  font_size: number;
  font_family?: string;
  raw_font_name?: string;
  latin_font_name?: string;
  color: string;
  bold: boolean;
  italic?: boolean;
  line_height?: number;
  baseline_y?: number;
  text_indent?: number;
  /** Word 文档中的节点定位符，用于导出写回 */
  docx_locator: string;
  /** 是否已被用户或 Agent 编辑过 */
  edited?: boolean;
  /** 首次编辑前保留的原文，支持单段还原 */
  original_text?: string;
  /** 多块合并后被主块吸收的子块会被标记为隐藏 */
  hidden?: boolean;
  single_line?: boolean;
  merged_block_ids?: string[];
}

/** 原样式文档的单个页面，包含背景图与页面内所有文本块 */
export interface OriginalPage {
  page_index: number;
  width: number;
  height: number;
  background_image: string;
  original_image?: string;
  blocks: OriginalBlock[];
}

/** 原样式保真文档描述（支持 PDF 矢量底图叠加与 DOCX 段落流） */
export interface OriginalLayoutDocument {
  source_type: "pdf" | "docx";
  pages: OriginalPage[];
}

/** Agent 返回的段落改写 Diff 提案（用于红绿对比与一键采纳） */
export interface DiffProposal {
  block_id: string;
  original_text: string;
  proposed_text: string;
  reason: string;
}

/** 模板渲染模式可选的预设模板 ID */
export type ResumeTemplateId = "minimal_dev" | "compact_single" | "dual_column_tech";

/** 简历版本完整实体 */
export interface ResumeVersion {
  id: number;
  resume_id: number;
  title: string;
  track: string;
  source_file_type: string;
  version_name: string;
  render_mode: "template" | "original_style";
  template_id: ResumeTemplateId;
  bound_job_id: number | null;
  structured_data: ResumeStructuredData;
  original_layout: OriginalLayoutDocument | null;
  /** 结合关联 JD 检测出的缺失关键词 */
  missing_keywords: string[];
  exported_pdf_url: string | null;
  exported_image_url: string | null;
  updated_at: string;
  parse_warning?: string;
}

/** 历史修改快照摘要（用于列表展示与一键回滚） */
export interface ResumeSnapshot {
  id: number;
  version_id: number;
  change_summary: string;
  created_at: string;
}

/** 简历导出（PDF / 高清长图）结果 */
export interface ResumeExportResult {
  format: "pdf" | "png";
  download_url: string;
  file_path: string;
  engine_used: string;
  fallback_used: boolean;
  notice: string;
}
