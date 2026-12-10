from typing import Any, Optional

from langchain_community.retrievers import BM25Retriever
from langchain_core.callbacks import CallbackManagerForRetrieverRun
from langchain_core.documents import Document
from langchain_core.language_models import BaseChatModel, BaseLLM
from langchain_core.output_parsers import StrOutputParser
from langchain_core.prompts import ChatPromptTemplate
from langchain_core.retrievers import BaseRetriever

from config import settings
from rag.prompts import HYDE_PROMPT, MULTI_QUERY_PROMPT
from vectorstore.chroma import get_vectorstore


def reciprocal_rank_fusion(
    ranked_lists: list[list[Document]],
    weights: list[float],
    rrf_k: int = 60,
    top_k: int = 10,
) -> list[Document]:
    """Fuse multiple ranked document lists using weighted Reciprocal Rank Fusion."""
    scores: dict[str, float] = {}
    doc_map: dict[str, Document] = {}

    for docs, weight in zip(ranked_lists, weights):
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
        doc.metadata["relevance_score"] = min(1.0, scores[key] / max_possible) if max_possible > 0 else 0.0
        fused.append(doc)
    return fused


class HybridRRFRetriever(BaseRetriever):
    """Hybrid retriever combining ChromaDB vector search and BM25 via Reciprocal Rank Fusion."""

    vectorstore: Any
    bm25_retriever: Optional[BM25Retriever] = None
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
            doc.metadata["relevance_score"] = float(score)
            vector_docs.append(doc)

        if self.bm25_retriever is None:
            return vector_docs

        bm25_docs = self.bm25_retriever.invoke(query)
        return reciprocal_rank_fusion(
            ranked_lists=[bm25_docs, vector_docs],
            weights=[self.bm25_weight, self.vector_weight],
            top_k=self.top_k,
        )


def get_hybrid_retriever() -> HybridRRFRetriever:
    vectorstore = get_vectorstore()
    all_docs = vectorstore.get()

    if not all_docs or not all_docs.get("documents"):
        return HybridRRFRetriever(
            vectorstore=vectorstore,
            bm25_retriever=None,
            bm25_weight=settings.bm25_weight,
            vector_weight=settings.vector_weight,
            top_k=settings.retrieval_top_k,
        )

    docs_for_bm25 = []
    metadatas = all_docs.get("metadatas") or [{}] * len(all_docs["documents"])
    for doc_text, metadata in zip(all_docs["documents"], metadatas):
        if doc_text:
            docs_for_bm25.append(Document(page_content=doc_text, metadata=metadata or {}))

    bm25_retriever = BM25Retriever.from_documents(docs_for_bm25) if docs_for_bm25 else None
    if bm25_retriever is not None:
        bm25_retriever.k = settings.retrieval_top_k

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

    retriever = get_hybrid_retriever()
    all_docs = []
    seen = set()
    for q in queries:
        docs = retriever.invoke(q)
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

    vectorstore = get_vectorstore()
    results = vectorstore.similarity_search_with_relevance_scores(
        hypothetical_answer, k=settings.retrieval_top_k
    )
    docs: list[Document] = []
    for doc, score in results:
        doc.metadata["relevance_score"] = float(score)
        docs.append(doc)
    return docs
