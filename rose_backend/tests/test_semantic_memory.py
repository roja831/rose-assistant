"""
Tests for the ChromaDB semantic-memory layer + SQLite sync.

Covers indexing, semantic retrieval, user isolation, deletion synchronization,
duplicate-embedding prevention, and graceful offline degradation.
"""

from __future__ import annotations

import asyncio
import os
import shutil

import pytest

from core.memory import semantic_memory as sm


@pytest.fixture()
def temp_chroma(tmp_path, monkeypatch):
    """Point the semantic layer at an isolated temp ChromaDB dir."""
    d = tmp_path / "chroma_test"
    # CHROMA_DIR is read at import time, so patch the module attribute directly.
    monkeypatch.setattr(sm, "CHROMA_DIR", str(d))
    sm._client = None
    sm._client_ready = False
    yield str(d)
    sm._client = None
    sm._client_ready = False
    shutil.rmtree(d, ignore_errors=True)


@pytest.mark.skipif(
    not sm._CHROMA_AVAILABLE, reason="chromadb not installed"
)
def test_index_and_semantic_retrieval(temp_chroma):
    assert sm.semantic_memory_available()

    ok = sm.index_memory(
        memory_id="m1", user_id="u1",
        text="Roja usually forgets her wallet when leaving for college",
        metadata={"type": "pattern"},
    )
    assert ok

    sm.index_memory(
        memory_id="m2", user_id="u1",
        text="I work at TCS and my sister's birthday is March 5th",
        metadata={"type": "fact"},
    )

    assert sm.collection_size() == 2

    hits = sm.search_memories("u1", "I'm going to college, I always forget things", limit=3)
    assert hits, "semantic search should return results"
    assert hits[0]["memory_id"] == "m1", (
        f"college/forget memory should rank first, got {hits[0]['memory_id']}"
    )


@pytest.mark.skipif(
    not sm._CHROMA_AVAILABLE, reason="chromadb not installed"
)
def test_user_isolation_in_semantic_search(temp_chroma):
    sm.index_memory(memory_id="m1", user_id="u1", text="Roja forgets wallet at college")
    sm.index_memory(memory_id="m3", user_id="u2", text="John likes green tea")

    u1_hits = sm.search_memories("u1", "going to college", limit=5)
    u2_hits = sm.search_memories("u2", "going to college", limit=5)

    assert [h["memory_id"] for h in u1_hits] == ["m1"]
    assert [h["memory_id"] for h in u2_hits] == ["m3"]


@pytest.mark.skipif(
    not sm._CHROMA_AVAILABLE, reason="chromadb not installed"
)
def test_delete_synchronization_removes_embedding(temp_chroma):
    sm.index_memory(memory_id="m1", user_id="u1", text="forget wallet at college")
    assert sm.collection_size() == 1

    ok = sm.delete_memory_from_index("m1")
    assert ok
    assert sm.collection_size() == 0

    # Search no longer finds the deleted memory.
    hits = sm.search_memories("u1", "forget wallet college", limit=5)
    assert hits == []


@pytest.mark.skipif(
    not sm._CHROMA_AVAILABLE, reason="chromadb not installed"
)
def test_duplicate_embedding_prevention(temp_chroma):
    """Indexing the same memory twice must not create duplicate embeddings."""
    md = {"type": "fact"}
    sm.index_memory(memory_id="m1", user_id="u1", text="same memory", metadata=md)
    sm.index_memory(memory_id="m1", user_id="u1", text="same memory", metadata=md)

    assert sm.collection_size() == 1


@pytest.mark.skipif(
    not sm._CHROMA_AVAILABLE, reason="chromadb not installed"
)
def test_rebuild_from_sqlite(temp_chroma):
    rows = [
        {"id": "r1", "user_id": "u1", "content": "Roja forgets wallet at college",
         "type": "pattern", "category": "forgetfulness"},
        {"id": "r2", "user_id": "u1", "content": "works at TCS",
         "type": "fact", "category": None},
    ]
    result = sm.rebuild_from_sqlite(rows)
    assert result == {"indexed": 2, "skipped": 0}
    assert sm.collection_size() == 2

    hits = sm.search_memories("u1", "going to college", limit=2)
    assert hits[0]["memory_id"] == "r1"


def test_offline_when_chromadb_missing(monkeypatch):
    """If ChromaDB is unavailable, operations return safe defaults, not errors."""
    monkeypatch.setattr(sm, "semantic_memory_available", lambda: False)

    assert sm.index_memory(memory_id="x", user_id="u", text="t") is False
    assert sm.delete_memory_from_index("x") is False
    assert sm.search_memories("u", "q") == []
    assert sm.rebuild_from_sqlite([{"id": "r", "user_id": "u", "content": "c"}]) == {
        "indexed": 0, "skipped": 1,
    }
    assert sm.collection_size() is None