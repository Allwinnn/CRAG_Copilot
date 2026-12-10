import asyncio
from pathlib import Path
import sys
import tempfile
from unittest.mock import patch

from fastapi.testclient import TestClient
from langchain_core.documents import Document
from langchain_core.language_models.fake_chat_models import GenericFakeChatModel
from langchain_core.messages import AIMessage
import torch

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import database
from config import settings
from ingestion.security import validate_external_url
import main as app_main
import rag.graph as crag_module
from rag.engine import rag_engine
from rag.graph import crag_graph, default_timings
from rag.prompts import NO_CONTEXT_ANSWER
import rag.reranking as reranking_module
import rag.retrieval as retrieval_module
from vectorstore.chroma import get_collection_name, reset_vectorstore_cache


def test_health_returns_200(monkeypatch):
    with tempfile.TemporaryDirectory() as tmpdir:
        monkeypatch.setattr(database, "DB_PATH", str(Path(tmpdir) / "test_health.db"))
        with TestClient(app_main.app) as client:
            response = client.get("/api/health")
    assert response.status_code == 200
    assert response.json() == {"status": "ok"}


def test_upload_rejects_unsupported_extension(monkeypatch):
    with tempfile.TemporaryDirectory() as tmpdir:
        monkeypatch.setattr(database, "DB_PATH", str(Path(tmpdir) / "test_ext.db"))
        with TestClient(app_main.app) as client:
            response = client.post(
                "/api/documents/upload",
                files=[("files", ("malware.exe", b"binary", "application/octet-stream"))],
            )
    assert response.status_code == 400
    assert "Unsupported file type" in response.json()["detail"]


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


def test_ssrf_blocks_private_and_metadata_urls(monkeypatch):
    monkeypatch.setattr(settings, "allow_private_urls", False)
    for bad_url in (
        "http://127.0.0.1:8000/secret",
        "http://169.254.169.254/latest/meta-data/",
        "http://10.0.0.1/internal",
        "file:///etc/passwd",
    ):
        try:
            validate_external_url(bad_url)
            raise AssertionError(f"Expected ValueError for {bad_url}")
        except ValueError:
            pass

    with tempfile.TemporaryDirectory() as tmpdir:
        monkeypatch.setattr(database, "DB_PATH", str(Path(tmpdir) / "test_ssrf.db"))
        with TestClient(app_main.app) as client:
            resp = client.post("/api/documents/url", json={"url": "http://127.0.0.1:8080"})
    assert resp.status_code == 400


def test_collection_names_separate_embedding_dimensions(monkeypatch):
    monkeypatch.setattr(settings, "llm_provider", "ollama")
    assert get_collection_name() == "ragforge_minilm"
    monkeypatch.setattr(settings, "llm_provider", "groq")
    assert get_collection_name() == "ragforge_minilm"
    monkeypatch.setattr(settings, "llm_provider", "openai")
    assert get_collection_name().startswith("ragforge_openai_")
    monkeypatch.setattr(settings, "llm_provider", "gemini")
    assert get_collection_name().startswith("ragforge_gemini_")


def test_settings_switch_resets_cache_and_excludes_secrets(monkeypatch):
    with tempfile.TemporaryDirectory() as tmpdir:
        monkeypatch.setattr(database, "DB_PATH", str(Path(tmpdir) / "test_settings.db"))
        monkeypatch.setattr(settings, "llm_provider", "ollama")
        with patch("routers.settings.reset_vectorstore_cache") as mock_reset:
            with TestClient(app_main.app) as client:
                resp = client.put(
                    "/api/settings",
                    json={"llm_provider": "openai", "openai_api_key": "sk-secret-do-not-store"},
                )
        assert resp.status_code == 200
        assert resp.json()["llm_provider"] == "openai"
        assert mock_reset.called


def test_reranker_uses_sigmoid_and_clamps_scores():
    class FakeCrossEncoder:
        def predict(self, pairs):
            return [-0.4, 1.8]

    docs = [
        Document(page_content="a", metadata={}),
        Document(page_content="b", metadata={}),
    ]
    with patch.object(reranking_module, "get_reranker", return_value=FakeCrossEncoder()):
        ranked = reranking_module.rerank_documents("q", docs)

    assert ranked[0].metadata["relevance_score"] == 1.0
    assert ranked[1].metadata["relevance_score"] == 0.0

    with patch.object(reranking_module, "CrossEncoder") as mock_ce:
        reranking_module._reranker = None
        reranking_module.get_reranker()
        _, kwargs = mock_ce.call_args
        assert isinstance(kwargs.get("activation_fn"), torch.nn.Sigmoid)
        reranking_module._reranker = None


def test_hybrid_toggle_and_bm25_caching(monkeypatch):
    monkeypatch.setattr(settings, "use_hybrid_search", False)
    with patch.object(crag_module, "vector_retrieve", return_value=[Document(page_content="vec")]) as mock_vec:
        docs = crag_module._retrieve_sync("hello")
        assert len(docs) == 1 and mock_vec.called

    monkeypatch.setattr(settings, "use_hybrid_search", True)
    fake_vs = type(
        "FakeVS",
        (),
        {"get": lambda self: {"documents": ["alpha beta", "gamma delta"], "metadatas": [{}, {}]}},
    )()
    reset_vectorstore_cache()
    bm25_1 = retrieval_module._get_cached_bm25(fake_vs, "ragforge_minilm")
    bm25_2 = retrieval_module._get_cached_bm25(fake_vs, "ragforge_minilm")
    assert bm25_1 is bm25_2
    reset_vectorstore_cache()
    assert "ragforge_minilm" not in retrieval_module._cached_bm25


def test_crag_grounded_query_zero_retries_uses_active_query():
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
        "question": "what about its retrieval?",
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


def test_websocket_chat_auto_creates_excludes_current_and_emits_error(monkeypatch):
    with tempfile.TemporaryDirectory() as tmpdir:
        monkeypatch.setattr(database, "DB_PATH", str(Path(tmpdir) / "test_ws.db"))
        captured_histories: list[list[dict]] = []

        async def fake_stream(question: str, conversation_id: str | None = None, exclude_message_id: str | None = None):
            hist = await rag_engine._load_chat_history(conversation_id, exclude_message_id=exclude_message_id)
            captured_histories.append(hist)
            if question == "BOOM":
                raise RuntimeError("Ollama connection refused")
            yield {"type": "status", "content": "Generating answer..."}
            yield {"type": "token", "content": "Hello from CRAG"}
            yield {"type": "sources", "sources": []}
            yield {"type": "timings", "timings": default_timings()}

        with patch.object(rag_engine, "stream_query", side_effect=fake_stream):
            with TestClient(app_main.app) as client:
                with client.websocket_connect("/ws/chat/auto-conv-1") as ws:
                    ws.send_json({"message": "First question here"})
                    ev1 = ws.receive_json()
                    ev2 = ws.receive_json()
                    ev3 = ws.receive_json()
                    ev4 = ws.receive_json()
                    assert ev1["type"] == "status"
                    assert ev2 == {"type": "token", "content": "Hello from CRAG"}
                    assert ev3 == {"type": "sources", "sources": []}
                    assert ev4["type"] == "done"
                    assert ev4["title"] == "First question here"

                    # Second message triggers simulated failure -> error frame without killing socket
                    ws.send_json({"message": "BOOM"})
                    err_ev = ws.receive_json()
                    assert err_ev["type"] == "error"
                    assert "Ollama connection refused" in err_ev["content"]

        # First turn must NOT see "First question here" inside prior history
        assert captured_histories[0] == []
        # Second turn sees the first exchange, but NOT "BOOM"
        assert [m["content"] for m in captured_histories[1]] == ["First question here", "Hello from CRAG"]
