"""Private TLS trust for the collector, isolated from other outbound clients."""

import base64
import ssl
from functools import lru_cache
from ipaddress import ip_address

import httpx

from core.config import settings


@lru_cache(maxsize=1)
def _collector_tls(encoded: str) -> ssl.SSLContext:
    return ssl.create_default_context(cadata=base64.b64decode(encoded, validate=True))


def collector_client() -> httpx.AsyncClient:
    encoded = settings.BELZAKUPKI_CA_DER_BASE64.strip()
    url = httpx.URL(settings.BELZAKUPKI_API_BASE_URL.strip())
    address = settings.BELZAKUPKI_CONNECT_IP.strip()
    if address or encoded or url.host == "belzakupki.internal":
        if url.scheme != "https" or not address or not encoded:
            raise ValueError("Private Belzakupki connections require HTTPS, a target IP and a CA")
        address = str(ip_address(address))

    async def connect_direct(request: httpx.Request) -> None:
        # Keep the original Host header and TLS identity while routing TCP by IP.
        if (request.url.scheme, request.url.host, request.url.port) != (url.scheme, url.host, url.port):
            raise ValueError("Unexpected Belzakupki origin")
        request.extensions["sni_hostname"] = url.host
        request.url = request.url.copy_with(host=address)

    return httpx.AsyncClient(
        timeout=settings.BELZAKUPKI_IMPORT_TIMEOUT_SECONDS,
        trust_env=False,
        verify=_collector_tls(encoded) if encoded else True,
        event_hooks={"request": [connect_direct]} if address else None,
    )
