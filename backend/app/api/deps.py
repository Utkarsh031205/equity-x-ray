from __future__ import annotations

from fastapi import HTTPException, UploadFile

from app.core.config import get_settings


async def read_upload(file: UploadFile) -> bytes:
    """Read an upload with a hard size cap (never buffers more than the limit + 1 chunk)."""
    limit = get_settings().max_upload_mb * 1024 * 1024
    chunks, size = [], 0
    while True:
        chunk = await file.read(1024 * 1024)
        if not chunk:
            break
        size += len(chunk)
        if size > limit:
            raise HTTPException(413, f"File exceeds the {get_settings().max_upload_mb} MB limit.")
        chunks.append(chunk)
    return b"".join(chunks)


def not_found(what: str = "Resource"):
    raise HTTPException(404, f"{what} not found")
