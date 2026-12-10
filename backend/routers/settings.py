from fastapi import APIRouter, Depends, HTTPException

from config import settings
from database import SUPPORTED_PROVIDERS, save_persisted_settings
from ingestion.security import require_api_key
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
        use_llm_grader=settings.use_llm_grader,
        use_answer_check=settings.use_answer_check,
    )


@router.put("/settings", response_model=SettingsOut, dependencies=[Depends(require_api_key)])
async def update_settings(body: SettingsUpdate):
    raw_updates = body.model_dump(exclude_none=True)
    if "llm_provider" in raw_updates and raw_updates["llm_provider"] not in SUPPORTED_PROVIDERS:
        raise HTTPException(
            status_code=400,
            detail=f"Unsupported provider '{raw_updates['llm_provider']}'. Must be one of: {sorted(SUPPORTED_PROVIDERS)}",
        )

    updates: dict = {}
    prev_provider = settings.llm_provider
    key_changed = False

    for field, value in raw_updates.items():
        if field.endswith("_api_key"):
            if isinstance(value, str) and not value.strip():
                continue
            key_changed = True
        if hasattr(settings, field):
            setattr(settings, field, value)
            updates[field] = value

    if settings.llm_provider != prev_provider or key_changed:
        reset_vectorstore_cache()

    await save_persisted_settings(updates)
    return await get_settings()
