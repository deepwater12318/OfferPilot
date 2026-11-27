import math
import re

_HEADING_RE = re.compile(r"^(#{1,3})\s+(.+?)\s*$")
_ASCII_TECH_RE = re.compile(r"[A-Za-z][A-Za-z0-9_+.#/-]{1,32}|[0-9]+[A-Za-z][A-Za-z0-9_+-]*")
_CJK_RUN_RE = re.compile(r"[\u4e00-\u9fff]+")

_CJK_STOPWORDS = {
    "的", "了", "吗", "呢", "啊", "吧", "呀", "是", "在", "和", "与", "或", "及",
    "等", "把", "被", "对", "从", "向", "到", "为", "以", "按", "用", "有", "没",
    "不", "都", "也", "就", "会", "能", "要", "可以", "可能", "这个", "那个", "怎么",
    "如何", "什么", "为什么", "哪些", "哪里", "请问", "解释", "说说", "讲讲", "聊一下",
    "介绍一下", "原理", "机制", "区别", "问题", "场景", "方案", "时候", "一个", "一下",
}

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
    """Compute bounded dual-dimension star rating in [1.0, 5.0]."""
    w = max(1.0, min(5.0, float(base_weight)))
    freq_score = min(5.0, 1.0 + math.log2(1 + max(0, int(recent_freq))))
    raw = w * 0.6 + freq_score * 0.4
    return round(max(1.0, min(5.0, raw)), 1)


def extract_feature_tokens(text: str) -> tuple[list[str], list[str], list[str]]:
    """Return (ascii_tech_tokens, cjk_ngrams, cjk_unigrams) with synonym expansion."""
    raw = (text or "").strip()
    if not raw:
        return [], [], []

    ascii_tokens: list[str] = []
    for match in _ASCII_TECH_RE.finditer(raw):
        tok = match.group(0).strip("./-").lower()
        if len(tok) < 2:
            continue
        ascii_tokens.append(tok)
        compact = re.sub(r"[+._/-]+", "", tok)
        if compact and compact != tok and len(compact) >= 2:
            ascii_tokens.append(compact)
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
            if i + 2 <= n:
                bg = run[i : i + 2]
                if bg not in _CJK_STOPWORDS:
                    cjk_ngrams.append(bg)
                    for syn in _SYNONYM_EXPANSIONS.get(bg, ()):
                        ascii_tokens.append(syn)
            if i + 3 <= n:
                tg = run[i : i + 3]
                if tg not in _CJK_STOPWORDS:
                    cjk_ngrams.append(tg)
                    for syn in _SYNONYM_EXPANSIONS.get(tg, ()):
                        ascii_tokens.append(syn)

    return ascii_tokens, cjk_ngrams, cjk_unigrams


def tokenize_for_fts(text: str) -> str:
    """Produce space-separated normalized tokens suitable for SQLite FTS5 indexing."""
    ascii_toks, cjk_ngrams, cjk_unis = extract_feature_tokens(text)
    seen: set[str] = set()
    ordered: list[str] = []
    for tok in (*ascii_toks, *cjk_ngrams, *cjk_unis):
        cleaned = re.sub(r'["\*\(\):^]', "", tok).strip()
        if cleaned and cleaned not in seen:
            seen.add(cleaned)
            ordered.append(cleaned)
    return " ".join(ordered)


def build_fts_match_query(query: str, max_terms: int = 24) -> str:
    """Build a safe OR FTS5 MATCH expression prioritizing tech terms and CJK n-grams."""
    ascii_toks, cjk_ngrams, cjk_unis = extract_feature_tokens(query)
    # Prioritize ASCII technical identifiers + multi-char CJK terms; fall back to unigrams only if needed.
    primary: list[str] = []
    seen: set[str] = set()
    for tok in (*ascii_toks, *cjk_ngrams):
        cleaned = re.sub(r'["\*\(\):^]', "", tok).strip()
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
    return " OR ".join(f'"{t}"' for t in primary)


def _split_long_section(section_text: str, *, target_len: int, max_len: int) -> list[str]:
    """Split a Markdown section into coherent 300-500 char child chunks preserving code fences & paragraph bounds."""
    cleaned = section_text.strip()
    if not cleaned:
        return []
    if len(cleaned) <= max_len:
        return [cleaned]

    # Group lines so fenced code blocks stay atomic instead of emitting bare ``` fences.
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
    """Return True if at least one non-heading body line exists."""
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
    """Split Markdown by H1-H3 boundaries into parent-child retrieval chunks."""
    text = (content_md or "").replace("\r\n", "\n").strip()
    if not text:
        return []

    heading_stack: list[tuple[int, str]] = []
    sections: list[tuple[str, str]] = []
    current_lines: list[str] = []
    current_heading = title.strip() or "核心要点"

    def _flush() -> None:
        if not _is_outside_fence_headings_only(current_lines):
            return
        body = "\n".join(current_lines).strip()
        if body:
            sections.append((current_heading, body))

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
        parent_text = sec_body if len(sec_body) <= parent_max else sec_body[:parent_max]
        # Remove leading Markdown heading lines outside code fences so child chunks contain real answer content.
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
