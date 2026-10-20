"""
ROSE Semantic Memory — ChromaDB-backed vector retrieval layer.

Architecture rule (single source of truth):
    SQLite  = authoritative structured memory (the `memories` table)
    ChromaDB = optional semantic/vector index of memory representations

ChromaDB is NEVER authoritative. If it is unavailable, ROSE continues to work
on SQLite alone (semantic retrieval degrades to lexical/keyword ranking through
`semantic_engine.fetch_relevant_memories`).

Synchronization contract:
- Every memory row intentionally stored as semantic memory gets a
  `semantic_memory_index` row in SQLite (the reference) AND a ChromaDB
  embedding. The SQLite index row is what allows safe dedupe / cleanup /
  rebuild, and is what lets us recover the ChromaDB collection if it is lost.
- When a memory is deleted or invalidated we also remove its embedding.

Privacy: we only ever store the user's own memory text. No API keys or tokens
are sent anywhere (embeddings run locally via ChromaDB's bundled ONNX model).
"""

from __future__ import annotations

import os
import threading
from typing import Any

from loguru import logger

CHROMA_DIR = os.environ.get("ROSE_CHROMA_DIR", "./chroma_data")
COLLECTION_NAME = "rose_memory"

try:
    import chromadb

    _CHROMA_AVAILABLE = True
except Exception:  # pragma: no cover - depends on environment
    chromadb = None  # type: ignore
    _CHROMA_AVAILABLE = False
    logger.warning("Chromadb unavailable — semantic memory disabled")


# ─── Client lifecycle ────────────────────────────────────────────────────────
# A single module-level client is shared; creating it lazily keeps startup
# fast and avoids failure when chromadb is not installed.

_client = None
_client_lock = threading.Lock()
_client_ready = False


def _get_client():
    global _client, _client_ready
    if _client_ready:
        return _client
    if not _CHROMA_AVAILABLE:
        return None
    with _client_lock:
        if _client_ready:
            return _client
        try:
            os.makedirs(CHROMA_DIR, exist_ok=True)
            _client = chromadb.PersistentClient(path=CHROMA_DIR)
            _client_ready = True
        except Exception as e:
            logger.warning(f"ChromaDB init failed — semantic memory disabled: {e}")
            _client = None
            _client_ready = True  # remember so we don't spam on every call
        return _client


def semantic_memory_available() -> bool:
    return _CHROMA_AVAILABLE and _get_client() is not None


def _get_collection():
    client = _get_client()
    if client is None:
        return None
    try:
        return client.get_or_create_collection(
            COLLECTION_NAME,
            metadata={"hnsw:space": "cosine"},
        )
    except Exception as e:
        logger.warning(f"ChromaDB collection error: {e}")
        return None


def _chroma_id(memory_id: str) -> str:
    return f"mem::{memory_id}"


def _collection_ids_for(memory_ids: list[str]) -> list[str]:
    return [_chroma_id(mid) for mid in memory_ids]
# ─── Core operations ─────────────────────────────────────────────────────────

def _sanitize_metadata(meta: dict[str, Any]) -> dict[str, Any]:
    """Coerce metadata into the value types ChromaDB accepts.

    ChromaDB only stores str / int / float / bool. Anything else — most
    commonly `None` for an optional column such as `category` or `source` —
    makes the *entire* `upsert` raise, so a single unmapped field would
    silently drop the whole memory from the semantic index. Dropping unmappable
    values is always safe: SQLite stays authoritative and the remaining keys
    still identify the row.
    """
    clean: dict[str, Any] = {}
    for key, value in meta.items():
        if value is None:
            continue
        if isinstance(value, bool) or isinstance(value, (int, float, str)):
            clean[key] = value
        elif isinstance(value, (list, tuple, set)):
            joined = ",".join(str(v) for v in value if v is not None)
            if joined:
                clean[key] = joined
        else:
            clean[key] = str(value)
    return clean


def index_memory(
    *,
    memory_id: str,
    user_id: str,
    text: str,
    metadata: dict[str, Any] | None = None,
) -> bool:
    """Embed `text` and store it in ChromaDB.

    The caller must ALREADY have persisted the memory row + a
    `semantic_memory_index` row in SQLite (that is the authoritative record).
    Returns True on success, False if ChromaDB is unavailable/unwritable
    (callers should treat failure as non-fatal — SQLite remains authoritative).

    Deduplication: upserting by stable chroma id means repeated indexing of the
    same memory never creates duplicate embeddings.
    """
    if not semantic_memory_available():
        return False
    col = _get_collection()
    if col is None:
        return False
    if not (text or "").strip():
        return False
    cid = _chroma_id(memory_id)
    meta = _sanitize_metadata(metadata or {})
    meta.setdefault("user_id", user_id)
    meta.setdefault("memory_id", memory_id)
    try:
        col.upsert(
            ids=[cid],
            documents=[text],
            metadatas=[meta],
        )
        return True
    except Exception as e:
        logger.warning(f"ChromaDB index_memory failed (non-fatal): {e}")
        return False


def delete_memory_from_index(memory_id: str) -> bool:
    """Remove the embedding for a memory row (called when SQLite deletes it)."""
    if not semantic_memory_available():
        return False
    col = _get_collection()
    if col is None:
        return False
    try:
        col.delete(ids=[_chroma_id(memory_id)])
        return True
    except Exception as e:
        logger.warning(f"ChromaDB delete_memory failed (non-fatal): {e}")
        return False


def search_memories(
    user_id: str,
    query: str,
    limit: int = 10,
) -> list[dict[str, Any]]:
    """Semantic retrieval. Returns a list of
    {"memory_id", "text", "score", "metadata"} ordered by relevance.

    If ChromaDB is unavailable, an empty list is returned — the caller should
    fall back to SQLite/lexical retrieval.
    """
    if not semantic_memory_available() or not query:
        return []
    col = _get_collection()
    if col is None:
        return []
    try:
        result = col.query(
            query_texts=[query],
            n_results=limit,
            where={"user_id": {"$eq": user_id}},
        )
    except Exception as e:
        logger.warning(f"ChromaDB search failed (non-fatal): {e}")
        return []

    ids = result.get("ids", [[]])[0]
    docs = result.get("documents", [[]])[0]
    metas = result.get("metadatas", [[]])[0]
    dists = result.get("distances", [[]])[0] if result.get("distances") else []
    out: list[dict[str, Any]] = []
    for i, cid in enumerate(ids):
        meta = metas[i] if i < len(metas) else {}
        out.append({
            "memory_id": meta.get("memory_id") or cid,
            "text": docs[i] if i < len(docs) else "",
            "score": _score_from_distance(dists[i]) if i < len(dists) else 0.0,
            "metadata": meta,
        })
    return out


def _score_from_distance(distance: float) -> float:
    """Convert a cosine distance to a 0..1 similarity score."""
    try:
        dist = float(distance)
    except (TypeError, ValueError):
        return 0.0
    return max(0.0, min(1.0, 1.0 - dist))


def rebuild_from_sqlite(db_rows: list[dict[str, Any]]) -> dict[str, int]:
    """Rebuild the ChromaDB collection from authoritative SQLite memory rows.

    `db_rows` is a list of {"id", "user_id", "content", "type", "category"}.
    Used for recovery when the ChromaDB store is lost/corrupted — SQLite is
    always the source of truth, so the index can always be regenerated.
    Returns {"indexed": n, "skipped": m}.
    """
    if not semantic_memory_available():
        return {"indexed": 0, "skipped": len(db_rows)}
    indexed = 0
    skipped = 0
    for row in db_rows:
        try:
            ok = index_memory(
                memory_id=row["id"],
                user_id=row["user_id"],
                text=row["content"],
                metadata={"type": row.get("type") or "fact",
                          "category": row.get("category"),
                          "source": row.get("source")},
            )
            if ok:
                indexed += 1
            else:
                skipped += 1
        except Exception as e:
            logger.debug(f"rebuild skip {row.get('id')}: {e}")
            skipped += 1
    logger.info(f"[SEMANTIC] Rebuilt ChromaDB: {indexed} indexed, {skipped} skipped")
    return {"indexed": indexed, "skipped": skipped}


def collection_size() -> int | None:
    """Number of embeddings in the collection (None if ChromaDB is down)."""
    if not semantic_memory_available():
        return None
    col = _get_collection()
    if col is None:
        return None
    try:
        return col.count()
    except Exception:
        return None