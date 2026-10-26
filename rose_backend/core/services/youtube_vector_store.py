"""
ROSE YouTube Learning - ChromaDB Vector Store
Provides semantic search over timestamped video transcript chunks and visual observations.
SQLite remains the authoritative source of truth.
"""
import os
import threading
from typing import List, Dict, Any, Optional
from loguru import logger

CHROMA_DIR = os.environ.get("ROSE_CHROMA_DIR", "./chroma_data")
COLLECTION_NAME = "rose_youtube_videos"

try:
    import chromadb
    _CHROMA_AVAILABLE = True
except Exception:
    chromadb = None
    _CHROMA_AVAILABLE = False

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
            logger.warning(f"[YOUTUBE_VECTOR] ChromaDB init failed: {e}")
            _client = None
            _client_ready = True
        return _client


def _get_collection():
    client = _get_client()
    if client is None:
        return None
    try:
        return client.get_or_create_collection(
            name=COLLECTION_NAME,
            metadata={"description": "Semantic embeddings for YouTube transcripts and visual notes"},
        )
    except Exception as e:
        logger.warning(f"[YOUTUBE_VECTOR] Failed to get/create collection: {e}")
        return None


def index_video_chunks(video_id: str, chunks: List[Dict[str, Any]], video_title: str = "") -> int:
    """Index timestamped transcript and visual chunks into ChromaDB."""
    collection = _get_collection()
    if collection is None or not chunks:
        return 0

    try:
        # First remove any existing embeddings for this video to prevent duplicates
        delete_video_index(video_id)

        ids = []
        documents = []
        metadatas = []

        for idx, chunk in enumerate(chunks):
            chunk_id = f"yt_{video_id}_chunk_{idx}"
            text = chunk.get("text", "").strip()
            if not text:
                continue

            ids.append(chunk_id)
            documents.append(text)
            metadatas.append({
                "video_id": str(video_id),
                "start": float(chunk.get("start", 0.0)),
                "end": float(chunk.get("end", 0.0)),
                "timestamp_str": str(chunk.get("timestamp_str", "00:00")),
                "title": str(video_title)[:200],
                "type": str(chunk.get("type", "transcript")),
            })

        if ids:
            collection.add(
                ids=ids,
                documents=documents,
                metadatas=metadatas,
            )
            logger.info(f"[YOUTUBE_VECTOR] Indexed {len(ids)} chunks for video {video_id}")
            return len(ids)
    except Exception as e:
        logger.error(f"[YOUTUBE_VECTOR] Failed to index video {video_id}: {e}")
    return 0


def search_video_content(video_id: str, query: str, top_k: int = 5) -> List[Dict[str, Any]]:
    """Perform semantic search on video transcript and visual observations."""
    collection = _get_collection()
    if collection is None or not query.strip():
        return []

    try:
        results = collection.query(
            query_texts=[query],
            n_results=top_k,
            where={"video_id": str(video_id)},
        )

        matches = []
        if results and "documents" in results and results["documents"]:
            docs = results["documents"][0]
            metas = results.get("metadatas", [[]])[0]
            distances = results.get("distances", [[]])[0] if "distances" in results else [0.0] * len(docs)

            for doc, meta, dist in zip(docs, metas, distances):
                matches.append({
                    "text": doc,
                    "start": meta.get("start", 0.0),
                    "end": meta.get("end", 0.0),
                    "timestamp_str": meta.get("timestamp_str", "00:00"),
                    "type": meta.get("type", "transcript"),
                    "distance": dist,
                })
        return matches
    except Exception as e:
        logger.warning(f"[YOUTUBE_VECTOR] Search failed for video {video_id}: {e}")
        return []


def delete_video_index(video_id: str) -> bool:
    """Delete all embeddings for a given video (sync with SQLite deletions)."""
    collection = _get_collection()
    if collection is None:
        return False
    try:
        collection.delete(where={"video_id": str(video_id)})
        logger.info(f"[YOUTUBE_VECTOR] Deleted ChromaDB embeddings for video {video_id}")
        return True
    except Exception as e:
        logger.debug(f"[YOUTUBE_VECTOR] Delete embeddings failed/empty for {video_id}: {e}")
        return False
