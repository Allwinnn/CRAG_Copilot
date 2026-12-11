import json
from contextlib import asynccontextmanager
from datetime import UTC, datetime
from pathlib import Path

import aiosqlite

from config import settings

DB_PATH = settings.sqlite_db_path

PERSISTED_SETTING_KEYS = frozenset(
    {
        "llm_provider",
        "ollama_base_url",
        "ollama_model",
        "openai_model",
        "groq_model",
        "gemini_model",
        "chunk_size",
        "chunk_overlap",
        "retrieval_top_k",
        "rerank_top_k",
        "bm25_weight",
        "vector_weight",
        "use_hybrid_search",
        "use_multi_query",
        "use_hyde",
        "use_reranking",
        "use_llm_grader",
        "use_answer_check",
    }
)

SUPPORTED_PROVIDERS = frozenset({"ollama", "openai", "groq", "gemini"})

SCHEMA = """
CREATE TABLE IF NOT EXISTS documents (
    id TEXT PRIMARY KEY,
    filename TEXT NOT NULL,
    file_type TEXT NOT NULL,
    file_size INTEGER,
    chunk_count INTEGER,
    status TEXT DEFAULT 'completed',
    source_type TEXT DEFAULT 'file',
    error_message TEXT,
    source_url TEXT,
    progress INTEGER DEFAULT 100,
    created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
);

CREATE TABLE IF NOT EXISTS connectors (
    id TEXT PRIMARY KEY,
    name TEXT NOT NULL,
    type TEXT NOT NULL,
    config TEXT NOT NULL,
    status TEXT DEFAULT 'disconnected',
    document_count INTEGER DEFAULT 0,
    last_synced TIMESTAMP,
    created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
);

CREATE TABLE IF NOT EXISTS conversations (
    id TEXT PRIMARY KEY,
    title TEXT NOT NULL,
    created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
    updated_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
);

CREATE TABLE IF NOT EXISTS messages (
    id TEXT PRIMARY KEY,
    conversation_id TEXT NOT NULL,
    role TEXT NOT NULL,
    content TEXT NOT NULL,
    sources TEXT,
    timings TEXT,
    created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
    FOREIGN KEY (conversation_id) REFERENCES conversations(id) ON DELETE CASCADE
);

CREATE TABLE IF NOT EXISTS app_settings (
    key TEXT PRIMARY KEY,
    value TEXT NOT NULL,
    updated_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
);
"""

# Columns to add to existing tables (safe migration)
_DOCUMENTS_MIGRATIONS = [
    ("status", "TEXT DEFAULT 'completed'"),
    ("source_type", "TEXT DEFAULT 'file'"),
    ("error_message", "TEXT"),
    ("source_url", "TEXT"),
    ("progress", "INTEGER DEFAULT 100"),
]

_MESSAGES_MIGRATIONS = [
    ("timings", "TEXT"),
]


async def init_db():
    Path(DB_PATH).parent.mkdir(parents=True, exist_ok=True)
    async with aiosqlite.connect(DB_PATH) as db:
        await db.executescript(SCHEMA)
        # Safe column additions for existing DBs without swallow-all except blocks
        cursor = await db.execute("PRAGMA table_info(documents)")
        doc_cols = {row[1] for row in await cursor.fetchall()}
        for col_name, col_def in _DOCUMENTS_MIGRATIONS:
            if col_name not in doc_cols:
                await db.execute(f"ALTER TABLE documents ADD COLUMN {col_name} {col_def}")

        cursor = await db.execute("PRAGMA table_info(messages)")
        msg_cols = {row[1] for row in await cursor.fetchall()}
        for col_name, col_def in _MESSAGES_MIGRATIONS:
            if col_name not in msg_cols:
                await db.execute(f"ALTER TABLE messages ADD COLUMN {col_name} {col_def}")
        await db.execute("PRAGMA journal_mode=WAL")
        await db.execute("PRAGMA foreign_keys=ON")
        await db.commit()


@asynccontextmanager
async def get_db():
    db = await aiosqlite.connect(DB_PATH)
    db.row_factory = aiosqlite.Row
    await db.execute("PRAGMA foreign_keys=ON")
    try:
        yield db
    finally:
        await db.close()


async def load_persisted_settings():
    """Load non-secret settings from SQLite into the runtime settings object."""
    async with get_db() as db:
        cursor = await db.execute("SELECT key, value FROM app_settings")
        rows = await cursor.fetchall()

    for row in rows:
        key = row["key"]
        if key in PERSISTED_SETTING_KEYS and hasattr(settings, key):
            setattr(settings, key, json.loads(row["value"]))


async def save_persisted_settings(updates: dict):
    """Persist non-secret setting updates to SQLite (never stores API keys)."""
    to_save = {k: v for k, v in updates.items() if k in PERSISTED_SETTING_KEYS}
    if not to_save:
        return

    now = datetime.now(UTC).isoformat()
    async with get_db() as db:
        for key, value in to_save.items():
            await db.execute(
                """INSERT INTO app_settings (key, value, updated_at)
                   VALUES (?, ?, ?)
                   ON CONFLICT(key) DO UPDATE SET value = excluded.value, updated_at = excluded.updated_at""",
                (key, json.dumps(value), now),
            )
        await db.commit()
