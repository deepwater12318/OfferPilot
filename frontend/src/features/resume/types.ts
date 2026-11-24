export interface ResumeBullet {
  block_id: string;
  text: string;
}

export interface ResumeProfile {
  name: string;
  title: string;
  phone: string;
  email: string;
  location: string;
  github: string;
  summary: string;
}

export interface EducationItem {
  block_id: string;
  school: string;
  degree: string;
  major: string;
  period: string;
  highlights: string;
}

export interface ExperienceItem {
  block_id: string;
  organization: string;
  role: string;
  period: string;
  tech_stack: string;
  bullets: ResumeBullet[];
}

export interface ResumeStructuredData {
  profile: ResumeProfile;
  education: EducationItem[];
  skills: ResumeBullet[];
  experiences: ExperienceItem[];
  projects: ExperienceItem[];
  awards: ResumeBullet[];
}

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
  docx_locator: string;
  edited?: boolean;
  original_text?: string;
  hidden?: boolean;
  single_line?: boolean;
  merged_block_ids?: string[];
}

export interface OriginalPage {
  page_index: number;
  width: number;
  height: number;
  background_image: string;
  original_image?: string;
  blocks: OriginalBlock[];
}

export interface OriginalLayoutDocument {
  source_type: "pdf" | "docx";
  pages: OriginalPage[];
}

export interface DiffProposal {
  block_id: string;
  original_text: string;
  proposed_text: string;
  reason: string;
}

export type ResumeTemplateId = "minimal_dev" | "compact_single" | "dual_column_tech";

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
  missing_keywords: string[];
  exported_pdf_url: string | null;
  exported_image_url: string | null;
  updated_at: string;
  parse_warning?: string;
}

export interface ResumeSnapshot {
  id: number;
  version_id: number;
  change_summary: string;
  created_at: string;
}

export interface ResumeExportResult {
  format: "pdf" | "png";
  download_url: string;
  file_path: string;
  engine_used: string;
  fallback_used: boolean;
  notice: string;
}
