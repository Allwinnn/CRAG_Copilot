import torch
from langchain_core.documents import Document
from sentence_transformers import CrossEncoder

from config import settings

_reranker = None


def get_reranker() -> CrossEncoder:
    global _reranker
    if _reranker is None:
        # Force Sigmoid activation so logits map cleanly to [0.0, 1.0] probabilities
        _reranker = CrossEncoder(
            "BAAI/bge-reranker-v2-m3",
            activation_fn=torch.nn.Sigmoid(),
        )
    return _reranker


def rerank_documents(query: str, documents: list[Document]) -> list[Document]:
    if not documents:
        return []

    reranker = get_reranker()
    pairs = [[query, doc.page_content] for doc in documents]
    scores = reranker.predict(pairs)

    scored_docs = list(zip(documents, scores, strict=True))
    scored_docs.sort(key=lambda x: float(x[1]), reverse=True)

    top_docs = scored_docs[: settings.rerank_top_k]
    result = []
    for doc, score in top_docs:
        clamped = max(0.0, min(1.0, float(score)))
        doc.metadata["relevance_score"] = clamped
        result.append(doc)

    return result
