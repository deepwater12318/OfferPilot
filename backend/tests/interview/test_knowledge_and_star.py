"""面试知识库与星级评估测试：覆盖星级计算与人工覆盖、父子分块切分、Top 200 种子初始化、本地 Git 仓库同步去噪、批量清理、文件/牛客网语义去重导入及六大八股预设清理打分。

Mock/Fixture 策略：
- 结合 api_client、db_session 与 tmp_path 在离线环境下测试完整知识库管线（使用 512 维确定性本地嵌入模型与 git init 临时仓库）。
"""

from pathlib import Path
import subprocess

from app.core.models import KnowledgeChunk, KnowledgeItem
from app.interview.chunker import chunk_markdown_parent_child, compute_knowledge_star
from app.interview.embeddings import LocalDeterministicEmbedder, cosine_similarity


# 验证知识点星级确定性计算公式、人工手动覆盖星级优先级，以及清除覆盖后恢复系统算分
async def test_star_rating_formula_and_manual_override(api_client):
    # Check deterministic bounded formula: W * 0.6 + min(5, 1 + log2(1 + F)) * 0.4
    assert compute_knowledge_star(5.0, 15) == 5.0
    assert compute_knowledge_star(1.0, 0) == 1.0
    assert 4.0 <= compute_knowledge_star(4.5, 8) <= 4.7

    # Create a custom knowledge item
    resp = await api_client.post(
        "/api/interview/knowledge",
        json={
            "title": "Caffeine 与 Redis 本地多级缓存一致性",
            "track": "java_backend",
            "category": "Redis 缓存与分布式",
            "content_md": "## 多级缓存架构\nCaffeine L1 本地缓存配合 Redis Pub/Sub 广播失效。\n\n## 监控指标\n关注命中率与 P99 延迟。",
            "base_weight": 4.0,
            "recent_freq": 3,
        },
    )
    assert resp.status_code == 201
    created = resp.json()
    item_id = created["id"]
    assert created["computed_star"] == compute_knowledge_star(4.0, 3)
    assert created["display_star"] == created["computed_star"]
    assert created["chunk_count"] >= 2

    # Manual star override takes precedence
    patch_resp = await api_client.patch(
        f"/api/interview/knowledge/{item_id}",
        json={"manual_star_override": 5.0, "mastery": "fuzzy", "increment_review": True},
    )
    assert patch_resp.status_code == 200
    patched = patch_resp.json()
    assert patched["manual_star_override"] == 5.0
    assert patched["display_star"] == 5.0
    assert patched["mastery"] == "fuzzy"
    assert patched["review_count"] == 1

    # Clearing manual override restores computed_star
    clear_resp = await api_client.patch(
        f"/api/interview/knowledge/{item_id}",
        json={"clear_manual_star": True},
    )
    assert clear_resp.status_code == 200
    assert clear_resp.json()["manual_star_override"] is None
    assert clear_resp.json()["display_star"] == created["computed_star"]


# 验证 Markdown 父子分块器不会在代码块内按 # 误切分，且子块剥离标题前缀同时保留更完整的父块上下文
def test_parent_child_chunker_preserves_heading_and_parent_context():
    md = (
        "# Redis 持久化机制\n\n"
        "## 空父标题过渡\n"
        "### 子章节带代码块\n"
        "```bash\n# shell comment should not split\nredis-cli --bigkeys\n```\n\n"
        "## RDB 与 AOF 对比\n"
        + "RDB 是全量二进制快照，通过 fork 写时复制（Copy-On-Write）减少主线程阻塞。" * 5
        + "\n\n"
        + "AOF 以追加写日志记录每次写命令，支持 everysec 每秒异步刷盘与重写瘦身。" * 5
        + "\n\n## AOF 混合持久化\n"
        + "Redis 4.0+ 开启 aof-use-rdb-preamble 后，AOF 重写前半部分写 RDB 二进制头部，后半部分追加增量命令，兼具快速加载与低丢失风险。"
    )
    chunks = chunk_markdown_parent_child(title="Redis 持久化机制", content_md=md)
    assert len(chunks) >= 2
    assert any("RDB 与 AOF 对比" in c["heading_path"] for c in chunks)
    assert all(
        c["child_text"].strip()
        and not c["child_text"].lstrip().startswith("#")
        and len(c["parent_text"]) >= len(c["child_text"])
        for c in chunks
    )


# 验证 Top 200 内置八股种子库幂等导入、离线扩展、本地 Git 仓库同步过滤随笔/广告与增量更新检测
async def test_seed_starter_idempotent_and_offline_local_repo_sync(api_client, tmp_path: Path):
    # First starter seed populates Top 200 curated Java & AI items with 5-tier stars
    r1 = await api_client.post("/api/interview/knowledge/seed-starter")
    assert r1.status_code == 200
    data1 = r1.json()
    assert data1["created_count"] == 200
    assert data1["total_count"] == 200
    assert data1["chunk_count"] >= 600

    listed = (await api_client.get("/api/interview/knowledge?page_size=200")).json()
    assert len(listed["categories"]) == 12
    assert listed["high_star_count"] >= 20
    assert listed["mid_star_count"] >= 30
    stars = [it["display_star"] for it in listed["items"]]
    assert any(s >= 4.6 for s in stars)
    assert any(3.8 <= s < 4.6 for s in stars)
    assert any(2.8 <= s < 3.8 for s in stars)
    assert any(1.8 <= s < 2.8 for s in stars)
    assert any(s < 1.8 for s in stars)

    # Check RAG status endpoint reports 512-dim & reranker enabled
    rag_status = (await api_client.get("/api/interview/rag/status")).json()
    assert rag_status["embedding_dim"] == 512
    assert rag_status["rerank_enabled"] is True

    # Second seed without refresh_existing is idempotent; refresh_existing=true updates curated items
    r2 = await api_client.post("/api/interview/knowledge/seed-starter")
    assert r2.status_code == 200
    assert r2.json()["created_count"] == 0
    assert r2.json()["total_count"] == 200

    r_refresh = await api_client.post("/api/interview/knowledge/seed-starter?refresh_existing=true")
    assert r_refresh.status_code == 200
    assert r_refresh.json()["total_count"] == 200

    # AI expand deterministic fallback extends content cleanly
    first_id = listed["items"][0]["id"]
    exp_resp = await api_client.post(f"/api/interview/knowledge/{first_id}/expand")
    assert exp_resp.status_code == 200
    assert "## 面试答题深挖清单（离线结构化扩展）" in exp_resp.json()["content_md"]

    # Prepare a local Git repo with technical docs + frontmatter + essay/ad noise (no network needed)
    local_repo = tmp_path / "sample-notes"
    (local_repo / "mysql").mkdir(parents=True)
    (local_repo / "mysql" / "innodb-locks.md").write_text(
        "# InnoDB 锁机制：Record Lock、Gap Lock 与 Next-Key Lock\n\n"
        "RR 隔离级别下 InnoDB 使用临键锁解决幻读问题；等值查询唯一索引命中记录时会退化为行锁。\n\n"
        "实际高并发写入链路需要关注唯一索引冲突产生的 Gap Lock 死锁风险，尽量把大事务拆小并在应用层重试。\n\n"
        "补充：RC 隔离级别配合 Binlog ROW 模式可以大幅降低间隙锁带来的并发阻塞。",
        encoding="utf-8",
    )
    (local_repo / "docs" / "ai").mkdir(parents=True)
    (local_repo / "docs" / "ai" / "ai-system-design-interview-questions.md").write_text(
        "---\n"
        "title: AI 系统设计面试题总结\n"
        "description: 覆盖模型网关、RAG、Memory 与 Tool Calling 高频考点。\n"
        "---\n\n"
        "::: tip\n关注公众号 JavaGuide 回复资料免费领取PDF，知识星球专属优惠\n:::\n\n"
        "## 模型网关与可观测性\n"
        "模型网关需要实现多供应商统一协议转换、限流熔断、Prompt 缓存命中率统计与 Token 配额控制。\n\n"
        "同时应对 RAG 召回切片做严格权限隔离与引用溯源，避免越权泄密与无依据幻觉编造。\n\n"
        "在线评估阶段需要接入 OpenTelemetry 追踪首字 TTFT、单字 TPOT、Tool Calling 成功率与人工反馈闭环。",
        encoding="utf-8",
    )
    (local_repo / "docs" / "about-the-author").mkdir(parents=True)
    (local_repo / "docs" / "about-the-author" / "feelings-after-one-month.md").write_text(
        "# 入职一个月随笔\n\n这是一篇完全不属于面试八股的个人随笔感想文章，即使字数超过二百字也不应该被导入知识库。" * 3,
        encoding="utf-8",
    )
    (local_repo / "docs" / "zhishixingqiu-promo.md").write_text(
        "# 知识星球优惠券领取指南\n\n扫码关注公众号回复优惠券免费领取广告内容，加入星球解锁全部专栏。" * 3,
        encoding="utf-8",
    )
    subprocess.run(["git", "init"], cwd=str(local_repo), check=True, capture_output=True)

    sync_resp = await api_client.post(
        "/api/interview/repos/sync",
        json={"local_path": str(local_repo), "track": "java_backend", "max_files": 20},
    )
    assert sync_resp.status_code == 200
    sync_data = sync_resp.json()
    assert sync_data["ok"] is True
    assert sync_data["created_count"] == 2  # essay & ad-heavy files skipped!

    # Verify frontmatter extracted into clean title/summary & AI route detected
    all_after = (await api_client.get("/api/interview/knowledge?q=AI%20%E7%B3%BB%E7%BB%9F%E8%AE%BE%E8%AE%A1")).json()["items"]
    assert len(all_after) == 1
    ai_item = all_after[0]
    assert ai_item["title"] == "AI 系统设计面试题总结"
    assert ai_item["track"] == "ai_app"
    assert "---" not in ai_item["summary"]
    ai_detail = (await api_client.get(f"/api/interview/knowledge/{ai_item['id']}")).json()
    assert "知识星球" not in ai_detail["content_md"]
    assert "title: AI 系统设计面试题总结" not in ai_detail["content_md"]

    # Unchanged files on re-sync skip redundant indexing cleanly
    sync_noop = await api_client.post(
        "/api/interview/repos/sync",
        json={"local_path": str(local_repo), "track": "java_backend", "max_files": 20},
    )
    assert sync_noop.status_code == 200
    assert sync_noop.json()["created_count"] == 0
    assert sync_noop.json()["updated_count"] == 0

    # Modifying a file triggers incremental re-chunking & update rather than creating a duplicate
    (local_repo / "mysql" / "innodb-locks.md").write_text(
        "# InnoDB 锁机制：Record Lock、Gap Lock 与 Next-Key Lock\n\n"
        "RR 隔离级别下 InnoDB 使用临键锁解决幻读问题；等值查询唯一索引命中记录时会退化为行锁。\n\n"
        "更新补充：排查死锁优先执行 SHOW ENGINE INNODB STATUS，定位最近一次死锁事务持锁与等待索引。",
        encoding="utf-8",
    )
    sync_again = await api_client.post(
        "/api/interview/repos/sync",
        json={"local_path": str(local_repo), "track": "java_backend", "max_files": 20},
    )
    assert sync_again.status_code == 200
    assert sync_again.json()["created_count"] == 0
    assert sync_again.json()["updated_count"] == 1


# 验证单条删除与批量删除知识点时，关联的父子知识切片也会一并清理且自动忽略不存在的 ID
async def test_single_and_batch_delete_knowledge_items(api_client, db_session):
    created_ids: list[int] = []
    for idx in range(3):
        resp = await api_client.post(
            "/api/interview/knowledge",
            json={
                "title": f"待清理临时知识点-{idx}",
                "track": "java_backend",
                "category": "Java 基础与集合",
                "content_md": f"## 要点 {idx}\n测试批量删除与单条删除的向量和全文索引联动清理逻辑。",
            },
        )
        assert resp.status_code == 201
        created_ids.append(resp.json()["id"])

    # Single delete
    del_single = await api_client.delete(f"/api/interview/knowledge/{created_ids[0]}")
    assert del_single.status_code == 204
    assert (await api_client.get(f"/api/interview/knowledge/{created_ids[0]}")).status_code == 404

    # Batch delete remaining two (plus nonexistent id ignored gracefully)
    del_batch = await api_client.post(
        "/api/interview/knowledge/batch-delete",
        json={"ids": [created_ids[1], created_ids[2], 999999]},
    )
    assert del_batch.status_code == 200
    assert del_batch.json()["deleted_count"] == 2
    assert db_session.query(KnowledgeItem).filter(KnowledgeItem.id.in_(created_ids)).count() == 0
    assert db_session.query(KnowledgeChunk).filter(KnowledgeChunk.knowledge_item_id.in_(created_ids)).count() == 0


# 验证直接上传本地 Markdown 与单页 PDF 文件导入知识库并生成可检索分块
async def test_local_md_and_pdf_upload_import(api_client, tmp_path: Path):
    import fitz

    # Upload markdown file
    md_resp = await api_client.post(
        "/api/interview/import/file",
        data={"track": "ai_app", "category": "RAG 检索与 Rerank"},
        files={"file": ("hybrid-rag.md", "# 混合检索优化\n\n使用 RRF 融合稠密向量与 BM25。", "text/markdown")},
    )
    assert md_resp.status_code == 201
    assert md_resp.json()["title"] == "混合检索优化"

    # Create a real single-page PDF via PyMuPDF and upload
    pdf_path = tmp_path / "notes.pdf"
    doc = fitz.open()
    page = doc.new_page()
    page.insert_text((50, 80), "Distributed Transaction Saga and TCC Pattern\nCompensating actions ensure eventual consistency.")
    doc.save(str(pdf_path))
    doc.close()

    pdf_resp = await api_client.post(
        "/api/interview/import/file",
        data={"track": "java_backend", "category": "Redis 缓存与分布式"},
        files={"file": ("saga-tcc.pdf", pdf_path.read_bytes(), "application/pdf")},
    )
    assert pdf_resp.status_code == 201
    pdf_created = pdf_resp.json()
    assert pdf_created["chunk_count"] >= 1
    pdf_detail = (await api_client.get(f"/api/interview/knowledge/{pdf_created['id']}")).json()
    assert pdf_detail["source_type"] == "local_file"


# 验证牛客面经批量导入能自动拆题，并与已有相似知识点语义合并累加频次、公司标签和星级
async def test_nowcoder_import_splits_and_semantic_dedups(api_client, db_session):
    seed_resp = await api_client.post(
        "/api/interview/knowledge",
        json={
            "title": "Redis 分布式锁 WatchDog 续期机制与主从切换脑裂丢锁如何处理？",
            "track": "java_backend",
            "category": "Redis 缓存与分布式",
            "company_tag": "美团",
            "summary": "Redisson WatchDog 每隔 10s 续期至 30s，Lua 原子删锁，主从切换风险与 RedLock 权衡。",
            "content_md": "## WatchDog 自动续期\n默认 leaseTime=-1 时启用看门狗后台定时线程每隔 10 秒检查持锁状态并续期。",
            "base_weight": 4.2,
            "recent_freq": 5,
        },
    )
    assert seed_resp.status_code == 201
    seed_item = seed_resp.json()

    nowcoder_raw = (
        "1. Redis 分布式锁 WatchDog 续期机制与主从切换脑裂丢锁如何处理？\n"
        "面试官追问如果 Redis 主节点宕机从节点未同步怎么办。\n\n"
        "2. Netty Epoll 空轮询 Bug 原理及官方是如何解决的？\n"
        "JDK NIO Selector 可能触发无效唤醒导致 CPU 100%，Netty 通过统计轮询次数超过 512 后重建 Selector 修复。"
    )
    imp_resp = await api_client.post(
        "/api/interview/import/nowcoder",
        json={"raw_text": nowcoder_raw, "company": "字节后端一面", "track": "java_backend"},
    )
    assert imp_resp.status_code == 200
    res = imp_resp.json()
    assert res["merged_count"] >= 1
    assert res["created_count"] >= 1

    updated = (await api_client.get(f"/api/interview/knowledge/{seed_item['id']}")).json()
    assert updated["recent_freq"] == 6
    assert "字节后端一面" in updated["company_tag"]
    assert updated["computed_star"] >= seed_item["computed_star"]

    near_vec_a = [1.0, 0.2, 0.0, 0.0] + [0.0] * 380
    near_vec_b = [0.99, 0.21, 0.0, 0.0] + [0.0] * 380
    other_vec = [0.0, 0.0, 1.0, 0.5] + [0.0] * 380
    assert cosine_similarity(near_vec_a, near_vec_b) >= 0.88
    assert cosine_similarity(near_vec_a, other_vec) < 0.5

    embedder = LocalDeterministicEmbedder()
    v_redis = embedder.embed_sync("Redis WatchDog 分布式锁续期与 Redisson Lua 脚本")
    v_paraphrase = embedder.embed_sync("Redisson 看门狗 WatchDog 分布式锁怎么续期，主从切换会怎样")
    v_agent = embedder.embed_sync("LLM Agent ReAct Function Calling 上下文窗口压缩")
    assert cosine_similarity(v_redis, v_paraphrase) > cosine_similarity(v_redis, v_agent)
    assert isinstance(db_session.query(KnowledgeItem).count(), int)
    assert db_session.query(KnowledgeChunk).count() >= 2


# 验证六大八股预设仓库清单、推广广告与失效图片清洗、合集文章拆分原子知识点及按来源标签筛选
async def test_six_bagu_repo_presets_cleaning_scoring_and_source_filter(api_client):
    from app.interview.ingest import (
        _infer_track_and_category,
        clean_markdown_and_extract_meta,
        extract_atomic_knowledge_points,
        list_repo_presets,
        score_repo_article_importance,
    )

    presets = list_repo_presets()
    assert len(presets) == 6
    preset_map = {p.id: p for p in presets}
    assert "xiaolincoder/CS-Base" in preset_map["xiaolincoding"].repo_url
    assert {"javaguide", "xiaolincoding", "cs_notes", "tobebetterjavaer", "advanced_java", "llm_interview_note"} <= set(preset_map)

    raw_note = (
        "# TCP 三次握手深入解析\n\n"
        "> 本文来自 cowbi 的投稿~\n\n"
        "二哥的编程星球专属优惠，扫码关注公众号回复 666 领取资料\n\n"
        "![本地失效配图](./images/broken.png)\n\n"
        "![握手图解](https://cdn.xiaolincoding.com/tcp-handshake.png)\n\n"
        + "三次握手核心目的是同步双方初始序列号 ISN 并确认双向收发信道畅通。" * 4
    )
    title, _, cleaned, skip = clean_markdown_and_extract_meta(raw_note, "tcp-handshake.md")
    assert skip is False
    assert title == "TCP 三次握手深入解析"
    assert "./images/broken.png" not in cleaned
    assert "编程星球" not in cleaned
    assert "投稿" not in cleaned
    assert "https://cdn.xiaolincoding.com/tcp-handshake.png" in cleaned

    # Pure TOC/link-index doc must be skipped
    toc_doc = "\n".join(f"- [问题 {i}](./doc-{i}.md)" for i in range(12))
    assert extract_atomic_knowledge_points(toc_doc, "toc.md") == []

    # Multi-Q&A compilation splits into atomic knowledge points cleanly, skips 前言/总结, disambiguates generic headings
    multi_qa = (
        "# Java 集合常见面试题总结\n\n"
        "### 前言\n"
        + ("这是一篇非常完整的集合高频总结前言，介绍阅读路线。" * 4)
        + "\n\n## HashMap 核心解析\n\n"
        + "### ⭐️ HashMap 1.7 与 1.8 区别是什么？\n"
        + ("JDK 1.7 采用数组加链表头插法，JDK 1.8 升级为数组加链表加红黑树尾插法，避免并发扩容死链。" * 6)
        + "\n\n### 扩容机制\n"
        + ("默认负载因子 0.75，容量超过阈值翻倍触发 resize，并通过高位掩码位运算决定桶下标迁移。" * 6)
        + "\n\n### Vector 和 Stack 的区别（了解即可）\n"
        + ("Vector 与 Stack 属于早期遗留同步集合容器，每个方法直接粗粒度 synchronized，日常工程统一已被取代。" * 6)
        + "\n\n### 总结\n"
        + ("以上是今天集合部分全部面试题，祝顺利上岸。" * 4)
    )
    pts = extract_atomic_knowledge_points(multi_qa, "java-collection-questions-01.md", "docs/java/collection/java-collection-questions-01.md")
    pt_titles = [p["title"] for p in pts]
    assert len(pts) == 3
    assert any("HashMap 1.7 与 1.8 区别是什么" in t for t in pt_titles)
    assert any("HashMap 核心解析：扩容机制" == t for t in pt_titles)
    assert not any("前言" in t or "总结" in t for t in pt_titles)
    p_hi = next(p for p in pts if "HashMap 1.7" in p["title"])
    p_lo = next(p for p in pts if "Vector" in p["title"])
    assert p_hi["boost_high"] is True
    assert p_lo["demote_low"] is True
    w_hi, f_hi = score_repo_article_importance("java/collection.md", p_hi["title"], p_hi["content_md"], "Java 基础与集合", boost_high=p_hi["boost_high"])
    w_lo, f_lo = score_repo_article_importance("java/collection.md", p_lo["title"], p_lo["content_md"], "Java 基础与集合", demote_low=p_lo["demote_low"])
    assert compute_knowledge_star(w_hi, f_hi) >= 4.6
    assert compute_knowledge_star(w_lo, f_lo) <= 2.5

    assert _infer_track_and_category("leetcode/binary-tree.md", title="二叉树递归")[1] == "数据结构与算法"
    assert _infer_track_and_category("design-patterns/singleton.md", title="单例模式")[1] == "设计模式与工程架构"

    w5, f5 = score_repo_article_importance("mysql/mvcc.md", "MySQL MVCC 与 InnoDB 索引源码", "```sql\nSELECT 1;\n```\n![](https://x.png)\n" + "内容" * 1200, "MySQL 事务与索引")
    w1, f1 = score_repo_article_importance("basics/hello-world.md", "Java 环境搭建与 HelloWorld", "安装 JDK 配置环境变量", "Java 基础与集合")
    assert compute_knowledge_star(w5, f5) >= 4.6
    assert compute_knowledge_star(w1, f1) <= 2.0

    # Source filter API works cleanly
    await api_client.post(
        "/api/interview/knowledge",
        json={
            "title": "Doocs 秒杀防超卖架构",
            "track": "java_backend",
            "category": "系统设计与高并发场景",
            "company_tag": "Doocs Advanced-Java",
            "content_md": "## 秒杀漏斗\nRedis Lua 预扣减库存结合 MQ 异步削峰。",
        },
    )
    resp = await api_client.get("/api/interview/knowledge?source_tag=Doocs%20Advanced-Java")
    assert resp.status_code == 200
    data = resp.json()
    assert data["total"] == 1
    assert any(s["source"] == "Doocs Advanced-Java" for s in data["sources"])
