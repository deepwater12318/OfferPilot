"""面试知识库分块、星级计算与中英混合分词核心模块。

主要职责：
1. 对数平滑星级评分（``compute_knowledge_star``）：融合基础权重与近期面经频次，输出 ``[1.0, 5.0]`` 区间星级。
2. 自研中英混合分词与同义词扩展（``extract_feature_tokens`` / ``tokenize_for_fts`` / ``build_fts_match_query``）：
   - 保留 ``C++``、``B+Tree``、``TIME_WAIT`` 等技术标识符及去符号紧凑形式；
   - 提取中文 2-gram / 3-gram 与单字，过滤常见虚词/提问词；
   - 挂载领域同义词表（如 ``mvcc`` -> ``readview`` / ``undolog``），提升 SQLite FTS5 BM25 召回率。
3. 父子文档切分（``chunk_markdown_parent_child``）：
   - 按 Markdown H1~H3 标题边界切分父块（保留完整章节上下文，上限 ``parent_max=1800``）；
   - 在代码围栏保护下将正文切分为 300~500 字高密度子块（用于向量与 FTS5 精准召回），并记录多级 ``heading_path`` 面包屑。
"""

import math
import re

# 匹配 Markdown 一至三级标题
_HEADING_RE = re.compile(r"^(#{1,3})\s+(.+?)\s*$")
# 匹配英文技术标识符（支持字母开头带 + . # / - 的复合词，或数字+字母如 2msl）
_ASCII_TECH_RE = re.compile(r"[A-Za-z][A-Za-z0-9_+.#/-]{1,32}|[0-9]+[A-Za-z][A-Za-z0-9_+-]*")
# 匹配连续中文汉字片段
_CJK_RUN_RE = re.compile(r"[\u4e00-\u9fff]+")

# 中文虚词及面试口语提问停用词表（避免高频提问模板词稀释 FTS5 与哈希特征权重）
_CJK_STOPWORDS = {
    "的", "了", "吗", "呢", "啊", "吧", "呀", "是", "在", "和", "与", "或", "及",
    "等", "把", "被", "对", "从", "向", "到", "为", "以", "按", "用", "有", "没",
    "不", "都", "也", "就", "会", "能", "要", "可以", "可能", "这个", "那个", "怎么",
    "如何", "什么", "为什么", "哪些", "哪里", "请问", "解释", "说说", "讲讲", "聊一下",
    "介绍一下", "原理", "机制", "区别", "问题", "场景", "方案", "时候", "一个", "一下",
}

# 领域中英同义词与缩写扩展表：检索或建索引时自动注入关联词条
_SYNONYM_EXPANSIONS: dict[str, tuple[str, ...]] = {
    "b+tree": ("btree", "bplus", "b树"),
    "b+树": ("btree", "b+tree"),
    "watchdog": ("看门狗", "自动续期"),
    "看门狗": ("watchdog", "redisson"),
    "time_wait": ("timewait", "2msl", "四次挥手"),
    "mvcc": ("readview", "undolog", "多版本并发"),
    "redlock": ("红锁", "分布式锁"),
    "rerank": ("重排", "交叉编码器"),
    "aqs": ("abstractqueuedsynchronizer", "clh", "reentrantlock"),
    "jmm": ("java内存模型", "happens-before", "volatile"),
    "gc": ("垃圾回收", "g1", "zgc", "cms"),
    "oom": ("内存溢出", "outofmemoryerror"),
    "tooluse": ("functioncalling", "工具调用"),
    "functioncalling": ("tooluse", "工具调用"),
    "kvcache": ("kv缓存", "pagedattention", "vllm"),
}


def compute_knowledge_star(base_weight: float, recent_freq: int) -> float:
    """计算限定在 [1.0, 5.0] 区间的双维度对数平滑星级评分。

    公式说明：
    - 基础重要度 ``w`` 截断在 ``[1.0, 5.0]``，占 60% 权重；
    - 近期面经频次得分 ``freq_score = min(5.0, 1.0 + log2(1 + recent_freq))``，通过 ``log2`` 对数平滑避免少数高频刷屏题把星级拉爆，占 40% 权重；
    - 加权求和后截断至 ``[1.0, 5.0]`` 并保留 1 位小数。
    """
    w = max(1.0, min(5.0, float(base_weight)))
    freq_score = min(5.0, 1.0 + math.log2(1 + max(0, int(recent_freq))))
    raw = w * 0.6 + freq_score * 0.4
    return round(max(1.0, min(5.0, raw)), 1)


def extract_feature_tokens(text: str) -> tuple[list[str], list[str], list[str]]:
    """提取中英混合特征词并做同义词扩展，返回 ``(ascii_tech_tokens, cjk_ngrams, cjk_unigrams)``。"""
    raw = (text or "").strip()
    if not raw:
        return [], [], []

    ascii_tokens: list[str] = []
    for match in _ASCII_TECH_RE.finditer(raw):
        tok = match.group(0).strip("./-").lower()
        if len(tok) < 2:
            continue
        ascii_tokens.append(tok)
        # 生成去符号紧凑词（如 b+tree -> btree、time_wait -> timewait）以兼容不同拼写
        compact = re.sub(r"[+._/-]+", "", tok)
        if compact and compact != tok and len(compact) >= 2:
            ascii_tokens.append(compact)
        # 按原词和紧凑词分别追加同义词扩展
        for syn in _SYNONYM_EXPANSIONS.get(tok, ()):
            ascii_tokens.append(syn)
        for syn in _SYNONYM_EXPANSIONS.get(compact, ()):
            ascii_tokens.append(syn)

    cjk_ngrams: list[str] = []
    cjk_unigrams: list[str] = []
    for run in _CJK_RUN_RE.findall(raw):
        n = len(run)
        for i in range(n):
            ch = run[i]
            if ch not in _CJK_STOPWORDS:
                cjk_unigrams.append(ch)
            # 提取中文 2-gram（双字词）及对应同义词
            if i + 2 <= n:
                bg = run[i : i + 2]
                if bg not in _CJK_STOPWORDS:
                    cjk_ngrams.append(bg)
                    for syn in _SYNONYM_EXPANSIONS.get(bg, ()):
                        ascii_tokens.append(syn)
            # 提取中文 3-gram（三字词，如“看门狗”、“分布式”）及对应同义词
            if i + 3 <= n:
                tg = run[i : i + 3]
                if tg not in _CJK_STOPWORDS:
                    cjk_ngrams.append(tg)
                    for syn in _SYNONYM_EXPANSIONS.get(tg, ()):
                        ascii_tokens.append(syn)

    return ascii_tokens, cjk_ngrams, cjk_unigrams


def tokenize_for_fts(text: str) -> str:
    """生成以空格分隔的去重归一化词元串，供 SQLite FTS5 全文索引入库。"""
    ascii_toks, cjk_ngrams, cjk_unis = extract_feature_tokens(text)
    seen: set[str] = set()
    ordered: list[str] = []
    for tok in (*ascii_toks, *cjk_ngrams, *cjk_unis):
        # 剔除可能干扰 FTS5 语法解析的特殊符号
        cleaned = re.sub(r'["\*\(\):^]', "", tok).strip()
        if cleaned and cleaned not in seen:
            seen.add(cleaned)
            ordered.append(cleaned)
    return " ".join(ordered)


def build_fts_match_query(query: str, max_terms: int = 24) -> str:
    """构建安全的 SQLite FTS5 ``OR`` 匹配表达式，优先使用英文技术词与中文多字 n-gram。"""
    ascii_toks, cjk_ngrams, cjk_unis = extract_feature_tokens(query)
    # 优先纳入英文技术标识符与中文 2/3-gram；仅当二者皆为空时才降级到中文单字
    primary: list[str] = []
    seen: set[str] = set()
    for tok in (*ascii_toks, *cjk_ngrams):
        cleaned = re.sub(r'["\*\(\):^]', "", tok).strip()
        # 过滤 FTS5 保留布尔操作符，防止语法报错
        if not cleaned or cleaned.upper() in {"AND", "OR", "NOT", "NEAR"}:
            continue
        if cleaned not in seen:
            seen.add(cleaned)
            primary.append(cleaned)
        if len(primary) >= max_terms:
            break

    if not primary:
        for tok in cjk_unis:
            cleaned = re.sub(r'["\*\(\):^]', "", tok).strip()
            if cleaned and cleaned not in seen:
                seen.add(cleaned)
                primary.append(cleaned)
            if len(primary) >= max_terms:
                break

    if not primary:
        return ""
    # 用双引号包裹每个词元并通过 OR 连接，兼顾特殊字符安全性与召回率
    return " OR ".join(f'"{t}"' for t in primary)


def _split_long_section(section_text: str, *, target_len: int, max_len: int) -> list[str]:
    """将长 Markdown 小节按代码围栏与段落边界切分为 300~500 字语义连贯的子块。"""
    cleaned = section_text.strip()
    if not cleaned:
        return []
    if len(cleaned) <= max_len:
        return [cleaned]

    # 先按空行和 ``` 代码围栏将文本聚合成原子块，确保代码块整体不被腰斩
    raw_blocks: list[str] = []
    cur_buf: list[str] = []
    in_fence = False
    for ln in cleaned.split("\n"):
        stripped = ln.strip()
        if stripped.startswith("```"):
            if in_fence:
                cur_buf.append(ln)
                in_fence = False
                raw_blocks.append("\n".join(cur_buf).strip())
                cur_buf = []
                continue
            else:
                if cur_buf:
                    raw_blocks.append("\n".join(cur_buf).strip())
                    cur_buf = []
                in_fence = True
                cur_buf.append(ln)
                continue
        if in_fence:
            cur_buf.append(ln)
        elif not stripped:
            if cur_buf:
                raw_blocks.append("\n".join(cur_buf).strip())
                cur_buf = []
        else:
            cur_buf.append(ln)
    if cur_buf:
        raw_blocks.append("\n".join(cur_buf).strip())

    # 超长普通段落按中英文句末标点细分，代码块即使超过 max_len 也保持完整不拆散
    pieces: list[str] = []
    for para in [b for b in raw_blocks if b]:
        if len(para) <= max_len or para.startswith("```"):
            pieces.append(para)
        else:
            sentences = [
                s.strip()
                for s in re.split(r"(?<=[。！？.!?\n])\s*", para)
                if s.strip()
            ]
            for sent in sentences:
                if len(sent) <= max_len:
                    pieces.append(sent)
                else:
                    for start in range(0, len(sent), target_len):
                        pieces.append(sent[start : start + target_len])

    # 按 max_len 贪心打包成子块，并在相邻普通文本块间保留 <=90 字的句级重叠
    chunks: list[str] = []
    buf: list[str] = []
    buf_len = 0
    for piece in pieces:
        add_len = len(piece) + (1 if buf else 0)
        if buf and buf_len + add_len > max_len:
            chunks.append("\n".join(buf).strip())
            overlap = buf[-1] if len(buf[-1]) <= 90 and not buf[-1].startswith("```") else ""
            buf = [overlap, piece] if overlap and len(overlap) + len(piece) + 1 <= max_len else [piece]
            buf_len = sum(len(x) for x in buf) + max(0, len(buf) - 1)
        else:
            buf.append(piece)
            buf_len += add_len

    if buf:
        tail = "\n".join(buf).strip()
        if tail:
            chunks.append(tail)
    return chunks or [cleaned[:max_len]]


def _is_outside_fence_headings_only(lines: list[str]) -> bool:
    """判断行列表是否包含至少一行非标题正文（代码围栏内内容也视为正文），过滤纯空标题块。"""
    in_fence = False
    for ln in lines:
        s = ln.strip()
        if s.startswith("```"):
            in_fence = not in_fence
            return True
        if in_fence:
            return True
        if s and not _HEADING_RE.match(ln):
            return True
    return False


def chunk_markdown_parent_child(
    title: str,
    content_md: str,
    *,
    child_target: int = 380,
    child_max: int = 500,
    parent_max: int = 1800,
) -> list[dict[str, str]]:
    """按 H1~H3 标题边界执行 Parent-Child 父子切分，返回包含 ``heading_path/child_text/parent_text`` 的切片列表。"""
    text = (content_md or "").replace("\r\n", "\n").strip()
    if not text:
        return []

    heading_stack: list[tuple[int, str]] = []
    sections: list[tuple[str, str]] = []
    current_lines: list[str] = []
    current_heading = title.strip() or "核心要点"

    def _flush() -> None:
        # 丢弃只有标题没有实质内容的空章节，避免无效向量入库
        if not _is_outside_fence_headings_only(current_lines):
            return
        body = "\n".join(current_lines).strip()
        if body:
            sections.append((current_heading, body))

    # 扫描全文划分章节，严格忽略 ``` 代码围栏内部的 `#` 注释行，避免被误认为标题
    in_fence = False
    for line in text.split("\n"):
        if line.strip().startswith("```"):
            in_fence = not in_fence
            current_lines.append(line)
            continue
        m = None if in_fence else _HEADING_RE.match(line)
        if m:
            _flush()
            current_lines = [line]
            level = len(m.group(1))
            heading_txt = m.group(2).strip()
            # 维护多级标题面包屑栈（例如 "底层原理 > 扩容机制"）
            heading_stack = [(lvl, h) for lvl, h in heading_stack if lvl < level]
            heading_stack.append((level, heading_txt))
            current_heading = " > ".join(h for _, h in heading_stack) or (title.strip() or "核心要点")
        else:
            current_lines.append(line)
    _flush()

    if not sections:
        sections = [(title.strip() or "核心要点", text)]

    output: list[dict[str, str]] = []
    for heading_path, sec_body in sections:
        # 父块保留完整小节上下文（上限 parent_max），供命中后喂给大模型作答
        parent_text = sec_body if len(sec_body) <= parent_max else sec_body[:parent_max]
        # 剔除围栏外的 Markdown 标题行，让子块仅聚焦真实干货内容，提升向量纯度
        body_lines: list[str] = []
        strip_fence = False
        for ln in sec_body.split("\n"):
            if ln.strip().startswith("```"):
                strip_fence = not strip_fence
                body_lines.append(ln)
            elif not strip_fence and _HEADING_RE.match(ln):
                continue
            else:
                body_lines.append(ln)
        clean_body = "\n".join(body_lines).strip() or sec_body
        children = _split_long_section(clean_body, target_len=child_target, max_len=child_max)
        for child in children:
            if not child:
                continue
            output.append(
                {
                    "heading_path": heading_path[:290],
                    "child_text": child,
                    "parent_text": parent_text,
                }
            )
    return output
