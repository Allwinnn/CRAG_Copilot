import os

os.environ["TOKENIZERS_PARALLELISM"] = "false"

from langchain_huggingface import HuggingFaceEmbeddings
from langchain_ollama import ChatOllama

from config import settings
from providers.base import EmbeddingProvider, LLMProvider

_cached_embeddings = None


class OllamaLLMProvider(LLMProvider):
    def get_llm(self):
        return ChatOllama(
            model=settings.ollama_model,
            base_url=settings.ollama_base_url,
            temperature=0,
        )

    def get_streaming_llm(self):
        return ChatOllama(
            model=settings.ollama_model,
            base_url=settings.ollama_base_url,
            temperature=0,
        )


class OllamaEmbeddingProvider(EmbeddingProvider):
    def get_embeddings(self):
        global _cached_embeddings
        if _cached_embeddings is None:
            _cached_embeddings = HuggingFaceEmbeddings(
                model_name="all-MiniLM-L6-v2",
            )
        return _cached_embeddings
