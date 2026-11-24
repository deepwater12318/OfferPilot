from datetime import datetime
from typing import Literal
from pydantic import BaseModel, Field


class ResumeBullet(BaseModel):
    block_id: str
    text: str


class ResumeProfile(BaseModel):
    name: str = ""
    title: str = ""
    phone: str = ""
    email: str = ""
    location: str = ""
    github: str = ""
    summary: str = ""


class EducationItem(BaseModel):
    block_id: str
    school: str = ""
    degree: str = ""
    major: str = ""
    period: str = ""
    highlights: str = ""


class ExperienceItem(BaseModel):
    block_id: str
    organization: str = ""
    role: str = ""
    period: str = ""
    tech_stack: str = ""
    bullets: list[ResumeBullet] = Field(default_factory=list)


class ResumeStructuredData(BaseModel):
    profile: ResumeProfile = Field(default_factory=ResumeProfile)
    education: list[EducationItem] = Field(default_factory=list)
    skills: list[ResumeBullet] = Field(default_factory=list)
    experiences: list[ExperienceItem] = Field(default_factory=list)
    projects: list[ExperienceItem] = Field(default_factory=list)
    awards: list[ResumeBullet] = Field(default_factory=list)


class OriginalBlock(BaseModel):
    block_id: str
    text: str
    x: float = 0.0
    y: float = 0.0
    width: float = 0.0
    height: float = 0.0
    font_size: float = 11.0
    font_family: str = ""
    raw_font_name: str = ""
    latin_font_name: str = ""
    color: str = "#0f172a"
    bold: bool = False
    italic: bool = False
    line_height: float = 0.0
    baseline_y: float = 0.0
    text_indent: float = 0.0
    docx_locator: str = ""  # e.g. "p:0" or "t:0:0:1:0"
    edited: bool = False
    original_text: str = ""
    hidden: bool = False
    single_line: bool = False
    merged_block_ids: list[str] = Field(default_factory=list)
    original_snapshot: dict | None = None


class OriginalPage(BaseModel):
    page_index: int
    width: float = 595.0
    height: float = 842.0
    background_image: str = ""
    original_image: str = ""
    blocks: list[OriginalBlock] = Field(default_factory=list)


class OriginalLayoutDocument(BaseModel):
    source_type: Literal["pdf", "docx"]
    pages: list[OriginalPage] = Field(default_factory=list)


class DiffProposal(BaseModel):
    block_id: str
    original_text: str
    proposed_text: str
    reason: str = ""


class ResumeVersionOut(BaseModel):
    id: int
    resume_id: int
    title: str
    track: str
    source_file_type: str
    version_name: str
    render_mode: Literal["template", "original_style"]
    template_id: str
    bound_job_id: int | None
    structured_data: ResumeStructuredData
    original_layout: OriginalLayoutDocument | None
    missing_keywords: list[str]
    exported_pdf_url: str | None
    exported_image_url: str | None
    updated_at: datetime
    parse_warning: str = ""


class ResumeVersionMetaUpdate(BaseModel):
    version_name: str | None = None
    render_mode: Literal["template", "original_style"] | None = None
    template_id: Literal["minimal_dev", "compact_single", "dual_column_tech"] | None = None
    bound_job_id: int | None = None
    clear_bound_job: bool = False


class ResumeBlockUpdate(BaseModel):
    block_id: str
    new_text: str
    mode: Literal["template", "original_style"] = "template"
    font_size: float | None = None
    bold: bool | None = None
    create_snapshot: bool = False
    change_summary: str = ""


class ResumeRegionUpdate(BaseModel):
    block_ids: list[str] = Field(..., min_length=1)
    new_text: str
    mode: Literal["template", "original_style"] = "template"
    create_snapshot: bool = True
    change_summary: str = ""
    font_size: float | None = None
    bold: bool | None = None


class ResumeForkRequest(BaseModel):
    version_name: str = Field(..., min_length=1)
    template_id: str | None = None


class ResumeSnapshotOut(BaseModel):
    id: int
    version_id: int
    change_summary: str
    created_at: datetime


class ResumeAgentChatRequest(BaseModel):
    selected_block_id: str
    selected_text: str
    instruction: str
    quick_action: Literal["star_quantify", "match_jd", "concise_one_page", "interviewer_critique"] | None = None
    job_posting_id: int | None = None


class ResumeExportRequest(BaseModel):
    format: Literal["pdf", "png"] = "pdf"


class ResumeExportOut(BaseModel):
    format: str
    download_url: str
    file_path: str
    engine_used: str
    fallback_used: bool = False
    notice: str = ""
