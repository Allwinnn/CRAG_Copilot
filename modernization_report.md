# RAG Forge Modernization Report

**Repository:** `d:\RAGForge-main`  
**Audit Date:** December 5, 2026  
**Scope:** Read-only full-repository inspection of backend, frontend, containerization, dependencies, AI model configurations, and security posture. No source files were modified and no packages were installed.

---

## 1. Executive Summary & Current Architecture

**RAG Forge** (`version="2.0.0"` in [main.py](file:///d:/RAGForge-main/backend/main.py#L20)) is a full-stack Retrieval-Augmented Generation application composed of:

- **Backend ([backend/](file:///d:/RAGForge-main/backend/)):** FastAPI + Uvicorn + `aiosqlite` (SQLite) + ChromaDB + LangChain (`0.3.x`) + `sentence-transformers` (`BAAI/bge-reranker-v2-m3` cross-encoder and `all-MiniLM-L6-v2` embeddings) + `rank-bm25`. Exposes REST APIs (`/api/chat`, `/api/documents/*`, `/api/conversations/*`, `/api/settings`, `/api/connectors/*`, `/api/health`) and WebSockets (`/ws/chat/{conversation_id}`, `/ws/ingest/{doc_id}`), with multi-provider LLM/embedding routing across OpenAI, Groq, Google Gemini, and IBM WatsonX.
- **Frontend ([frontend/](file:///d:/RAGForge-main/frontend/)):** Next.js `14.2.15` (App Router) + React `18.3.1` + TypeScript `5.6.3` + Tailwind CSS `3.4.13` + `lucide-react`. Provides streaming chat over WebSockets, expandable source cards, conversation sidebar, multi-tab Data Sources panel (Files, URLs, Connectors), runtime Settings modal, theme toggle, and toast notifications.
- **Containers ([docker-compose.yml](file:///d:/RAGForge-main/docker-compose.yml)):** Multi-container setup using [Dockerfile.backend](file:///d:/RAGForge-main/Dockerfile.backend) (`python:3.11-slim`) and [Dockerfile.frontend](file:///d:/RAGForge-main/Dockerfile.frontend) (`node:20-alpine`).

### Key Findings at a Glance

1. **Critical Security Exposure:** `next==14.2.15`, `chromadb==0.5.5`, `python-multipart==0.0.9`, `pypdf==4.3.1`, and `langchain-community==0.3.1` have multiple known high/critical CVEs (including middleware bypass, RSC RCE, pre-auth Chroma RCE, and multipart/PDF DoS).
2. **Broken Runtime Defaults (Retired Models & Missing Deps):** Default Google Gemini (`gemini-2.0-flash`, `models/embedding-001`), Groq (`llama-3.1-8b-instant`), and IBM WatsonX (`ibm/granite-13b-chat-v2`) models are deprecated or shut down in 2026; [Dockerfile.frontend](file:///d:/RAGForge-main/Dockerfile.frontend#L19) contains an invalid `COPY ... 2>/dev/null || true` instruction; and [loader.py](file:///d:/RAGForge-main/backend/ingestion/loader.py#L3-L26) imports loaders whose underlying packages (`unstructured`, `docx2txt`, `jq`) are missing from [requirements.txt](file:///d:/RAGForge-main/backend/requirements.txt).
3. **EOL Runtimes:** `node:20-alpine` reached End-of-Life on **April 30, 2026**; `python:3.11-slim` is in security-fix-only mode (EOL October 2027) and incompatible with modern FastAPI/Uvicorn/Pydantic-Settings minimum Python requirements (`>=3.11`–`3.13`).
4. **Major Framework Transitions:** LangChain (`0.3.x` → `1.x`) and Next.js (`14.x` → `16.x` / `15.x`) both introduced breaking module/CLI changes that require targeted code adjustments during upgrade.

---

## 2. Essential Updates (Security, Compatibility & Broken Functionality)

> [!CAUTION]
> Items in this section address active security vulnerabilities, End-of-Life runtimes, retired AI provider endpoints, or broken build/runtime paths.

### 2.1 Security Vulnerabilities & Supply Chain Risks

| Component | Current Version | Known Risk / CVE | Recommended Upgrade | Affected Files |
| :--- | :--- | :--- | :--- | :--- |
| **Next.js** | `14.2.15` | Exposed to **CVE-2025-29927** (middleware authorization bypass) and RSC/React2Shell advisories (**CVE-2025-55182**, **CVE-2025-66478**). `14.x` no longer receives regular security backports. | **`next@^16.5.x`** (with `react@^19.3.0`, `react-dom@^19.3.0`) or **`15.x` LTS** | [package.json](file:///d:/RAGForge-main/frontend/package.json#L12-L14), [package-lock.json](file:///d:/RAGForge-main/frontend/package-lock.json), [next.config.js](file:///d:/RAGForge-main/frontend/next.config.js) |
| **ChromaDB** | `0.5.5` | **CVE-2026-45829** (CVSS 10.0 pre-auth RCE via embedding configuration) and **CVE-2026-45833** (authenticated code injection). | **`chromadb==1.5.9`** + `langchain-chroma==1.2.0` | [requirements.txt](file:///d:/RAGForge-main/backend/requirements.txt#L14), [chroma.py](file:///d:/RAGForge-main/backend/vectorstore/chroma.py#L1-L2), [connectors.py](file:///d:/RAGForge-main/backend/ingestion/connectors.py#L13-L68) |
| **python-multipart** | `0.0.9` | **CVE-2024-24762** (ReDoS via malformed `Content-Type`) and **CVE-2026-42561** (DoS via unbounded multipart part headers), directly affecting `/api/documents/upload`. | **`python-multipart==0.0.34`** | [requirements.txt](file:///d:/RAGForge-main/backend/requirements.txt#L3), [documents.py](file:///d:/RAGForge-main/backend/routers/documents.py#L31-L32) |
| **pypdf** | `4.3.1` | Multiple DoS flaws (infinite loops / excessive memory consumption on malformed xref tables, `/ASCIIHexDecode` streams, or large Roman numeral page labels). | **`pypdf==7.2.0`** | [requirements.txt](file:///d:/RAGForge-main/backend/requirements.txt#L18), [loader.py](file:///d:/RAGForge-main/backend/ingestion/loader.py#L4) |
| **LangChain Core & Community** | `langchain==0.3.1`, `langchain-community==0.3.1`, `langchain-google-genai` (unpinned) | SSRF advisories in URL loaders (`RecursiveUrlLoader`), **CVE-2024-10940**, and **CVE-2025-68664** (serialization injection in `langchain-core`). Unpinned `langchain-google-genai` causes non-deterministic builds. | Upgrade & pin full LangChain **`1.x`** stack (see Section 2.3) | [requirements.txt](file:///d:/RAGForge-main/backend/requirements.txt#L7-L12), [loader.py](file:///d:/RAGForge-main/backend/ingestion/loader.py#L54-L65) |

### 2.2 Application-Level Security Hardening (Essential for Production)

- **Permissive CORS with Credentials ([main.py](file:///d:/RAGForge-main/backend/main.py#L22-L28)):**
  - *Issue:* `allow_origins=["*"]` with `allow_credentials=True` allows any origin to interact with endpoints (including unauthenticated `PUT /api/settings`, file uploads, and deletions).
  - *Recommendation:* Configure explicit allowed origins via `CORS_ORIGINS` in [config.py](file:///d:/RAGForge-main/backend/config.py) and [.env.example](file:///d:/RAGForge-main/backend/.env.example), and disable `allow_credentials` if cookies/auth headers are not used.
- **Unvalidated SSRF Vectors ([loader.py](file:///d:/RAGForge-main/backend/ingestion/loader.py#L46-L65), [connectors.py](file:///d:/RAGForge-main/backend/ingestion/connectors.py#L9-L68)):**
  - *Issue:* `/api/documents/url` (`WebBaseLoader` / `RecursiveUrlLoader`) and `/api/connectors/{id}/test|sync` accept arbitrary URLs/hosts without blocking loopback, private RFC1918, or cloud metadata IPs (`169.254.169.254`).
  - *Recommendation:* Validate resolved IP addresses (block private/loopback/link-local ranges), enforce `http`/`https` schemes, and set request timeouts and page/depth caps on `RecursiveUrlLoader`.
- **Unbounded File Upload Buffering ([documents.py](file:///d:/RAGForge-main/backend/routers/documents.py#L40)):**
  - *Issue:* `content = await file.read()` loads entire uploaded files into RAM with no size cap.
  - *Recommendation:* Stream uploads in chunks to disk and enforce a configurable `MAX_UPLOAD_SIZE_MB` limit (e.g., 50 MB).
- **Plaintext Connector Credentials ([connectors.py](file:///d:/RAGForge-main/backend/routers/connectors.py#L33)):**
  - *Issue:* Connector `config` JSON (including `api_key` fields for Pinecone/Weaviate) is stored unencrypted in SQLite.
  - *Recommendation:* Encrypt sensitive config fields at rest (e.g., Fernet key from env) or avoid persisting raw secrets in SQLite.

### 2.3 Retired / Deprecated AI Models & Provider APIs

| Provider | Current Config / Code | Status (Dec 2026) | Recommended Replacement | Affected Files |
| :--- | :--- | :--- | :--- | :--- |
| **Google Gemini (Chat)** | `gemini_model = "gemini-2.0-flash"` | **Shut down June 1, 2026** (and `gemini-2.5-flash` retired Oct 20, 2026). API calls return hard errors. | Current active Gemini Flash model (e.g., Gemini 3.x/4 Flash ID supported by `langchain-google-genai==4.5.4`) | [config.py](file:///d:/RAGForge-main/backend/config.py#L19), [README.md](file:///d:/RAGForge-main/README.md#L38) |
| **Google Gemini (Embeddings)** | `gemini_embedding_model = "models/embedding-001"` | **Retired late 2025** (`text-embedding-004` also retired Jan 14, 2026). | **`gemini-embedding-001`** (or `gemini-embedding-2`; **requires ChromaDB re-indexing** due to incompatible vector spaces) | [config.py](file:///d:/RAGForge-main/backend/config.py#L20) |
| **Groq** | `groq_model = "llama-3.1-8b-instant"` | **Deprecated August 2026** in Groq's catalog restructuring. | Active Groq production model (e.g., Llama 4 Scout or current Groq LPU model) | [config.py](file:///d:/RAGForge-main/backend/config.py#L15), [SettingsPanel.tsx](file:///d:/RAGForge-main/frontend/components/settings/SettingsPanel.tsx#L86), [README.md](file:///d:/RAGForge-main/README.md#L36) |
| **OpenAI** | `openai_model = "gpt-4o-mini"` | Phasing out / scheduled deprecation in late 2026. | **`gpt-5-mini`** (or current OpenAI mini/nano tier) | [config.py](file:///d:/RAGForge-main/backend/config.py#L10), [README.md](file:///d:/RAGForge-main/README.md#L37) |
| **IBM WatsonX** | `watsonx_model = "ibm/granite-13b-chat-v2"`, `WatsonxLLM`, `ibm/slate-125m-english-rtrvr` | `granite-13b-chat-v2` is **deprecated**; `WatsonxLLM` is the legacy raw-text completion wrapper; `slate-125m` is superseded by Granite embedding models. | Granite 3.x/4.x (e.g., `ibm/granite-3-8b-instruct`), migrate to **`ChatWatsonx`** (`langchain-ibm==1.1.2`), and consider IBM Granite embedding models (requires re-indexing) | [config.py](file:///d:/RAGForge-main/backend/config.py#L26-L27), [watsonx_provider.py](file:///d:/RAGForge-main/backend/providers/watsonx_provider.py#L1-L26) |

### 2.4 End-of-Life Runtimes & Broken Container / Dependency Configurations

1. **Node.js 20 EOL ([Dockerfile.frontend](file:///d:/RAGForge-main/Dockerfile.frontend#L1-L14)):**
   - *Why:* `node:20-alpine` reached End-of-Life on **April 30, 2026** and receives no further security patches.
   - *Upgrade:* Switch base images to **`node:22-alpine`** (LTS until April 2027) or **`node:24-alpine`** (LTS until April 2028), add `libc6-compat` if needed in `deps`, and run the `runner` stage as a non-root user (`nextjs:nodejs`).
2. **Broken `COPY` Instruction in [Dockerfile.frontend](file:///d:/RAGForge-main/Dockerfile.frontend#L19):**
   - *Why:* `COPY --from=builder /app/public ./public 2>/dev/null || true` is invalid Dockerfile syntax (`COPY` treats `2>/dev/null`, `||`, and `true` as source file paths), and `frontend/public/` does not exist in the repository—causing `docker build` to fail.
   - *Fix:* Remove the shell redirection and either create a `frontend/public/.gitkeep` directory or omit copying `public` until static assets are added.
3. **Obsolete Compose Key & Missing Healthchecks ([docker-compose.yml](file:///d:/RAGForge-main/docker-compose.yml#L1-L29)):**
   - *Why:* Top-level `version: "3.8"` is obsolete in Docker Compose V2 and triggers warnings. Additionally, `depends_on: - backend` does not wait for FastAPI `/api/health` readiness.
   - *Fix:* Remove `version: "3.8"` and add a `healthcheck` on `backend` with `condition: service_healthy`.
4. **Python Runtime ([Dockerfile.backend](file:///d:/RAGForge-main/Dockerfile.backend#L1), [README.md](file:///d:/RAGForge-main/README.md#L121)):**
   - *Why:* `python:3.11-slim` is in security-fix-only mode (EOL Oct 2027), and newer FastAPI/Uvicorn/Pydantic-Settings releases require Python `>=3.11` while Ecosystem tooling targets 3.12–3.14.
   - *Upgrade:* Target **`python:3.13-slim`** (or `python:3.12-slim` if any binary ML dependency lacks 3.13/3.14 wheels; avoid `3.14t` free-threaded builds until PyTorch wheel parity is verified).
5. **Missing Ingestion Dependencies ([requirements.txt](file:///d:/RAGForge-main/backend/requirements.txt) vs. [loader.py](file:///d:/RAGForge-main/backend/ingestion/loader.py#L3-L26)):**
   - *Why:* `loader.py` imports `Docx2txtLoader` (requires `docx2txt`, whereas `requirements.txt` installs `python-docx`), `UnstructuredPowerPointLoader` / `UnstructuredExcelLoader` / `UnstructuredMarkdownLoader` (require `unstructured`), and `JSONLoader` (requires `jq`). Uploading `.docx`, `.pptx`, `.xlsx`, `.md`, or `.json` will fail with `ImportError` in a clean install.
   - *Fix:* Add `docx2txt`, `unstructured` (or swap to lightweight native parsers using already-declared `python-docx`, `python-pptx`, `openpyxl`, and stdlib `json`), and `jq` (or replace `JSONLoader` with Python's built-in `json` module to avoid native `libjq` build issues).

### 2.5 Breaking Framework & API Migrations (Essential When Upgrading)

#### Backend: LangChain `0.3.x` → `1.x` & Python `3.12+` Compatibility
- **Target Packages (`backend/requirements.txt`):**
  - `langchain==1.5.2`, `langchain-core>=1.0.0`, `langchain-community==0.4.2`
  - `langchain-openai==1.8.6`, `langchain-groq==1.2.1`, `langchain-google-genai==4.5.4`, `langchain-ibm==1.1.2`
  - **New modular packages:** `langchain-text-splitters==1.2.0`, `langchain-chroma==1.2.0`, `langchain-huggingface==1.3.0`
- **Code Changes Required:**
  1. [chunking.py](file:///d:/RAGForge-main/backend/rag/chunking.py#L2): Change `from langchain.text_splitter import RecursiveCharacterTextSplitter` → `from langchain_text_splitters import RecursiveCharacterTextSplitter`.
  2. [chroma.py](file:///d:/RAGForge-main/backend/vectorstore/chroma.py#L2): Change `from langchain_community.vectorstores import Chroma` → `from langchain_chroma import Chroma`.
  3. [groq_provider.py](file:///d:/RAGForge-main/backend/providers/groq_provider.py#L5): Change `from langchain_community.embeddings import HuggingFaceEmbeddings` → `from langchain_huggingface import HuggingFaceEmbeddings`.
  4. [postprocessing.py](file:///d:/RAGForge-main/backend/rag/postprocessing.py#L2): Remove unused `from langchain.retrievers.document_compressors import EmbeddingsFilter` (will raise `ImportError` in LangChain `1.x`).
  5. [retrieval.py](file:///d:/RAGForge-main/backend/rag/retrieval.py#L2-L36): `langchain.retrievers.EnsembleRetriever` was moved out of `langchain` core in `1.x`. Either install `langchain-classic==1.1.0` (`from langchain_classic.retrievers import EnsembleRetriever`) or replace with a small Reciprocal Rank Fusion (RRF) helper (also fixing line 17 where the empty-index fallback returns a `VectorStoreRetriever` despite the `EnsembleRetriever` return annotation).
  6. **Deprecated `datetime.utcnow()`** across [main.py](file:///d:/RAGForge-main/backend/main.py#L74), [chat.py](file:///d:/RAGForge-main/backend/routers/chat.py#L21), [connectors.py](file:///d:/RAGForge-main/backend/routers/connectors.py#L28), [conversations.py](file:///d:/RAGForge-main/backend/routers/conversations.py#L28), [documents.py](file:///d:/RAGForge-main/backend/routers/documents.py#L45), and [ingestion/connectors.py](file:///d:/RAGForge-main/backend/ingestion/connectors.py#L77): Replace with `datetime.now(timezone.utc).isoformat()`.

#### Frontend: Next.js `14.2.15` → `16.5.x` (or `15.x` LTS) & React `19.3.0`
- **Target Packages (`frontend/package.json`):**
  - `next@^16.5.x` (or `^15.x`), `react@^19.3.0`, `react-dom@^19.3.0`, `@types/react@^19.x`, `@types/react-dom@^19.x`
- **Code & Config Changes Required:**
  1. **Linting Removal in Next.js 16 ([package.json](file:///d:/RAGForge-main/frontend/package.json#L9)):** Next.js 16 removes the `next lint` CLI command (`"lint": "next lint"` will fail). Replace with `"lint": "eslint ."`, add `eslint` and `eslint-config-next@latest` to `devDependencies`, and create an ESLint v9+ flat config (`eslint.config.mjs`).
  2. **Config Standardization ([next.config.js](file:///d:/RAGForge-main/frontend/next.config.js)):** Migrate to `next.config.ts` using `import type { NextConfig } from "next";` (keeping `output: "standalone"`).
  3. **Run Codemod & Verify React 19 Types:** Run `npx @next/codemod@latest upgrade` and update `tsconfig.json` / component types (`ReactNode`, `React.FormEvent`, etc.) for `@types/react@19`. (All routes currently use client-side state without dynamic route `params`/`searchParams` or `cookies()`/`headers()`, so the async Request APIs breaking change in Next 15/16 has minimal surface impact here.)
  4. **Outdated `.env.example` & Settings Schema Mismatch:**
     - [backend/.env.example](file:///d:/RAGForge-main/backend/.env.example) omits `GROQ_API_KEY`, `GOOGLE_API_KEY`, and documents only `"openai" or "watsonx"`.
     - [schemas.py](file:///d:/RAGForge-main/backend/models/schemas.py#L100-L135) (`SettingsOut` / `SettingsUpdate`) omits `groq_model` and `gemini_model`, and [api.ts](file:///d:/RAGForge-main/frontend/lib/api.ts#L128-L135) omits `groq_api_key` and `google_api_key` from its TypeScript signature.

---

## 3. Optional / Recommended Improvements

> [!TIP]
> The items below are not strictly required to patch CVEs or fix retired endpoints, but they resolve concurrency bottlenecks, outdated UI tooling, and maintainability debt.

### 3.1 Remaining Dependency Upgrades

#### Backend (`backend/requirements.txt`)
| Package | Current | Latest Stable (Dec 2026) | Notes / Impact |
| :--- | :--- | :--- | :--- |
| `fastapi` | `0.115.0` | **`0.165.1`** | Modern Pydantic v2 performance, OpenAPI & lifespan improvements. Requires Python `>=3.11`. |
| `uvicorn[standard]` | `0.30.6` | **`0.55.0`** | HTTP/WebSocket runtime stability & Python 3.13+ support. Requires Python `>=3.11`. |
| `pydantic-settings` | `2.5.2` | **`2.16.3`** | Better env parsing and validation. Requires Python `>=3.11`. |
| `aiosqlite` | `0.20.0` | **`0.22.1`** | Async SQLite fixes and Python 3.13/3.14 compatibility. |
| `sentence-transformers` | `3.1.0` | **`6.3.0`** | Major performance & HuggingFace `transformers` v5+ alignment; verify `CrossEncoder("BAAI/bge-reranker-v2-m3")` behavior. |
| `websockets` | `13.0` | **`17.4`** | Improved asyncio WebSocket performance and keepalive handling. |
| `python-dotenv` | `1.0.1` | **`1.2.4`** | Maintenance and encoding fixes. |
| `python-docx` | `1.1.2` | **`1.2.0`** | Maintenance update (or drop if sticking with `docx2txt`). |
| `beautifulsoup4` | `4.12.3` | **`4.15.0`** | Improved HTML parsing and Python 3.13+ compatibility. |
| `python-pptx` / `openpyxl` / `rank-bm25` | `1.0.2` / `3.1.5` / `0.2.2` | `1.0.2` / `3.1.5` / `0.2.2` | Already at latest release. |

#### Frontend (`frontend/package.json`)
| Package | Current | Latest Stable (Dec 2026) | Notes / Impact |
| :--- | :--- | :--- | :--- |
| `tailwindcss` | `^3.4.13` | **`^4.3.5`** (+ `@tailwindcss/postcss@^4.3.5`) | Optional major upgrade to Oxide CSS-first engine (`@import "tailwindcss";` + `@theme` in [globals.css](file:///d:/RAGForge-main/frontend/app/globals.css), removing [tailwind.config.ts](file:///d:/RAGForge-main/frontend/tailwind.config.ts) and `autoprefixer`). Staying on `3.4.x` remains viable with Next.js 16 if minimal CSS churn is preferred. |
| `lucide-react` | `^0.451.0` | **`^1.87.0`** | Major version bump; verify icon names (`BrainCircuit`, `GitCompareArrows`, `PanelLeftClose`, `PanelLeft`, `Link`). |
| `tailwind-merge` | `^2.5.3` | **`^3.7.3`** | Required for Tailwind v4 class merging compatibility. |
| `typescript` | `^5.6.3` | **`^7.0.2`** (or `5.9.x`) | TS 7.x provides major compiler speedups; verify IDE/Next plugin compatibility before jumping from 5.x to 7.x. |
| `@types/node` | `^22.7.5` | **`^22.x` / `^24.x`** | Align with chosen Node.js LTS image. |
| `clsx` | `^2.1.1` | `2.1.1` | Already current. |

### 3.2 Architecture & Code Quality Improvements

1. **Unblock the FastAPI Event Loop ([engine.py](file:///d:/RAGForge-main/backend/rag/engine.py#L59-L145), [documents.py](file:///d:/RAGForge-main/backend/routers/documents.py#L135)):**
   - `RAGEngine.query` and `RAGEngine.stream_query` are `async def` but invoke synchronous `_retrieve` (sync Chroma queries, sync LLM `invoke`, sync `CrossEncoder.predict`, sync `embed_documents`) and `chain.invoke(...)` directly on the event loop, freezing concurrent WebSockets/requests during inference. Wrap sync work in `asyncio.to_thread(...)` or use `await chain.ainvoke(...)`.
   - `delete_document` calls synchronous `delete_document_vectors(doc_id)` without `asyncio.to_thread`.
2. **Fix `get_db()` Async Generator Lifecycle ([database.py](file:///d:/RAGForge-main/backend/database.py#L77-L84), [routers/*.py](file:///d:/RAGForge-main/backend/routers/)):**
   - Routers iterate `async for db in get_db():` and `return` or `raise HTTPException` mid-loop, which defers `finally: await db.close()` until garbage collection. Convert `get_db` to a `@asynccontextmanager` or use FastAPI `Depends(get_db)`.
3. **Persist Settings & Complete Stubbed Connectors:**
   - `PUT /api/settings` ([settings.py](file:///d:/RAGForge-main/backend/routers/settings.py#L27-L32)) only mutates the in-memory `settings` object (lost on restart / inconsistent across multiple workers). Persist non-secret settings in SQLite.
   - `pinecone` and `weaviate` connectors are selectable in [ConnectorForm.tsx](file:///d:/RAGForge-main/frontend/components/documents/ConnectorForm.tsx#L11-L33) and [schemas.py](file:///d:/RAGForge-main/backend/models/schemas.py#L51-L54) but return `"not yet implemented"` in [connectors.py](file:///d:/RAGForge-main/backend/ingestion/connectors.py#L21-L24). Either implement them or disable them in the UI.
4. **Frontend Hook & WebSocket Reliability:**
   - [Toast.tsx](file:///d:/RAGForge-main/frontend/components/ui/Toast.tsx#L123-L127): Memoize `value` with `useMemo` so `handleSend` ([page.tsx](file:///d:/RAGForge-main/frontend/app/page.tsx#L150)) and `handleFiles` ([DocumentUpload.tsx](file:///d:/RAGForge-main/frontend/components/documents/DocumentUpload.tsx#L90)) do not re-allocate on every render.
   - [websocket.ts](file:///d:/RAGForge-main/frontend/lib/websocket.ts#L15-L41): Handle `ws.onclose` without a prior `done` event (currently leaves the returned `Promise` unsettled if the server disconnects mid-stream) and wrap `JSON.parse` in `try/catch`.
   - [layout.tsx](file:///d:/RAGForge-main/frontend/app/layout.tsx#L28) & [ConnectorForm.tsx](file:///d:/RAGForge-main/frontend/components/documents/ConnectorForm.tsx#L5): Remove redundant `<link rel="icon">` (handled by `app/icon.svg` + `metadata.icons`) and unused `testConnector` import.
5. **Tooling, Lockfiles & Automated Testing:**
   - Replace unpinned `requirements.txt` with `pyproject.toml` + `uv.lock` (or `pip-compile`) for reproducible backend builds.
   - Add a `pytest` + `httpx` backend test suite, Vitest/Playwright frontend tests, and a CI workflow (neither backend nor frontend currently has any automated tests).

---

## 4. Recommended Phased Upgrade Order

1. **Phase 1 — Security & Runtime Baseline (Essential):**
   - Update [Dockerfile.backend](file:///d:/RAGForge-main/Dockerfile.backend) (`python:3.13-slim`), [Dockerfile.frontend](file:///d:/RAGForge-main/Dockerfile.frontend) (`node:22-alpine` or `24-alpine`, fix `COPY public`), and [docker-compose.yml](file:///d:/RAGForge-main/docker-compose.yml) (drop `version: "3.8"`, add healthcheck).
   - Update [config.py](file:///d:/RAGForge-main/backend/config.py) and [.env.example](file:///d:/RAGForge-main/backend/.env.example) to active Gemini, Groq, OpenAI, and WatsonX model IDs; add `CORS_ORIGINS` and SSRF/upload-size guards.
2. **Phase 2 — Python Backend Stack Upgrade (Essential):**
   - Upgrade `requirements.txt` (`fastapi`, `uvicorn`, `chromadb==1.5.9`, `python-multipart==0.0.34`, `pypdf==7.2.0`, `sentence-transformers==6.3.0`, LangChain `1.x` + `langchain-text-splitters`, `langchain-chroma`, `langchain-huggingface`, plus missing ingestion packages or stdlib replacements).
   - Apply import updates in `chunking.py`, `chroma.py`, `groq_provider.py`, `watsonx_provider.py`, `postprocessing.py`, `retrieval.py`, and replace `datetime.utcnow()`.
   - Re-index ChromaDB collections if changing embedding models (`models/embedding-001` → `gemini-embedding-001`, or `slate-125m`).
3. **Phase 3 — Frontend Stack Upgrade (Essential for CVEs):**
   - Upgrade `next` (`16.5.x` or `15.x` LTS), `react`/`react-dom` (`19.3.0`), and `@types/react*`; run `@next/codemod`; convert `next.config.js` → `next.config.ts`; set up ESLint flat config (`eslint .`); update `api.ts`/`schemas.py` settings parity.
4. **Phase 4 — Optional Enhancements:**
   - Migrate Tailwind CSS v3 → v4, upgrade `lucide-react` / `tailwind-merge` / TypeScript, refactor sync blocking calls & `get_db()` usage, and introduce `uv.lock` + automated test suites.
