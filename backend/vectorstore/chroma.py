import re

import chromadb
from langchain_chroma import Chroma

from config import settings
from providers.factory import get_embeddings

_cached_vectorstore = None
_cached_collection_name: str | None = None


def get_collection_name() -> str:
    """Return an embedding-model-specific Chroma collection name to prevent dimension mismatches."""
    provider = settings.llm_provider
    if provider in ("ollama", "groq"):
        # Both local/Groq modes share HuggingFace all-MiniLM-L6-v2 (384 dims)
        return "ragforge_minilm"
    if provider == "openai":
        suffix = re.sub(r"[^a-zA-Z0-9_]", "_", settings.openai_embedding_model)
        return f"ragforge_openai_{suffix}"[:63]
    if provider == "gemini":
        suffix = re.sub(r"[^a-zA-Z0-9_]", "_", settings.gemini_embedding_model)
        return f"ragforge_gemini_{suffix}"[:63]
    return f"ragforge_{provider}"


def get_vectorstore() -> Chroma:
    global _cached_vectorstore, _cached_collection_name
    collection_name = get_collection_name()
    if _cached_vectorstore is None or _cached_collection_name != collection_name:
        _cached_vectorstore = Chroma(
            collection_name=collection_name,
            embedding_function=get_embeddings(),
            persist_directory=settings.chroma_persist_dir,
        )
        _cached_collection_name = collection_name
    return _cached_vectorstore


def reset_vectorstore_cache():
    global _cached_vectorstore, _cached_collection_name
    _cached_vectorstore = None
    _cached_collection_name = None
    from rag.retrieval import invalidate_bm25_cache

    invalidate_bm25_cache()


def delete_document_vectors(doc_id: str):
    client = chromadb.PersistentClient(path=settings.chroma_persist_dir)
    collection_name = get_collection_name()
    collection = client.get_or_create_collection(collection_name)
    results = collection.get(where={"doc_id": doc_id})
    if results["ids"]:
        collection.delete(ids=results["ids"])
    reset_vectorstore_cache()
