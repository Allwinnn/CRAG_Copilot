export interface Source {
  doc_name: string;
  page: number | null;
  chunk_text: string;
  relevance_score: number;
}

export interface TelemetryTimings {
  retrieval_ms: number;
  rerank_ms: number;
  grade_ms: number;
  llm_ms: number;
  total_ms: number;
  retries_used: number;
}

export interface Message {
  id: string;
  role: "user" | "assistant";
  content: string;
  sources?: Source[] | null;
  timings?: TelemetryTimings | null;
  created_at: string;
  isError?: boolean;
  retryPrompt?: string;
}

export interface Conversation {
  id: string;
  title: string;
  created_at: string;
  updated_at: string;
}

export interface ConversationDetail extends Conversation {
  messages: Message[];
}

export interface Document {
  id: string;
  filename: string;
  file_type: string;
  file_size: number | null;
  chunk_count: number | null;
  status: string;
  source_type: string;
  error_message: string | null;
  source_url: string | null;
  progress: number;
  created_at: string;
}

export interface Connector {
  id: string;
  name: string;
  type: string;
  status: string;
  document_count: number;
  last_synced: string | null;
  created_at: string;
}

export interface IngestionEvent {
  stage: string;
  progress: number;
  detail?: string;
  error?: string;
}

export interface Settings {
  llm_provider: string;
  ollama_base_url: string;
  ollama_model: string;
  openai_model: string;
  groq_model: string;
  gemini_model: string;
  chunk_size: number;
  chunk_overlap: number;
  retrieval_top_k: number;
  rerank_top_k: number;
  bm25_weight: number;
  vector_weight: number;
  use_hybrid_search: boolean;
  use_multi_query: boolean;
  use_hyde: boolean;
  use_reranking: boolean;
  use_llm_grader: boolean;
  use_answer_check: boolean;
}

export interface ChatResponse {
  message: string;
  sources: Source[];
  conversation_id: string;
  timings?: TelemetryTimings | null;
}

export interface StreamEvent {
  type: "token" | "sources" | "status" | "error" | "done";
  content?: string;
  sources?: Source[];
  timings?: TelemetryTimings;
  title?: string | null;
}
