import asyncio
from pathlib import Path
import sys
import tempfile
from unittest.mock import patch

from fastapi.testclient import TestClient
from langchain_core.documents import Document
from langchain_core.language_models.fake_chat_models import GenericFakeChatModel
from langchain_core.messages import AIMessage

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import database
import main as app_main
from config import settings
import rag.graph as crag_module
from rag.graph import crag_graph, default_timings
from rag.prompts import NO_CONTEXT_ANSWER


def test_health_returns_200(monkeypatch):
    with tempfile.TemporaryDirectory() as tmpdir:
        monkeypatch.setattr(database, "DB_PATH", str(Path(tmpdir) / "test_health.db"))
        with TestClient(app_main.app) as client:
            response = client.get("/api/health")
    assert response.status_code == 200
    assert response.json() == {"status": "ok"}


def test_upload_exceeding_max_size_returns_413(monkeypatch):
    with tempfile.TemporaryDirectory() as tmpdir:
        monkeypatch.setattr(database, "DB_PATH", str(Path(tmpdir) / "test_upload.db"))
        monkeypatch.setattr(settings, "max_upload_size_mb", 1)

        oversized_payload = b"x" * (1024 * 1024 + 1024)
        with TestClient(app_main.app) as client:
            response = client.post(
                "/api/documents/upload",
                files=[("files", ("large.txt", oversized_payload, "text/plain"))],
            )

    assert response.status_code == 413
    assert "exceeds maximum size" in response.json()["detail"]


def test_crag_grounded_query_zero_retries():
    doc = Document(
        page_content="RAG Forge uses ChromaDB and BM25 fused with Reciprocal Rank Fusion.",
        metadata={"source_file": "architecture.md", "page": 1, "chunk_id": "chunk-1"},
    )
    fake_llm = GenericFakeChatModel(
        messages=iter(
            [AIMessage(content="RAG Forge fuses ChromaDB and BM25 via RRF [Source: architecture.md, p.1].")]
        )
    )

    def fake_rerank(query: str, docs: list[Document]) -> list[Document]:
        for d in docs:
            d.metadata["relevance_score"] = 0.92
        return docs

    initial_state = {
        "question": "How does RAG Forge retrieve documents?",
        "active_query": "How does RAG Forge retrieve documents?",
        "chat_history": [],
        "documents": [],
        "relevant_documents": [],
        "attempts": 0,
        "max_attempts": 2,
        "rewritten_queries": [],
        "answer": "",
        "timings": default_timings(),
    }

    with (
        patch.object(crag_module, "_retrieve_sync", return_value=[doc]),
        patch.object(crag_module, "rerank_documents", side_effect=fake_rerank),
        patch.object(crag_module, "remove_redundant", side_effect=lambda docs: docs),
        patch.object(crag_module, "reorder_long_context", side_effect=lambda docs: docs),
        patch.object(crag_module, "get_llm", return_value=fake_llm),
    ):
        final_state = asyncio.run(crag_graph.ainvoke(initial_state))

    assert final_state["attempts"] == 0
    assert final_state["timings"]["retries_used"] == 0
    assert len(final_state["relevant_documents"]) == 1
    assert "ChromaDB" in final_state["answer"]


def test_crag_out_of_scope_triggers_rewrite_and_refusal():
    irrelevant_doc = Document(
        page_content="Sourdough starter feeding ratios and fermentation schedules.",
        metadata={"source_file": "baking.txt", "chunk_id": "chunk-2"},
    )
    fake_llm = GenericFakeChatModel(
        messages=iter(
            [
                AIMessage(content="quantum gravity loop equations"),
                AIMessage(content="quantum spacetime spin network theory"),
            ]
        )
    )

    def fake_rerank_low(query: str, docs: list[Document]) -> list[Document]:
        for d in docs:
            d.metadata["relevance_score"] = 0.05
        return docs

    initial_state = {
        "question": "Explain loop quantum gravity equations.",
        "active_query": "Explain loop quantum gravity equations.",
        "chat_history": [],
        "documents": [],
        "relevant_documents": [],
        "attempts": 0,
        "max_attempts": 2,
        "rewritten_queries": [],
        "answer": "",
        "timings": default_timings(),
    }

    with (
        patch.object(crag_module, "_retrieve_sync", return_value=[irrelevant_doc]),
        patch.object(crag_module, "rerank_documents", side_effect=fake_rerank_low),
        patch.object(crag_module, "remove_redundant", side_effect=lambda docs: docs),
        patch.object(crag_module, "reorder_long_context", side_effect=lambda docs: docs),
        patch.object(crag_module, "get_llm", return_value=fake_llm),
    ):
        final_state = asyncio.run(crag_graph.ainvoke(initial_state))

    assert final_state["attempts"] == 2
    assert final_state["timings"]["retries_used"] == 2
    assert len(final_state["rewritten_queries"]) == 2
    assert final_state["relevant_documents"] == []
    assert final_state["answer"] == NO_CONTEXT_ANSWER
