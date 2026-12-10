# CRAG COPILOT

A production-ready, full-stack **Agentic Corrective RAG (CRAG)** application with a Next.js frontend, FastAPI backend, hybrid retrieval + cross-encoder reranking, per-stage latency telemetry, and **100% free local execution via Ollama** (plus optional cloud providers).

![Next.js](https://img.shields.io/badge/Next.js_14-black?style=flat-square&logo=next.js)
![FastAPI](https://img.shields.io/badge/FastAPI-009688?style=flat-square&logo=fastapi&logoColor=white)
![LangGraph](https://img.shields.io/badge/LangGraph-1C3C3C?style=flat-square&logo=langchain&logoColor=white)
![ChromaDB](https://img.shields.io/badge/ChromaDB-FF6F00?style=flat-square)
![TypeScript](https://img.shields.io/badge/TypeScript-3178C6?style=flat-square&logo=typescript&logoColor=white)
![Python](https://img.shields.io/badge/Python_3.12-3776AB?style=flat-square&logo=python&logoColor=white)

## Architecture

```mermaid
flowchart TB
    subgraph FE["Frontend (Next.js 14, React 18, TypeScript)"]
        Page["page.tsx (App Shell)"]
        Sidebar["Sidebar (Conversation History)"]
        Chat["ChatPanel (Streaming and Telemetry)"]
        Data["DataSourcesPanel"]
        Upload["DocumentUpload (Files and URLs)"]
        Settings["SettingsPanel"]

        Page --> Sidebar
        Page --> Chat
        Page --> Data
        Page --> Settings
        Data --> Upload
    end

    subgraph API["FastAPI Backend"]
        ApiLayer["REST and WebSocket API Layer (/api/*, /ws/chat, /ws/ingest)"]
        Ingestion["Ingestion and Chunking Pipeline"]

        subgraph CRAG["LangGraph CRAG Core (backend/rag/graph.py)"]
            Retrieve["retrieve_and_rerank (ChromaDB + BM25 RRF + BGE Reranker)"]
            Grade["grade_documents (Relevance Threshold Gate)"]
            Rewrite["rewrite_query (LLM Keyword Reformulation)"]
            Generate["generate (Grounded Citations or Refusal)"]

            Retrieve --> Grade
            Grade -->|"relevant_documents found"| Generate
            Grade -.->|"empty and attempts < 2"| Rewrite
            Rewrite -.->|"retry"| Retrieve
            Grade -->|"retries exhausted"| Generate
        end
    end

    subgraph Storage["Storage and LLM Providers"]
        SQLite[("SQLite (conversations, messages, app_settings)")]
        Chroma[("ChromaDB Vector Store")]
        LLM["LLM Providers (Ollama default, Groq, OpenAI, Gemini)"]
    end

    Chat <-->|"WebSocket and REST"| ApiLayer
    Sidebar -->|"REST"| ApiLayer
    Upload -->|"Upload and WS Progress"| ApiLayer
    Settings -->|"GET and PUT"| ApiLayer

    ApiLayer --> CRAG
    ApiLayer --> Ingestion
    ApiLayer --> SQLite
    Ingestion --> Chroma
    Ingestion --> SQLite
    Retrieve <--> Chroma
    Rewrite --> LLM
    Generate --> LLM
```

## Features

**LangGraph Corrective RAG (CRAG) Pipeline**
- **Hybrid Search (RRF):** Combines ChromaDB vector similarity search and BM25 lexical search using weighted Reciprocal Rank Fusion.
- **Cross-Encoder Reranking:** Scores candidate chunks with `BAAI/bge-reranker-v2-m3` (`sentence-transformers`) offloaded to worker threads.
- **Self-Correcting Retrieval Loop:** `grade_documents` filters chunks against `RELEVANCE_THRESHOLD`; when no relevant context is found, `rewrite_query` reformulates the search query (up to 2 retries) before falling back to an explicit zero-hallucination refusal.
- **Per-Stage Latency Telemetry:** Tracks `retrieval_ms`, `rerank_ms`, `grade_ms`, `llm_ms`, `total_ms`, and `retries_used` in `/api/chat`, WebSocket `done` payloads, SQLite history, and a compact telemetry pill under each assistant response.
- **Multi-Format Ingestion:** Supports PDF, DOCX, PPTX, XLSX, MD, CSV, TXT, JSON, single/recursive URL crawling, and remote ChromaDB connectors with chunked streaming upload size enforcement.

**Local-First & Multi-Provider LLM Support**
- **Ollama (Default, 100% Local & Free):** `qwen2.5:3b` via `ChatOllama` + `all-MiniLM-L6-v2` HuggingFace embeddings (no API keys required).
- **Groq:** `meta-llama/llama-4-scout-17b-16e-instruct`
- **OpenAI:** `gpt-5-mini`
- **Google Gemini:** `gemini-3.8-flash` + `gemini-embedding-001`
- Runtime provider switching and persistent non-secret settings stored in SQLite (`app_settings`).

**Frontend**
- Real-time WebSocket streaming with live CRAG stage status (`Retrieving...`, `Grading...`, `Rewriting search query...`)
- Expandable source citation cards with relevance scores and per-message latency telemetry pills
- Drag-and-drop file upload and URL ingestion with live progress WebSockets
- Settings modal (Ollama Base URL/Model, cloud API keys, RAG tuning) and dark/light theme toggle

## Quick Start

### 1. Local Ollama Setup (Recommended Default)

Install [Ollama](https://ollama.com) and pull the default local model:

```bash
ollama pull qwen2.5:3b
```

### 2. Backend

```bash
cd backend
python -m venv .venv
# Windows: .venv\Scripts\activate  |  macOS/Linux: source .venv/bin/activate
pip install -r requirements.txt
cp .env.example .env   # Optional; defaults to local Ollama with zero API keys
uvicorn main:app --reload
```

### 3. Frontend

```bash
cd frontend
npm install
npm run dev
```

Open `http://localhost:3000`, upload documents, and start chatting.

### 4. Docker Compose

Make sure Ollama is running on the host machine (`ollama serve`). The backend container connects to host Ollama via `http://host.docker.internal:11434`:

```bash
docker compose up --build
```

## Running Tests

```bash
cd backend
pytest
```

## Project Structure

```
backend/
├── main.py                  # FastAPI app, CORS, healthcheck & WebSocket endpoints
├── config.py                # Pydantic settings (Ollama default, CRAG & security limits)
├── database.py              # Async SQLite context manager, schema & app_settings persistence
├── providers/               # LLM/Embedding providers (Ollama, OpenAI, Groq, Gemini)
├── rag/                     # LangGraph CRAG workflow, RRF hybrid retrieval, reranking, prompts
├── ingestion/               # Lightweight document loaders, async processor & Chroma connector
├── vectorstore/             # ChromaDB persistence & cache reset
├── routers/                 # REST routes (chat, documents, conversations, settings, connectors)
├── models/                  # Pydantic schemas (including TelemetryTimings)
└── tests/                   # Backend pytest smoke & CRAG workflow tests

frontend/
├── app/                     # Next.js 14 App Router
├── components/              # Chat (with telemetry pill), Sidebar, Documents, Settings, UI
├── lib/                     # REST client, hardened WebSocket hooks
└── types/                   # TypeScript interfaces
```

## API Endpoints

| Method | Endpoint | Purpose |
|--------|----------|---------|
| GET | `/api/health` | Healthcheck (`{"status": "ok"}`) |
| POST | `/api/chat` | Send message, run CRAG graph, return answer, sources & `timings` |
| WS | `/ws/chat/{id}` | Streaming CRAG status, tokens, sources & `done` telemetry |
| POST | `/api/documents/upload` | Chunk-streamed document upload (enforces `MAX_UPLOAD_SIZE_MB`) |
| GET | `/api/documents` | List all documents |
| DELETE | `/api/documents/{id}` | Delete document + vectors |
| POST | `/api/documents/url` | Ingest from URL (single or recursive crawl) |
| WS | `/ws/ingest/{id}` | Live document ingestion progress |
| GET | `/api/conversations` | List conversations |
| POST | `/api/conversations` | Create new conversation |
| GET | `/api/conversations/{id}` | Get conversation with messages & telemetry |
| DELETE | `/api/conversations/{id}` | Delete conversation |
| GET | `/api/settings` | Get current non-secret config |
| PUT | `/api/settings` | Update & persist non-secret settings (API keys stay in memory only) |

## Tech Stack

| Layer | Technologies |
|-------|-------------|
| Frontend | Next.js 14, React 18, TypeScript, Tailwind CSS |
| Backend | FastAPI, Python 3.12, LangGraph, LangChain 1.x, Pydantic |
| LLM Providers | Ollama (local default), Groq, OpenAI, Google Gemini |
| Vector Store & Reranker | ChromaDB (`langchain-chroma`), BM25 (`rank-bm25`), `BAAI/bge-reranker-v2-m3` |
| Database | SQLite (`aiosqlite`) |
| Deployment | Docker (`python:3.12-slim`, `node:22-alpine`), Docker Compose |
