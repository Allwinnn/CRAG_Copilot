import threading
from typing import Any

from langchain_community.retrievers import BM25Retriever
from langchain_core.callbacks import CallbackManagerForRetrieverRun
from langchain_core.documents import Document
from langchain_core.language_models import BaseChatModel, BaseLLM
from langchain_core.output_parsers import StrOutputParser
from langchain_core.prompts import ChatPromptTemplate
from langchain_core.retrievers import BaseRetriever

from config import settings
from rag.prompts import HYDE_PROMPT, MULTI_QUERY_PROMPT
from vectorstore.chroma import get_collection_name, get_vectorstore

_bm25_lock = threading.Lock()
_cached_bm25: dict[str, BM25Retriever | None] = {}


def invalidate_bm25_cache():
    """Clear cached BM25 retrievers after ingestion, deletion, or provider switches."""
    with _bm25_lock:
        _cached_bm25.clear()


def _clamp_score(score: float) -> float:
    return max(0.0, min(1.0, float(score)))


def vector_retrieve(query: str, top_k: int | None = None) -> list[Document]:
    """Run vector-only similarity search and normalize scores to [0.0, 1.0]."""
    k = top_k or settings.retrieval_top_k
    vectorstore = get_vectorstore()
    results = vectorstore.similarity_search_with_relevance_scores(query, k=k)
    docs: list[Document] = []
    for doc, score in results:
        doc.metadata["relevance_score"] = _clamp_score(score)
        docs.append(doc)
    return docs


def reciprocal_rank_fusion(
    ranked_lists: list[list[Document]],
    weights: list[float],
    rrf_k: int = 60,
    top_k: int = 10,
) -> list[Document]:
    """Fuse multiple ranked document lists using weighted Reciprocal Rank Fusion."""
    scores: dict[str, float] = {}
    doc_map: dict[str, Document] = {}

    for docs, weight in zip(ranked_lists, weights, strict=True):
        for rank, doc in enumerate(docs):
            key = str(doc.metadata.get("chunk_id") or doc.page_content[:200])
            if key not in doc_map:
                doc_map[key] = doc
                scores[key] = 0.0
            scores[key] += weight / (rrf_k + rank + 1)

    sorted_keys = sorted(scores.keys(), key=lambda k: scores[k], reverse=True)[:top_k]
    max_possible = sum(weights) / (rrf_k + 1) if weights else 1.0
    fused: list[Document] = []
    for key in sorted_keys:
        doc = doc_map[key]
        # Blend normalized RRF rank score with existing vector score if present so pure-RRF scores remain conservative
        rrf_norm = _clamp_score(scores[key] / max_possible) if max_possible > 0 else 0.0
        vec_score = doc.metadata.get("vector_score")
        if vec_score is not None:
            doc.metadata["relevance_score"] = round(0.5 * rrf_norm + 0.5 * _clamp_score(vec_score), 4)
        else:
            doc.metadata["relevance_score"] = round(rrf_norm, 4)
        fused.append(doc)
    return fused


class HybridRRFRetriever(BaseRetriever):
    """Hybrid retriever combining ChromaDB vector search and cached BM25 via RRF."""

    vectorstore: Any
    bm25_retriever: BM25Retriever | None = None
    bm25_weight: float = 0.4
    vector_weight: float = 0.6
    top_k: int = 10

    def _get_relevant_documents(
        self,
        query: str,
        *,
        run_manager: CallbackManagerForRetrieverRun,
    ) -> list[Document]:
        vector_results = self.vectorstore.similarity_search_with_relevance_scores(
            query, k=self.top_k
        )
        vector_docs: list[Document] = []
        for doc, score in vector_results:
            clamped = _clamp_score(score)
            doc.metadata["vector_score"] = clamped
            doc.metadata["relevance_score"] = clamped
            vector_docs.append(doc)

        if self.bm25_retriever is None:
            return vector_docs

        self.bm25_retriever.k = self.top_k
        bm25_docs = self.bm25_retriever.invoke(query)
        return reciprocal_rank_fusion(
            ranked_lists=[bm25_docs, vector_docs],
            weights=[self.bm25_weight, self.vector_weight],
            top_k=self.top_k,
        )


def _get_cached_bm25(vectorstore: Any, collection_name: str) -> BM25Retriever | None:
    with _bm25_lock:
        if collection_name in _cached_bm25:
            return _cached_bm25[collection_name]

    all_docs = vectorstore.get()
    bm25_retriever: BM25Retriever | None = None

    if all_docs and all_docs.get("documents"):
        docs_for_bm25 = []
        metadatas = all_docs.get("metadatas") or [{}] * len(all_docs["documents"])
        for doc_text, metadata in zip(all_docs["documents"], metadatas, strict=False):
            if doc_text:
                docs_for_bm25.append(Document(page_content=doc_text, metadata=metadata or {}))
        if docs_for_bm25:
            bm25_retriever = BM25Retriever.from_documents(docs_for_bm25)
            bm25_retriever.k = settings.retrieval_top_k

    with _bm25_lock:
        _cached_bm25[collection_name] = bm25_retriever
    return bm25_retriever


def get_hybrid_retriever() -> HybridRRFRetriever:
    vectorstore = get_vectorstore()
    collection_name = get_collection_name()
    bm25_retriever = _get_cached_bm25(vectorstore, collection_name)

    return HybridRRFRetriever(
        vectorstore=vectorstore,
        bm25_retriever=bm25_retriever,
        bm25_weight=settings.bm25_weight,
        vector_weight=settings.vector_weight,
        top_k=settings.retrieval_top_k,
    )


def multi_query_retrieve(question: str, llm: BaseChatModel | BaseLLM) -> list[Document]:
    prompt = ChatPromptTemplate.from_template(MULTI_QUERY_PROMPT)
    chain = prompt | llm | StrOutputParser()
    result = chain.invoke({"question": question})

    queries = [q.strip() for q in result.strip().split("\n") if q.strip()]
    queries = queries[:3]
    queries.append(question)

    retriever = get_hybrid_retriever() if settings.use_hybrid_search else None
    all_docs = []
    seen = set()
    for q in queries:
        docs = retriever.invoke(q) if retriever is not None else vector_retrieve(q)
        for doc in docs:
            key = str(doc.metadata.get("chunk_id") or doc.page_content[:200])
            if key not in seen:
                seen.add(key)
                all_docs.append(doc)

    return all_docs


def hyde_retrieve(question: str, llm: BaseChatModel | BaseLLM) -> list[Document]:
    prompt = ChatPromptTemplate.from_template(HYDE_PROMPT)
    chain = prompt | llm | StrOutputParser()
    hypothetical_answer = chain.invoke({"question": question})
    return vector_retrieve(hypothetical_answer, top_k=settings.retrieval_top_k)
