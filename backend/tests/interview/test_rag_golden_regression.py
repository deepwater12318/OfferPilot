"""RAG 黄金数据集回归测试：以 20 道高频 Java 后端与 AI 工程核心题验证混合检索 Top-5 召回率、SSE 引用溯源及 Rerank 状态。

Mock/Fixture 策略：
- 初始化 Top 200 内置种子知识库后，基于本地确定性向量与 BM25 混合检索执行端到端回归断言（要求召回率 >= 90%）。
"""

import json
import re


# 20 道覆盖 Java 后端与 AI 应用方向的黄金评测题集（赛道、查询词、期望命中的知识点 source_ref）
GOLDEN_RAG_20: list[tuple[str, str, str]] = [
    ("java_backend", "CMS G1 ZGC 染色指针与读屏障原理区别", "curated://jvm-gc-g1-zgc"),
    ("java_backend", "ThreadPoolExecutor 核心参数执行流程与动态线程池", "curated://threadpool-executors"),
    ("java_backend", "AQS CLH 双向队列与 ConcurrentHashMap 1.8 锁粒度", "curated://aqs-concurrenthashmap"),
    ("java_backend", "Redisson 分布式锁 WatchDog 看门狗自动续期与主从脑裂", "curated://redis-redlock-watchdog"),
    ("java_backend", "缓存穿透 缓存击穿 缓存雪崩以及 Canal 订阅 Binlog 删缓存", "curated://redis-cache-avalanche-consistency"),
    ("java_backend", "MySQL MVCC ReadView 快照读与间隙锁 Gap Lock 防止幻读", "curated://mysql-mvcc-readview"),
    ("java_backend", "InnoDB B+Tree 聚簇索引 覆盖索引与索引下推 ICP", "curated://mysql-innodb-btree"),
    ("java_backend", "Redo Log Buffer Binlog 两阶段提交 2PC 怎么恢复", "curated://mysql-redo-undo-binlog"),
    ("java_backend", "TCP 四次挥手大量 TIME_WAIT 状态和 2MSL SO_REUSEADDR", "curated://net-tcp-timewait"),
    ("java_backend", "epoll 红黑树 rdlist 以及 Kafka sendfile 零拷贝 zero copy", "curated://os-epoll-zero-copy"),
    ("ai_app", "RAG Small-to-Big Parent-Child 父子索引切分怎么提升上下文完整度", "curated://rag-chunking-parent-child"),
    ("ai_app", "RAG Hybrid 混合检索 RRF 倒数排名融合与 Cross-Encoder Rerank 重排", "curated://rag-hybrid-rrf-rerank"),
    ("ai_app", "RAG 幻觉治理与 RAGAS Faithfulness Context Recall 指标怎么测", "curated://rag-evaluation-hallucination"),
    ("ai_app", "HNSW 分层导航小世界图向量索引和 LanceDB 本地持久化", "curated://rag-embedding-hnsw-lancedb"),
    ("ai_app", "Agent ReAct Thought Action Observation 与 Plan-and-Execute Reflection", "curated://agent-react-plan-execute"),
    ("ai_app", "Function Calling JSON Schema 结构化工具调用和 MCP 协议", "curated://agent-function-calling-mcp"),
    ("ai_app", "Agent 短期工作记忆 长期语义记忆与 Context Engineering 压缩", "curated://agent-memory-context-engineering"),
    ("ai_app", "LLM 推理 KV Cache PagedAttention vLLM 与 Speculative Decoding 投机采样", "curated://llm-vllm-kvcache-inference"),
    ("java_backend", "Kafka acks all min.insync.replicas ISR 不丢失以及消费积压幂等防重", "curated://mq-kafka-backlog-idempotent"),
    ("java_backend", "HTTP/1.1 队头阻塞 HTTP/2 多路复用帧结构与 HTTP/3 QUIC 0-RTT", "curated://net-http2-http3-quic"),
]


# 验证 20 道黄金评测题的 Top-5 召回率达到 90% 以上，且 RAG 流式问答能返回带 [1] 引用标注的结构化回答
async def test_rag_golden_20_questions_top5_accuracy_and_sse_citations(api_client, db_session):
    from app.core.models import KnowledgeItem

    seed_resp = await api_client.post("/api/interview/knowledge/seed-starter")
    assert seed_resp.status_code == 200
    assert seed_resp.json()["total_count"] == 200

    ref_by_id = {
        row.id: row.source_ref
        for row in db_session.query(KnowledgeItem.id, KnowledgeItem.source_ref).all()
    }

    hits_count = 0
    missed_cases: list[tuple[str, list[str]]] = []
    for track, query, expected_ref in GOLDEN_RAG_20:
        resp = await api_client.post(
            "/api/interview/rag/search",
            json={"query": query, "track": track, "top_k": 5},
        )
        assert resp.status_code == 200
        hits = resp.json()
        assert len(hits) >= 1
        returned_refs = [ref_by_id.get(h["knowledge_item_id"], "") for h in hits]
        if expected_ref in returned_refs:
            hits_count += 1
        else:
            missed_cases.append((query, returned_refs))

    hit_rate = hits_count / len(GOLDEN_RAG_20)
    assert hit_rate >= 0.90, f"Top-5 hit rate {hit_rate:.2%} < 90%; missed={missed_cases}"

    async with api_client.stream(
        "POST",
        "/api/interview/rag/chat",
        json={"query": "Redis 分布式锁 WatchDog 怎么续期，主从切换会怎样？", "track": "java_backend", "top_k": 5},
    ) as stream_resp:
        assert stream_resp.status_code == 200
        events = []
        async for raw_line in stream_resp.aiter_lines():
            if raw_line.startswith("data: "):
                events.append(json.loads(raw_line[6:]))

    event_types = [e["type"] for e in events]
    assert "citations" in event_types
    assert "delta" in event_types
    assert "done" in event_types

    done_evt = next(e for e in events if e["type"] == "done")
    citations = done_evt["citations"]
    assert len(citations) >= 1
    assert "[1]" in done_evt["clean_reply"]
    assert "## 底层原理" in done_evt["clean_reply"] or "## 一句话核心结论" in done_evt["clean_reply"]
    assert not any(c["child_text"].strip().startswith("#") for c in citations)

    status_resp = await api_client.get("/api/interview/rag/status")
    assert status_resp.status_code == 200
    assert status_resp.json()["rerank_enabled"] is True
