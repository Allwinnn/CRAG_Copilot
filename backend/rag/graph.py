import asyncio
import logging
import time
from typing import Any, Literal, TypedDict

from langchain_core.documents import Document
from langchain_core.output_parsers import StrOutputParser
from langchain_core.prompts import ChatPromptTemplate
from langgraph.graph import END, START, StateGraph

from config import settings
from providers.factory import get_llm
from rag.postprocessing import remove_redundant, reorder_long_context
from rag.prompts import (
    ANSWER_CHECK_PROMPT,
    LLM_GRADER_PROMPT,
    NO_CONTEXT_ANSWER,
    RAG_PROMPT,
    REWRITE_QUERY_PROMPT,
)
from rag.reranking import rerank_documents
from rag.retrieval import (
    get_hybrid_retriever,
    hyde_retrieve,
    multi_query_retrieve,
    vector_retrieve,
)

logger = logging.getLogger(__name__)


class RAGTimings(TypedDict):
    retrieval_ms: float
    rerank_ms: float
    grade_ms: float
    llm_ms: float
    total_ms: float
    retries_used: int


class RAGState(TypedDict):
    question: str
    active_query: str
    chat_history: list[dict]
    documents: list[Document]
    relevant_documents: list[Document]
    attempts: int
    max_attempts: int
    rewritten_queries: list[str]
    answer: str
    timings: RAGTimings


def default_timings() -> RAGTimings:
    return {
        "retrieval_ms": 0.0,
        "rerank_ms": 0.0,
        "grade_ms": 0.0,
        "llm_ms": 0.0,
        "total_ms": 0.0,
        "retries_used": 0,
    }


def _format_chat_history_block(chat_history: list[dict]) -> str:
    if not chat_history:
        return ""
    lines = []
    for msg in chat_history:
        role = "User" if msg["role"] == "user" else "Assistant"
        lines.append(f"{role}: {msg['content']}")
    return "\nConversation so far:\n" + "\n".join(lines) + "\n"


def build_context(docs: list[Document]) -> str:
    """Format retrieved chunks with explicit source tags for inline citation."""
    parts = []
    for doc in docs:
        name = doc.metadata.get("source_file", "unknown")
        page = doc.metadata.get("page")
        tag = f"{name}, p.{page}" if page is not None else name
        parts.append(f"[Source: {tag}]\n{doc.page_content}")
    return "\n\n---\n\n".join(parts)


def _active_relevance_threshold() -> float:
    """Return the calibrated relevance threshold for the active retrieval/reranking mode."""
    if settings.use_reranking:
        return settings.relevance_threshold
    if settings.use_hybrid_search:
        return settings.rrf_relevance_threshold
    return settings.vector_relevance_threshold


def _retrieve_sync(query: str) -> list[Document]:
    """Run configured retrieval strategy synchronously (hybrid RRF or vector-only)."""
    if settings.use_multi_query:
        return multi_query_retrieve(query, get_llm())
    if settings.use_hyde:
        return hyde_retrieve(query, get_llm())
    if settings.use_hybrid_search:
        return get_hybrid_retriever().invoke(query)
    return vector_retrieve(query)


async def _llm_grade_chunk(question: str, doc: Document) -> bool:
    llm = get_llm()
    prompt = ChatPromptTemplate.from_template(LLM_GRADER_PROMPT)
    chain = prompt | llm | StrOutputParser()
    verdict = await chain.ainvoke({"question": question, "chunk": doc.page_content[:1200]})
    return verdict.strip().upper().startswith("YES")


async def retrieve_and_rerank(state: RAGState) -> dict[str, Any]:
    """Fetch candidate documents (honoring use_hybrid_search) and optionally rerank."""
    query = state["active_query"]
    timings = dict(state.get("timings") or default_timings())

    t0 = time.perf_counter()
    docs = await asyncio.to_thread(_retrieve_sync, query)
    retrieval_ms = (time.perf_counter() - t0) * 1000.0
    timings["retrieval_ms"] = round(timings.get("retrieval_ms", 0.0) + retrieval_ms, 2)

    rerank_ms = 0.0
    if docs and settings.use_reranking:
        t1 = time.perf_counter()
        docs = await asyncio.to_thread(rerank_documents, query, docs)
        rerank_ms = (time.perf_counter() - t1) * 1000.0
        timings["rerank_ms"] = round(timings.get("rerank_ms", 0.0) + rerank_ms, 2)

    logger.info(
        "CRAG retrieve_and_rerank: query=%r hybrid=%s rerank=%s docs=%d retrieval_ms=%.1f rerank_ms=%.1f",
        query,
        settings.use_hybrid_search,
        settings.use_reranking,
        len(docs),
        retrieval_ms,
        rerank_ms,
    )
    return {"documents": docs, "timings": timings}


async def grade_documents(state: RAGState) -> dict[str, Any]:
    """Filter retrieved chunks using per-mode score thresholds (plus optional LLM grader)."""
    t0 = time.perf_counter()
    timings = dict(state.get("timings") or default_timings())
    threshold = _active_relevance_threshold()

    filtered = [
        doc
        for doc in state.get("documents", [])
        if float(doc.metadata.get("relevance_score", 0.0)) >= threshold
    ]

    if filtered and settings.use_llm_grader:
        checks = await asyncio.gather(
            *(_llm_grade_chunk(state["active_query"], doc) for doc in filtered)
        )
        filtered = [doc for doc, keep in zip(filtered, checks, strict=True) if keep]

    if filtered:
        filtered = await asyncio.to_thread(remove_redundant, filtered)
        filtered = await asyncio.to_thread(reorder_long_context, filtered)

    grade_ms = (time.perf_counter() - t0) * 1000.0
    timings["grade_ms"] = round(timings.get("grade_ms", 0.0) + grade_ms, 2)
    timings["retries_used"] = state.get("attempts", 0)

    logger.info(
        "CRAG grade_documents: kept=%d/%d threshold=%.2f llm_grader=%s grade_ms=%.1f",
        len(filtered),
        len(state.get("documents", [])),
        threshold,
        settings.use_llm_grader,
        grade_ms,
    )
    return {"relevant_documents": filtered, "timings": timings}


def route_after_grade(state: RAGState) -> Literal["rewrite_query", "generate"]:
    """Retry with a rewritten query only when no relevant chunks passed the gate."""
    if state.get("relevant_documents"):
        return "generate"
    if state.get("attempts", 0) < state.get("max_attempts", settings.crag_max_attempts):
        return "rewrite_query"
    return "generate"


def route_after_grade_retrieval_only(state: RAGState) -> Literal["rewrite_query", "__end__"]:
    """Routing helper for the streaming retrieval-only subgraph."""
    if state.get("relevant_documents"):
        return END
    if state.get("attempts", 0) < state.get("max_attempts", settings.crag_max_attempts):
        return "rewrite_query"
    return END


async def rewrite_query(state: RAGState) -> dict[str, Any]:
    """Rewrite the active query with alternative search keywords for another retrieval pass."""
    llm = get_llm()
    prompt = ChatPromptTemplate.from_template(REWRITE_QUERY_PROMPT)
    chain = prompt | llm | StrOutputParser()

    previous = state.get("rewritten_queries", [])
    rewritten = await chain.ainvoke(
        {
            "question": state["question"],
            "active_query": state["active_query"],
            "previous_queries": ", ".join(previous) if previous else "none",
        }
    )
    new_query = rewritten.strip().strip('"').strip("'") or state["active_query"]
    attempts = state.get("attempts", 0) + 1
    timings = dict(state.get("timings") or default_timings())
    timings["retries_used"] = attempts

    logger.info("CRAG rewrite_query (attempt %d): %r -> %r", attempts, state["active_query"], new_query)
    return {
        "active_query": new_query,
        "attempts": attempts,
        "rewritten_queries": [*previous, new_query],
        "timings": timings,
    }


async def generate(state: RAGState) -> dict[str, Any]:
    """Generate a grounded answer using the condensed active_query, or refuse when ungrounded."""
    relevant_docs = state.get("relevant_documents", [])
    timings = dict(state.get("timings") or default_timings())
    timings["retries_used"] = state.get("attempts", 0)

    if not relevant_docs:
        timings["total_ms"] = round(
            timings.get("retrieval_ms", 0.0)
            + timings.get("rerank_ms", 0.0)
            + timings.get("grade_ms", 0.0)
            + timings.get("llm_ms", 0.0),
            2,
        )
        return {"answer": NO_CONTEXT_ANSWER, "timings": timings}

    llm = get_llm()
    context = build_context(relevant_docs)
    chat_history_block = _format_chat_history_block(state.get("chat_history", []))
    prompt = ChatPromptTemplate.from_template(RAG_PROMPT)
    chain = prompt | llm | StrOutputParser()

    t0 = time.perf_counter()
    # Use condensed active_query so follow-ups remain unambiguous
    answer = await chain.ainvoke(
        {
            "context": context,
            "question": state["active_query"],
            "chat_history_block": chat_history_block,
        }
    )

    if settings.use_answer_check:
        check_prompt = ChatPromptTemplate.from_template(ANSWER_CHECK_PROMPT)
        verdict = await (check_prompt | llm | StrOutputParser()).ainvoke(
            {"context": context, "answer": answer}
        )
        if verdict.strip().upper().startswith("UNSUPPORTED"):
            answer = NO_CONTEXT_ANSWER

    llm_ms = (time.perf_counter() - t0) * 1000.0
    timings["llm_ms"] = round(llm_ms, 2)
    timings["total_ms"] = round(
        timings.get("retrieval_ms", 0.0)
        + timings.get("rerank_ms", 0.0)
        + timings.get("grade_ms", 0.0)
        + llm_ms,
        2,
    )
    return {"answer": answer, "timings": timings}


def build_crag_graph():
    """Compile the full 4-node Corrective RAG workflow."""
    builder = StateGraph(RAGState)
    builder.add_node("retrieve_and_rerank", retrieve_and_rerank)
    builder.add_node("grade_documents", grade_documents)
    builder.add_node("rewrite_query", rewrite_query)
    builder.add_node("generate", generate)

    builder.add_edge(START, "retrieve_and_rerank")
    builder.add_edge("retrieve_and_rerank", "grade_documents")
    builder.add_conditional_edges(
        "grade_documents",
        route_after_grade,
        {"rewrite_query": "rewrite_query", "generate": "generate"},
    )
    builder.add_edge("rewrite_query", "retrieve_and_rerank")
    builder.add_edge("generate", END)
    return builder.compile()


def build_crag_retrieval_graph():
    """Compile the retrieval/grading/rewrite subgraph for streaming generation."""
    builder = StateGraph(RAGState)
    builder.add_node("retrieve_and_rerank", retrieve_and_rerank)
    builder.add_node("grade_documents", grade_documents)
    builder.add_node("rewrite_query", rewrite_query)

    builder.add_edge(START, "retrieve_and_rerank")
    builder.add_edge("retrieve_and_rerank", "grade_documents")
    builder.add_conditional_edges(
        "grade_documents",
        route_after_grade_retrieval_only,
        {"rewrite_query": "rewrite_query", END: END},
    )
    builder.add_edge("rewrite_query", "retrieve_and_rerank")
    return builder.compile()


crag_graph = build_crag_graph()
crag_retrieval_graph = build_crag_retrieval_graph()
