import asyncio
import contextlib
import os
import tempfile
import uuid
from datetime import UTC, datetime
from typing import Annotated

from fastapi import APIRouter, Depends, File, HTTPException, UploadFile

from config import settings
from database import get_db
from ingestion.processor import (
    process_document_async,
    process_url_async,
    spawn_background_task,
)
from ingestion.security import (
    SUPPORTED_EXTENSIONS,
    require_api_key,
    validate_external_url,
)
from models.schemas import DocumentOut, URLIngestRequest
from vectorstore.chroma import delete_document_vectors

router = APIRouter()

_UPLOAD_CHUNK_SIZE = 1024 * 1024  # 1 MiB


def _doc_from_row(row) -> DocumentOut:
    return DocumentOut(
        id=row["id"],
        filename=row["filename"],
        file_type=row["file_type"],
        file_size=row["file_size"],
        chunk_count=row["chunk_count"],
        status=row["status"] or "completed",
        source_type=row["source_type"] or "file",
        error_message=row["error_message"],
        source_url=row["source_url"],
        progress=row["progress"] if row["progress"] is not None else 100,
        created_at=row["created_at"],
    )


async def _save_upload_stream(file: UploadFile, suffix: str) -> tuple[str, int]:
    """Stream upload to a temp file in chunks, enforcing max_upload_size_mb."""
    max_bytes = settings.max_upload_size_mb * 1024 * 1024
    total_bytes = 0
    tmp_path = ""
    try:
        with tempfile.NamedTemporaryFile(delete=False, suffix=suffix) as tmp:
            tmp_path = tmp.name
            while chunk := await file.read(_UPLOAD_CHUNK_SIZE):
                total_bytes += len(chunk)
                if total_bytes > max_bytes:
                    raise HTTPException(
                        status_code=413,
                        detail=f"File '{file.filename}' exceeds maximum size of {settings.max_upload_size_mb} MB",
                    )
                tmp.write(chunk)
        return tmp_path, total_bytes
    except Exception:
        if tmp_path:
            with contextlib.suppress(OSError):
                os.unlink(tmp_path)
        raise


@router.post("/documents/upload", response_model=list[DocumentOut], dependencies=[Depends(require_api_key)])
async def upload_documents(files: Annotated[list[UploadFile], File()]):
    for file in files:
        suffix = os.path.splitext(file.filename or "")[1].lower()
        if suffix not in SUPPORTED_EXTENSIONS:
            raise HTTPException(
                status_code=400,
                detail=f"Unsupported file type '{suffix or 'none'}'. Supported: {sorted(SUPPORTED_EXTENSIONS)}",
            )

    results = []
    pending_tasks: list[tuple[str, str, str, int, str]] = []

    async with get_db() as db:
        for file in files:
            doc_id = str(uuid.uuid4())
            suffix = os.path.splitext(file.filename or "")[1].lower()
            tmp_path, total_bytes = await _save_upload_stream(file, suffix)

            now = datetime.now(UTC).isoformat()
            await db.execute(
                """INSERT INTO documents
                   (id, filename, file_type, file_size, chunk_count, status, source_type, progress, created_at)
                   VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)""",
                (doc_id, file.filename, suffix, total_bytes, 0, "pending", "file", 0, now),
            )

            results.append(
                DocumentOut(
                    id=doc_id,
                    filename=file.filename or "",
                    file_type=suffix,
                    file_size=total_bytes,
                    chunk_count=0,
                    status="pending",
                    source_type="file",
                    progress=0,
                    created_at=now,
                )
            )
            pending_tasks.append((doc_id, tmp_path, file.filename or "", total_bytes, suffix))

        await db.commit()

    for args in pending_tasks:
        spawn_background_task(process_document_async(*args))

    return results


@router.post("/documents/url", response_model=DocumentOut, dependencies=[Depends(require_api_key)])
async def ingest_url(request: URLIngestRequest):
    try:
        safe_url = validate_external_url(request.url)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc

    doc_id = str(uuid.uuid4())
    now = datetime.now(UTC).isoformat()

    async with get_db() as db:
        await db.execute(
            """INSERT INTO documents
               (id, filename, file_type, file_size, chunk_count, status, source_type, source_url, progress, created_at)
               VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)""",
            (doc_id, safe_url, "url", 0, 0, "pending", "url", safe_url, 0, now),
        )
        await db.commit()

    spawn_background_task(process_url_async(doc_id, safe_url, deep_crawl=request.deep_crawl))

    return DocumentOut(
        id=doc_id,
        filename=safe_url,
        file_type="url",
        file_size=0,
        chunk_count=0,
        status="pending",
        source_type="url",
        source_url=safe_url,
        progress=0,
        created_at=now,
    )


@router.get("/documents", response_model=list[DocumentOut])
async def list_documents():
    async with get_db() as db:
        cursor = await db.execute("SELECT * FROM documents ORDER BY created_at DESC")
        rows = await cursor.fetchall()
        return [_doc_from_row(row) for row in rows]


@router.get("/documents/{doc_id}/status")
async def get_document_status(doc_id: str):
    async with get_db() as db:
        cursor = await db.execute(
            "SELECT status, progress, error_message FROM documents WHERE id = ?", (doc_id,)
        )
        row = await cursor.fetchone()
        if not row:
            raise HTTPException(status_code=404, detail="Document not found")
        return {
            "status": row["status"],
            "progress": row["progress"],
            "error_message": row["error_message"],
        }


@router.delete("/documents/{doc_id}", dependencies=[Depends(require_api_key)])
async def delete_document(doc_id: str):
    async with get_db() as db:
        cursor = await db.execute("SELECT id FROM documents WHERE id = ?", (doc_id,))
        if not await cursor.fetchone():
            raise HTTPException(status_code=404, detail="Document not found")

        await asyncio.to_thread(delete_document_vectors, doc_id)
        await db.execute("DELETE FROM documents WHERE id = ?", (doc_id,))
        await db.commit()

    return {"status": "deleted"}
