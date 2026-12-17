import base64
import ssl
from unittest.mock import Mock

import certifi
import httpx
import pytest

from core.config import settings
from services.belzakupki_http import collector_client


def test_private_client_trust_is_scoped_to_the_collector(monkeypatch):
    # Use one CA from the bundled test environment as the private trust anchor.
    root = ssl.create_default_context(cafile=certifi.where()).get_ca_certs(binary_form=True)[0]
    monkeypatch.setattr(settings, "BELZAKUPKI_CA_DER_BASE64", base64.b64encode(root).decode())
    monkeypatch.setattr(settings, "BELZAKUPKI_API_BASE_URL", "https://belzakupki.internal")
    monkeypatch.setattr(settings, "BELZAKUPKI_CONNECT_IP", "10.77.0.1")
    client = Mock()
    monkeypatch.setattr("services.belzakupki_http.httpx.AsyncClient", client)
    collector_client()
    options = client.call_args.kwargs
    context = options["verify"]
    assert options["trust_env"] is False
    assert context.check_hostname and context.verify_mode == ssl.CERT_REQUIRED
    assert context.get_ca_certs(binary_form=True) == [root]


@pytest.mark.parametrize(("scheme", "ca", "target"), [
    ("http", "abc", "10.77.0.1"),
    ("https", "", "10.77.0.1"),
    ("https", "!!!", "10.77.0.1"),
    ("https", "abc", ""),
    ("https", "abc", "example.org"),
])
def test_bad_private_transport_fails_before_network(monkeypatch, scheme, ca, target):
    monkeypatch.setattr(settings, "BELZAKUPKI_CA_DER_BASE64", ca)
    monkeypatch.setattr(settings, "BELZAKUPKI_CONNECT_IP", target)
    monkeypatch.setattr(settings, "BELZAKUPKI_API_BASE_URL", f"{scheme}://belzakupki.internal")
    with pytest.raises(ValueError):
        collector_client()


@pytest.mark.asyncio
async def test_direct_connection_preserves_tls_identity_host_and_cursor(monkeypatch):
    root = ssl.create_default_context(cafile=certifi.where()).get_ca_certs(binary_form=True)[0]
    monkeypatch.setattr(settings, "BELZAKUPKI_CA_DER_BASE64", base64.b64encode(root).decode())
    monkeypatch.setattr(settings, "BELZAKUPKI_CONNECT_IP", "10.77.0.1")
    monkeypatch.setattr(settings, "BELZAKUPKI_API_BASE_URL", "https://belzakupki.internal")

    def receive(request):
        assert str(request.url) == "https://10.77.0.1/api/v1/opportunities?cursor=a%2Bb"
        assert request.headers["Host"] == "belzakupki.internal"
        assert request.extensions["sni_hostname"] == "belzakupki.internal"
        return httpx.Response(200)

    client = httpx.AsyncClient
    monkeypatch.setattr(httpx, "AsyncClient", lambda **kw: client(transport=httpx.MockTransport(receive), **kw))
    async with collector_client() as connection:
        response = await connection.get(settings.BELZAKUPKI_API_BASE_URL + "/api/v1/opportunities?cursor=a%2Bb")
        assert response.status_code == 200
        with pytest.raises(ValueError, match="Unexpected Belzakupki origin"):
            await connection.get("https://unrelated.invalid/healthz")
