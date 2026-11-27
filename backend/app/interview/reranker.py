import logging
import os
from pathlib import Path
import threading

from app.interview.chunker import extract_feature_tokens
from app.interview.schemas import RagChunkHit

logger = logging.getLogger(__name__)

DEFAULT_RERANK_MODEL = "BAAI/bge-reranker-v2-m3-int8"

_RERANK_LOCK = threading.Lock()
_RERANK_CACHE: dict[tuple[str, str], object] = {}


def _use_fast_test_rerank() -> bool:
    return os.environ.get("OFFERPILOT_FAST_TEST_EMBEDDINGS", "").strip() == "1"


def _load_cross_encoder(model_name: str, cache_dir: Path | None):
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
                if not os.environ.get("HF_ENDPOINT"):
                    os.environ["HF_ENDPOINT"] = "https://hf-mirror.com"
                encoder = TextCrossEncoder(**kwargs)
            _RERANK_CACHE[key] = encoder
            return encoder
        except Exception as exc:  # noqa: BLE001
            logger.warning("Cross-Encoder Reranker initialization failed (%s): %s", model_name, exc)
            return None


def _lexical_fallback_score(query: str, hit: RagChunkHit) -> float:
    q_ascii, q_bi, _ = extract_feature_tokens(query)
    d_ascii, d_bi, _ = extract_feature_tokens(f"{hit.title} {hit.heading_path} {hit.child_text}")
    q_terms = set(q_ascii) | set(q_bi)
    d_terms = set(d_ascii) | set(d_bi)
    overlap = len(q_terms & d_terms) / max(1, len(q_terms))
    title_ascii, title_bi, _ = extract_feature_tokens(hit.title)
    title_overlap = len(q_terms & (set(title_ascii) | set(title_bi))) / max(1, len(q_terms))
    return round(hit.rrf_score * 10.0 + overlap * 0.7 + title_overlap * 0.9, 4)


class CrossEncoderReranker:
    """Real local ONNX Cross-Encoder reranker (BAAI/bge-reranker-v2-m3-int8) with test/fallback mode."""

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
        if not hits:
            return []
        if len(hits) == 1:
            score = _lexical_fallback_score(query, hits[0])
            return [hits[0].model_copy(update={"rerank_score": score})]

        if not _use_fast_test_rerank():
            encoder = _load_cross_encoder(self.model_name, self.cache_dir)
            if encoder is not None:
                try:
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

        self._last_engine = "lexical_test_fallback" if _use_fast_test_rerank() else "lexical_fallback"
        rescored = [
            hit.model_copy(update={"rerank_score": _lexical_fallback_score(query, hit)})
            for hit in hits
        ]
        rescored.sort(key=lambda h: (h.rerank_score or 0.0, h.rrf_score), reverse=True)
        return rescored[:top_k]

    def describe(self) -> dict[str, object]:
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
