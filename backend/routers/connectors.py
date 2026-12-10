import json
import uuid
from datetime import datetime, timezone

from fastapi import APIRouter, Depends, HTTPException

from database import get_db
from ingestion.connectors import sync_connector, test_connection
from ingestion.processor import spawn_background_task
from ingestion.security import require_api_key
from models.schemas import ConnectorCreate, ConnectorOut

router = APIRouter()


def _connector_from_row(row) -> ConnectorOut:
    return ConnectorOut(
        id=row["id"],
        name=row["name"],
        type=row["type"],
        status=row["status"] or "disconnected",
        document_count=row["document_count"] or 0,
        last_synced=row["last_synced"],
        created_at=row["created_at"],
    )


@router.post("/connectors", response_model=ConnectorOut, dependencies=[Depends(require_api_key)])
async def create_connector(data: ConnectorCreate):
    connector_id = str(uuid.uuid4())
    now = datetime.now(timezone.utc).isoformat()
    async with get_db() as db:
        await db.execute(
            """INSERT INTO connectors (id, name, type, config, status, document_count, created_at)
               VALUES (?, ?, ?, ?, ?, ?, ?)""",
            (connector_id, data.name, data.type.value, json.dumps(data.config), "disconnected", 0, now),
        )
        await db.commit()
    return ConnectorOut(
        id=connector_id,
        name=data.name,
        type=data.type.value,
        status="disconnected",
        document_count=0,
        created_at=now,
    )


@router.get("/connectors", response_model=list[ConnectorOut])
async def list_connectors():
    async with get_db() as db:
        cursor = await db.execute("SELECT * FROM connectors ORDER BY created_at DESC")
        rows = await cursor.fetchall()
        return [_connector_from_row(row) for row in rows]


@router.post("/connectors/{connector_id}/test", dependencies=[Depends(require_api_key)])
async def test_connector(connector_id: str):
    async with get_db() as db:
        cursor = await db.execute("SELECT type, config FROM connectors WHERE id = ?", (connector_id,))
        row = await cursor.fetchone()
        if not row:
            raise HTTPException(status_code=404, detail="Connector not found")
        result = await test_connection(row["type"], json.loads(row["config"]))
        if result["ok"]:
            await db.execute("UPDATE connectors SET status = ? WHERE id = ?", ("connected", connector_id))
            await db.commit()
        return result


@router.post("/connectors/{connector_id}/sync", dependencies=[Depends(require_api_key)])
async def trigger_sync(connector_id: str):
    async with get_db() as db:
        cursor = await db.execute("SELECT id FROM connectors WHERE id = ?", (connector_id,))
        if not await cursor.fetchone():
            raise HTTPException(status_code=404, detail="Connector not found")
    spawn_background_task(sync_connector(connector_id))
    return {"status": "sync_started"}


@router.delete("/connectors/{connector_id}", dependencies=[Depends(require_api_key)])
async def delete_connector(connector_id: str):
    async with get_db() as db:
        cursor = await db.execute("SELECT id FROM connectors WHERE id = ?", (connector_id,))
        if not await cursor.fetchone():
            raise HTTPException(status_code=404, detail="Connector not found")
        await db.execute("DELETE FROM connectors WHERE id = ?", (connector_id,))
        await db.commit()
    return {"status": "deleted"}
