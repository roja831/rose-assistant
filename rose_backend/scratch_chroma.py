import sys
sys.path.append(r'b:\Rose Final 2026\rose_backend')
import os
from loguru import logger
os.environ["ROSE_CHROMA_DIR"] = r"b:\Rose Final 2026\rose_backend\chroma_data"
try:
    from core.memory.semantic_memory import semantic_memory_available, search_memories, _get_collection, _get_client
    print(f"ChromaDB Available: {semantic_memory_available()}")
    if semantic_memory_available():
        client = _get_client()
        print(f"Client: {client}")
        col = _get_collection()
        print(f"Collection: {col.name if col else None}")
        if col:
            print(f"Count: {col.count()}")
            
            # test a query
            hits = search_memories("test_user", "test query")
            print(f"Hits: {hits}")
except Exception as e:
    print(f"Error: {e}")
