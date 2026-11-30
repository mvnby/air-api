"""Bind offer metadata to private mail bytes and reconcile generated wording."""

from hashlib import sha256

from modules.documents.application.offer_files import read_offer_file
from modules.documents.domain.offer_terms import OFFER_BLOCKS
from services.mail_workspace_access import MailStateConflictError


async def load_mail_offer(session, actor, row, document_id, revision):
    document, content, filename, mime_type, is_preview = await read_offer_file(
        session, actor.tenant_scope, document_id, revision, "pdf",
    )
    meta = document.render_snapshot.get("meta") or {}
    if row.order_id != document.order_id or (row.customer_id is not None and row.customer_id != meta.get("customer_id")):
        raise MailStateConflictError("Выберите письму тот же заказ и клиента, что в сохранённой редакции КП")
    if not meta.get("offer_terms"):
        raise MailStateConflictError("Выберите редакцию КП с сохранёнными блоками условий")
    return content, filename, mime_type, {
        "document_id": document.id, "document_revision": revision, "document_type": "offer",
        "proposal_id": document.proposal_id, "is_document_preview": is_preview,
        "offer_conditions": {name: meta["offer_terms"][name]["text"] for name in OFFER_BLOCKS},
    }


def _body(texts):
    return "\n\n".join(["Здравствуйте!", "Во вложении коммерческое предложение.",
        *(value for value in texts.values() if value)])


def _body_hash(text):
    return sha256((text or "").encode()).hexdigest()


def apply_offer_body(row, metadata, replaced):
    previous = (replaced.source_metadata if replaced else {}) or {}
    texts = metadata["offer_conditions"]
    before = previous.get("offer_conditions") or {}
    metadata["changed_conditions"] = [name for name in OFFER_BLOCKS if texts.get(name) != before.get(name)]
    if row.body_html is None and (not (row.body_text or "").strip()
            or _body_hash(row.body_text) == previous.get("generated_offer_body_hash")):
        row.body_text = _body(texts)
        metadata["generated_offer_body_hash"] = _body_hash(row.body_text)


def offer_body_review(row, snapshots):
    item = next((item for item in reversed(snapshots) if (item.source_metadata or {}).get("offer_conditions")), None)
    if item is None:
        return None
    metadata = item.source_metadata
    suggested = _body(metadata["offer_conditions"])
    return {"attachment_id": item.id, "document_id": metadata["document_id"],
        "document_revision": metadata["document_revision"], "suggested_body_text": suggested,
        "changed_conditions": metadata.get("changed_conditions", []),
        "requires_review": row.body_html is not None or row.body_text != suggested}
