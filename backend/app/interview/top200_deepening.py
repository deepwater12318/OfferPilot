"""整合 Top 200 全量 1★~5★ 星级校准与四段式深度问答重构逻辑。

本模块将三份深度补充字典（``CORE_DEEP_SPECS``、``INFRA_DEEP_SPECS``、``AI_DEEP_SPECS``）
合并为统一索引 ``DEEP_SPECS_200``，用于在题库聚合阶段完成两项增强：
1. 星级权重校准：覆盖每道题目的 ``base_weight`` 与 ``recent_freq``，使 Top 200 呈现清晰的 1★~5★ 优先级梯度。
2. 四段式回答模板重组：将零散 Markdown 重排为「一句话核心结论 -> 底层原理与核心机制 -> 关键实现与参数对照 -> 面试官连环追问与工程兜底」，既便于候选人背诵，也利于父子分块器生成高纯度检索切片。
"""

from __future__ import annotations

from copy import deepcopy

from app.interview.top200_deep_ai import AI_DEEP_SPECS
from app.interview.top200_deep_core import CORE_DEEP_SPECS
from app.interview.top200_deep_infra import INFRA_DEEP_SPECS

# 合并 Java 核心、基础设施、AI 三大板块的 200 题深度校准规格（以 source_ref 为键）
DEEP_SPECS_200: dict[str, tuple[float, int, str, str, str]] = {
    **CORE_DEEP_SPECS,
    **INFRA_DEEP_SPECS,
    **AI_DEEP_SPECS,
}


def _reformat_content_md(original_md: str, summary: str, code_or_table: str, followup_extra: str) -> str:
    """将原有题干重组为结构化四段式 Markdown（核心结论 -> 底层原理 -> 关键代码/参数 -> 连环追问）。

    参数说明:
        original_md: 静态题库原始 Markdown 正文。
        summary: 深度规格中的一句话核心结论。
        code_or_table: 源码示例、调优参数或对比表格。
        followup_extra: 额外补充的大厂连环追问 Q&A。
    """
    marker = "## 面试高分追问 / 工程兜底"
    text = (original_md or "").strip()
    # 统一将原始的“## 核心原理”标题归一化为“## 底层原理与核心机制”
    if text.startswith("## 核心原理"):
        text = "## 底层原理与核心机制" + text[len("## 核心原理"):]
    elif "## 核心原理" in text:
        text = text.replace("## 核心原理", "## 底层原理与核心机制", 1)
    elif not text.startswith("## "):
        text = f"## 底层原理与核心机制\n{text}"

    # 拆出原有追问段落并把深度追问追加到末尾，保证逻辑闭环不丢失旧内容
    if marker in text:
        core_part, follow_part = text.split(marker, 1)
        follow_section = f"## 面试官连环追问与工程兜底\n{follow_part.strip()}\n{followup_extra.strip()}"
    else:
        core_part = text
        follow_section = f"## 面试官连环追问与工程兜底\n{followup_extra.strip()}"

    return (
        f"## 一句话核心结论\n{summary.strip()}\n\n"
        f"{core_part.strip()}\n\n"
        f"## 关键实现与参数对照\n{code_or_table.strip()}\n\n"
        f"{follow_section.strip()}"
    )


def apply_top200_deepening(items: list[dict]) -> list[dict]:
    """返回经过 1★~5★ 星级校准与内容深度扩展后的 Top 200 条目拷贝。

    注意：通过 ``deepcopy`` 生成副本而不原地修改原列表；若发现某道题缺少对应的
    ``DEEP_SPECS_200`` 校准项会直接抛出 ``ValueError``，确保题库完整性。
    """
    enriched: list[dict] = []
    for raw in items:
        item = deepcopy(raw)
        ref = item.get("source_ref", "")
        spec = DEEP_SPECS_200.get(ref)
        if spec is None:
            raise ValueError(f"Missing deep spec calibration for curated source_ref: {ref}")
        base_weight, recent_freq, summary, code_or_table, followup_extra = spec
        item["base_weight"] = base_weight
        item["recent_freq"] = recent_freq
        item["content_md"] = _reformat_content_md(
            item.get("content_md", ""),
            summary=summary,
            code_or_table=code_or_table,
            followup_extra=followup_extra,
        )
        enriched.append(item)
    return enriched
