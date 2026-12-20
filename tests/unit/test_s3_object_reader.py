import asyncio
import threading
from io import BytesIO
from unittest.mock import Mock

import pytest
from botocore.exceptions import IncompleteReadError
from botocore.response import StreamingBody

from services.general_media_storage_service import S3CompatibleGeneralMediaStorage
from services.private_attachment_storage_service import S3PrivateAttachmentStorage


@pytest.fixture(params=["general", "private"])
def reader(request):
    client = Mock()
    common = dict(bucket="files", endpoint_url="https://storage.invalid", client=client)
    if request.param == "general":
        storage = S3CompatibleGeneralMediaStorage(**common, public_base_url="https://cdn.invalid")
        return storage.read_media, client
    storage = S3PrivateAttachmentStorage(
        **common, access_key_id="test", secret_access_key="test", region="auto", key_prefix="",
    )
    return storage.read, client


@pytest.mark.parametrize("expected_size", [4, 8])
async def test_read_closes_body_and_preserves_sdk_length_check(reader, expected_size):
    read, client = reader
    stream = BytesIO(b"data")
    client.get_object.return_value = {"Body": StreamingBody(stream, expected_size)}

    if expected_size == 4:
        assert await read("path/key") == b"data"
    else:
        with pytest.raises(IncompleteReadError):
            await read("path/key")

    client.get_object.assert_called_once_with(Bucket="files", Key="path/key")
    assert stream.closed


async def test_cancellation_during_get_closes_late_response_without_reading(reader):
    read, client = reader
    loop = asyncio.get_running_loop()
    started = asyncio.Event()
    closed = asyncio.Event()
    release = threading.Event()
    body = Mock()
    body.close.side_effect = lambda: loop.call_soon_threadsafe(closed.set)

    def get_object(**kwargs):
        loop.call_soon_threadsafe(started.set)
        assert release.wait(timeout=5)
        return {"Body": body}

    client.get_object.side_effect = get_object
    task = asyncio.create_task(read("path/key"))
    try:
        await asyncio.wait_for(started.wait(), timeout=2)
        task.cancel()
        with pytest.raises(asyncio.CancelledError):
            await task
    finally:
        release.set()

    await asyncio.wait_for(closed.wait(), timeout=2)
    body.close.assert_called_once_with()
    body.read.assert_not_called()
