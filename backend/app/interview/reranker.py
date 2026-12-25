"""RAG 第二阶段 Cross-Encoder 精排模块（支持本地 ONNX 与词面兜底）。

在第一阶段「LanceDB 向量召回 + SQLite FTS5 全文召回 -> RRF 粗排」产出候选集后，
由本模块使用 ``BAAI/bge-reranker-v2-m3-int8`` 对 Query 与候选切片做交叉注意力精细打分：
- 线上常规模式：通过 FastEmbed ``TextCrossEncoder`` 推理（上层路由与问答流式接口通过 ``asyncio.to_thread`` 异步调度，避免阻塞事件循环）；
- 测试或无模型降级模式：平滑回退至 ``_lexical_fallback_score``，综合 RRF 原始分与标题/正文关键词重合度排序。
"""

import logging
import os
from pathlib import Path
import threading

from app.interview.chunker import extract_feature_tokens
from app.interview.schemas import RagChunkHit

logger = logging.getLogger(__name__)

DEFAULT_RERANK_MODEL = "BAAI/bge-reranker-v2-m3-int8"

# 线程锁与跨编码器模型实例缓存，避免并发请求重复加载 ONNX 权重
_RERANK_LOCK = threading.Lock()
_RERANK_CACHE: dict[tuple[str, str], object] = {}


def _use_fast_test_rerank() -> bool:
    """判断当前是否处于快速测试模式（跳过 ONNX 重排模型下载，启用词面打分）。"""
    return os.environ.get("OFFERPILOT_FAST_TEST_EMBEDDINGS", "").strip() == "1"


def _load_cross_encoder(model_name: str, cache_dir: Path | None):
    """线程安全懒加载 Cross-Encoder ONNX 模型，直连失败时自动回退至 ``hf-mirror.com``。"""
    key = (model_name, str(cache_dir or ""))
    with _RERANK_LOCK:
        cached = _RERANK_CACHE.get(key)
        if cached is not None:
            return cached
        try:
            from fastembed.rerank.cross_encoder import TextCrossEncoder

            kwargs = {"model_name": model_name}
            if cache_dir is not None:
                cache_dir.mkdir(parents=True, exist_ok=True)
                kwargs["cache_dir"] = str(cache_dir)
            try:
                encoder = TextCrossEncoder(**kwargs)
            except Exception:
                # 若 HuggingFace 官方端点不可达，自动启用国内镜像重试
                if not os.environ.get("HF_ENDPOINT"):
                    os.environ["HF_ENDPOINT"] = "https://hf-mirror.com"
                encoder = TextCrossEncoder(**kwargs)
            _RERANK_CACHE[key] = encoder
            return encoder
        except Exception as exc:  # noqa: BLE001
            logger.warning("Cross-Encoder Reranker initialization failed (%s): %s", model_name, exc)
            return None


def _lexical_fallback_score(query: str, hit: RagChunkHit) -> float:
    """词面兜底打分：结合 RRF 融合分、全文特征词覆盖率与标题命中率给出可比精排分。"""
    q_ascii, q_bi, _ = extract_feature_tokens(query)
    d_ascii, d_bi, _ = extract_feature_tokens(f"{hit.title} {hit.heading_path} {hit.child_text}")
    q_terms = set(q_ascii) | set(q_bi)
    d_terms = set(d_ascii) | set(d_bi)
    overlap = len(q_terms & d_terms) / max(1, len(q_terms))
    title_ascii, title_bi, _ = extract_feature_tokens(hit.title)
    title_overlap = len(q_terms & (set(title_ascii) | set(title_bi))) / max(1, len(q_terms))
    return round(hit.rrf_score * 10.0 + overlap * 0.7 + title_overlap * 0.9, 4)


class CrossEncoderReranker:
    """基于本地 ONNX Cross-Encoder（``BAAI/bge-reranker-v2-m3-int8``）的精排器，支持测试与离线兜底。"""

    def __init__(
        self,
        model_name: str = DEFAULT_RERANK_MODEL,
        cache_dir: Path | None = None,
    ) -> None:
        self.model_name = model_name
        self.cache_dir = cache_dir
        self._last_engine = "fastembed_cross_encoder" if not _use_fast_test_rerank() else "lexical_test_fallback"

    def rerank_hits_sync(
        self,
        query: str,
        hits: list[RagChunkHit],
        *,
        top_k: int = 5,
    ) -> list[RagChunkHit]:
        """同步对候选切片执行交叉编码精排并截取 Top-K（通常由外层 ``asyncio.to_thread`` 调用）。"""
        if not hits:
            return []
        if len(hits) == 1:
            score = _lexical_fallback_score(query, hits[0])
            return [hits[0].model_copy(update={"rerank_score": score})]

        if not _use_fast_test_rerank():
            encoder = _load_cross_encoder(self.model_name, self.cache_dir)
            if encoder is not None:
                try:
                    # 拼接标题、章节面包屑与前 550 字子块内容，控制交叉编码序列长度与耗时
                    docs = [
                        f"{h.title} | {h.heading_path}\n{h.child_text[:550]}"
                        for h in hits
                    ]
                    raw_scores = list(encoder.rerank(query, docs, batch_size=16))
                    self._last_engine = "fastembed_cross_encoder"
                    rescored = [
                        hit.model_copy(update={"rerank_score": round(float(sc), 4)})
                        for hit, sc in zip(hits, raw_scores, strict=True)
                    ]
                    rescored.sort(key=lambda h: (h.rerank_score or 0.0, h.rrf_score), reverse=True)
                    return rescored[:top_k]
                except Exception as exc:  # noqa: BLE001
                    logger.warning("Cross-Encoder rerank failed, keeping RRF+lexical order: %s", exc)

        # 测试模式或模型初始化/推理失败时，降级到基于 RRF + 词面重合度的打分排序
        self._last_engine = "lexical_test_fallback" if _use_fast_test_rerank() else "lexical_fallback"
        rescored = [
            hit.model_copy(update={"rerank_score": _lexical_fallback_score(query, hit)})
            for hit in hits
        ]
        rescored.sort(key=lambda h: (h.rerank_score or 0.0, h.rrf_score), reverse=True)
        return rescored[:top_k]

    def describe(self) -> dict[str, object]:
        """返回当前精排器的启用状态、执行引擎与模型名称（供 ``/rag/status`` 查询）。"""
        if _use_fast_test_rerank():
            return {
                "enabled": True,
                "engine": "lexical_test_fallback",
                "model": f"{self.model_name} (test-fast)",
            }
        key = (self.model_name, str(self.cache_dir or ""))
        loaded = key in _RERANK_CACHE
        return {
            "enabled": loaded or self._last_engine == "fastembed_cross_encoder",
            "engine": "fastembed_cross_encoder" if loaded or self._last_engine == "fastembed_cross_encoder" else self._last_engine,
            "model": self.model_name,
        }
