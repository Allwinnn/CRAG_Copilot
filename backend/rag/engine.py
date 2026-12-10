import logging
import time
import uuid

from langchain_core.documents import Document
from langchain_core.output_parsers import StrOutputParser
from langchain_core.prompts import ChatPromptTemplate

from config import settings
from database import get_db
from models.schemas import Source, TelemetryTimings
from providers.factory import get_llm, get_streaming_llm
from rag.graph import (
    RAGState,
    build_context,
    crag_graph,
    crag_retrieval_graph,
    default_timings,
)
from rag.prompts import CONDENSE_QUESTION_PROMPT, NO_CONTEXT_ANSWER, RAG_PROMPT

logger = logging.getLogger(__name__)

MAX_HISTORY_MESSAGES = 10


class RAGEngine:
    async def _load_chat_history(
        self, conversation_id: str | None, exclude_message_id: str | None = None
    ) -> list[dict]:
        """Load last N prior messages from the conversation, excluding the current message."""
        if not conversation_id:
            return []
        async with get_db() as db:
            cursor = await db.execute(
                """SELECT role, content FROM messages
                   WHERE conversation_id = ? AND (? IS NULL OR id != ?)
                   ORDER BY created_at DESC LIMIT ?""",
                (conversation_id, exclude_message_id, exclude_message_id, MAX_HISTORY_MESSAGES),
            )
            rows = await cursor.fetchall()
        # Rows come newest-first, reverse to chronological order
        return [{"role": row["role"], "content": row["content"]} for row in reversed(rows)]

    def _format_chat_history(self, chat_history: list[dict]) -> str:
        """Format history into a readable string for prompts."""
        if not chat_history:
            return ""
        lines = []
        for msg in chat_history:
            role = "User" if msg["role"] == "user" else "Assistant"
            lines.append(f"{role}: {msg['content']}")
        return "\n".join(lines)

    async def _condense_question(self, question: str, chat_history: list[dict]) -> str:
        """Rewrite a follow-up question into a standalone question using history."""
        if not chat_history:
            return question
        llm = get_llm()
        history_str = self._format_chat_history(chat_history)
        prompt = ChatPromptTemplate.from_template(CONDENSE_QUESTION_PROMPT)
        chain = prompt | llm | StrOutputParser()
        condensed = await chain.ainvoke({"chat_history": history_str, "question": question})
        logger.info("Condensed question: %s -> %s", question, condensed.strip())
        return condensed.strip()

    def _build_sources(self, docs: list[Document]) -> list[Source]:
        return [
            Source(
                doc_name=doc.metadata.get("source_file", "unknown"),
                page=doc.metadata.get("page"),
                chunk_text=doc.page_content[:300],
                relevance_score=round(float(doc.metadata.get("relevance_score", 0.0)), 4),
            )
            for doc in docs
        ]

    def _build_chat_history_block(self, chat_history: list[dict]) -> str:
        if not chat_history:
            return ""
        formatted = self._format_chat_history(chat_history)
        return f"\nConversation so far:\n{formatted}\n"

    async def _init_state(
        self,
        question: str,
        conversation_id: str | None,
        exclude_message_id: str | None = None,
    ) -> RAGState:
        chat_history = await self._load_chat_history(
            conversation_id, exclude_message_id=exclude_message_id
        )
        active_query = await self._condense_question(question, chat_history)
        return {
            "question": question,
            "active_query": active_query,
            "chat_history": chat_history,
            "documents": [],
            "relevant_documents": [],
            "attempts": 0,
            "max_attempts": settings.crag_max_attempts,
            "rewritten_queries": [],
            "answer": "",
            "timings": default_timings(),
        }

    async def query(
        self,
        question: str,
        conversation_id: str | None = None,
        exclude_message_id: str | None = None,
    ) -> tuple[str, list[Source], TelemetryTimings]:
        req_id = uuid.uuid4().hex[:8]
        t_start = time.perf_counter()
        initial_state = await self._init_state(
            question, conversation_id, exclude_message_id=exclude_message_id
        )
        final_state = await crag_graph.ainvoke(initial_state)

        timings = dict(final_state.get("timings") or default_timings())
        timings["total_ms"] = round((time.perf_counter() - t_start) * 1000.0, 2)
        timings["retries_used"] = int(final_state.get("attempts", 0))

        logger.info("req=%s query_complete timings=%s", req_id, timings)
        relevant_docs = final_state.get("relevant_documents", [])
        return (
            final_state.get("answer", NO_CONTEXT_ANSWER),
            self._build_sources(relevant_docs),
            TelemetryTimings(**timings),
        )

    async def stream_query(
        self,
        question: str,
        conversation_id: str | None = None,
        exclude_message_id: str | None = None,
    ):
        req_id = uuid.uuid4().hex[:8]
        t_start = time.perf_counter()
        state = dict(
            await self._init_state(
                question, conversation_id, exclude_message_id=exclude_message_id
            )
        )

        yield {"type": "status", "content": "Retrieving documents..."}

        async for update in crag_retrieval_graph.astream(state, stream_mode="updates"):
            for node_name, node_output in update.items():
                if isinstance(node_output, dict):
                    state.update(node_output)
                if node_name == "retrieve_and_rerank":
                    yield {"type": "status", "content": "Grading document relevance..."}
                elif node_name == "rewrite_query":
                    attempt = state.get("attempts", 1)
                    max_att = state.get("max_attempts", settings.crag_max_attempts)
                    yield {
                        "type": "status",
                        "content": f"Rewriting search query (retry {attempt}/{max_att})...",
                    }

        relevant_docs = state.get("relevant_documents", [])
        timings = dict(state.get("timings") or default_timings())
        timings["retries_used"] = int(state.get("attempts", 0))

        if not relevant_docs:
            yield {"type": "token", "content": NO_CONTEXT_ANSWER}
            yield {"type": "sources", "sources": []}
            timings["llm_ms"] = 0.0
            timings["total_ms"] = round((time.perf_counter() - t_start) * 1000.0, 2)
            logger.info("req=%s stream_refusal timings=%s", req_id, timings)
            yield {"type": "timings", "timings": TelemetryTimings(**timings).model_dump()}
            return

        yield {"type": "status", "content": "Generating answer..."}

        streaming_llm = get_streaming_llm()
        context = build_context(relevant_docs)
        chat_history_block = self._build_chat_history_block(state.get("chat_history", []))
        prompt = ChatPromptTemplate.from_template(RAG_PROMPT)
        chain = prompt | streaming_llm

        t_llm = time.perf_counter()
        # Pass condensed active_query so follow-ups keep full context
        async for chunk in chain.astream(
            {
                "context": context,
                "question": state["active_query"],
                "chat_history_block": chat_history_block,
            }
        ):
            token = chunk.content if hasattr(chunk, "content") else str(chunk)
            if token:
                yield {"type": "token", "content": token}

        timings["llm_ms"] = round((time.perf_counter() - t_llm) * 1000.0, 2)
        timings["total_ms"] = round((time.perf_counter() - t_start) * 1000.0, 2)
        logger.info("req=%s stream_complete timings=%s", req_id, timings)

        sources = self._build_sources(relevant_docs)
        yield {"type": "sources", "sources": [s.model_dump() for s in sources]}
        yield {"type": "timings", "timings": TelemetryTimings(**timings).model_dump()}


rag_engine = RAGEngine()
