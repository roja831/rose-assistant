import sys
sys.path.append(r'b:\Rose Final 2026\rose_backend')
import os
import traceback
from loguru import logger
os.environ["ROSE_CHROMA_DIR"] = r"b:\Rose Final 2026\rose_backend\chroma_data_v2"
try:
    from core.memory.semantic_memory import semantic_memory_available, search_memories, _get_collection, _get_client
    client = _get_client()
    try:
        col = client.get_or_create_collection("rose_memory", metadata={"hnsw:space": "cosine"})
        print("Success:", col)
    except Exception as e:
        print("Detailed error:")
        traceback.print_exc()
except Exception as e:
    print(f"Error: {e}")
