import base64
import ssl
from pathlib import Path
from unittest.mock import Mock

import certifi
import pytest
import yaml

from core.config import settings
from services.belzakupki_http import collector_client


def test_private_client_trust_is_scoped_to_the_collector(monkeypatch):
    # Use one CA from the bundled test environment as the private trust anchor.
    root = ssl.create_default_context(cafile=certifi.where()).get_ca_certs(binary_form=True)[0]
    monkeypatch.setattr(settings, "BELZAKUPKI_CA_DER_BASE64", base64.b64encode(root).decode())
    monkeypatch.setattr(settings, "BELZAKUPKI_API_BASE_URL", "https://belzakupki.internal")
    client = Mock()
    monkeypatch.setattr("services.belzakupki_http.httpx.AsyncClient", client)
    collector_client()
    options = client.call_args.kwargs
    context = options["verify"]
    assert options["trust_env"] is False
    assert context.check_hostname and context.verify_mode == ssl.CERT_REQUIRED
    assert context.get_ca_certs(binary_form=True) == [root]


@pytest.mark.parametrize(("scheme", "ca"), [("http", "abc"), ("https", ""), ("https", "!!!")])
def test_bad_private_transport_fails_before_network(monkeypatch, scheme, ca):
    monkeypatch.setattr(settings, "BELZAKUPKI_CA_DER_BASE64", ca)
    monkeypatch.setattr(settings, "BELZAKUPKI_API_BASE_URL", f"{scheme}://belzakupki.internal")
    with pytest.raises(ValueError):
        collector_client()


@pytest.mark.parametrize("node", ["mvn-api", "zakup"])
def test_collector_name_survives_slot_and_role_changes(node):
    path = Path(__file__).resolve().parents[2] / "deploy" / "ha" / node / "docker-compose.patroni.yml"
    services = yaml.safe_load(path.read_text())["services"]
    for service in ("app", "app-blue", "app-green", "communications-worker"):
        assert "belzakupki.internal:10.77.0.1" in services[service]["extra_hosts"]
