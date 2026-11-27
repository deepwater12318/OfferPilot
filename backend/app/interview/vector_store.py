import logging
from pathlib import Path
from sqlalchemy import text
from sqlalchemy.orm import Session

from app.core.models import KnowledgeChunk, KnowledgeItem
from app.interview.chunker import build_fts_match_query, tokenize_for_fts
from app.interview.embeddings import EMBEDDING_DIM, cosine_similarity
from app.interview.schemas import RagChunkHit

logger = logging.getLogger(__name__)

_TABLE_NAME = "knowledge_chunks"


class HybridIndexManager:
    """Synchronizes FTS5 + LanceDB indexes and executes RRF hybrid retrieval."""

    def __init__(self, lancedb_dir: Path, dim: int = EMBEDDING_DIM) -> None:
        self.lancedb_dir = Path(lancedb_dir)
        self.dim = dim
        self._lancedb_conn = None
        # Also keep lightweight in-process mirror if lancedb encounters a transient runtime failure.
        self._fallback_vectors: dict[int, tuple[int, str, list[float]]] = {}

    def _get_lancedb(self):
        try:
            import lancedb
        except ImportError:
            return None
        self.lancedb_dir.mkdir(parents=True, exist_ok=True)
        if self._lancedb_conn is None:
            self._lancedb_conn = lancedb.connect(str(self.lancedb_dir))
        return self._lancedb_conn

    def _table_exists(self, conn) -> bool:
        if hasattr(conn, "list_tables"):
            res = conn.list_tables()
            tables = getattr(res, "tables", res)
            return _TABLE_NAME in tables
        return _TABLE_NAME in conn.table_names()

    def _open_table(self):
        conn = self._get_lancedb()
        if conn is None:
            return None
        try:
            if self._table_exists(conn):
                return conn.open_table(_TABLE_NAME)
        except Exception as exc:  # noqa: BLE001
            logger.warning("Failed to open LanceDB table: %s", exc)
        return None

    def upsert_item_chunks(
        self,
        db: Session,
        item: KnowledgeItem,
        chunks: list[KnowledgeChunk],
        vectors: list[list[float]],
    ) -> None:
        """Replace both SQLite FTS5 and LanceDB entries for a knowledge item's chunks."""
        self.delete_item_chunks(db, item.id)
        if not chunks:
            return

        lance_rows: list[dict] = []
        for chunk, vec in zip(chunks, vectors, strict=True):
            token_blob = tokenize_for_fts(f"{item.title} {chunk.heading_path} {chunk.child_text}")
            db.execute(
                text(
                    """
                    INSERT INTO knowledge_chunks_fts (
                        chunk_id, knowledge_item_id, title, heading_path, child_text, tokens
                    ) VALUES (:chunk_id, :item_id, :title, :heading_path, :child_text, :tokens)
                    """
                ),
                {
                    "chunk_id": chunk.id,
                    "item_id": item.id,
                    "title": item.title,
                    "heading_path": chunk.heading_path,
                    "child_text": chunk.child_text,
                    "tokens": token_blob,
                },
            )
            norm_vec = [float(x) for x in vec[: self.dim]]
            if len(norm_vec) < self.dim:
                norm_vec.extend([0.0] * (self.dim - len(norm_vec)))
            self._fallback_vectors[chunk.id] = (item.id, item.track, norm_vec)
            lance_rows.append(
                {
                    "chunk_id": int(chunk.id),
                    "knowledge_item_id": int(item.id),
                    "track": str(item.track),
                    "category": str(item.category),
                    "vector": norm_vec,
                }
            )
        db.commit()

        conn = self._get_lancedb()
        if conn is None or not lance_rows:
            return
        try:
            if self._table_exists(conn):
                tbl = conn.open_table(_TABLE_NAME)
                try:
                    tbl.delete(f"knowledge_item_id = {int(item.id)}")
                    tbl.add(lance_rows)
                except Exception:
                    # Recreate cleanly if old table schema or dimension mismatched.
                    existing_ok = []
                    conn.create_table(_TABLE_NAME, data=lance_rows + existing_ok, mode="overwrite")
            else:
                conn.create_table(_TABLE_NAME, data=lance_rows, mode="overwrite")
        except Exception as exc:  # noqa: BLE001
            logger.warning("LanceDB upsert failed cleanly (FTS5 + in-memory vector intact): %s", exc)

    def delete_item_chunks(self, db: Session, knowledge_item_id: int) -> None:
        db.execute(
            text("DELETE FROM knowledge_chunks_fts WHERE knowledge_item_id = :item_id"),
            {"item_id": knowledge_item_id},
        )
        db.commit()
        stale_ids = [cid for cid, meta in self._fallback_vectors.items() if meta[0] == knowledge_item_id]
        for cid in stale_ids:
            self._fallback_vectors.pop(cid, None)

        tbl = self._open_table()
        if tbl is not None:
            try:
                tbl.delete(f"knowledge_item_id = {int(knowledge_item_id)}")
            except Exception as exc:  # noqa: BLE001
                logger.warning("LanceDB delete skipped: %s", exc)

    def delete_items_chunks(self, db: Session, knowledge_item_ids: list[int]) -> None:
        """Remove FTS5, in-memory fallback vectors, and LanceDB rows for multiple items at once."""
        unique_ids = sorted({int(i) for i in knowledge_item_ids if i is not None})
        if not unique_ids:
            return
        id_set = set(unique_ids)
        placeholders = ", ".join(str(i) for i in unique_ids)
        db.execute(text(f"DELETE FROM knowledge_chunks_fts WHERE knowledge_item_id IN ({placeholders})"))
        db.commit()

        stale_ids = [cid for cid, meta in self._fallback_vectors.items() if meta[0] in id_set]
        for cid in stale_ids:
            self._fallback_vectors.pop(cid, None)

        tbl = self._open_table()
        if tbl is not None:
            try:
                tbl.delete(f"knowledge_item_id IN ({placeholders})")
            except Exception as exc:  # noqa: BLE001
                logger.warning("LanceDB batch delete skipped: %s", exc)

    def bulk_upsert_items(
        self,
        db: Session,
        entries: list[tuple[KnowledgeItem, list[KnowledgeChunk], list[list[float]]]],
    ) -> None:
        """Batch-insert FTS5 & LanceDB entries for many knowledge items in a single commit/write."""
        if not entries:
            return
        item_ids = [item.id for item, _, _ in entries]
        self.delete_items_chunks(db, item_ids)

        lance_rows: list[dict] = []
        for item, chunks, vectors in entries:
            for chunk, vec in zip(chunks, vectors, strict=True):
                token_blob = tokenize_for_fts(f"{item.title} {chunk.heading_path} {chunk.child_text}")
                db.execute(
                    text(
                        """
                        INSERT INTO knowledge_chunks_fts (
                            chunk_id, knowledge_item_id, title, heading_path, child_text, tokens
                        ) VALUES (:chunk_id, :item_id, :title, :heading_path, :child_text, :tokens)
                        """
                    ),
                    {
                        "chunk_id": chunk.id,
                        "item_id": item.id,
                        "title": item.title,
                        "heading_path": chunk.heading_path,
                        "child_text": chunk.child_text,
                        "tokens": token_blob,
                    },
                )
                norm_vec = [float(x) for x in vec[: self.dim]]
                if len(norm_vec) < self.dim:
                    norm_vec.extend([0.0] * (self.dim - len(norm_vec)))
                self._fallback_vectors[chunk.id] = (item.id, item.track, norm_vec)
                lance_rows.append(
                    {
                        "chunk_id": int(chunk.id),
                        "knowledge_item_id": int(item.id),
                        "track": str(item.track),
                        "category": str(item.category),
                        "vector": norm_vec,
                    }
                )
        db.commit()

        conn = self._get_lancedb()
        if conn is None or not lance_rows:
            return
        try:
            if self._table_exists(conn):
                tbl = conn.open_table(_TABLE_NAME)
                try:
                    tbl.add(lance_rows)
                except Exception:
                    conn.create_table(_TABLE_NAME, data=lance_rows, mode="overwrite")
            else:
                conn.create_table(_TABLE_NAME, data=lance_rows, mode="overwrite")
        except Exception as exc:  # noqa: BLE001
            logger.warning("LanceDB bulk upsert fallback triggered: %s", exc)

    def _vector_search(
        self,
        db: Session,
        query_vector: list[float],
        *,
        track: str | None = None,
        limit: int = 10,
    ) -> list[int]:
        tbl = self._open_table()
        if tbl is not None:
            try:
                search = tbl.search(query_vector)
                if track and track != "all":
                    search = search.where(f"track = '{track}'", prefilter=True)
                rows = search.limit(limit).to_list()
                if rows:
                    return [int(r["chunk_id"]) for r in rows if r.get("chunk_id") is not None]
            except Exception as exc:  # noqa: BLE001
                logger.warning("LanceDB query fallback triggered: %s", exc)

        # Deterministic cosine fallback when LanceDB table hasn't been created in this process/test
        scored: list[tuple[float, int]] = []
        valid_chunk_ids = {
            cid
            for (cid,) in (
                db.query(KnowledgeChunk.id)
                .filter(*( [KnowledgeChunk.track == track] if track and track != "all" else [] ))
                .all()
            )
        }
        for cid in valid_chunk_ids:
            meta = self._fallback_vectors.get(cid)
            if meta is None:
                continue
            scored.append((cosine_similarity(query_vector, meta[2]), cid))
        scored.sort(key=lambda pair: pair[0], reverse=True)
        return [cid for _, cid in scored[:limit]]

    def _fts_search(
        self,
        db: Session,
        query: str,
        *,
        track: str | None = None,
        limit: int = 10,
    ) -> list[int]:
        match_expr = build_fts_match_query(query)
        if not match_expr:
            return []
        try:
            rows = db.execute(
                text(
                    """
                    SELECT f.chunk_id
                    FROM knowledge_chunks_fts f
                    JOIN knowledge_chunks kc ON kc.id = f.chunk_id
                    WHERE knowledge_chunks_fts MATCH :expr
                      AND (:track_filter IS NULL OR kc.track = :track_filter)
                    ORDER BY bm25(knowledge_chunks_fts, 2.0, 1.5, 1.0, 2.5)
                    LIMIT :lim
                    """
                ),
                {
                    "expr": match_expr,
                    "track_filter": track if (track and track != "all") else None,
                    "lim": limit,
                },
            ).fetchall()
            return [int(r[0]) for r in rows]
        except Exception as exc:  # noqa: BLE001
            logger.warning("FTS5 search failed safely: %s", exc)
            return []

    def hybrid_search(
        self,
        db: Session,
        query: str,
        query_vector: list[float],
        *,
        track: str | None = None,
        top_k: int = 5,
        reranker=None,
    ) -> list[RagChunkHit]:
        """Run dual LanceDB + FTS5 retrieval, merge via RRF, and optionally cross-encode rerank."""
        cand_limit = max(15, top_k * 3) if reranker is not None else max(10, top_k * 2)
        vec_ids = self._vector_search(db, query_vector, track=track, limit=cand_limit)
        fts_ids = self._fts_search(db, query, track=track, limit=cand_limit)

        vec_rank_map = {cid: idx + 1 for idx, cid in enumerate(vec_ids)}
        fts_rank_map = {cid: idx + 1 for idx, cid in enumerate(fts_ids)}
        candidate_ids = list(dict.fromkeys([*fts_ids, *vec_ids]))
        if not candidate_ids:
            return []

        rrf_scores: dict[int, float] = {}
        for cid in candidate_ids:
            score = 0.0
            if cid in vec_rank_map:
                score += 1.0 / (60.0 + vec_rank_map[cid])
            if cid in fts_rank_map:
                score += 1.0 / (60.0 + fts_rank_map[cid])
            rrf_scores[cid] = score

        pre_k = cand_limit if reranker is not None else top_k
        ranked_ids = sorted(candidate_ids, key=lambda cid: rrf_scores[cid], reverse=True)[:pre_k]
        chunk_rows = (
            db.query(KnowledgeChunk, KnowledgeItem)
            .join(KnowledgeItem, KnowledgeChunk.knowledge_item_id == KnowledgeItem.id)
            .filter(KnowledgeChunk.id.in_(ranked_ids))
            .all()
        )
        row_map = {chunk.id: (chunk, item) for chunk, item in chunk_rows}

        hits: list[RagChunkHit] = []
        for cid in ranked_ids:
            pair = row_map.get(cid)
            if pair is None:
                continue
            chunk, item = pair
            display_star = (
                item.manual_star_override
                if item.manual_star_override is not None
                else item.computed_star
            )
            hits.append(
                RagChunkHit(
                    chunk_id=chunk.id,
                    knowledge_item_id=item.id,
                    title=item.title,
                    category=item.category,
                    track=item.track,
                    heading_path=chunk.heading_path,
                    child_text=chunk.child_text,
                    parent_text=chunk.parent_text,
                    display_star=display_star,
                    mastery=item.mastery,
                    vector_rank=vec_rank_map.get(cid),
                    fts_rank=fts_rank_map.get(cid),
                    rrf_score=round(rrf_scores[cid], 6),
                )
            )
        if reranker is not None and hits:
            return reranker.rerank_hits_sync(query, hits, top_k=top_k)
        return hits[:top_k]
