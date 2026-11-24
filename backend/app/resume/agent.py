from collections.abc import AsyncIterator
import json
import logging
import re

from app.core.ai_service import AIServiceError
from app.resume.schemas import DiffProposal, ResumeAgentChatRequest, ResumeStructuredData

logger = logging.getLogger(__name__)

QUICK_ACTION_PROMPTS = {
    "star_quantify": "请按 STAR 法则（情境-任务-行动-量化结果）重写选中内容，补充关键技术手段与可信的工程量化维度（若原文无具体数字，请保留占位提示如 [X%] 或结合技术指标明确亮点）。",
    "match_jd": "请对照关联的目标岗位 JD，自然融入缺失的核心技术关键词，突出与该岗位的直接匹配度，严禁凭空编造未做过的经历。",
    "concise_one_page": "请在不丢失技术深度与量化成果的前提下，将选中内容压缩 25%~35%，使其更加紧凑凝练，帮助整份简历控制在单页以内。",
    "interviewer_critique": "请以大厂资深技术面试官视角指出选中内容的薄弱点与容易被追问的坑，并给出更具工程说服力的改写版本。",
}

AGENT_SYSTEM_PROMPT = """你是 OfferPilot 资深研发简历精修专家（专注 Java 后端与 AI 应用/大模型工程方向）。
请先用 2~4 句清晰中文给出诊断建议；然后**无论用户是让你提意见、点评还是直接改写，只要内容有可优化之处，在回复末尾必须输出**一个如下格式的 Markdown 代码块，供前端自动生成红绿 Diff 与一键采纳：
```diff_proposal
{"proposed_text": "改写后的完整替换文本（不要包含多余解释，多行请用 \\n 表示）", "reason": "一句话总结修改亮点"}
```
格式与风格要求：
1. 保持与简历原文一致的精炼排版风格，可适度使用 **关键词** 加粗核心技术栈或量化成果，不要输出 # 标题或额外说明文字到 proposed_text 中。
2. 严禁虚构不存在的工作经历或编造虚假公司名。"""

_DIFF_FENCE_RE = re.compile(
    r"```(?:diff_proposal|diff|json)?\s*(\{.*?\})\s*```",
    re.DOTALL | re.IGNORECASE,
)


def _try_parse_proposal_json(raw_json: str) -> dict | None:
    """Parse JSON tolerantly (handling unescaped newlines and trailing commas)."""
    candidates = [raw_json.strip()]
    # Remove trailing commas before closing braces/brackets
    cleaned = re.sub(r",\s*([}\]])", r"\1", candidates[0])
    if cleaned != candidates[0]:
        candidates.append(cleaned)
    # Also try escaping raw newlines inside JSON string values if strict=False fails
    escaped_nl = cleaned.replace("\r\n", "\n").replace("\n", "\\n")
    candidates.append(escaped_nl)

    for cand in candidates:
        try:
            parsed = json.loads(cand, strict=False)
            if isinstance(parsed, dict) and isinstance(parsed.get("proposed_text"), str):
                return parsed
        except json.JSONDecodeError:
            continue
    return None


def _find_proposal_match(full_text: str) -> tuple[tuple[int, int], dict] | None:
    """Locate the best diff_proposal JSON block (fenced first, then raw trailing JSON)."""
    # 1. Prefer fenced blocks (specifically ones containing proposed_text)
    fenced_matches = list(_DIFF_FENCE_RE.finditer(full_text))
    for match in reversed(fenced_matches):
        parsed = _try_parse_proposal_json(match.group(1))
        if parsed is not None:
            return match.span(), parsed

    # 2. Fallback: find a raw JSON object containing "proposed_text" near the end
    key_idx = full_text.rfind('"proposed_text"')
    if key_idx != -1:
        start = full_text.rfind("{", 0, key_idx)
        end = full_text.find("}", key_idx)
        while start != -1 and end != -1:
            candidate = full_text[start : end + 1]
            parsed = _try_parse_proposal_json(candidate)
            if parsed is not None:
                return (start, end + 1), parsed
            end = full_text.find("}", end + 1)
    return None


def extract_diff_proposal(full_text: str, block_id: str, original_text: str) -> DiffProposal | None:
    """Extract a structured DiffProposal from the assistant reply if valid."""
    found = _find_proposal_match(full_text)
    if not found:
        return None
    _, parsed = found
    raw_proposed = parsed.get("proposed_text")
    if not isinstance(raw_proposed, str):
        return None
    proposed = raw_proposed.strip()
    if not proposed:
        return None
    raw_reason = parsed.get("reason")
    reason = raw_reason.strip() if isinstance(raw_reason, str) else ""
    return DiffProposal(
        block_id=block_id,
        original_text=original_text,
        proposed_text=proposed,
        reason=reason,
    )


def strip_diff_block(full_text: str) -> str:
    """Remove the extracted diff_proposal block from the assistant reply."""
    found = _find_proposal_match(full_text)
    if not found:
        return full_text.strip()
    start, end = found[0]
    return (full_text[:start] + full_text[end:]).strip()


def _format_sse_event(payload: dict) -> str:
    return f"data: {json.dumps(payload, ensure_ascii=False)}\n\n"


async def stream_resume_agent_sse(
    *,
    ai_service,
    req: ResumeAgentChatRequest,
    structured: ResumeStructuredData,
    jd_text: str | None,
) -> AsyncIterator[str]:
    """Stream resume refinement deltas, optional diff_proposal, and completion/error SSE events."""
    preset_hint = QUICK_ACTION_PROMPTS.get(req.quick_action or "", "")
    user_parts = [
        f"【当前选中块 ID】：{req.selected_block_id}",
        f"【当前选中原文】：\n{req.selected_text}",
        f"【简历完整结构摘要】：\n{structured.model_dump_json()[:4000]}",
    ]
    if jd_text:
        user_parts.append(f"【关联目标岗位 JD】：\n{jd_text[:2500]}")
    if preset_hint:
        user_parts.append(f"【快捷精修目标】：{preset_hint}")
    user_parts.append(f"【用户补充指令】：{req.instruction}")

    messages = [
        {"role": "system", "content": AGENT_SYSTEM_PROMPT},
        {"role": "user", "content": "\n\n".join(user_parts)},
    ]

    accumulated = ""
    try:
        async for delta in ai_service.stream_chat_completion(messages, tier="primary", temperature=0.35):
            accumulated += delta
            yield _format_sse_event({"type": "delta", "content": delta})

        proposal = extract_diff_proposal(accumulated, req.selected_block_id, req.selected_text)
        if proposal is not None:
            yield _format_sse_event({"type": "diff_proposal", "proposal": proposal.model_dump()})
        yield _format_sse_event(
            {
                "type": "done",
                "clean_reply": strip_diff_block(accumulated),
                "has_proposal": proposal is not None,
            }
        )
    except AIServiceError as exc:
        logger.warning("Resume agent AI streaming error: %s", exc)
        yield _format_sse_event(
            {"type": "error", "message": str(exc), "partial_content": accumulated}
        )
    except Exception:  # noqa: BLE001
        logger.exception("Unexpected error during resume agent SSE stream")
        yield _format_sse_event(
            {
                "type": "error",
                "message": "简历精修流式生成失败，请稍后重试",
                "partial_content": accumulated,
            }
        )
