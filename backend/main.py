import json
import logging
import uuid
from contextlib import asynccontextmanager, suppress
from datetime import UTC, datetime

from fastapi import FastAPI, WebSocket, WebSocketDisconnect
from fastapi.middleware.cors import CORSMiddleware

from config import settings
from database import get_db, init_db, load_persisted_settings
from ingestion.processor import get_progress_channel, remove_progress_channel
from rag.engine import rag_engine
from routers import chat, connectors, conversations, documents
from routers import settings as settings_router

logger = logging.getLogger(__name__)


@asynccontextmanager
async def lifespan(app: FastAPI):
    await init_db()
    await load_persisted_settings()
    yield


app = FastAPI(title="RAG Forge API", version="2.0.0", lifespan=lifespan)

app.add_middleware(
    CORSMiddleware,
    allow_origins=settings.cors_origins,
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)

app.include_router(chat.router, prefix="/api", tags=["Chat"])
app.include_router(documents.router, prefix="/api", tags=["Documents"])
app.include_router(conversations.router, prefix="/api", tags=["Conversations"])
app.include_router(settings_router.router, prefix="/api", tags=["Settings"])
app.include_router(connectors.router, prefix="/api", tags=["Connectors"])


@app.get("/api/health")
async def health():
    return {"status": "ok"}


@app.websocket("/ws/ingest/{doc_id}")
async def websocket_ingest(websocket: WebSocket, doc_id: str):
    await websocket.accept()
    queue = get_progress_channel(doc_id)
    try:
        while True:
            event = await queue.get()
            if event is None:
                break
            await websocket.send_json(event)
    except WebSocketDisconnect:
        pass
    finally:
        remove_progress_channel(doc_id)
        with suppress(RuntimeError, WebSocketDisconnect):
            await websocket.close()


def _derive_title(question: str) -> str:
    cleaned = " ".join(question.strip().split())
    if not cleaned:
        return "New Chat"
    return cleaned[:57] + "..." if len(cleaned) > 60 else cleaned


@app.websocket("/ws/chat/{conversation_id}")
async def websocket_chat(websocket: WebSocket, conversation_id: str):
    await websocket.accept()
    try:
        while True:
            data = await websocket.receive_json()
            question = str(data.get("message", ""))
            now = datetime.now(UTC).isoformat()
            user_msg_id = str(uuid.uuid4())
            updated_title: str | None = None

            async with get_db() as db:
                cursor = await db.execute(
                    "SELECT title FROM conversations WHERE id = ?", (conversation_id,)
                )
                conv = await cursor.fetchone()
                if not conv:
                    updated_title = _derive_title(question)
                    await db.execute(
                        "INSERT INTO conversations (id, title, created_at, updated_at) VALUES (?, ?, ?, ?)",
                        (conversation_id, updated_title, now, now),
                    )
                elif conv["title"] == "New Chat":
                    updated_title = _derive_title(question)
                    await db.execute(
                        "UPDATE conversations SET title = ? WHERE id = ?",
                        (updated_title, conversation_id),
                    )

                await db.execute(
                    "INSERT INTO messages (id, conversation_id, role, content, created_at) VALUES (?, ?, ?, ?, ?)",
                    (user_msg_id, conversation_id, "user", question, now),
                )
                await db.commit()

            full_response = ""
            sources_data = []
            timings_data = None

            try:
                async for event in rag_engine.stream_query(
                    question,
                    conversation_id=conversation_id,
                    exclude_message_id=user_msg_id,
                ):
                    if event["type"] == "token":
                        full_response += event["content"]
                        await websocket.send_json(event)
                    elif event["type"] == "status":
                        await websocket.send_json(event)
                    elif event["type"] == "sources":
                        sources_data = event["sources"]
                        await websocket.send_json(event)
                    elif event["type"] == "timings":
                        timings_data = event["timings"]
            except Exception as exc:
                logger.exception("WebSocket chat error for conversation=%s", conversation_id)
                await websocket.send_json(
                    {"type": "error", "content": str(exc) or "Failed to generate response"}
                )
                continue

            await websocket.send_json(
                {"type": "done", "timings": timings_data, "title": updated_title}
            )

            async with get_db() as db:
                assistant_msg_id = str(uuid.uuid4())
                done_now = datetime.now(UTC).isoformat()
                await db.execute(
                    "INSERT INTO messages (id, conversation_id, role, content, sources, timings, created_at) VALUES (?, ?, ?, ?, ?, ?, ?)",
                    (
                        assistant_msg_id,
                        conversation_id,
                        "assistant",
                        full_response,
                        json.dumps(sources_data),
                        json.dumps(timings_data) if timings_data else None,
                        done_now,
                    ),
                )
                await db.execute(
                    "UPDATE conversations SET updated_at = ? WHERE id = ?",
                    (done_now, conversation_id),
                )
                await db.commit()

    except WebSocketDisconnect:
        pass
