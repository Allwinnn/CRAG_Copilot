import json
import uuid
from datetime import datetime, timezone

from fastapi import APIRouter

from database import get_db
from models.schemas import ChatRequest, ChatResponse
from rag.engine import rag_engine

router = APIRouter()


@router.post("/chat", response_model=ChatResponse)
async def chat(request: ChatRequest):
    async with get_db() as db:
        now = datetime.now(timezone.utc).isoformat()
        conversation_id = request.conversation_id
        if not conversation_id:
            conversation_id = str(uuid.uuid4())
            await db.execute(
                "INSERT INTO conversations (id, title, created_at, updated_at) VALUES (?, ?, ?, ?)",
                (conversation_id, request.message[:50], now, now),
            )

        user_msg_id = str(uuid.uuid4())
        await db.execute(
            "INSERT INTO messages (id, conversation_id, role, content, created_at) VALUES (?, ?, ?, ?, ?)",
            (user_msg_id, conversation_id, "user", request.message, now),
        )
        await db.commit()

    # Run CRAG workflow outside the DB session lock
    answer, sources, timings = await rag_engine.query(
        request.message, conversation_id=conversation_id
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
