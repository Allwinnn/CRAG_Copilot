import json
import uuid
from datetime import datetime, timezone

from fastapi import APIRouter, Depends

from database import get_db
from ingestion.security import require_api_key
from models.schemas import ChatRequest, ChatResponse
from rag.engine import rag_engine

router = APIRouter()


@router.post("/chat", response_model=ChatResponse, dependencies=[Depends(require_api_key)])
async def chat(request: ChatRequest):
    auto_title = request.message.strip()[:50] or "New Chat"
    async with get_db() as db:
        now = datetime.now(timezone.utc).isoformat()
        conversation_id = request.conversation_id
        if not conversation_id:
            conversation_id = str(uuid.uuid4())
            await db.execute(
                "INSERT INTO conversations (id, title, created_at, updated_at) VALUES (?, ?, ?, ?)",
                (conversation_id, auto_title, now, now),
            )
        else:
            cursor = await db.execute("SELECT title FROM conversations WHERE id = ?", (conversation_id,))
            conv = await cursor.fetchone()
            if not conv:
                await db.execute(
                    "INSERT INTO conversations (id, title, created_at, updated_at) VALUES (?, ?, ?, ?)",
                    (conversation_id, auto_title, now, now),
                )
            elif conv["title"] == "New Chat":
                await db.execute(
                    "UPDATE conversations SET title = ? WHERE id = ?",
                    (auto_title, conversation_id),
                )

        user_msg_id = str(uuid.uuid4())
        await db.execute(
            "INSERT INTO messages (id, conversation_id, role, content, created_at) VALUES (?, ?, ?, ?, ?)",
            (user_msg_id, conversation_id, "user", request.message, now),
        )
        await db.commit()

    # Exclude current user message when loading prior chat history
    answer, sources, timings = await rag_engine.query(
        request.message,
        conversation_id=conversation_id,
        exclude_message_id=user_msg_id,
    )

    async with get_db() as db:
        assistant_msg_id = str(uuid.uuid4())
        now = datetime.now(timezone.utc).isoformat()
        await db.execute(
            "INSERT INTO messages (id, conversation_id, role, content, sources, timings, created_at) VALUES (?, ?, ?, ?, ?, ?, ?)",
            (
                assistant_msg_id,
                conversation_id,
                "assistant",
                answer,
                json.dumps([s.model_dump() for s in sources]),
                json.dumps(timings.model_dump()),
                now,
            ),
        )
        await db.execute(
            "UPDATE conversations SET updated_at = ? WHERE id = ?",
            (now, conversation_id),
        )
        await db.commit()

    return ChatResponse(
        message=answer,
        sources=sources,
        conversation_id=conversation_id,
        timings=timings,
    )
