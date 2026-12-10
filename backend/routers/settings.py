from fastapi import APIRouter

from config import settings
from database import save_persisted_settings
from models.schemas import SettingsOut, SettingsUpdate
from vectorstore.chroma import reset_vectorstore_cache

router = APIRouter()


@router.get("/settings", response_model=SettingsOut)
async def get_settings():
    return SettingsOut(
        llm_provider=settings.llm_provider,
        ollama_base_url=settings.ollama_base_url,
        ollama_model=settings.ollama_model,
        openai_model=settings.openai_model,
        groq_model=settings.groq_model,
        gemini_model=settings.gemini_model,
        chunk_size=settings.chunk_size,
        chunk_overlap=settings.chunk_overlap,
        retrieval_top_k=settings.retrieval_top_k,
        rerank_top_k=settings.rerank_top_k,
        bm25_weight=settings.bm25_weight,
        vector_weight=settings.vector_weight,
        use_hybrid_search=settings.use_hybrid_search,
        use_multi_query=settings.use_multi_query,
        use_hyde=settings.use_hyde,
        use_reranking=settings.use_reranking,
    )


@router.put("/settings", response_model=SettingsOut)
async def update_settings(body: SettingsUpdate):
    updates = body.model_dump(exclude_none=True)
    prev_provider = settings.llm_provider

    for field, value in updates.items():
        if hasattr(settings, field):
            setattr(settings, field, value)

    if settings.llm_provider != prev_provider:
        reset_vectorstore_cache()

    await save_persisted_settings(updates)
    return await get_settings()
