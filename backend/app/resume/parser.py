"""简历纯文本 LLM 结构化解析器。

将从 PDF/DOCX 提取的纯文本交由大语言模型解析为标准 `ResumeStructuredData`（包含个人信息、
教育背景、技能、工作经历、项目经历、荣誉奖项），用于模板渲染与 JD 关键词缺口比对。
当未提取到有效文本、LLM 密钥未配置或返回格式异常时，自动降级为纯文本行结构，保证上传流程不中断。
"""

import json
import re

from app.resume.schemas import (
    ExperienceItem,
    ResumeBullet,
    ResumeProfile,
    ResumeStructuredData,
)

PARSE_SYSTEM_PROMPT = """你是专业的中文研发简历结构化解析器。
将用户提供的简历纯文本解析为严格 JSON，必须包含以下顶层键：
profile(name,title,phone,email,location,github,summary),
education([{block_id,school,degree,major,period,highlights}]),
skills([{block_id,text}]),
experiences([{block_id,organization,role,period,tech_stack,bullets:[{block_id,text}]}]),
projects([{block_id,organization,role,period,tech_stack,bullets:[{block_id,text}]}]),
awards([{block_id,text}]).
禁止输出 Markdown 代码块之外的任何解释。每个 block_id 必须全局唯一。"""


def fallback_parse_plain_text(plain_text: str) -> ResumeStructuredData:
    """当 LLM 解析失败或文档纯文本为空时，构造保底的纯文本条目结构，确保工作台仍可正常加载与精修。"""
    lines = [ln.strip() for ln in plain_text.splitlines() if ln.strip()]
    name = lines[0][:30] if lines else "未命名候选人"
    bullets = [
        ResumeBullet(block_id=f"raw_b{idx}", text=ln)
        for idx, ln in enumerate(lines[1:], start=1)
    ]
    return ResumeStructuredData(
        profile=ResumeProfile(name=name, title="软件研发工程师"),
        projects=[
            ExperienceItem(
                block_id="raw_proj_1",
                organization="简历正文（点击或框选任意条目精修）",
                role="",
                period="",
                bullets=bullets,
            )
        ]
        if bullets
        else [],
    )


def _extract_json_object(raw: str) -> str:
    """从模型原始回复中剥离 ```json 代码围栏或前后说明文字，提取最外层 JSON 对象。"""
    cleaned = raw.strip()
    fence = re.search(r"```(?:json)?\s*(\{.*\})\s*```", cleaned, re.DOTALL)
    if fence:
        return fence.group(1)
    start = cleaned.find("{")
    end = cleaned.rfind("}")
    if start != -1 and end > start:
        return cleaned[start : end + 1]
    return cleaned


def _has_structured_content(parsed: ResumeStructuredData) -> bool:
    """校验解析出的结构化数据是否至少包含任意有效内容，避免全空模型通过校验。"""
    return bool(
        parsed.profile.name.strip()
        or parsed.profile.title.strip()
        or parsed.profile.summary.strip()
        or parsed.education
        or parsed.skills
        or parsed.experiences
        or parsed.projects
        or parsed.awards
    )


async def parse_resume_to_structured_with_status(
    ai_service, plain_text: str
) -> tuple[ResumeStructuredData, str]:
    """调用 LLM 将简历纯文本解析为 ResumeStructuredData，返回 `(结构化数据, 警告提示)`。

    无论大模型是否可用都不会抛出异常阻断上传；失败时降级返回保底结构并附带可读提示。
    """
    if not plain_text.strip():
        return (
            fallback_parse_plain_text(plain_text),
            "简历文档未提取到有效文本，已降级为默认结构。",
        )
    try:
        raw = await ai_service.chat_completion(
            [
                {"role": "system", "content": PARSE_SYSTEM_PROMPT},
                # 限制输入前 12000 字符以控制单次解析 Token 成本
                {"role": "user", "content": plain_text[:12000]},
            ],
            tier="primary",
            temperature=0.1,
        )
        data = json.loads(_extract_json_object(raw))
        parsed = ResumeStructuredData.model_validate(data)
        if not _has_structured_content(parsed):
            return (
                fallback_parse_plain_text(plain_text),
                "AI 返回的简历结构为空或字段不匹配，已降级为纯文本结构，请在 AI 设置页检查模型配置后点击「AI 重新解析」。",
            )
        return parsed, ""
    except Exception as exc:  # noqa: BLE001
        reason = str(exc).strip() or type(exc).__name__
        if len(reason) > 160:
            reason = reason[:160] + "..."
        warning = (
            f"AI 解析失败（{reason}），已降级为纯文本结构，"
            "请在 AI 设置页配置正确密钥后点击「AI 重新解析」。"
        )
        return fallback_parse_plain_text(plain_text), warning


async def parse_resume_to_structured(ai_service, plain_text: str) -> ResumeStructuredData:
    """仅返回结构化解析结果的便捷封装（忽略降级告警信息）。"""
    parsed, _ = await parse_resume_to_structured_with_status(ai_service, plain_text)
    return parsed
