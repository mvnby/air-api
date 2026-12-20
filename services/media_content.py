"""I/O shared by the media library and product image processing."""

import asyncio
from io import BytesIO
from pathlib import Path

import httpx


async def read_local_media(path: Path) -> bytes | None:
    def read() -> bytes | None:
        return path.read_bytes() if path.exists() else None

    return await asyncio.to_thread(read)


async def read_image_body(response: httpx.Response, *, max_bytes: int, label: str) -> bytes:
    """Check declared and decoded sizes before accepting a streamed image."""
    length = response.headers.get("content-length")
    if length and int(length) > max_bytes:
        raise ValueError(f"{label} is too large")

    with BytesIO() as data:
        async for chunk in response.aiter_bytes():
            if data.tell() + len(chunk) > max_bytes:
                raise ValueError(f"{label} is too large")
            data.write(chunk)
        if not data.tell():
            raise ValueError(f"{label} is empty")
        return data.getvalue()
