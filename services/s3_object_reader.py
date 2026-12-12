"""Keep a blocking S3 response in its worker until it is closed."""

import asyncio
from collections.abc import Callable
from contextlib import closing
from threading import Event
from typing import Any


async def read_s3_object(
    get_client: Callable[[], Any], *, bucket: str, key: str, byte_count: int | None = None,
) -> bytes:
    cancelled = Event()

    def read() -> bytes:
        options = {} if byte_count is None else {"Range": f"bytes=0-{byte_count - 1}"}
        response = get_client().get_object(Bucket=bucket, Key=key, **options)
        # StreamingBody.__enter__ exposes the raw response stream, bypassing length checks.
        with closing(response["Body"]) as body:
            if cancelled.is_set():
                raise asyncio.CancelledError
            return body.read() if byte_count is None else body.read(byte_count)

    try:
        return await asyncio.to_thread(read)
    except asyncio.CancelledError:
        # A running GET cannot be cancelled. Skip downloading a late response.
        cancelled.set()
        raise
