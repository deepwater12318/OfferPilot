import asyncio
import hashlib
import logging
import math
import os
from pathlib import Path
import struct
import threading
import httpx

from app.core.ai_service import normalize_base_url
from app.core.models import AIProviderConfig
from app.interview.chunker import extract_feature_tokens

logger = logging.getLogger(__name__)

# Matches BAAI/bge-small-zh-v1.5 output dimension.
EMBEDDING_DIM = 512
DEFAULT_LOCAL_EMBED_MODEL = "BAAI/bge-small-zh-v1.5"

_MODEL_LOCK = threading.Lock()
_FASTEMBED_CACHE: dict[tuple[str, str], object] = {}


def _use_fast_test_embeddings() -> bool:
    return os.environ.get("OFFERPILOT_FAST_TEST_EMBEDDINGS", "").strip() == "1"


def _load_fastembed_model(model_name: str, cache_dir: Path | None):
    key = (model_name, str(cache_dir or ""))
    with _MODEL_LOCK:
        cached = _FASTEMBED_CACHE.get(key)
        if cached is not None:
            return cached
        try:
            from fastembed import TextEmbedding

            kwargs = {"model_name": model_name}
            if cache_dir is not None:
                cache_dir.mkdir(parents=True, exist_ok=True)
                kwargs["cache_dir"] = str(cache_dir)
            try:
                model = TextEmbedding(**kwargs)
            except Exception:
                # Retry cleanly via HF mirror if default endpoint is blocked/throttled
                if not os.environ.get("HF_ENDPOINT"):
                    os.environ["HF_ENDPOINT"] = "https://hf-mirror.com"
                model = TextEmbedding(**kwargs)
            _FASTEMBED_CACHE[key] = model
            return model
        except Exception as exc:  # noqa: BLE001
            logger.warning("FastEmbed ONNX initialization failed (%s): %s", model_name, exc)
            return None


def _stable_slot_and_sign(key: str, dim: int = EMBEDDING_DIM) -> tuple[int, float]:
    digest = hashlib.blake2b(key.encode("utf-8"), digest_size=8).digest()
    val = struct.unpack("<Q", digest)[0]
    slot = val % dim
    sign = 1.0 if ((val >> 63) == 0) else -1.0
    return slot, sign


def cosine_similarity(vec_a: list[float], vec_b: list[float]) -> float:
    """Compute cosine similarity safely between two equal-length float vectors."""
    if not vec_a or not vec_b or len(vec_a) != len(vec_b):
        return 0.0
    dot = sum(a * b for a, b in zip(vec_a, vec_b))
    norm_a = math.sqrt(sum(a * a for a in vec_a))
    norm_b = math.sqrt(sum(b * b for b in vec_b))
    if norm_a == 0.0 or norm_b == 0.0:
        return 0.0
    return float(max(-1.0, min(1.0, dot / (norm_a * norm_b))))


class LocalDeterministicEmbedder:
    """Fast zero-download feature-hashing embedder used in unit tests and offline emergency fallback."""

    def __init__(self, dim: int = EMBEDDING_DIM) -> None:
        self.dim = dim

    def embed_sync(self, text: str) -> list[float]:
        vec = [0.0] * self.dim
        ascii_toks, cjk_ngrams, cjk_unis = extract_feature_tokens(text)

        for tok in ascii_toks:
            slot, sign = _stable_slot_and_sign(f"en:{tok}", self.dim)
            vec[slot] += sign * 3.0

        for ng in cjk_ngrams:
            weight = 2.4 if len(ng) >= 3 else 2.0
            slot, sign = _stable_slot_and_sign(f"ng:{ng}", self.dim)
            vec[slot] += sign * weight

        for ch in cjk_unis:
            slot, sign = _stable_slot_and_sign(f"ch:{ch}", self.dim)
            vec[slot] += sign * 0.45

        norm = math.sqrt(sum(v * v for v in vec))
        if norm == 0.0:
            vec[0] = 1.0
            return vec
        return [round(v / norm, 6) for v in vec]

    def embed_batch_sync(self, texts: list[str]) -> list[list[float]]:
        return [self.embed_sync(t) for t in texts]


class EmbeddingService:
    """Embedding service supporting local FastEmbed ONNX (BAAI/bge-small-zh-v1.5) & OpenAI API."""

    def __init__(
        self,
        *,
        mode: str = "local",
        model: str = DEFAULT_LOCAL_EMBED_MODEL,
        base_url: str = "",
        api_key: str = "",
        dim: int = EMBEDDING_DIM,
        models_dir: Path | None = None,
    ) -> None:
        self.mode = mode if mode in ("local", "api") else "local"
        self.model = model or DEFAULT_LOCAL_EMBED_MODEL
        self.base_url = normalize_base_url(base_url)
        self.api_key = (api_key or "").strip()
        self.dim = dim
        self.models_dir = models_dir
        self.local_hash = LocalDeterministicEmbedder(dim=dim)
        self._last_engine = "fastembed_onnx" if self.mode == "local" else "openai_api"

    @classmethod
    def from_ai_config(
        cls,
        cfg: AIProviderConfig | None,
        secret_box,
        *,
        models_dir: Path | None = None,
    ) -> "EmbeddingService":
        if cfg is None:
            return cls(models_dir=models_dir)
        emb_key = secret_box.safe_decrypt(cfg.embedding_api_key_encrypted)
        fallback_key = secret_box.safe_decrypt(cfg.api_key_encrypted)
        return cls(
            mode=cfg.embedding_mode or "local",
            model=cfg.embedding_model or DEFAULT_LOCAL_EMBED_MODEL,
            base_url=cfg.embedding_base_url or cfg.base_url or "",
            api_key=emb_key or fallback_key or "",
            models_dir=models_dir,
        )

    def _embed_onnx_sync(self, texts: list[str]) -> list[list[float]] | None:
        if _use_fast_test_embeddings():
            return None
        model_name = self.model if self.model.startswith(("BAAI/", "jinaai/", "sentence-transformers/")) else DEFAULT_LOCAL_EMBED_MODEL
        model = _load_fastembed_model(model_name, self.models_dir)
        if model is None:
            return None
        try:
            vectors = [vec.tolist() for vec in model.embed(texts, batch_size=32)]
            normalized: list[list[float]] = []
            for v in vectors:
                arr = [float(x) for x in v[: self.dim]]
                if len(arr) < self.dim:
                    arr.extend([0.0] * (self.dim - len(arr)))
                normalized.append(arr)
            self._last_engine = "fastembed_onnx"
            return normalized
        except Exception as exc:  # noqa: BLE001
            logger.warning("FastEmbed ONNX inference failed, using fallback embedder: %s", exc)
            return None

    async def embed_texts(self, texts: list[str]) -> list[list[float]]:
        if not texts:
            return []
        if self.mode == "api" and self.base_url and self.api_key:
            try:
                headers = {"Content-Type": "application/json", "Authorization": f"Bearer {self.api_key}"}
                async with httpx.AsyncClient(timeout=20.0) as client:
                    resp = await client.post(
                        f"{self.base_url}/embeddings",
                        headers=headers,
                        json={"model": self.model, "input": texts},
                    )
                if resp.status_code == 200:
                    data = resp.json().get("data", [])
                    ordered = sorted(data, key=lambda x: int(x.get("index", 0)))
                    vectors = [item.get("embedding") for item in ordered]
                    if len(vectors) == len(texts) and all(isinstance(v, list) and len(v) == self.dim for v in vectors):
                        self._last_engine = "openai_api"
                        return vectors
            except Exception as exc:  # noqa: BLE001
                logger.warning("Remote embedding API unavailable, falling back to local ONNX/hash: %s", exc)

        onnx_vecs = await asyncio.to_thread(self._embed_onnx_sync, texts)
        if onnx_vecs is not None:
            return onnx_vecs

        self._last_engine = "local_hash_fallback"
        return self.local_hash.embed_batch_sync(texts)

    async def embed_query(self, text: str) -> list[float]:
        res = await self.embed_texts([text])
        return res[0]

    def describe(self) -> dict[str, object]:
        if _use_fast_test_embeddings():
            return {"engine": "local_hash_test", "model": f"{self.model} (test-fast)", "dim": self.dim}
        if self.mode == "api" and self.base_url and self.api_key:
            return {"engine": "openai_api", "model": self.model, "dim": self.dim}
        key = (
            self.model if self.model.startswith(("BAAI/", "jinaai/", "sentence-transformers/")) else DEFAULT_LOCAL_EMBED_MODEL,
            str(self.models_dir or ""),
        )
        loaded = key in _FASTEMBED_CACHE
        return {
            "engine": "fastembed_onnx" if loaded or self._last_engine == "fastembed_onnx" else self._last_engine,
            "model": key[0],
            "dim": self.dim,
        }
