"""知识库 Top 200 高频八股种子全集聚合导出模块（含 1★~5★ 分化与深度扩展）。

本模块负责将三大静态题库分片合并为统一的 ``STARTER_KNOWLEDGE_ITEMS``：
1. ``TOP200_JAVA_CORE``（74 题）：Java 基础、JVM、JUC 并发、Spring/微服务。
2. ``TOP200_JAVA_INFRA``（86 题）：MySQL、Redis、计网、OS、MQ 与高并发系统设计。
3. ``TOP200_AI``（40 题）：大模型原理、RAG 检索与 Agent 工程实战。

合并后的 200 道题目会经过 ``apply_top200_deepening`` 进行星级重校准与四段式深度题解重组，
最终由 ``knowledge_service.seed_starter_knowledge`` 批量切分并写入 SQLite 与 LanceDB。
"""

from app.interview.top200_ai import TOP200_AI
from app.interview.top200_deepening import apply_top200_deepening
from app.interview.top200_java_core import TOP200_JAVA_CORE
from app.interview.top200_java_infra import TOP200_JAVA_INFRA

# 聚合 200 道精选基础题目并统一执行星级标定与四段式内容重构
TOP200_KNOWLEDGE_ITEMS: list[dict] = apply_top200_deepening(
    [
        *TOP200_JAVA_CORE,
        *TOP200_JAVA_INFRA,
        *TOP200_AI,
    ]
)

# 对外暴露的默认启动种子题库别名（供 knowledge_service 导入使用）
STARTER_KNOWLEDGE_ITEMS: list[dict] = TOP200_KNOWLEDGE_ITEMS
