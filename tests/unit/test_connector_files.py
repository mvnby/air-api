"""Official fileParams shape and bounded, pinned ChatGPT photo source behavior."""
import socket
from contextlib import asynccontextmanager

import aiohttp
import pytest

from core.config import settings
from schemas_connector_maintenance import OpenAIFile
from services.connector_file_service import ConnectorFileError, ConnectorFileService, ConnectorFileUnavailable, _PinnedResolver
from services.connector_mcp_tools import TOOLS
from tests.integration.test_maintenance_observations_api import image_bytes


def file(**changes):
    return OpenAIFile(download_url=changes.pop('download_url', 'https://delivery.example/file-123?signature=secret'),
                      file_id='file-123', **changes)


def test_file_params_discovery_and_bounded_tools():
    assert len(TOOLS) == 122
    assert {
        "list_tender_inbox", "get_tender_source_preview",
        "get_mail_tender_preview", "start_mail_tender_analysis", "get_mail_tender_analysis",
        "read_tender_document_text", "analyze_tender_documents",
    } <= TOOLS.keys()
    assert {"list_document_templates", "read_document_template", "save_template_audit_report", "get_template_audit_report", "prepare_template_revision"} <= TOOLS.keys()
    assert {"create_service_order", "get_service_order_intake", "get_service_order_proposal", "edit_service_order_proposal",
            "prepare_service_order_contract", "get_service_order_contract",
            "preview_contract_payments", "update_service_order_contract",
            "get_order_equipment", "save_order_equipment", "list_order_consumer_documents"} <= TOOLS.keys()
    assert {"list_contract_amendment_bases", "prepare_contract_amendment", "get_contract_amendment"} <= TOOLS.keys()
    assert {"prepare_service_order_offer", "get_service_order_offer", "get_service_order_offer_file",
            "preview_service_order_offer_refresh", "refresh_service_order_offer", "update_service_order_offer",
            "attach_service_order_offer_to_mail", "change_incoming_customer", "change_order_customer"} <= TOOLS.keys()
    preview = TOOLS["preview_contract_payments"].definition().model_dump(by_alias=True)
    assert preview["annotations"]["readOnlyHint"]
    assert preview["_meta"]["securitySchemes"][0]["scopes"] == [
        "kitlane:read", "kitlane:contracts:drafts:write", "kitlane:orders:write",
    ]
    update = TOOLS["update_service_order_contract"].definition().model_dump(by_alias=True)
    assert not update["annotations"]["readOnlyHint"]
    assert "expected_document_revision" in update["inputSchema"]["required"]
    assert "reset_editable_copy" not in update["inputSchema"]["properties"]
    catalog = TOOLS["list_offer_term_profiles"].definition().model_dump(by_alias=True)
    assert catalog["annotations"]["readOnlyHint"] is True
    assert catalog["inputSchema"]["required"] == ["legal_entity_id"]
    assert {"prepare_order_offer", "get_order_offer", "get_order_offer_file",
            "preview_order_offer_refresh", "refresh_order_offer", "update_order_offer"} <= TOOLS.keys()
    for name in ("upload_mail_draft_attachment", "replace_mail_draft_attachment"):
        attachment = TOOLS[name].definition().model_dump(by_alias=True)
        assert attachment["_meta"]["openai/fileParams"] == ["file"]
        assert set(attachment["inputSchema"]["$defs"]["OpenAIFile"]["required"]) == {"download_url", "file_id"}
    for name in ("list_contract_amendment_bases", "prepare_contract_amendment", "get_contract_amendment"):
        tool = TOOLS[name].definition().model_dump(by_alias=True)
        assert tool['_meta']['securitySchemes'][0]['scopes'] == ['kitlane:read', 'kitlane:contracts:drafts:write']
        assert tool['annotations']['readOnlyHint'] is (name != "prepare_contract_amendment")
    definition = TOOLS['upload_maintenance_finding_photo'].definition().model_dump(by_alias=True)
    assert definition['_meta']['openai/fileParams'] == ['file']
    schema = definition['inputSchema']['$defs']['OpenAIFile']
    assert set(schema['properties']) == {'download_url', 'file_id', 'mime_type', 'file_name'}
    assert set(schema['required']) == {'download_url', 'file_id'}
    assert schema['properties']['mime_type']['type'] == 'string'
    assert schema['properties']['file_name']['type'] == 'string'
    assert definition['annotations']['readOnlyHint'] is False
    assert definition['_meta']['securitySchemes'][0]['scopes'] == ['kitlane:read', 'kitlane:maintenance:write']
    assert not {'issue_maintenance_offer', 'accept_maintenance_offer', 'resolve_maintenance_finding'} & TOOLS.keys()


@pytest.mark.parametrize('url', [
    'http://delivery.example/photo', 'https://evil.example/photo', 'https://delivery.example.evil.example/photo',
    'https://user@delivery.example/photo', 'https://delivery.example:443/photo',
    'https://delivery.example/photo#fragment', 'https://127.0.0.1/photo', 'https://[::1]/photo',
    'https://delivery.example\\@evil.example/photo', 'https://delivery.example/pho\nto',
])
def test_untrusted_urls_fail_closed(monkeypatch, url):
    monkeypatch.setattr(settings, 'CONNECTOR_CHATGPT_FILE_HOSTS', ['delivery.example'])
    with pytest.raises(ConnectorFileError):
        ConnectorFileService.validate_source(file(download_url=url))


def test_empty_operator_host_evidence_blocks_upload(monkeypatch):
    monkeypatch.setattr(settings, 'CONNECTOR_CHATGPT_FILE_HOSTS', [])
    with pytest.raises(ConnectorFileError, match='not configured') as caught:
        ConnectorFileService.validate_source(file())
    assert 'delivery hostname: delivery.example' in str(caught.value)
    assert not any(secret in str(caught.value) for secret in ('https://', 'file-123', 'signature', 'secret'))
    assert settings.CONNECTOR_CHATGPT_FILE_HOSTS == []


@pytest.mark.parametrize('host', [
    'sdmntprcentralus.oaiusercontent.com', 'sdmntprdenmarkeast.oaiusercontent.com',
    'sdmntprjapaneast.oaiusercontent.com', 'sdmntprnortheu.oaiusercontent.com',
])
def test_native_regional_file_sources_require_explicit_opt_in(monkeypatch, host):
    monkeypatch.setattr(settings, 'CONNECTOR_CHATGPT_FILE_HOSTS', [])
    source = file(download_url=f'https://{host}/private-file?signature=secret')
    monkeypatch.setattr(settings, 'CONNECTOR_OPENAI_REGIONAL_FILES_ENABLED', False)
    with pytest.raises(ConnectorFileError, match='not configured'):
        ConnectorFileService.validate_source(source)
    monkeypatch.setattr(settings, 'CONNECTOR_OPENAI_REGIONAL_FILES_ENABLED', True)
    assert ConnectorFileService.validate_source(source) == host


@pytest.mark.parametrize('url', [
    'https://oaiusercontent.com/file', 'https://web-sandbox.oaiusercontent.com/file',
    'https://sdmntpr.oaiusercontent.com/file',
    'https://sdmntprnortheu.oaiusercontent.com.evil.example/file',
    'https://evil.sdmntprnortheu.oaiusercontent.com/file',
    'https://sdmntprnortheu-oaiusercontent.com/file',
    'https://sdmntprnortheu.oaiusercontent.com:443/file',
    'https://user:secret@sdmntprnortheu.oaiusercontent.com/file',
    'https://sdmntprnortheu.oaiusercontent.com/file#secret',
    'http://sdmntprnortheu.oaiusercontent.com/file', 'https://127.0.0.1/file',
])
def test_regional_opt_in_never_allows_other_sources_or_unsafe_urls(monkeypatch, url):
    monkeypatch.setattr(settings, 'CONNECTOR_CHATGPT_FILE_HOSTS', [])
    monkeypatch.setattr(settings, 'CONNECTOR_OPENAI_REGIONAL_FILES_ENABLED', True)
    with pytest.raises(ConnectorFileError):
        ConnectorFileService.validate_source(file(download_url=url))


@pytest.mark.asyncio
async def test_regional_source_still_rejects_private_dns_before_download(monkeypatch):
    monkeypatch.setattr(settings, 'CONNECTOR_CHATGPT_FILE_HOSTS', [])
    monkeypatch.setattr(settings, 'CONNECTOR_OPENAI_REGIONAL_FILES_ENABLED', True)
    async def resolve(*args, **kwargs):
        return [(socket.AF_INET, socket.SOCK_STREAM, 6, '', ('127.0.0.1', 443))]
    monkeypatch.setattr('asyncio.BaseEventLoop.getaddrinfo', resolve)
    with pytest.raises(ConnectorFileError, match='public network'):
        await ConnectorFileService.download_attachment(file(
            download_url='https://sdmntprnortheu.oaiusercontent.com/file?signature=secret',
        ))


def test_regional_opt_in_does_not_relax_invalid_operator_configuration(monkeypatch):
    monkeypatch.setattr(settings, 'CONNECTOR_CHATGPT_FILE_HOSTS', ['*.oaiusercontent.com'])
    monkeypatch.setattr(settings, 'CONNECTOR_OPENAI_REGIONAL_FILES_ENABLED', True)
    with pytest.raises(ConnectorFileError, match='configuration is invalid'):
        ConnectorFileService.validate_source(file(
            download_url='https://sdmntprnortheu.oaiusercontent.com/file',
        ))


@pytest.mark.parametrize('url', [
    'https://user:secret@delivery.example/private?signature=secret',
    'https://delivery.example:443/private?signature=secret',
    'https://delivery.example/private#secret', 'https://127.0.0.1/private',
    'https://[::1]/private', 'https://delivery.example/private\nsecret',
    'https://délivery.example/private', 'https://localhost/private',
])
def test_unconfigured_transport_does_not_disclose_invalid_source(monkeypatch, url):
    monkeypatch.setattr(settings, 'CONNECTOR_CHATGPT_FILE_HOSTS', [])
    with pytest.raises(ConnectorFileError) as caught:
        ConnectorFileService.validate_source(file(download_url=url))
    assert str(caught.value) == 'File source must be a supported ChatGPT file'


@pytest.mark.asyncio
@pytest.mark.parametrize('address', ['127.0.0.1', '10.0.0.1', '169.254.169.254', '::1', '::ffff:127.0.0.1'])
async def test_private_dns_fails_before_fetch(monkeypatch, address):
    async def resolve(*args, **kwargs):
        return [(socket.AF_INET, socket.SOCK_STREAM, 6, '', (address, 443))]
    monkeypatch.setattr('asyncio.BaseEventLoop.getaddrinfo', resolve)
    with pytest.raises(ConnectorFileError, match='public network'):
        await ConnectorFileService.public_addresses('delivery.example')


@pytest.mark.asyncio
async def test_pinned_resolver_cannot_resolve_another_destination():
    resolver = _PinnedResolver('delivery.example', ['8.8.8.8'])
    assert (await resolver.resolve('delivery.example', 443))[0]['host'] == '8.8.8.8'
    with pytest.raises(ConnectorFileError):
        await resolver.resolve('other.example', 443)
    with pytest.raises(ConnectorFileError):
        await resolver.resolve('delivery.example', 80)


@pytest.mark.asyncio
async def test_mail_attachment_download_uses_same_pinned_bounded_transport(monkeypatch):
    monkeypatch.setattr(settings, 'CONNECTOR_CHATGPT_FILE_HOSTS', ['delivery.example'])
    content = b'%PDF-1.7\nprivate frozen specification'
    observed = []
    async def fetch(file, *, limit, accept):
        observed.append((limit, accept))
        return content, 'application/pdf'
    monkeypatch.setattr(ConnectorFileService, '_download_content', fetch)
    assert await ConnectorFileService.download_attachment(file(mime_type='application/pdf')) == content
    assert observed[0][0] <= 10 * 1024 * 1024 and observed[0][1] == '*/*'
    with pytest.raises(ConnectorFileError, match='metadata'):
        await ConnectorFileService.download_attachment(file(mime_type='application/zip'))


@pytest.mark.asyncio
@pytest.mark.parametrize('host,regional', [
    ('delivery.example', False), ('sdmntprnortheu.oaiusercontent.com', True),
])
@pytest.mark.parametrize('status,body,mime,limit,expected', [
    (200, image_bytes(), 'image/png', 1024, None),
    (302, image_bytes(), 'image/png', 1024, 'unavailable'),
    (200, b'invalid-image', 'image/png', 1024, 'valid'),
    (200, image_bytes(), 'text/plain', 1024, 'match'),
    (200, image_bytes(), 'image/png', 1, 'size'),
])
async def test_download_disallows_redirects_and_bounds_verified_content(monkeypatch, host, regional, status, body, mime, limit, expected):
    monkeypatch.setattr(settings, 'CONNECTOR_CHATGPT_FILE_HOSTS', [] if regional else [host])
    monkeypatch.setattr(settings, 'CONNECTOR_OPENAI_REGIONAL_FILES_ENABLED', regional)
    monkeypatch.setattr(settings, 'SERVICE_ATTACHMENT_MAX_SIZE_BYTES', limit)
    calls = []
    async def addresses(host):
        calls.append(host)
        return ['8.8.8.8']
    monkeypatch.setattr(ConnectorFileService, 'public_addresses', addresses)
    class Content:
        async def iter_chunked(self, size):
            yield body
    class Response:
        content = Content()
        content_length = None  # Streaming bound must work without Content-Length.
        headers = {'Content-Type': mime, 'Location': 'http://127.0.0.1/secret'}
    response = Response()
    response.status = status
    class Client:
        def __init__(self, **kwargs):
            assert kwargs['trust_env'] is False
            self.connector = kwargs['connector']
            assert self.connector._resolver.addresses == ['8.8.8.8']
            assert self.connector._resolver.host == host
        async def __aenter__(self):
            return self
        async def __aexit__(self, *args):
            await self.connector.close()
        @asynccontextmanager
        async def get(self, url, **kwargs):
            assert kwargs == {'allow_redirects': False}
            yield response
    monkeypatch.setattr('services.connector_file_service.aiohttp.ClientSession', Client)
    source = file(download_url=f'https://{host}/file-123?signature=secret')
    if expected:
        with pytest.raises(ConnectorFileError, match=expected):
            await ConnectorFileService.download(source)
    else:
        content, filename, kind = await ConnectorFileService.download(source)
        assert content == body and filename == 'file-123.png' and kind == 'image/png'
    assert calls == [host]


@pytest.mark.asyncio
@pytest.mark.parametrize('failure', [OSError('provider DNS failed'), TimeoutError('provider DNS timed out')])
async def test_transient_dns_failure_is_retryable(monkeypatch, failure):
    async def resolve(*args, **kwargs):
        raise failure
    monkeypatch.setattr('asyncio.BaseEventLoop.getaddrinfo', resolve)
    with pytest.raises(ConnectorFileUnavailable, match='retry the same file and key'):
        await ConnectorFileService.public_addresses('delivery.example')


@pytest.mark.asyncio
@pytest.mark.parametrize('failure', [
    429, 500, 503, 599,
    aiohttp.ClientConnectionError('https://delivery.example/photo?signature=secret'),
    TimeoutError('https://delivery.example/photo?signature=secret'),
])
async def test_transient_provider_failure_is_retryable_without_source_secrets(monkeypatch, failure):
    monkeypatch.setattr(settings, 'CONNECTOR_CHATGPT_FILE_HOSTS', ['delivery.example'])
    async def addresses(host):
        return ['8.8.8.8']
    monkeypatch.setattr(ConnectorFileService, 'public_addresses', addresses)
    class Client:
        def __init__(self, **kwargs):
            self.connector = kwargs['connector']
        async def __aenter__(self):
            return self
        async def __aexit__(self, *args):
            await self.connector.close()
        @asynccontextmanager
        async def get(self, url, **kwargs):
            if isinstance(failure, Exception):
                raise failure
            class Response:
                status = failure
            yield Response()
    monkeypatch.setattr('services.connector_file_service.aiohttp.ClientSession', Client)
    with pytest.raises(ConnectorFileUnavailable, match='retry the same file and key') as caught:
        await ConnectorFileService.download(file())
    assert 'signature' not in str(caught.value) and 'delivery.example' not in str(caught.value)
