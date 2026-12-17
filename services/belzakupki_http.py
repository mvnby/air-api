"""Private TLS trust for the collector, isolated from other outbound clients."""

import base64
import ssl
from functools import lru_cache

import httpx

from core.config import settings


@lru_cache(maxsize=1)
def _collector_tls(encoded: str) -> ssl.SSLContext:
    return ssl.create_default_context(cadata=base64.b64decode(encoded, validate=True))


def collector_client() -> httpx.AsyncClient:
    encoded = settings.BELZAKUPKI_CA_DER_BASE64.strip()
    url = httpx.URL(settings.BELZAKUPKI_API_BASE_URL.strip())
    if url.host == "belzakupki.internal" and not encoded:
        raise ValueError("Missing Belzakupki private CA")
    if encoded and url.scheme != "https":
        raise ValueError("Private Belzakupki connections require HTTPS")
    return httpx.AsyncClient(
        timeout=settings.BELZAKUPKI_IMPORT_TIMEOUT_SECONDS,
        trust_env=False,
        verify=_collector_tls(encoded) if encoded else True,
    )
