from pathlib import Path
from threading import get_ident
from types import SimpleNamespace

import httpx
import pytest

from services import media_library_service, product_image_variant_service
from services.media_library_service import MediaLibraryService
from services.product_image_variant_service import ProductImageVariantService


class ImageStream(httpx.AsyncByteStream):
    def __init__(self):
        self.chunks = 0
        self.closed = False

    async def __aiter__(self):
        for chunk in (b"ab", b"cd", b"ef", b"gh"):
            self.chunks += 1
            yield chunk

    async def aclose(self):
        self.closed = True


def mock_transport(monkeypatch, handler):
    client = httpx.AsyncClient
    monkeypatch.setattr(httpx, "AsyncClient", lambda **kw: client(transport=httpx.MockTransport(handler), **kw))


@pytest.mark.parametrize(("size", "limit", "consumed"), [("8", 4, 0), (None, 4, 3), (None, 8, 4)])
async def test_remote_variant_stops_at_size_limit_and_closes(monkeypatch, size, limit, consumed):
    stream = ImageStream()
    headers = {"content-type": "image/webp"}
    if size:
        headers["content-length"] = size
    mock_transport(monkeypatch, lambda request: httpx.Response(200, headers=headers, stream=stream))
    monkeypatch.setattr(product_image_variant_service, "MAX_SOURCE_IMAGE_BYTES", limit)

    download = ProductImageVariantService._download_remote_media_content("https://cdn.invalid/image.webp")
    if limit < 8:
        with pytest.raises(ValueError, match="Remote source image is too large"):
            await download
    else:
        assert await download == b"abcdefgh"
    assert stream.closed
    assert stream.chunks == consumed


async def test_media_library_validates_each_hop_once_off_loop(monkeypatch):
    lookups, requests = [], []

    def resolve(hostname, port):
        lookups.append((hostname, get_ident()))
        return [(None, None, None, None, ("8.8.8.8", port))]

    def handle(request):
        requests.append(request.url.host)
        if request.url.host == "first.invalid":
            return httpx.Response(302, headers={"Location": "https://second.invalid/photo.webp"})
        return httpx.Response(200, headers={"Content-Type": "image/webp"}, content=b"data")

    monkeypatch.setattr(media_library_service.socket, "getaddrinfo", resolve)
    mock_transport(monkeypatch, handle)
    result = await MediaLibraryService.download_remote_image("  https://first.invalid/photo  ")
    assert result == (b"data", "photo.webp")
    assert [host for host, _ in lookups] == requests == ["first.invalid", "second.invalid"]
    assert all(worker != get_ident() for _, worker in lookups)


async def test_local_image_sources_are_read_off_loop(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    source = Path("media/photo.webp")
    source.parent.mkdir()
    source.write_bytes(b"data")
    read = Path.read_bytes
    workers = []

    def record_read(path):
        workers.append(get_ident())
        return read(path)

    monkeypatch.setattr(Path, "read_bytes", record_read)
    asset = SimpleNamespace(url="/media/photo.webp")
    assert await MediaLibraryService._asset_content_for_processing(asset) == b"data"
    assert await ProductImageVariantService._source_content_for_url(asset.url) == b"data"
    assert len(workers) == 2 and all(worker != get_ident() for worker in workers)
