"""简历工作台 Pydantic 数据模型与 API 请求/响应契约定义。

涵盖两条核心数据链路：
1. 结构化模式（`ResumeStructuredData`）：由 LLM 解析得到的语义化章节数据，用于 3 套极客模板重排、JD 缺口分析及 Agent 上下文；
2. 原样式模式（`OriginalLayoutDocument`）：基于 PDF/DOCX 坐标与字体的版面还原树，支撑点击/框选直改、单块还原与矢量合成。
"""

from datetime import datetime
from typing import Literal
from pydantic import BaseModel, Field


class ResumeBullet(BaseModel):
    """单条要点文本（用于技能列表、获奖记录及经历要点）。"""

    block_id: str
    text: str


class ResumeProfile(BaseModel):
    """候选人基础资料与个人简介。"""

    name: str = ""
    title: str = ""
    phone: str = ""
    email: str = ""
    location: str = ""
    github: str = ""
    summary: str = ""


class EducationItem(BaseModel):
    """单段教育背景条目。"""

    block_id: str
    school: str = ""
    degree: str = ""
    major: str = ""
    period: str = ""
    highlights: str = ""


class ExperienceItem(BaseModel):
    """单段实习/工作经历或项目经历条目。"""

    block_id: str
    organization: str = ""
    role: str = ""
    period: str = ""
    tech_stack: str = ""
    bullets: list[ResumeBullet] = Field(default_factory=list)


class ResumeStructuredData(BaseModel):
    """简历完整结构化语义数据（模板模式与 AI 分析的数据源）。"""

    profile: ResumeProfile = Field(default_factory=ResumeProfile)
    education: list[EducationItem] = Field(default_factory=list)
    skills: list[ResumeBullet] = Field(default_factory=list)
    experiences: list[ExperienceItem] = Field(default_factory=list)
    projects: list[ExperienceItem] = Field(default_factory=list)
    awards: list[ResumeBullet] = Field(default_factory=list)


class OriginalBlock(BaseModel):
    """原样式版面中的单个可编辑文本块（含坐标、字体排版属性及还原状态）。"""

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
    # 首次编辑前保存的原始几何与字体快照，用于单块还原与局部矢量擦除定位
    original_snapshot: dict | None = None


class OriginalPage(BaseModel):
    """原样式文档中的单页描述（PDF 为点阵坐标页面，DOCX 默认汇总为第 0 页）。"""

    page_index: int
    width: float = 595.0
    height: float = 842.0
    background_image: str = ""
    original_image: str = ""
    blocks: list[OriginalBlock] = Field(default_factory=list)


class OriginalLayoutDocument(BaseModel):
    """原样式文档版面根对象，记录文档来源类型与逐页文本块列表。"""

    source_type: Literal["pdf", "docx"]
    pages: list[OriginalPage] = Field(default_factory=list)


class DiffProposal(BaseModel):
    """AI Agent 生成的结构化改写建议，供前端展示红绿 Diff 与一键采纳。"""

    block_id: str
    original_text: str
    proposed_text: str
    reason: str = ""


class ResumeVersionOut(BaseModel):
    """简历版本详情响应模型，聚合双模内容、JD 缺失关键词与导出文件链接。"""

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
    """更新简历版本元信息（重命名、切换渲染模式/模板、绑定或解绑目标 JD）请求体。"""

    version_name: str | None = None
    render_mode: Literal["template", "original_style"] | None = None
    template_id: Literal["minimal_dev", "compact_single", "dual_column_tech"] | None = None
    bound_job_id: int | None = None
    clear_bound_job: bool = False


class ResumeBlockUpdate(BaseModel):
    """单个文本块更新请求体（支持局部调整字号、加粗及按需创建历史快照）。"""

    block_id: str
    new_text: str
    mode: Literal["template", "original_style"] = "template"
    font_size: float | None = None
    bold: bool | None = None
    create_snapshot: bool = False
    change_summary: str = ""


class ResumeRegionUpdate(BaseModel):
    """多块框选区域原子更新请求体（PDF 下合并为主块并隐藏被吸收子块）。"""

    block_ids: list[str] = Field(..., min_length=1)
    new_text: str
    mode: Literal["template", "original_style"] = "template"
    create_snapshot: bool = True
    change_summary: str = ""
    font_size: float | None = None
    bold: bool | None = None


class ResumeForkRequest(BaseModel):
    """基于现有版本分叉创建新独立版本的请求体。"""

    version_name: str = Field(..., min_length=1)
    template_id: str | None = None


class ResumeSnapshotOut(BaseModel):
    """版本历史快照摘要响应模型。"""

    id: int
    version_id: int
    change_summary: str
    created_at: datetime


class ResumeAgentChatRequest(BaseModel):
    """简历 AI 精修对话请求体（支持快捷动作枚举与关联岗位 JD）。"""

    selected_block_id: str
    selected_text: str
    instruction: str
    quick_action: Literal["star_quantify", "match_jd", "concise_one_page", "interviewer_critique"] | None = None
    job_posting_id: int | None = None


class ResumeExportRequest(BaseModel):
    """简历导出格式请求体（pdf 或 png）。"""

    format: Literal["pdf", "png"] = "pdf"


class ResumeExportOut(BaseModel):
    """简历导出结果响应模型，包含下载地址、实际使用引擎及降级提示。"""

    format: str
    download_url: str
    file_path: str
    engine_used: str
    fallback_used: bool = False
    notice: str = ""
