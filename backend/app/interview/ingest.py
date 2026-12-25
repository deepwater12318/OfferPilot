"""面试知识库多源数据摄取与清洗入库模块（GitHub 开源仓库、牛客面经、本地文档）。

核心链路：
1. **GitHub / 本地 Markdown 目录同步（``sync_markdown_repo`` / ``sync_all_preset_repos``）**：
   - 支持浅克隆/拉取六大预设八股仓库（JavaGuide、小林 coding、CS-Notes、二哥面渣逆袭、Doocs Advanced-Java、LLM Interview Note）及国内镜像回退；
   - 过滤非技术目录/文件与公众号/知识星球引流块（``_is_excluded_markdown_path`` / ``clean_markdown_and_extract_meta``）；
   - 通过 ``extract_atomic_knowledge_points`` 在代码围栏保护下把大篇幅文档拆分为原子级知识点，并自动推断赛道分类与 1★~5★ 初始权重（``score_repo_article_importance``）；
   - 按 ``source_ref`` 与归一化标题去重（重复命中则提升 ``recent_freq`` 与星级），并按 60 篇一批集中切分、向量化后调用 ``index_manager.bulk_upsert_items`` 批量建索引。
2. **牛客面经智能拆解与语义去重（``import_nowcoder_experience``）**：
   - 支持大模型 JSON 拆题与离线正则兜底拆题；
   - 基于余弦相似度（阈值 ``>= 0.88``）或归一化标题精确匹配执行语义去重，命中旧题时合并补充内容并拉升频次星级。
3. **本地个人文档导入（``import_local_document``）**：
   - 支持 ``.md`` / ``.markdown`` / ``.txt`` 与 ``.pdf``（基于 PyMuPDF ``fitz`` 逐页抽取文本），清洗后实时切片建索引。
"""

import asyncio
import json
import logging
from pathlib import Path
import re
import subprocess
import fitz
from sqlalchemy.orm import Session

from app.config import Settings
from app.core.ai_service import AIServiceError
from app.core.models import KnowledgeChunk, KnowledgeItem
from app.interview.chunker import chunk_markdown_parent_child, compute_knowledge_star
from app.interview.embeddings import EmbeddingService, cosine_similarity
from app.interview.knowledge_service import is_ai_service_ready, sync_item_chunks_and_index
from app.interview.schemas import (
    NowcoderImportItemResult,
    NowcoderImportRequest,
    NowcoderImportResult,
    RepoBatchSyncItemOut,
    RepoBatchSyncResult,
    RepoPresetOut,
    RepoSyncRequest,
    RepoSyncResult,
)
from app.interview.vector_store import HybridIndexManager

logger = logging.getLogger(__name__)

# 内置六大主流开源八股与大模型面试仓库预设（自带国内加速镜像备用地址）
REPO_PRESETS: list[RepoPresetOut] = [
    RepoPresetOut(
        id="javaguide",
        name="JavaGuide（Java 后端面试全量宝典）",
        repo_url="https://github.com/Snailclimb/JavaGuide.git",
        mirror_url="https://gh-proxy.com/https://github.com/Snailclimb/JavaGuide.git",
        track="java_backend",
        default_category="Java 基础与集合",
        description="Java 基础、JVM、JUC 并发、Spring/微服务、MySQL、Redis、系统设计与分布式全量文档。",
    ),
    RepoPresetOut(
        id="xiaolincoding",
        name="小林 coding（CS-Base 图解八股全库）",
        repo_url="https://github.com/xiaolincoder/CS-Base.git",
        mirror_url="https://gh-proxy.com/https://github.com/xiaolincoder/CS-Base.git",
        track="java_backend",
        default_category="计算机网络",
        description="《图解网络》《图解系统》《图解 MySQL》《图解 Redis》全量图解 Markdown 原文。",
    ),
    RepoPresetOut(
        id="cs_notes",
        name="CyC2018 CS-Notes（算法与系统底层核心）",
        repo_url="https://github.com/CyC2018/CS-Notes.git",
        mirror_url="https://gh-proxy.com/https://github.com/CyC2018/CS-Notes.git",
        track="java_backend",
        default_category="数据结构与算法",
        description="剑指 Offer/LeetCode 题解、操作系统、计网、设计模式、系统设计与数据库经典面试笔记。",
    ),
    RepoPresetOut(
        id="tobebetterjavaer",
        name="二哥的 Java 进阶之路（面渣逆袭全集）",
        repo_url="https://github.com/itwanger/toBeBetterJavaer.git",
        mirror_url="https://gh-proxy.com/https://github.com/itwanger/toBeBetterJavaer.git",
        track="java_backend",
        default_category="Java 基础与集合",
        description="《面渣逆袭》系列与 Java/并发/JVM/Spring/Redis/RocketMQ/AI Agent 全套大白话精讲。",
    ),
    RepoPresetOut(
        id="advanced_java",
        name="Doocs Advanced-Java（大厂高并发与分布式进阶）",
        repo_url="https://github.com/doocs/advanced-java.git",
        mirror_url="https://gh-proxy.com/https://github.com/doocs/advanced-java.git",
        track="java_backend",
        default_category="系统设计与高并发场景",
        description="深耕高并发、分布式锁、消息队列、分库分表、微服务架构演进与线上高可用。",
    ),
    RepoPresetOut(
        id="llm_interview_note",
        name="LLM Interview Note（大模型 & RAG & Agent 八股）",
        repo_url="https://github.com/wdndev/llm_interview_note.git",
        mirror_url="https://gh-proxy.com/https://github.com/wdndev/llm_interview_note.git",
        track="ai_app",
        default_category="大模型与 RAG 检索",
        description="大模型基础、Transformer、RLHF/DPO、微调量化、RAG 检索与 Agent 面试高频精选。",
    ),
]


def list_repo_presets() -> list[RepoPresetOut]:
    """返回前端仓库同步弹窗展示的预设开源八股仓库列表。"""
    return list(REPO_PRESETS)


# 非技术正文目录黑名单（如随笔、广告、学习路线、工具配置等，避免污染检索库）
_EXCLUDED_DIR_NAMES: set[str] = {
    "about-the-author",
    "about",
    "zhuanlan",
    "books",
    "roadmap",
    "open-source-project",
    "snippets",
    "tools",
    "interview-preparation",
    "media",
    "scripts",
    ".vuepress",
    ".github",
    ".git",
    "node_modules",
    "public",
    "assets",
    "nice-article",
    "gongzhonghao",
    "pdf",
    "zhishixingqiu",
    "images",
    "img",
    "static",
    "appendix",
    "diary",
    "life",
    "download",
    "course",
    "video",
    "resource",
    "study-route",
    "xuexiluxian",
    "ide",
    "intellij",
    "vscode",
    "mac",
    "windows",
    "blog",
    "suibi",
    "gongju",
    "overview",
    "shezhao",
    "xiaozhao",
    "donate",
    "sponsor",
    "extra",
    "news",
    "weekly",
    "offer",
    "city",
    "basic-extra-meal",
    "xianliaolaoke",
    "szjy",
    "cityselect",
    "xuexijianyi",
    "kaiyuan",
    "common-tool",
    "mianjing",
}

_EXCLUDED_EXACT_STEMS: set[str] = {
    "home",
    "readme",
    "index",
    "summary",
    "todo",
    "changelog",
    "contributing",
    "license",
    "about",
    "menu",
    "toc",
    "sidebar",
    "preface",
}

_EXCLUDED_FILE_KEYWORDS: tuple[str, ...] = (
    "zhishixingqiu",
    "xingqiu",
    "gongzhonghao",
    "wechat",
    "sponsor",
    "advertise",
    "promotion",
    "essay",
    "feelings",
    "college-life",
    "internet-addiction",
    "stolen",
    "100k-star",
    "six-years",
    "changelog",
    "contributing",
    "license",
    "readme",
    "summary",
    "sidebar",
    "donate",
    "gongju",
    "xuexiluxian",
    "study-route",
)

# 广告/引流语句、二维码外链与 VuePress 容器过滤正则
_PROMO_LINE_RE = re.compile(
    r"(知识星球|星球优惠|星球专属|二哥的编程星球|加微信|个人微信|关注.{0,8}公众号|"
    r"回复.{0,12}领取|扫码关注|长按识别|点击购买|免费领取\s*PDF|JavaGuide\s*专属|"
    r"小林.{0,8}星球|广告赞助|公众号[：:]|微信搜|微信群|交流群|QQ群|打赏|赞赏|"
    r"沉默王二.*星球|作者微信|私信领取|点击下方卡片|阅读原文|B站视频合集|"
    r"本文来自.{0,25}投稿|投稿[~～\s]*$|^>\s*作者[：:]|原文链接[：:]|"
    r"大家好[，,]\s*我是|我是小林|我是二哥|欢迎关注|点个赞|一键三连|面试鸭)",
    flags=re.IGNORECASE,
)
_PROMO_IMAGE_RE = re.compile(
    r"^!\[[^\]]*\]\([^\)]*(?:xingqiu|zhishixingqiu|gongzhonghao|wechat|qr|qrcode|ad|banner|sponsor|promo|avatar|badge|shields\.io)[^\)]*\)\s*$",
    flags=re.IGNORECASE,
)
_RELATIVE_IMAGE_RE = re.compile(r"^!\[[^\]]*\]\((?!https?://)[^\)]+\)\s*$", flags=re.IGNORECASE)
_HTML_IMG_PROMO_RE = re.compile(
    r"<img\b[^>]*(?:src=[\"'](?!https?://)|xingqiu|gongzhonghao|wechat|qr|qrcode|sponsor|avatar)[^>]*>",
    flags=re.IGNORECASE,
)
_HTML_IMG_EXTRACT_RE = re.compile(
    r"<img\b[^>]*src=[\"'](https?://[^\"']+)[\"'][^>]*>",
    flags=re.IGNORECASE,
)
_FRONTMATTER_RE = re.compile(r"^---\s*\r?\n(.*?)\r?\n---\s*(?:\r?\n|$)", flags=re.DOTALL)
_HTML_COMMENT_RE = re.compile(r"<!--.*?-->", flags=re.DOTALL)
_VUEPRESS_CONTAINER_RE = re.compile(r"^\s*:::\s*.*$")


def _is_excluded_markdown_path(md_path: Path, root_dir: Path) -> bool:
    """判断仓库内的 Markdown 路径是否属于非技术目录、索引文件或引流文章，命中则跳过。"""
    try:
        rel_parts = md_path.relative_to(root_dir).parts
    except ValueError:
        rel_parts = md_path.parts
    for part in rel_parts[:-1]:
        low_part = part.lower()
        if low_part in _EXCLUDED_DIR_NAMES or low_part.startswith("."):
            return True
    stem_low = md_path.stem.lower()
    if stem_low in _EXCLUDED_EXACT_STEMS:
        return True
    name_low = md_path.name.lower()
    if any(kw in name_low for kw in _EXCLUDED_FILE_KEYWORDS):
        return True
    return False


def _unquote_yaml_val(val: str) -> str:
    """去除 YAML Frontmatter 属性值两端的单双引号。"""
    s = val.strip()
    if len(s) >= 2 and ((s[0] == '"' and s[-1] == '"') or (s[0] == "'" and s[-1] == "'")):
        s = s[1:-1].strip()
    return s


def clean_markdown_and_extract_meta(raw_md: str, filename: str) -> tuple[str, str, str, bool]:
    """剥离 YAML Frontmatter、失效相对路径图片、HTML 注释及引流广告块。

    返回值：``(title, summary, clean_md, should_skip)``，当清洗后正文过短（<140 字）或广告行占比 >35% 时 ``should_skip=True``。
    """
    text = (raw_md or "").replace("\r\n", "\n").lstrip("\ufeff")
    fm_title = ""
    fm_desc = ""
    fm_match = _FRONTMATTER_RE.match(text)
    if fm_match:
        fm_block = fm_match.group(1)
        for ln in fm_block.splitlines():
            if ":" not in ln or ln.lstrip().startswith("-"):
                continue
            key, val = ln.split(":", 1)
            k = key.strip().lower()
            v = _unquote_yaml_val(val)
            if k == "title" and v:
                fm_title = v[:240]
            elif k in ("description", "summary") and v:
                fm_desc = v[:200]
        text = text[fm_match.end() :]

    text = _HTML_COMMENT_RE.sub("", text)
    text = _HTML_IMG_PROMO_RE.sub("", text)
    text = _HTML_IMG_EXTRACT_RE.sub(r"\n![架构图解](\1)\n", text)

    raw_lines = text.splitlines()
    kept_lines: list[str] = []
    non_empty_total = 0
    promo_removed = 0
    for ln in raw_lines:
        s = ln.strip()
        if not s:
            kept_lines.append("")
            continue
        non_empty_total += 1
        if _VUEPRESS_CONTAINER_RE.match(s):
            continue
        if _PROMO_IMAGE_RE.match(s) or _PROMO_LINE_RE.search(s):
            promo_removed += 1
            continue
        if _RELATIVE_IMAGE_RE.match(s):
            continue
        kept_lines.append(ln)

    cleaned_md = re.sub(r"\n{3,}", "\n\n", "\n".join(kept_lines)).strip()
    should_skip = len(cleaned_md) < 140 or (
        non_empty_total > 0 and (promo_removed / non_empty_total) > 0.35
    )

    h1_title = ""
    body_summary = ""
    for line in cleaned_md.splitlines():
        s = line.strip()
        if not s or s in ("---", "***", "___"):
            continue
        if s.startswith("# ") and not h1_title:
            h1_title = s[2:].strip()[:240]
            continue
        if not s.startswith("#") and not s.startswith("```") and not s.startswith("!") and not s.startswith(">"):
            candidate = re.sub(r"[*`\[\]]", "", s).strip()[:160]
            if candidate and not candidate.startswith("---"):
                body_summary = candidate
                break

    fallback_stem = Path(filename).stem.replace("-", " ").replace("_", " ").strip() or "未命名笔记"
    title = fm_title or h1_title or fallback_stem
    summary = fm_desc or body_summary or title
    return title, summary, cleaned_md, should_skip


def _infer_track_and_category(
    rel_path: str,
    *,
    title: str = "",
    track_hint: str = "java_backend",
    fallback: str = "",
) -> tuple[str, str]:
    """根据相对路径与标题关键字自动推断知识所属赛道（``java_backend`` / ``ai_app``）及二级分类。"""
    low = f"{rel_path} {title}".lower()
    if any(k in low for k in ("agent", "mcp", "tool", "react", "function calling", "multi-agent", "prompt", "context-engineering", "memory")):
        return "ai_app", "Agent 编排与工程实战"
    if any(k in low for k in ("docs/ai/", "/ai/", "llm_interview", "rag", "embed", "rerank", "vector", "llm", "langchain", "ragas", "kv cache", "pagedattention", "transformer", "lora", "rlhf", "dpo", "sft", "大模型")):
        return "ai_app", "大模型与 RAG 检索"
    if any(k in low for k in ("redis", "cache", "缓存", "redisson", "布隆过滤", "bloom")):
        return "java_backend", "Redis 缓存与分布式"
    if any(k in low for k in ("mysql", "innodb", "sql", "mvcc", "database", "b+树", "b+tree", "聚簇索引", "聚集索引", "覆盖索引", "回表", "慢查询", "binlog", "redolog", "undolog", "索引", "事务", "分库分表")):
        return "java_backend", "MySQL 事务与索引"
    if any(k in low for k in ("jvm", "gc", "g1", "zgc", "类加载", "字节码", "oom", "运行时数据区", "metaspace")):
        return "java_backend", "JVM 与垃圾回收"
    if any(k in low for k in ("concurrent", "juc", "thread", "aqs", "lock", "volatile", "synchronized", "并发", "线程池", "cas")):
        return "java_backend", "JUC 并发编程"
    if any(k in low for k in ("spring", "mybatis", "dubbo", "nacos", "sentinel", "微服务", "ioc", "aop")):
        return "java_backend", "Spring 与微服务"
    if any(k in low for k in ("kafka", "rocketmq", "rabbitmq", "mq", "distributed", "seata", "cap", "raft", "分布式", "消息队列", "zookeeper", "etcd")):
        return "java_backend", "消息队列与分布式系统"
    if any(k in low for k in ("system-design", "high-performance", "high-availability", "seckill", "秒杀", "高并发", "限流", "高可用", "系统设计", "短链", "排行榜")):
        return "java_backend", "系统设计与高并发场景"
    if any(k in low for k in ("network", "tcp", "udp", "http", "https", "dns", "websocket", "quic", "计网", "网络")):
        return "java_backend", "计算机网络"
    if any(k in low for k in ("/os/", "os_", "linux", "epoll", "zero-copy", "零拷贝", "操作系统", "进程", "虚拟内存", "文件系统", "deadlock", "死锁")):
        return "java_backend", "操作系统与 Linux"
    if any(k in low for k in ("leetcode", "algorithm", "剑指", "binary-tree", "二叉树", "动态规划", "回溯", "链表", "排序算法", "data-structure", "数据结构", "算法")):
        return "java_backend", "数据结构与算法"
    if any(k in low for k in ("design-pattern", "design_pattern", "设计模式", "单例模式", "工厂模式", "观察者模式", "solid", "架构模式", "面向对象设计", "refactor")):
        return "java_backend", "设计模式与工程架构"
    if any(k in low for k in ("java", "collection", "hashmap", "generics", "reflection", "string", "io", "nio", "netty", "泛型", "反射", "集合")):
        return "java_backend", "Java 基础与集合"

    inferred_track = "ai_app" if track_hint == "ai_app" else "java_backend"
    if fallback:
        return inferred_track, fallback
    return (
        ("ai_app", "大模型与 RAG 检索")
        if inferred_track == "ai_app"
        else ("java_backend", "Java 基础与集合")
    )


def _infer_category_from_path(rel_path: str, *, track: str, fallback: str) -> str:
    """仅返回推断后的二级分类名称（供牛客拆题与本地导入复用）。"""
    _, cat = _infer_track_and_category(rel_path, track_hint=track, fallback=fallback)
    return cat


# 星级重要度关键词分层：5★ 必考核心 / 4★ 进阶原理 / 低优先级入门概述
_SCORE_TIER_5_KEYS = (
    "hashmap", "concurrenthashmap", "aqs", "threadpool", "线程池", "volatile", "synchronized",
    "mvcc", "b+tree", "b+树", "innodb", "redolog", "binlog", "undolog", "索引",
    "分布式锁", "redisson", "watchdog", "缓存穿透", "缓存击穿", "缓存雪崩", "双写一致",
    "jvm", "g1", "zgc", "oom", "类加载", "双亲委派", "bean生命周期", "循环依赖", "transactional",
    "tcp三次握手", "四次挥手", "time_wait", "epoll", "零拷贝", "kafka", "raft", "cap",
    "秒杀", "seckill", "rag", "rerank", "agent", "mcp", "kv cache", "pagedattention", "面渣逆袭", "面试题总结",
)
_SCORE_TIER_4_KEYS = (
    "原理", "源码", "深入", "机制", "调优", "排查", "高并发", "分布式", "微服务",
    "spring", "mybatis", "rocketmq", "netty", "http/2", "http/3", "https", "tls",
    "虚拟内存", "死锁", "布隆过滤", "lru", "设计模式", "动态规划", "二叉树", "lora", "rlhf",
)
_SCORE_LOW_SIGNALS = (
    "helloworld", "hello world", "环境搭建", "安装", "配置指南", "基础语法", "注释",
    "关键字", "变量类型", "命名规范", "发展历史", "简介", "概述", "概念对比",
    "maven", "git", "shortcut", "工具",
)


def score_repo_article_importance(
    rel_path: str,
    title: str,
    content_md: str,
    category: str,
    *,
    boost_high: bool = False,
    demote_low: bool = False,
) -> tuple[float, int]:
    """结合标题信号词、正文字数与代码/图解密度，评估开源知识点重要度并返回 ``(base_weight, recent_freq)``。"""
    low_title = f"{rel_path} {title}".lower()
    body_len = len(content_md or "")

    if demote_low and not boost_high:
        return (1.6, 0) if body_len < 1600 else (2.4, 1)

    if any(k in low_title for k in _SCORE_LOW_SIGNALS) and not any(k in low_title for k in _SCORE_TIER_5_KEYS) and not boost_high:
        if body_len < 1800:
            return 1.5, 0
        return 2.4, 1

    score = 2.6
    t5_hits = sum(1 for k in _SCORE_TIER_5_KEYS if k in low_title)
    t4_hits = sum(1 for k in _SCORE_TIER_4_KEYS if k in low_title)
    if t5_hits >= 2 or (boost_high and (t5_hits >= 1 or t4_hits >= 1)):
        score = 4.9
    elif t5_hits == 1 or boost_high:
        score = 4.5
    elif t4_hits >= 2:
        score = 4.1
    elif t4_hits == 1:
        score = 3.7
    elif category in ("数据结构与算法", "操作系统与 Linux", "计算机网络"):
        score = 3.3
    elif body_len >= 2400:
        score = 3.5
    elif body_len < 700:
        score = 2.1

    has_code = "```" in (content_md or "")
    has_diagram = "![" in (content_md or "")
    if score >= 4.5 and (body_len >= 1200 or (has_code or has_diagram) or boost_high):
        base_weight = min(5.0, score + 0.1)
        freq = 12 if base_weight >= 4.8 else 9
    elif score >= 3.8:
        base_weight = min(4.5, score + (0.2 if body_len >= 1800 else 0.0))
        freq = 7 if base_weight >= 4.2 else 5
    elif score >= 2.8:
        base_weight = min(3.7, score)
        freq = 3 if body_len >= 1000 else 2
    elif score >= 1.9:
        base_weight = 2.3
        freq = 1
    else:
        base_weight = 1.4
        freq = 0
    return round(base_weight, 1), freq


_SKIP_HEADING_KEYWORDS = (
    "前言", "引言", "导读", "目录", "思维导图", "总结", "小结", "小总结",
    "写在最后", "参考文章", "参考资料", "推荐阅读", "延伸阅读", "学习路线",
    "复习时先抓住哪些问题", "按准备时间安排复习", "致谢", "投稿", "关于作者",
    "公众号", "知识星球", "面试前准备",
)
_GENERIC_HEADING_SET = {
    "原理", "底层原理", "实现原理", "分类", "优缺点", "特点", "区别",
    "使用场景", "应用场景", "适用场景", "扩容机制", "底层结构", "数据结构",
    "底层实现", "基本概念", "实现方式", "注意事项", "常见问题", "工作流程",
    "核心流程", "执行流程", "核心概念", "概念", "定义", "作用", "优势",
    "缺点", "对比", "概述", "机制", "参数", "调优", "实战", "解决方式", "解决方案",
}
_LINK_BULLET_RE = re.compile(r"^\s*[-*]\s*\[[^\]]+\]\([^\)]+\)")
_HEADING_LINE_RE = re.compile(r"^(#{1,3})\s+(.+?)\s*$")
_HEADING_PREFIX_NOISE_RE = re.compile(
    r"^(?:[⭐️⭐🌟🔥💡✅❓🚀📌🎯]+\s*|\[(?:高频|必考|重点|了解)\]\s*|\d+(?:\.\d+)*\\?[.、)）]\s*|Q\d+[:：]\s*|\([0-9一二三四五六七八九十]+\)\s*)+"
)
_DOC_TITLE_SUFFIX_RE = re.compile(
    r"(常见面试题总结|面试题总结|常见面试题|面试题|专题总结|面渣逆袭|源码分析|原理剖析|详解|实战|全解|[（(][上中下\d]+[)）])"
)


def _is_skip_section_heading(heading: str) -> bool:
    """判断小节标题是否为前言、导读、参考资料等非考点章节。"""
    clean = re.sub(r"[\s：:（）()]+", "", heading).lower()
    if clean in ("参考", "最后", "简介", "引言", "前言"):
        return True
    return any(kw in clean for kw in _SKIP_HEADING_KEYWORDS)


def _clean_heading_decorators(raw_heading: str) -> tuple[str, bool, bool]:
    """清理标题中的序号/Emoji/高频徽标，并识别提权（``boost``）与降权（``demote``）信号。"""
    boost = bool(re.search(r"[⭐️⭐🌟🔥]|高频|必考|必问|重要", raw_heading))
    demote = bool(re.search(r"了解即可|（了解）|\(了解\)|拓展阅读", raw_heading))
    cleaned = _HEADING_PREFIX_NOISE_RE.sub("", raw_heading.strip()).strip()
    cleaned = re.sub(r"[（(]\s*(?:了解即可|了解|高频|必考)\s*[)）]", "", cleaned).strip()
    cleaned = cleaned.strip("# ").strip()
    return cleaned or raw_heading.strip(), boost, demote


def _extract_doc_topic(doc_title: str) -> str:
    """从长篇汇总文档标题中剥离“常见面试题总结”等后缀，提取核心主题词用于消歧前缀。"""
    topic = _DOC_TITLE_SUFFIX_RE.sub("", doc_title).strip()
    for sep in ("：", ":", "—", "|"):
        if sep in topic and len(topic.split(sep, 1)[0].strip()) >= 2:
            topic = topic.split(sep, 1)[0].strip()
            break
    return topic[:28] or doc_title[:28]


def _disambiguate_section_title(clean_h: str, parent_h2: str, doc_title: str) -> str:
    """为过于宽泛的短标题（如“底层原理”、“优缺点”）补全上级 H2 或文档主题前缀（如“HashMap：底层原理”）。"""
    doc_topic = _extract_doc_topic(doc_title)
    h_low = clean_h.lower()
    is_short_generic = (
        h_low in _GENERIC_HEADING_SET
        or (len(clean_h) <= 7 and not re.search(r"[A-Za-z]{2,}", clean_h))
    )
    if not is_short_generic:
        return clean_h[:240]

    prefix = ""
    if parent_h2 and not _is_skip_section_heading(parent_h2) and parent_h2.lower() not in _GENERIC_HEADING_SET:
        if parent_h2.lower() != h_low:
            prefix = parent_h2[:32]
    if not prefix:
        prefix = doc_topic
    if prefix and prefix.lower() not in h_low:
        return f"{prefix}：{clean_h}"[:240]
    return clean_h[:240]


def _trim_markdown_cleanly(text: str, max_chars: int = 4500) -> str:
    """按段落边界安全截断超长 Markdown，并在截断后自动闭合未配对的 ``` 代码围栏。"""
    if len(text) <= max_chars:
        return text.strip()
    cut = text[:max_chars]
    last_break = cut.rfind("\n\n")
    if last_break > max_chars * 0.6:
        cut = cut[:last_break]
    # 若截断位置落在了代码块内部，主动补全闭合围栏防止前端 Markdown 渲染错乱
    if cut.count("```") % 2 == 1:
        cut = cut.rstrip() + "\n```"
    return cut.strip()


def _first_prose_summary(md_text: str, fallback_title: str) -> str:
    """提取小节中第一段非标题/非代码/非表格的正文作为摘要。"""
    for line in md_text.splitlines():
        s = line.strip()
        if not s or s in ("---", "***", "___"):
            continue
        if s.startswith(("#", "```", "!", ">", "|")):
            continue
        candidate = re.sub(r"[*`\[\]]", "", s).strip()[:160]
        if len(candidate) >= 10:
            return candidate
    return fallback_title[:160]


def extract_atomic_knowledge_points(
    raw_md: str,
    filename: str,
    rel_path: str = "",
) -> list[dict]:
    """将多主题汇总面经/八股长文智能拆分为原子级知识点，单主题短文档则保持整篇完整。

    拆分规则：
    - 先跳过链接目录型文件（链接行占比 > 45%）与过短文档；
    - 扫描 H1~H3 标题时严格保护 ``` 代码围栏内部不被误切；
    - 规则 1：问答汇总类文档（``is_qa_doc``）优先按 H3（>=3 题）或 H2（>=3 题）切分；
    - 规则 2：超长非问答综合指南（>=5500 字且非步骤流水账）仅按 H2 切分，避免把完整教程拆碎。
    """
    doc_title, doc_summary, cleaned_md, should_skip = clean_markdown_and_extract_meta(raw_md, filename)
    if should_skip or not cleaned_md:
        return []

    non_empty_lines = [ln.strip() for ln in cleaned_md.splitlines() if ln.strip()]
    if non_empty_lines:
        link_lines = sum(1 for ln in non_empty_lines if _LINK_BULLET_RE.match(ln))
        if len(non_empty_lines) >= 5 and (link_lines / len(non_empty_lines)) > 0.45:
            return []

    # Parse sections respecting fenced code blocks
    raw_sections: list[dict] = []
    cur_level = 1
    cur_raw_heading = doc_title
    cur_h2 = ""
    cur_lines: list[str] = []
    in_fence = False

    def _flush_sec() -> None:
        nonlocal cur_lines
        body = "\n".join(cur_lines).strip()
        if not body:
            return
        body_no_headings = "\n".join(
            ln for ln in cur_lines if not _HEADING_LINE_RE.match(ln)
        ).strip()
        raw_sections.append(
            {
                "level": cur_level,
                "raw_heading": cur_raw_heading,
                "parent_h2": cur_h2,
                "body": body,
                "body_text_len": len(body_no_headings),
            }
        )

    for line in cleaned_md.splitlines():
        if line.strip().startswith("```"):
            in_fence = not in_fence
            cur_lines.append(line)
            continue
        m = None if in_fence else _HEADING_LINE_RE.match(line)
        if m:
            _flush_sec()
            lvl = len(m.group(1))
            raw_h = m.group(2).strip()
            clean_h, _, _ = _clean_heading_decorators(raw_h)
            if lvl == 2:
                cur_h2 = clean_h
            elif lvl == 1:
                cur_h2 = ""
            cur_level = lvl
            cur_raw_heading = raw_h
            cur_lines = []
        else:
            cur_lines.append(line)
    _flush_sec()

    # Very short single-topic files stay as 1 atomic item
    if len(cleaned_md) < 1000 or not raw_sections:
        _, doc_boost, doc_demote = _clean_heading_decorators(doc_title)
        trimmed = _trim_markdown_cleanly(cleaned_md, 4500)
        return [
            {
                "title": doc_title,
                "summary": doc_summary,
                "content_md": trimmed,
                "section_key": "",
                "boost_high": doc_boost,
                "demote_low": doc_demote,
            }
        ]

    # Build H3 candidates
    h3_points: list[dict] = []
    for idx, sec in enumerate(raw_sections):
        if sec["level"] != 3:
            continue
        clean_h, b_flag, d_flag = _clean_heading_decorators(sec["raw_heading"])
        if _is_skip_section_heading(clean_h) or sec["body_text_len"] < 140:
            continue
        sec_lines = [ln.strip() for ln in sec["body"].splitlines() if ln.strip()]
        if sec_lines and (sum(1 for ln in sec_lines if _LINK_BULLET_RE.match(ln)) / len(sec_lines)) > 0.6:
            continue
        full_title = _disambiguate_section_title(clean_h, sec["parent_h2"], doc_title)
        body_md = _trim_markdown_cleanly(f"## {full_title}\n\n{sec['body']}", 4500)
        h3_points.append(
            {
                "title": full_title,
                "summary": _first_prose_summary(sec["body"], full_title),
                "content_md": body_md,
                "section_key": f"s{idx}",
                "boost_high": b_flag,
                "demote_low": d_flag,
            }
        )

    # Group H2 + nested H3 sections for H2-level splitting fallback
    h2_groups: list[dict] = []
    cur_h2_group: dict | None = None
    for idx, sec in enumerate(raw_sections):
        if sec["level"] == 2:
            if cur_h2_group is not None:
                h2_groups.append(cur_h2_group)
            cur_h2_group = {
                "idx": idx,
                "raw_heading": sec["raw_heading"],
                "parts": [sec["body"]] if sec["body"] else [],
                "text_len": sec["body_text_len"],
            }
        elif sec["level"] >= 3 and cur_h2_group is not None:
            clean_sub, _, _ = _clean_heading_decorators(sec["raw_heading"])
            if not _is_skip_section_heading(clean_sub):
                cur_h2_group["parts"].append(f"### {clean_sub}\n{sec['body']}")
                cur_h2_group["text_len"] += sec["body_text_len"]
    if cur_h2_group is not None:
        h2_groups.append(cur_h2_group)

    low_ctx = f"{rel_path} {doc_title}".lower()
    h3_raw_headings = [s["raw_heading"] for s in raw_sections if s["level"] == 3]
    qa_h3_count = sum(
        1
        for h in h3_raw_headings
        if re.search(r"[？?⭐️⭐🔥]|什么|为什么|为何|区别|如何|怎么|\bvs\b", h, flags=re.IGNORECASE)
    )
    is_qa_doc = (
        any(k in low_ctx for k in ("question", "interview", "sanfene", "面试", "面渣", "高频", "八股"))
        or qa_h3_count >= 4
    )

    h3_min_len = 160 if is_qa_doc else 280
    h3_points = [
        p for p in h3_points if len(p["content_md"]) >= h3_min_len
    ]

    h2_min_len = 220 if is_qa_doc else 380
    h2_points: list[dict] = []
    step_heading_count = 0
    for grp in h2_groups:
        raw_h2 = grp["raw_heading"].strip()
        if re.match(r"^(?:0?\d+[、.]|步骤\s*\d+|第[一二三四五六七八九十]+步|场景[一二三四五六])", raw_h2):
            step_heading_count += 1
        clean_h, b_flag, d_flag = _clean_heading_decorators(raw_h2)
        if _is_skip_section_heading(clean_h) or grp["text_len"] < h2_min_len:
            continue
        combined_body = "\n\n".join(p for p in grp["parts"] if p).strip()
        body_lines = [ln.strip() for ln in combined_body.splitlines() if ln.strip()]
        if body_lines and (sum(1 for ln in body_lines if _LINK_BULLET_RE.match(ln)) / len(body_lines)) > 0.6:
            continue
        full_title = _disambiguate_section_title(clean_h, "", doc_title)
        body_md = _trim_markdown_cleanly(f"## {full_title}\n\n{combined_body}", 4500)
        h2_points.append(
            {
                "title": full_title,
                "summary": _first_prose_summary(combined_body, full_title),
                "content_md": body_md,
                "section_key": f"h2_{grp['idx']}",
                "boost_high": b_flag,
                "demote_low": d_flag,
            }
        )

    # Rule 1: Q&A compilations split cleanly at H3 (if >= 3 Q&As) else at H2
    if is_qa_doc:
        if len(h3_points) >= 3:
            return h3_points
        if len(h2_points) >= 3:
            return h2_points
    # Rule 2: Giant non-Q&A multi-topic guides split ONLY at H2 (never shattered into H3 sub-steps)
    elif len(cleaned_md) >= 5500 and len(h2_points) >= 4 and step_heading_count < 3:
        return h2_points

    _, doc_boost, doc_demote = _clean_heading_decorators(doc_title)
    return [
        {
            "title": doc_title,
            "summary": doc_summary,
            "content_md": _trim_markdown_cleanly(cleaned_md, 4500),
            "section_key": "",
            "boost_high": doc_boost,
            "demote_low": doc_demote,
        }
    ]


_PRESET_INCLUDE_PREFIXES: dict[str, tuple[str, ...]] = {
    "tobebetterjavaer": ("docs/src/sidebar/sanfene/", "docs/src/interview/"),
}


def _estimate_repo_base_weight(rel_path: str, title: str) -> float:
    """快速估算仓库文章的基础权重（仅依据路径与标题）。"""
    w, _ = score_repo_article_importance(rel_path, title, "", "")
    return w


def _run_git_sync(target_dir: Path, candidates_to_try: list[str]) -> tuple[bool, str]:
    """执行浅克隆（``git clone --depth 1``）或快进拉取（``git pull --ff-only``），依次尝试主地址与镜像地址。"""
    last_err = ""
    for clone_url in candidates_to_try:
        try:
            if (target_dir / ".git").exists():
                proc = subprocess.run(
                    ["git", "-C", str(target_dir), "pull", "--ff-only"],
                    capture_output=True,
                    text=True,
                    timeout=180,
                    check=False,
                )
            else:
                target_dir.parent.mkdir(parents=True, exist_ok=True)
                proc = subprocess.run(
                    ["git", "clone", "--depth", "1", clone_url, str(target_dir)],
                    capture_output=True,
                    text=True,
                    timeout=180,
                    check=False,
                )
            if proc.returncode == 0:
                return True, ""
            last_err = (proc.stderr or proc.stdout or f"exit={proc.returncode}").strip()[:220]
        except (subprocess.TimeoutExpired, FileNotFoundError, OSError) as exc:
            last_err = str(exc)[:220]
    return False, last_err


def _chunk_repo_article(title: str, content_md: str, *, max_chunks: int = 10) -> list[dict[str, str]]:
    """对同步的仓库文章做父子切分，并将超长文档均匀抽样限制在 ``max_chunks`` 以内。"""
    if len(content_md) > 4000:
        pieces = chunk_markdown_parent_child(
            title, content_md, child_target=650, child_max=900, parent_max=2200
        )
    else:
        pieces = chunk_markdown_parent_child(title, content_md)
    if len(pieces) <= max_chunks:
        return pieces
    indices = [0] + [
        min(len(pieces) - 1, round(i * (len(pieces) - 1) / (max_chunks - 1)))
        for i in range(1, max_chunks)
    ]
    dedup_idx: list[int] = []
    for idx in indices:
        if idx not in dedup_idx:
            dedup_idx.append(idx)
    return [pieces[i] for i in dedup_idx]


async def sync_markdown_repo(
    db: Session,
    settings: Settings,
    index_manager: HybridIndexManager,
    embedder: EmbeddingService,
    payload: RepoSyncRequest,
) -> RepoSyncResult:
    """拉取开源 Markdown 仓库或扫描本地文件夹，完成清洗、拆题、去重并批量写入检索索引。"""
    preset = next((p for p in REPO_PRESETS if p.id == payload.preset_id), None)
    track = payload.track or (preset.track if preset else "java_backend")
    default_cat = payload.category.strip() or (preset.default_category if preset else "JVM 与并发编程")

    target_dir: Path | None = None
    source_prefix = "repo://custom"

    if payload.local_path.strip():
        candidate = Path(payload.local_path.strip()).expanduser()
        if not candidate.exists() or not candidate.is_dir():
            return RepoSyncResult(
                ok=False,
                created_count=0,
                updated_count=0,
                chunk_count=0,
                message=f"指定的本地目录不存在或不可读：{candidate}",
            )
        target_dir = candidate
        source_prefix = f"localdir://{candidate.name}"
    else:
        raw_url = payload.mirror_url.strip() or payload.repo_url.strip() or (
            preset.repo_url if preset else ""
        )
        if not raw_url:
            return RepoSyncResult(
                ok=False,
                created_count=0,
                updated_count=0,
                chunk_count=0,
                message="请提供 Git 仓库 URL、镜像 URL 或本地 Markdown 目录路径",
            )
        slug = (preset.id if preset else re.sub(r"[^A-Za-z0-9_-]+", "_", raw_url.split("/")[-1]))[:48]
        target_dir = settings.repos_dir / slug
        source_prefix = f"repo://{slug}"

        candidates_to_try = [raw_url]
        if (
            not payload.mirror_url.strip()
            and preset is not None
            and preset.mirror_url
            and raw_url == preset.repo_url
        ):
            candidates_to_try.append(preset.mirror_url)

        git_ok, last_err = await asyncio.to_thread(_run_git_sync, target_dir, candidates_to_try)
        if not git_ok:
            return RepoSyncResult(
                ok=False,
                created_count=0,
                updated_count=0,
                chunk_count=0,
                message=(
                    f"开源仓库拉取失败（{last_err}）。可在弹窗填写国内镜像 URL、"
                    "指定本地已克隆文件夹路径，或直接使用右上角「+ 导入本地文档」。"
                ),
            )

    include_prefixes = _PRESET_INCLUDE_PREFIXES.get(preset.id) if (preset and not payload.local_path.strip()) else None
    md_files = sorted(
        p
        for p in target_dir.rglob("*.md")
        if p.is_file()
        and not _is_excluded_markdown_path(p, target_dir)
        and (
            include_prefixes is None
            or p.relative_to(target_dir).as_posix().startswith(include_prefixes)
        )
    )

    existing_rows = db.query(KnowledgeItem).all()
    existing_by_ref: dict[str, KnowledgeItem] = {
        row.source_ref: row for row in existing_rows if row.source_ref
    }
    existing_by_title_key: dict[str, KnowledgeItem] = {
        _normalized_title_key(row.title): row for row in existing_rows if row.title
    }

    source_tag = preset.name.split("（")[0] if preset else "开源仓库同步"
    created_count = 0
    updated_count = 0
    total_chunks = 0
    processed = 0
    pending_new_items: list[tuple[KnowledgeItem, list[dict[str, str]]]] = []

    for md_path in md_files:
        if processed >= payload.max_files:
            break
        try:
            raw_content = md_path.read_text(encoding="utf-8", errors="ignore").strip()
        except OSError:
            continue
        rel = md_path.relative_to(target_dir).as_posix()
        points = extract_atomic_knowledge_points(raw_content, md_path.name, rel)
        if not points:
            continue

        processed += 1
        for pt in points:
            title = pt["title"]
            summary = pt["summary"]
            bounded_content = pt["content_md"]
            sec_key = pt["section_key"]
            source_ref = f"{source_prefix}/{rel}#{sec_key}" if sec_key else f"{source_prefix}/{rel}"
            inferred_track, category = _infer_track_and_category(
                rel,
                title=title,
                track_hint=track,
                fallback=default_cat if not payload.local_path.strip() else "",
            )
            base_weight, recent_freq = score_repo_article_importance(
                rel,
                title,
                bounded_content,
                category,
                boost_high=pt["boost_high"],
                demote_low=pt["demote_low"],
            )

            existing = existing_by_ref.get(source_ref)
            if existing is not None:
                if (
                    existing.content_md != bounded_content
                    or existing.title != title
                    or existing.category != category
                ):
                    existing.title = title
                    existing.summary = summary
                    existing.track = inferred_track
                    existing.category = category
                    existing.content_md = bounded_content
                    existing.base_weight = base_weight
                    existing.recent_freq = recent_freq
                    existing.computed_star = compute_knowledge_star(base_weight, recent_freq)
                    db.commit()
                    db.refresh(existing)
                    total_chunks += await sync_item_chunks_and_index(db, existing, index_manager, embedder)
                    updated_count += 1
                continue

            tkey = _normalized_title_key(title)
            dup_item = existing_by_title_key.get(tkey) if tkey else None
            if dup_item is not None:
                if dup_item.id is not None:
                    dup_item.recent_freq = min(25, int(dup_item.recent_freq or 0) + 1)
                    dup_item.computed_star = compute_knowledge_star(dup_item.base_weight, dup_item.recent_freq)
                    if source_tag and source_tag not in (dup_item.company_tag or ""):
                        dup_item.company_tag = (
                            f"{dup_item.company_tag} · {source_tag}".strip(" ·")[:120]
                            if dup_item.company_tag
                            else source_tag
                        )
                    updated_count += 1
                continue

            item = KnowledgeItem(
                title=title,
                track=inferred_track,
                category=category,
                source_type="github_repo" if not payload.local_path.strip() else "local_file",
                source_ref=source_ref,
                company_tag=source_tag,
                summary=summary,
                content_md=bounded_content,
                base_weight=base_weight,
                recent_freq=recent_freq,
                computed_star=compute_knowledge_star(base_weight, recent_freq),
                mastery="unmastered",
            )
            pieces = _chunk_repo_article(title, bounded_content, max_chunks=3)
            pending_new_items.append((item, pieces))
            if tkey:
                existing_by_title_key[tkey] = item
            existing_by_ref[source_ref] = item

    db.commit()

    # 每 60 篇知识点分为一批执行入库、父子切片、批量向量化及 bulk_upsert_items 建索引，平衡内存与事务性能
    batch_size = 60
    for start in range(0, len(pending_new_items), batch_size):
        batch = pending_new_items[start : start + batch_size]
        for item, _ in batch:
            db.add(item)
        db.commit()
        for item, _ in batch:
            db.refresh(item)

        batch_entries_meta: list[tuple[KnowledgeItem, list[KnowledgeChunk]]] = []
        texts_to_embed: list[str] = []
        chunk_slices: list[tuple[int, int]] = []

        for item, pieces in batch:
            c_rows: list[KnowledgeChunk] = []
            c_start = len(texts_to_embed)
            for idx, piece in enumerate(pieces):
                c_row = KnowledgeChunk(
                    knowledge_item_id=item.id,
                    chunk_index=idx,
                    heading_path=piece["heading_path"],
                    child_text=piece["child_text"],
                    parent_text=piece["parent_text"],
                    track=item.track,
                    category=item.category,
                )
                db.add(c_row)
                c_rows.append(c_row)
                texts_to_embed.append(f"{item.title} {piece['heading_path']} {piece['child_text']}")
            chunk_slices.append((c_start, len(texts_to_embed)))
            batch_entries_meta.append((item, c_rows))

        db.commit()
        for _, c_rows in batch_entries_meta:
            for c_row in c_rows:
                db.refresh(c_row)

        vectors = await embedder.embed_texts(texts_to_embed) if texts_to_embed else []
        bulk_entries = [
            (item, c_rows, vectors[s:e])
            for (item, c_rows), (s, e) in zip(batch_entries_meta, chunk_slices, strict=True)
            if c_rows
        ]
        if bulk_entries:
            index_manager.bulk_upsert_items(db, bulk_entries)
        total_chunks += sum(len(c_rows) for _, c_rows in batch_entries_meta)
        created_count += len(batch)

    return RepoSyncResult(
        ok=True,
        created_count=created_count,
        updated_count=updated_count,
        chunk_count=total_chunks,
        message=f"同步完成：新增 {created_count} 篇，更新 {updated_count} 篇，共重建 {total_chunks} 个知识切片",
    )


async def sync_all_preset_repos(
    db: Session,
    settings: Settings,
    index_manager: HybridIndexManager,
    embedder: EmbeddingService,
    *,
    max_files_per_repo: int = 1000,
) -> RepoBatchSyncResult:
    """顺序同步全部预设 GitHub 八股仓库并汇总新增、更新与重建切片统计。"""
    details: list[RepoBatchSyncItemOut] = []
    total_created = 0
    total_updated = 0
    total_chunks = 0
    repos_ok = 0

    for preset in REPO_PRESETS:
        res = await sync_markdown_repo(
            db,
            settings,
            index_manager,
            embedder,
            RepoSyncRequest(preset_id=preset.id, max_files=max_files_per_repo),
        )
        details.append(
            RepoBatchSyncItemOut(
                preset_id=preset.id,
                name=preset.name,
                ok=res.ok,
                created_count=res.created_count,
                updated_count=res.updated_count,
                chunk_count=res.chunk_count,
                message=res.message,
            )
        )
        if res.ok:
            repos_ok += 1
        total_created += res.created_count
        total_updated += res.updated_count
        total_chunks += res.chunk_count

    return RepoBatchSyncResult(
        ok=repos_ok > 0,
        repos_synced=repos_ok,
        created_count=total_created,
        updated_count=total_updated,
        chunk_count=total_chunks,
        details=details,
        message=(
            f"全网八股仓库同步完成（{repos_ok}/{len(REPO_PRESETS)} 个平台成功）："
            f"共新增 {total_created} 篇，更新 {total_updated} 篇，重建 {total_chunks} 个切片"
        ),
    )


def _fallback_split_nowcoder(raw_text: str, company: str, track: str) -> list[dict]:
    """当 LLM 不可用或解析失败时，按序号/Q1/标题边界执行确定性面经拆题（上限 25 题）。"""
    text = raw_text.replace("\r\n", "\n").strip()
    blocks = re.split(r"\n(?=(?:\d+[.、)）]|[一二三四五六七八九十]+、|Q\d+[:：]|#+\s))", text)
    questions: list[dict] = []
    for blk in blocks:
        cleaned = re.sub(r"^(?:\d+[.、)）]|[一二三四五六七八九十]+、|Q\d+[:：]|#+\s*)\s*", "", blk).strip()
        if len(cleaned) < 6:
            continue
        lines = [ln.strip() for ln in cleaned.splitlines() if ln.strip()]
        q_title = lines[0][:200]
        body = "\n".join(lines)
        cat = _infer_category_from_path(cleaned, track=track, fallback="牛客高频面经拆解库")
        questions.append(
            {
                "title": q_title,
                "category": cat,
                "summary": body[:160],
                "content_md": f"## 面试原题\n{q_title}\n\n## 追问与笔记要点\n{body}",
                "company_tag": company.strip() or "牛客面经",
            }
        )
    if not questions and text:
        questions.append(
            {
                "title": text.splitlines()[0][:200],
                "category": "牛客高频面经拆解库",
                "summary": text[:160],
                "content_md": text,
                "company_tag": company.strip() or "牛客面经",
            }
        )
    return questions[:25]


async def _llm_split_nowcoder(ai_service, raw_text: str, company: str, track: str) -> list[dict]:
    """调用快速档位 LLM 从原始面经中结构化拆分独立题目与追问笔记，异常时回退确定性拆题。"""
    if not is_ai_service_ready(ai_service):
        return _fallback_split_nowcoder(raw_text, company, track)

    prompt = (
        "请从下面的面经原文中拆分出所有独立的技术面试问题或工程考察点。\n"
        "严格返回 JSON 对象，字段如下：\n"
        '{"questions": [{"title": "精准题干", "category": "JVM 与并发编程|Redis 缓存与分布式|MySQL 事务与索引|计网 & 操作系统|RAG 检索与 Rerank|Agent 编排与 ToolUse|牛客高频面经拆解库", '
        '"summary": "一句话考察要点", "content_md": "包含提问背景、常见追问与参考思路的 Markdown", "company_tag": "公司/面次标签"}]}\n\n'
        f"公司/轮次参考：{company or '未指定'} | 目标方向：{track}\n"
        f"面经原文：\n{raw_text[:6000]}"
    )
    try:
        raw = await ai_service.chat_completion(
            [{"role": "user", "content": prompt}],
            tier="fast",
            temperature=0.2,
            response_format={"type": "json_object"},
        )
        fence = re.search(r"```(?:json)?\s*(\{.*\})\s*```", raw, flags=re.DOTALL)
        parsed = json.loads(fence.group(1) if fence else raw)
        items = parsed.get("questions") if isinstance(parsed, dict) else None
        if isinstance(items, list) and items:
            valid: list[dict] = []
            for it in items:
                if not isinstance(it, dict):
                    continue
                t = str(it.get("title") or "").strip()
                if len(t) < 4:
                    continue
                valid.append(
                    {
                        "title": t[:240],
                        "category": str(it.get("category") or "牛客高频面经拆解库").strip()[:100],
                        "summary": str(it.get("summary") or t)[:200],
                        "content_md": str(it.get("content_md") or t).strip(),
                        "company_tag": str(it.get("company_tag") or company or "牛客面经").strip()[:120],
                    }
                )
            if valid:
                return valid
    except (AIServiceError, ValueError, TypeError, json.JSONDecodeError) as exc:
        logger.warning("LLM Nowcoder splitter failed, using deterministic splitter: %s", exc)
    return _fallback_split_nowcoder(raw_text, company, track)


def _normalized_title_key(title: str) -> str:
    """去除空格与中英文标点并转小写，生成用于精确查重的标题指纹键。"""
    return re.sub(r"[\s？?！!。.,，:：;；()（）\[\]【】]+", "", (title or "").lower())


async def import_nowcoder_experience(
    db: Session,
    ai_service,
    index_manager: HybridIndexManager,
    embedder: EmbeddingService,
    payload: NowcoderImportRequest,
) -> NowcoderImportResult:
    """拆解牛客面经并与现有题库做语义去重（余弦相似度 >= 0.88 或标题指纹一致），命中则合并笔记并拉升星级。"""
    extracted = await _llm_split_nowcoder(ai_service, payload.raw_text, payload.company, payload.track)
    existing_items = db.query(KnowledgeItem).all()
    existing_vecs = (
        await embedder.embed_texts([f"{it.title} {it.summary}" for it in existing_items])
        if existing_items
        else []
    )

    results: list[NowcoderImportItemResult] = []
    created_count = 0
    merged_count = 0

    for q in extracted:
        q_vec = (await embedder.embed_texts([f"{q['title']} {q['summary']}"]))[0]
        q_key = _normalized_title_key(q["title"])

        best_idx = -1
        best_sim = 0.0
        for idx, (ex_item, ex_vec) in enumerate(zip(existing_items, existing_vecs)):
            sim = cosine_similarity(q_vec, ex_vec)
            if _normalized_title_key(ex_item.title) == q_key and q_key:
                sim = 1.0
            if sim > best_sim:
                best_sim = sim
                best_idx = idx

        if best_idx >= 0 and best_sim >= 0.88:
            target = existing_items[best_idx]
            target.recent_freq = int(target.recent_freq or 0) + 1
            target.computed_star = compute_knowledge_star(target.base_weight, target.recent_freq)
            tag_to_add = (q["company_tag"] or payload.company).strip()
            if tag_to_add and tag_to_add not in target.company_tag:
                target.company_tag = (
                    f"{target.company_tag} · {tag_to_add}".strip(" ·")
                    if target.company_tag
                    else tag_to_add
                )
            note_snippet = q["content_md"].strip()
            if note_snippet and note_snippet[:40] not in target.content_md:
                target.content_md = (
                    f"{target.content_md}\n\n### 面经补充（{tag_to_add or '面经'}）\n{note_snippet[:800]}"
                )
            db.commit()
            db.refresh(target)
            await sync_item_chunks_and_index(db, target, index_manager, embedder)
            merged_count += 1
            display_star = target.manual_star_override if target.manual_star_override is not None else target.computed_star
            results.append(
                NowcoderImportItemResult(
                    knowledge_item_id=target.id,
                    title=target.title,
                    category=target.category,
                    merged=True,
                    similarity=round(best_sim, 3),
                    recent_freq=target.recent_freq,
                    display_star=display_star,
                )
            )
            continue

        item = KnowledgeItem(
            title=q["title"],
            track=payload.track,
            category=q["category"] or "牛客高频面经拆解库",
            source_type="nowcoder",
            source_ref=f"nowcoder://{q_key[:60]}",
            company_tag=q["company_tag"] or payload.company or "牛客面经",
            summary=q["summary"],
            content_md=q["content_md"],
            base_weight=3.8,
            recent_freq=1,
            computed_star=compute_knowledge_star(3.8, 1),
            mastery="unmastered",
        )
        db.add(item)
        db.commit()
        db.refresh(item)
        await sync_item_chunks_and_index(db, item, index_manager, embedder)
        existing_items.append(item)
        existing_vecs.append(q_vec)
        created_count += 1
        results.append(
            NowcoderImportItemResult(
                knowledge_item_id=item.id,
                title=item.title,
                category=item.category,
                merged=False,
                similarity=round(best_sim, 3),
                recent_freq=item.recent_freq,
                display_star=item.computed_star,
            )
        )

    return NowcoderImportResult(
        created_count=created_count,
        merged_count=merged_count,
        items=results,
    )


async def import_local_document(
    db: Session,
    index_manager: HybridIndexManager,
    embedder: EmbeddingService,
    *,
    filename: str,
    content_bytes: bytes,
    track: str,
    category: str,
) -> dict:
    """导入本地 ``.md`` / ``.txt`` / ``.pdf`` 笔记文档（PDF 使用 PyMuPDF 提取文本），清洗后写入知识库并建索引。"""
    suffix = Path(filename or "").suffix.lower()
    if suffix == ".pdf":
        doc = fitz.open(stream=content_bytes, filetype="pdf")
        try:
            text_parts = [page.get_text("text").strip() for page in doc if page.get_text("text").strip()]
        finally:
            doc.close()
        text_md = "\n\n".join(text_parts).strip()
    elif suffix in (".md", ".markdown", ".txt"):
        text_md = content_bytes.decode("utf-8", errors="ignore").strip()
    else:
        raise ValueError("目前仅支持 .md / .txt / .pdf 格式的本地个人资料导入")

    if not text_md:
        raise ValueError("导入文档内容为空，无法提取有效文本")

    if suffix in (".md", ".markdown", ".txt"):
        title, summary, text_md, _ = clean_markdown_and_extract_meta(text_md, filename or "个人笔记.md")
        if not text_md:
            raise ValueError("导入文档过滤广告/元数据后有效内容为空")
    else:
        title, summary, _, _ = clean_markdown_and_extract_meta(text_md, filename or "个人笔记.pdf")
    inferred_cat = category.strip() or _infer_category_from_path(filename + " " + title, track=track, fallback="个人资料笔记")
    item = KnowledgeItem(
        title=title,
        track=track,
        category=inferred_cat,
        source_type="local_file",
        source_ref=f"file://{Path(filename).name}",
        company_tag="个人笔记导入",
        summary=summary,
        content_md=text_md[:24000],
        base_weight=4.0,
        recent_freq=1,
        computed_star=compute_knowledge_star(4.0, 1),
        mastery="unmastered",
    )
    db.add(item)
    db.commit()
    db.refresh(item)
    chunk_count = await sync_item_chunks_and_index(db, item, index_manager, embedder)
    return {"id": item.id, "title": item.title, "category": item.category, "chunk_count": chunk_count}
