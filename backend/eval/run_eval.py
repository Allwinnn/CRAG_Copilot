"""Retrieval & CRAG evaluation harness computing Hit Rate@K, MRR@K, and latency.

Usage:
    python eval/run_eval.py [--top-k 5] [--with-rerank]
"""

import argparse
import json
import sys
import time
import zlib
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import chromadb
from langchain_community.retrievers import BM25Retriever
from langchain_core.documents import Document
from langchain_core.embeddings import Embeddings

from rag.retrieval import reciprocal_rank_fusion


class LocalHashEmbeddings(Embeddings):
    """Deterministic zero-network character n-gram embeddings for reproducible offline benchmarks."""

    def __init__(self, dim: int = 256):
        self.dim = dim

    def _embed(self, text: str) -> list[float]:
        vec = [0.0] * self.dim
        lowered = text.lower()
        for n in (3, 4):
            for i in range(max(1, len(lowered) - n + 1)):
                gram = lowered[i : i + n].encode("utf-8")
                vec[zlib.crc32(gram) % self.dim] += 1.0
        norm = sum(v * v for v in vec) ** 0.5 or 1.0
        return [v / norm for v in vec]

    def embed_documents(self, texts: list[str]) -> list[list[float]]:
        return [self._embed(t) for t in texts]

    def embed_query(self, text: str) -> list[float]:
        return self._embed(text)


def score_ranking(ranked_docs: list[Document], expected_id: str, k: int) -> tuple[bool, float]:
    for idx, doc in enumerate(ranked_docs[:k], start=1):
        if doc.metadata.get("doc_id") == expected_id:
            return True, 1.0 / idx
    return False, 0.0


def evaluate_modes(dataset_path: Path, top_k: int = 5, with_rerank: bool = False):
    data = json.loads(dataset_path.read_text(encoding="utf-8"))
    corpus_docs = [
        Document(
            page_content=item["text"],
            metadata={"doc_id": item["id"], "chunk_id": item["id"], "source_file": item["source"]},
        )
        for item in data["corpus"]
    ]
    queries = data["queries"]

    embedder = LocalHashEmbeddings()
    bm25 = BM25Retriever.from_documents(corpus_docs)
    bm25.k = 10

    client = chromadb.EphemeralClient()
    collection_name = f"eval_bench_{int(time.time() * 1000)}"
    collection = client.get_or_create_collection(collection_name)
    vectors = embedder.embed_documents([d.page_content for d in corpus_docs])
    collection.add(
        ids=[d.metadata["doc_id"] for d in corpus_docs],
        embeddings=vectors,
        documents=[d.page_content for d in corpus_docs],
        metadatas=[d.metadata for d in corpus_docs],
    )

    def run_vector(query: str) -> list[Document]:
        q_vec = embedder.embed_query(query)
        res = collection.query(query_embeddings=[q_vec], n_results=10)
        out: list[Document] = []
        for text, meta, dist in zip(res["documents"][0], res["metadatas"][0], res["distances"][0], strict=True):
            m = dict(meta)
            m["vector_score"] = max(0.0, 1.0 - float(dist))
            m["relevance_score"] = m["vector_score"]
            out.append(Document(page_content=text, metadata=m))
        return out

    def run_hybrid(query: str) -> list[Document]:
        vec_docs = run_vector(query)
        bm25_docs = bm25.invoke(query)
        return reciprocal_rank_fusion([bm25_docs, vec_docs], weights=[0.4, 0.6], top_k=10)

    modes: list[tuple[str, callable]] = [
        ("Vector-Only", run_vector),
        ("Hybrid (BM25 + Vector RRF)", run_hybrid),
    ]

    if with_rerank:
        from rag.reranking import rerank_documents

        def run_hybrid_rerank(query: str) -> list[Document]:
            return rerank_documents(query, run_hybrid(query))

        modes.append(("Hybrid + BGE Reranker", run_hybrid_rerank))

    print(f"Evaluated {len(queries)} queries over {len(corpus_docs)} chunks (K={top_k}):\n")
    print(f"| Mode | Hit@1 | Hit@{top_k} | MRR@{top_k} | Avg Latency (ms) |")
    print("|---|---:|---:|---:|---:|")

    for name, fn in modes:
        hits_1 = 0
        hits_k = 0
        rr_sum = 0.0
        t0 = time.perf_counter()
        for row in queries:
            docs = fn(row["query"])
            h1, _ = score_ranking(docs, row["expected_doc_id"], 1)
            hk, rr = score_ranking(docs, row["expected_doc_id"], top_k)
            hits_1 += int(h1)
            hits_k += int(hk)
            rr_sum += rr
        elapsed_ms = (time.perf_counter() - t0) * 1000.0
        print(
            f"| {name} | {hits_1 / len(queries) * 100:.1f}% | "
            f"{hits_k / len(queries) * 100:.1f}% | {rr_sum / len(queries):.3f} | "
            f"{elapsed_ms / len(queries):.2f} |"
        )


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description="Run RAG Forge retrieval evaluation")
    parser.add_argument("--top-k", type=int, default=5)
    parser.add_argument("--with-rerank", action="store_true", help="Include BGE CrossEncoder reranker")
    args = parser.parse_args()
    evaluate_modes(Path(__file__).with_name("dataset.json"), top_k=args.top_k, with_rerank=args.with_rerank)
