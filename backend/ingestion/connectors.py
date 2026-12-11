import asyncio
import json
import logging
import uuid
from datetime import UTC, datetime

from database import get_db
from ingestion.security import validate_connector_host
from vectorstore.chroma import get_vectorstore, reset_vectorstore_cache

logger = logging.getLogger(__name__)


async def test_connection(connector_type: str, config: dict) -> dict:
    """Test connectivity to a remote vector DB."""
    if connector_type == "chroma_remote":
        try:
            import chromadb

            host = validate_connector_host(config.get("host", "localhost"))
            port = int(config.get("port", 8000))
            client = await asyncio.to_thread(chromadb.HttpClient, host=host, port=port)
            await asyncio.to_thread(client.heartbeat)
            return {"ok": True, "message": "Connected successfully"}
        except (OSError, ValueError, TimeoutError, RuntimeError) as e:
            logger.warning("Remote Chroma connection test failed: %s", e)
            return {"ok": False, "message": str(e)}
    return {"ok": False, "message": f"Unknown connector type: {connector_type}"}


async def sync_connector(connector_id: str):
    """Pull documents from a remote ChromaDB and merge into local vectorstore."""
    async with get_db() as db:
        cursor = await db.execute("SELECT * FROM connectors WHERE id = ?", (connector_id,))
        row = await cursor.fetchone()
        if not row:
            return

        config = json.loads(row["config"])
        connector_type = row["type"]

    if connector_type != "chroma_remote":
        async with get_db() as db:
            await db.execute(
                "UPDATE connectors SET status = ? WHERE id = ?",
                ("error", connector_id),
            )
            await db.commit()
        return

    try:
        async with get_db() as db:
            await db.execute(
                "UPDATE connectors SET status = ? WHERE id = ?",
                ("syncing", connector_id),
            )
            await db.commit()

        from langchain_core.documents import Document

        import chromadb

        host = validate_connector_host(config.get("host", "localhost"))
        port = int(config.get("port", 8000))
        collection_name = config.get("collection", "default")

        client = await asyncio.to_thread(chromadb.HttpClient, host=host, port=port)
        collection = await asyncio.to_thread(client.get_collection, collection_name)
        result = await asyncio.to_thread(collection.get, include=["documents", "metadatas"])

        documents = result.get("documents", [])
        metadatas = result.get("metadatas", [])

        if not documents:
            async with get_db() as db:
                await db.execute(
                    "UPDATE connectors SET status = ?, document_count = 0, last_synced = ? WHERE id = ?",
                    ("connected", datetime.now(UTC).isoformat(), connector_id),
                )
                await db.commit()
            return

        lc_docs = []
        for doc_text, meta in zip(documents, metadatas, strict=False):
            if doc_text:
                m = meta or {}
                m["doc_id"] = f"connector-{connector_id}"
                m["chunk_id"] = str(uuid.uuid4())
                lc_docs.append(Document(page_content=doc_text, metadata=m))

        if lc_docs:
            vectorstore = get_vectorstore()
            await asyncio.to_thread(vectorstore.add_documents, lc_docs)
            reset_vectorstore_cache()

        async with get_db() as db:
            await db.execute(
                "UPDATE connectors SET status = ?, document_count = ?, last_synced = ? WHERE id = ?",
                ("connected", len(lc_docs), datetime.now(UTC).isoformat(), connector_id),
            )
            await db.commit()

    except Exception:
        async with get_db() as db:
            await db.execute(
                "UPDATE connectors SET status = ? WHERE id = ?",
                ("error", connector_id),
            )
            await db.commit()
        raise
