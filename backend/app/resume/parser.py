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
    """Build a minimal structured resume when LLM parsing fails or text is empty."""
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


async def parse_resume_to_structured(ai_service, plain_text: str) -> ResumeStructuredData:
    """Parse extracted resume plain text into ResumeStructuredData via LLM with fallback."""
    if not plain_text.strip():
        return fallback_parse_plain_text(plain_text)
    try:
        raw = await ai_service.chat_completion(
            [
                {"role": "system", "content": PARSE_SYSTEM_PROMPT},
                {"role": "user", "content": plain_text[:12000]},
            ],
            tier="primary",
            temperature=0.1,
        )
        data = json.loads(_extract_json_object(raw))
        parsed = ResumeStructuredData.model_validate(data)
        if not _has_structured_content(parsed):
            return fallback_parse_plain_text(plain_text)
        return parsed
    except Exception:  # noqa: BLE001
        return fallback_parse_plain_text(plain_text)
