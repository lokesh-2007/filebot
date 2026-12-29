"""Lazy local vector + BM25 retrieval fused with reciprocal rank fusion."""
from __future__ import annotations

import logging
import hashlib
import math
import re
import threading
from pathlib import Path
from typing import Any

from filebot_config import expand_config_path, path_is_within_roots
from storage.db import Database

log = logging.getLogger(__name__)
_DEFAULT_MAX_BM25_CHUNKS = 10_000
_DEFAULT_MAX_COSINE_DISTANCE = 0.4


class HybridEngine:
    """Owns heavy embedding/search objects only while the assistant is awake."""
    def __init__(self, settings: dict[str, Any], db: Database) -> None:
        self.settings, self.db = settings, db
        glossary = settings.get("retrieval", {}).get("glossary", {})
        if glossary:
            self.db.seed_glossary_entries(glossary)
        self.roots = [expand_config_path(root) for root in settings.get("index", {}).get("roots", [])]
        self._restrict_roots = "roots" in settings.get("index", {})
        self._embedder = self._collection = self._client = None
        self._bm25 = self._tokens = self._corpus = self._rows = None
        self._bm25_capped = False
        self._lock = threading.RLock()

    def activate(self) -> None:
        with self._lock:
            self._refresh_bm25()
            try:
                from fastembed import TextEmbedding
                import chromadb
                model = self.settings["models"]["embeddings"]
                embedder = TextEmbedding(
                    model_name=model["model"],
                    cache_dir=str(expand_config_path(model["cache_dir"])),
                )
                vector_path = expand_config_path(self.settings["models"]["vector_store"]["path"])
                vector_path.mkdir(parents=True, exist_ok=True)
                client = chromadb.PersistentClient(path=str(vector_path))
                collection = client.get_or_create_collection(
                    name="filebot_chunks", metadata={"hnsw:space": "cosine"},
                )
                self._embedder, self._client, self._collection = embedder, client, collection
            except Exception:
                self._embedder = self._collection = self._client = None
                log.exception(
                    "Vector retrieval unavailable; continuing with BM25/SQLite lexical retrieval"
                )

    def _refresh_bm25(self) -> None:
        with self._lock:
            maximum = int(self.settings.get("retrieval", {}).get(
                "max_in_memory_chunks", _DEFAULT_MAX_BM25_CHUNKS,
            ))
            rows = self.db.all_chunks(limit=maximum + 1)
            if len(rows) > maximum:
                self._rows = []
                self._corpus = []
                self._bm25 = self._tokens = None
                if not self._bm25_capped:
                    log.warning(
                        "BM25 in-memory corpus exceeds the %d chunk limit; "
                        "using SQLite lexical and persistent vector retrieval", maximum,
                    )
                self._bm25_capped = True
                return
            self._bm25_capped = False
            if self._restrict_roots:
                rows = [row for row in rows if path_is_within_roots(row["path"], self.roots)]
            self._rows = rows
            self._corpus = [str(row["snippet"]) for row in rows]
            if not rows:
                self._bm25 = self._tokens = None
                return
            try:
                import bm25s
                self._bm25 = bm25s.BM25()
                self._tokens = bm25s.tokenize(
                    self._corpus, stopwords="en", show_progress=False,
                )
                self._bm25.index(self._tokens, show_progress=False)
            except Exception:
                log.exception("BM25 index unavailable; lexical SQLite fallback will be used")
                self._bm25 = self._tokens = None

    def upsert(self, file_path: Path, chunks: list[Any], *, content_hash: str,
               refresh_lexical: bool = True) -> None:
        with self._lock:
            batch_size = max(1, int(self.settings["models"]["embeddings"].get("batch_size", 8)))
            normalized = str(file_path.expanduser().resolve())
            for start in range(0, len(chunks), batch_size):
                batch = chunks[start:start + batch_size]
                texts = [chunk.text for chunk in batch]
                embeddings = list(self._embedder.embed(texts))
                ids = [hashlib.sha256(
                    f"{normalized}:{content_hash}:{index}".encode("utf-8")
                ).hexdigest() for index in range(start, start + len(batch))]
                self._collection.upsert(ids=ids, embeddings=[vector.tolist() for vector in embeddings],
                    documents=texts, metadatas=[{"path": normalized, "chunk_index": i}
                                                for i in range(start, start + len(batch))])
            if refresh_lexical:
                self._refresh_bm25()

    def delete_obsolete(self, file_path: str | Path, keep_ids: list[str]) -> None:
        """Delete stale vectors only after their replacement is committed in SQLite."""
        with self._lock:
            normalized = str(Path(file_path).expanduser().resolve())
            existing = self._collection.get(where={"path": normalized}, include=[]).get("ids", [])
            keep = set(keep_ids)
            obsolete = [chunk_id for chunk_id in existing if chunk_id not in keep]
            if obsolete:
                self._collection.delete(ids=obsolete)

    def delete(self, path: str | Path, *, refresh_lexical: bool = True) -> None:
        with self._lock:
            file = str(Path(path).resolve())
            found = self._collection.get(where={"path": file}, include=[])
            if found.get("ids"):
                self._collection.delete(ids=found["ids"])
            if refresh_lexical:
                self._refresh_bm25()

    def refresh_lexical_index(self) -> None:
        """Rebuild in-memory BM25 once after a group of queued file changes."""
        with self._lock:
            self._refresh_bm25()

    def refresh_file_signal(self, path: str | Path) -> None:
        """Refresh one file's ranking counters without rebuilding the corpus index."""
        with self._lock:
            normalized = str(Path(path).expanduser().resolve())
            opens, upvotes, downvotes = self.db.file_signal_counts(normalized)
            for index, row in enumerate(self._rows or []):
                if str(Path(str(row["path"])).expanduser().resolve()) == normalized:
                    updated = dict(row)
                    updated.update(open_count=opens, upvotes=upvotes, downvotes=downvotes)
                    self._rows[index] = updated

    @staticmethod
    def reciprocal_rank_fusion(
        dense_ids: list[str], lexical_ids: list[str], rows: list[Any], limit: int, *, k: int = 60,
    ) -> list[dict[str, Any]]:
        """Fuse ranked chunk IDs and attach their stored source metadata."""
        if limit <= 0:
            return []
        if k < 0:
            raise ValueError("RRF k must be non-negative")
        scores: dict[str, float] = {}
        lookup = {str(row["chunk_id"]): row for row in rows if row["path"]}
        for ranking in (dense_ids, lexical_ids):
            seen: set[str] = set()
            rank = 0
            for chunk_id in ranking:
                if chunk_id not in lookup or chunk_id in seen:
                    continue
                seen.add(chunk_id)
                rank += 1
                scores[chunk_id] = scores.get(chunk_id, 0.0) + 1.0 / (k + rank)
        results: list[dict[str, Any]] = []
        adjusted: list[tuple[str, float]] = []
        for chunk_id, score in scores.items():
            row = lookup.get(chunk_id)
            if row is not None and "open_count" in row.keys():
                opens = max(0, int(row["open_count"]))
                upvotes = max(0, int(row["upvotes"]))
                downvotes = max(0, int(row["downvotes"]))
                score += max(-0.01, min(0.008, 0.001 * math.log1p(opens)
                                         + 0.003 * (upvotes - downvotes)))
            adjusted.append((chunk_id, score))
        for chunk_id, score in sorted(adjusted, key=lambda item: item[1], reverse=True)[:limit]:
            row = lookup.get(chunk_id)
            results.append({
                "path": row["path"] if row else "",
                "snippet": row["snippet"] if row else "",
                "score": score,
                "page_or_line": row["page_or_line"] if row else None,
                "heading": row["heading"] if row else None,
            })
        return results

    def search(self, query: str, limit: int = 10) -> list[dict[str, Any]]:
        with self._lock:
            expand = getattr(self.db, "expand_glossary", None)
            expanded_query = expand(query) if callable(expand) else query
            return self._search_locked(expanded_query, limit)

    def _search_locked(self, query: str, limit: int) -> list[dict[str, Any]]:
        normalized_query = query.strip()
        if not normalized_query:
            return []
        # Dense embeddings blur terse identifiers such as h1, API, and C#.
        # For a single short token, return only exact token matches so unrelated
        # documents do not outrank an empty result through semantic similarity.
        if len(normalized_query.split()) == 1 and len(normalized_query) <= 3:
            return self._search_short_token(normalized_query, limit)
        take = max(limit * 4, 20)
        dense: list[str] = []
        dense_rows: list[dict[str, Any]] = []
        if self._embedder is not None and self._collection is not None:
            try:
                vector = list(self._embedder.query_embed(query))[0].tolist()
                result = self._collection.query(
                    query_embeddings=[vector], n_results=take,
                    include=["documents", "metadatas", "distances"],
                )
                candidate_ids = (result.get("ids") or [[]])[0]
                documents = (result.get("documents") or [[]])[0]
                metadatas = (result.get("metadatas") or [[]])[0]
                distances = (result.get("distances") or [[]])[0]
                try:
                    maximum_distance = float(self.settings.get("retrieval", {}).get(
                        "max_vector_distance", _DEFAULT_MAX_COSINE_DISTANCE,
                    ))
                    if not math.isfinite(maximum_distance):
                        raise ValueError("max_vector_distance must be finite")
                except (TypeError, ValueError):
                    log.warning("Invalid retrieval.max_vector_distance; using %.2f",
                                _DEFAULT_MAX_COSINE_DISTANCE)
                    maximum_distance = _DEFAULT_MAX_COSINE_DISTANCE
                maximum_distance = min(2.0, max(0.0, maximum_distance))
                for index, chunk_id in enumerate(candidate_ids):
                    if index >= len(distances):
                        continue
                    try:
                        distance = float(distances[index])
                    except (TypeError, ValueError):
                        continue
                    if not math.isfinite(distance) or distance > maximum_distance:
                        continue
                    dense.append(str(chunk_id))
                    metadata = metadatas[index] if index < len(metadatas) else {}
                    document = documents[index] if index < len(documents) else ""
                    metadata = metadata if isinstance(metadata, dict) else {}
                    dense_rows.append({
                        "chunk_id": chunk_id,
                        "path": str(metadata.get("path") or ""),
                        "snippet": str(document or ""),
                        "page_or_line": metadata.get("page_or_line"),
                        "heading": metadata.get("heading"),
                    })
            except Exception:
                log.exception("Vector search failed; continuing with lexical retrieval")
        lexical: list[str] = []
        rows = list(self._rows or [])
        known_ids = {str(row["chunk_id"]) for row in rows}
        for row in dense_rows:
            if row["chunk_id"] not in known_ids:
                rows.append(row)
                known_ids.add(row["chunk_id"])
        if self._bm25 is not None and self._tokens is not None and self._rows:
            try:
                tokens = __import__("bm25s").tokenize(
                    [query], stopwords="en", show_progress=False,
                )
                indexes, scores = self._bm25.retrieve(
                    tokens, k=min(take, len(self._rows)), show_progress=False,
                )
                for index, score in zip(indexes[0], scores[0]):
                    if int(index) >= 0 and float(score) > 0.0:
                        row = self._rows[int(index)]
                        key = str(row["chunk_id"])
                        lexical.append(key)
            except Exception:
                log.exception("BM25 search failed")
        if not lexical:
            for row in self.db.search_lexical(query, take):
                if self._restrict_roots and not path_is_within_roots(row["path"], self.roots):
                    continue
                key = str(row["chunk_id"])
                lexical.append(key)
                if key not in known_ids:
                    rows.append(row)
                    known_ids.add(key)
        return self.reciprocal_rank_fusion(dense, lexical, rows, limit)

    def _search_short_token(self, query: str, limit: int) -> list[dict[str, Any]]:
        """Rank exact short-token hits in the already-loaded SQLite chunk rows."""
        pattern = re.compile(rf"(?<!\w){re.escape(query)}(?!\w)", re.IGNORECASE)
        matches: list[tuple[int, float, int, Any]] = []
        rows = self._rows or []
        if not rows:
            rows = self.db.search_lexical(query, 2_000)
        for position, row in enumerate(rows):
            if self._restrict_roots and not path_is_within_roots(row["path"], self.roots):
                continue
            text = f"{row['file_name']}\n{row['snippet']}"
            count = sum(1 for _ in pattern.finditer(text))
            if count:
                boost = 0.0
                if "open_count" in row.keys():
                    boost = max(-0.01, min(
                        0.008,
                        0.001 * math.log1p(max(0, int(row["open_count"])))
                        + 0.003 * (int(row["upvotes"]) - int(row["downvotes"])),
                    ))
                matches.append((count, boost, position, row))
        matches.sort(key=lambda item: (-item[0], -item[1], item[2]))
        return [{
            "path": row["path"],
            "snippet": row["snippet"],
            "score": count / (count + 1.0) + boost,
            "page_or_line": row["page_or_line"],
            "heading": row["heading"],
        } for count, boost, _, row in matches[:max(0, limit)]]

    def close(self) -> None:
        """Release references to all heavyweight objects so they can unload."""
        with self._lock:
            client = self._client
            # Chroma's persistent client owns SQLite/native resources beyond the
            # lifetime of Python references. Close it explicitly before dropping
            # the last local handle so sleep releases file locks and memory.
            self._collection = self._client = self._embedder = None
            self._bm25 = self._tokens = self._corpus = self._rows = None
            close_client = getattr(client, "close", None)
            if callable(close_client):
                try:
                    close_client()
                except Exception:
                    log.exception("Could not close the persistent Chroma client cleanly")
            elif client is not None:
                log.warning("Chroma client has no close() method; resources may remain until process exit")
