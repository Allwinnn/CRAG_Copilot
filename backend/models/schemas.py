from enum import StrEnum

from pydantic import BaseModel


class ChatRequest(BaseModel):
    message: str
    conversation_id: str | None = None


class Source(BaseModel):
    doc_name: str
    page: int | None = None
    chunk_text: str
    relevance_score: float


class TelemetryTimings(BaseModel):
    retrieval_ms: float = 0.0
    rerank_ms: float = 0.0
    grade_ms: float = 0.0
    llm_ms: float = 0.0
    total_ms: float = 0.0
    retries_used: int = 0


class ChatResponse(BaseModel):
    message: str
    sources: list[Source]
    conversation_id: str
    timings: TelemetryTimings | None = None


class DocumentOut(BaseModel):
    id: str
    filename: str
    file_type: str
    file_size: int | None
    chunk_count: int | None
    status: str = "completed"
    source_type: str = "file"
    error_message: str | None = None
    source_url: str | None = None
    progress: int = 100
    created_at: str


class URLIngestRequest(BaseModel):
    url: str
    deep_crawl: bool = False


class IngestionEvent(BaseModel):
    stage: str
    progress: int
    detail: str | None = None
    error: str | None = None


class ConnectorType(StrEnum):
    chroma_remote = "chroma_remote"


class ConnectorCreate(BaseModel):
    name: str
    type: ConnectorType
    config: dict


class ConnectorOut(BaseModel):
    id: str
    name: str
    type: str
    status: str
    document_count: int
    last_synced: str | None = None
    created_at: str


class ConversationOut(BaseModel):
    id: str
    title: str
    created_at: str
    updated_at: str


class ConversationCreate(BaseModel):
    title: str = "New Chat"


class MessageOut(BaseModel):
    id: str
    role: str
    content: str
    sources: list[Source] | None = None
    timings: TelemetryTimings | None = None
    created_at: str


class ConversationDetail(BaseModel):
    id: str
    title: str
    messages: list[MessageOut]
    created_at: str
    updated_at: str


class SettingsOut(BaseModel):
    llm_provider: str
    ollama_base_url: str
    ollama_model: str
    openai_model: str
    groq_model: str
    gemini_model: str
    chunk_size: int
    chunk_overlap: int
    retrieval_top_k: int
    rerank_top_k: int
    bm25_weight: float
    vector_weight: float
    use_hybrid_search: bool
    use_multi_query: bool
    use_hyde: bool
    use_reranking: bool
    use_llm_grader: bool = False
    use_answer_check: bool = False


class SettingsUpdate(BaseModel):
    llm_provider: str | None = None
    ollama_base_url: str | None = None
    ollama_model: str | None = None
    openai_api_key: str | None = None
    groq_api_key: str | None = None
    google_api_key: str | None = None
    openai_model: str | None = None
    groq_model: str | None = None
    gemini_model: str | None = None
    chunk_size: int | None = None
    chunk_overlap: int | None = None
    retrieval_top_k: int | None = None
    rerank_top_k: int | None = None
    bm25_weight: float | None = None
    vector_weight: float | None = None
    use_hybrid_search: bool | None = None
    use_multi_query: bool | None = None
    use_hyde: bool | None = None
    use_reranking: bool | None = None
    use_llm_grader: bool | None = None
    use_answer_check: bool | None = None
