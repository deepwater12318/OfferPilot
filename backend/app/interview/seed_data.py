"""知识库 Top 200 高频八股种子全集聚合导出模块（含 1★~5★ 分化与深度扩展）。"""

from app.interview.top200_ai import TOP200_AI
from app.interview.top200_deepening import apply_top200_deepening
from app.interview.top200_java_core import TOP200_JAVA_CORE
from app.interview.top200_java_infra import TOP200_JAVA_INFRA

TOP200_KNOWLEDGE_ITEMS: list[dict] = apply_top200_deepening(
    [
        *TOP200_JAVA_CORE,
        *TOP200_JAVA_INFRA,
        *TOP200_AI,
    ]
)

STARTER_KNOWLEDGE_ITEMS: list[dict] = TOP200_KNOWLEDGE_ITEMS
