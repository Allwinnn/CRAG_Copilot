from pydantic_settings import BaseSettings


class Settings(BaseSettings):
    llm_provider: str = "ollama"

    # Ollama (Local)
    ollama_base_url: str = "http://localhost:11434"
    ollama_model: str = "qwen2.5:3b"

    # OpenAI
    openai_api_key: str = ""
    openai_model: str = "gpt-5-mini"
    openai_embedding_model: str = "text-embedding-3-small"

    # Groq
    groq_api_key: str = ""
    groq_model: str = "meta-llama/llama-4-scout-17b-16e-instruct"

    # Google Gemini
    google_api_key: str = ""
    gemini_model: str = "gemini-3.8-flash"
    gemini_embedding_model: str = "gemini-embedding-001"

    # Storage
    chroma_persist_dir: str = "./chromadb"
    sqlite_db_path: str = "./data/ragforge.db"

    # Security & Limits
    cors_origins: list[str] = ["http://localhost:3000"]
    max_upload_size_mb: int = 50
    app_api_key: str = ""
    allow_private_urls: bool = False

    # RAG
    chunk_size: int = 1000
    chunk_overlap: int = 200
    retrieval_top_k: int = 10
    rerank_top_k: int = 8
    bm25_weight: float = 0.4
    vector_weight: float = 0.6
    relevance_threshold: float = 0.25
    vector_relevance_threshold: float = 0.35
    rrf_relevance_threshold: float = 0.40
    crag_max_attempts: int = 2

    # Pipeline toggles
    use_hybrid_search: bool = True
    use_multi_query: bool = False
    use_hyde: bool = False
    use_reranking: bool = True
    use_llm_grader: bool = False
    use_answer_check: bool = False

    model_config = {"env_file": ".env", "extra": "ignore"}


settings = Settings()
