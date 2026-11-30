"""Plan or activate a reviewed private DOCX version for one existing B2B offer template."""

import argparse
import asyncio
import json
import sys
from hashlib import sha256

from sqlmodel import select

from core.database import async_session_maker
from models import DocumentTemplate, DocumentTemplateVersion, Storefront
from models.tenancy import TenantScope
from modules.documents.application.native_template_discovery import discover_native_placeholder_contract
from modules.documents.application.offer_snapshot import require_offer_blocks
from modules.documents.application.template_versions import MAX_NATIVE_TEMPLATE_BYTES, NativeTemplateVersionService
from modules.documents.infrastructure.renderers import NativeDocxRenderer
from modules.documents.infrastructure.renderers.contracts import DocumentTemplateVersion as RenderVersion
from modules.documents.infrastructure.template_source_storage import PrivateTemplateSourceStorage
from services.private_attachment_storage_service import get_private_attachment_storage


async def publish(args, content):
    digest = sha256(content).hexdigest()
    if digest != args.reviewed_sha256:
        raise ValueError("Private DOCX differs from the reviewed SHA-256")
    contract = discover_native_placeholder_contract(content)
    probe = DocumentTemplateVersion(placeholder_schema=contract.as_persisted_schema())
    require_offer_blocks(probe)
    checked = NativeDocxRenderer().validate(RenderVersion(template_key="service-offer", version=1,
        source=content, field_catalog=contract.field_catalog, condition_catalog=contract.condition_catalog,
        table_blocks=contract.table_blocks))
    if not checked.is_valid:
        raise ValueError("Invalid native offer template: " + ", ".join(item.code for item in checked.issues))

    async with async_session_maker() as session:
        storefront = await session.get(Storefront, args.storefront_id)
        if storefront is None or storefront.tenant_id != args.tenant_id or storefront.status != "active":
            raise ValueError("Active storefront for the selected tenant is required")
        scope = TenantScope(tenant_id=args.tenant_id, storefront_id=args.storefront_id)
        statement = select(DocumentTemplate).where(DocumentTemplate.id == args.template_id,
            DocumentTemplate.tenant_id == args.tenant_id, DocumentTemplate.legal_entity_id == args.legal_entity_id,
            DocumentTemplate.doc_type == "offer", DocumentTemplate.is_active.is_(True))
        if args.apply:
            await NativeTemplateVersionService._lock_template(session, args.tenant_id, args.template_id)
            statement = statement.with_for_update()
        template = (await session.execute(statement)).scalar_one_or_none()
        if template is None:
            raise ValueError("Active offer template does not match the specified seller")
        active = (await session.execute(select(DocumentTemplateVersion).where(
            DocumentTemplateVersion.template_id == template.id, DocumentTemplateVersion.status == "active",
        ))).scalar_one()
        result = {"template_id": template.id, "active_version_id": active.id,
                  "active_sha256": active.checksum_sha256, "reviewed_sha256": digest}
        if active.checksum_sha256 == digest:
            return {**result, "action": "keep"}
        if active.id != args.expected_active_version_id:
            raise ValueError("The active version changed. Review the current version before activation")
        if not args.apply:
            return {**result, "action": "upload_and_activate"}
        storage = PrivateTemplateSourceStorage(get_private_attachment_storage())
        new_version = await NativeTemplateVersionService.upload_native_docx_version(session,
            tenant_scope=scope, legal_entity_id=args.legal_entity_id, template_id=template.id,
            filename="B2B — Коммерческое предложение — условия КП.docx", content=content,
            placeholder_contract=contract, storage=storage, change_note="Самостоятельные условия КП, работы и поставка, проверенная вёрстка A4", commit=False)
        await NativeTemplateVersionService.activate_version(session, tenant_scope=scope,
            legal_entity_id=args.legal_entity_id, template_id=template.id, version_id=new_version.id,
            expected_active_version_id=active.id)
        return {**result, "action": "activated", "version_id": new_version.id}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    for name in ("tenant-id", "storefront-id", "legal-entity-id", "template-id", "expected-active-version-id"):
        parser.add_argument("--" + name, type=int, required=True)
    parser.add_argument("--reviewed-sha256", required=True)
    parser.add_argument("--apply", action="store_true")
    args = parser.parse_args()
    content = sys.stdin.buffer.read(MAX_NATIVE_TEMPLATE_BYTES + 1)
    if not content or len(content) > MAX_NATIVE_TEMPLATE_BYTES:
        parser.error("Supply the private DOCX (up to 5 MB) on stdin")
    print(json.dumps(asyncio.run(publish(args, content)), ensure_ascii=False))


if __name__ == "__main__":
    main()
