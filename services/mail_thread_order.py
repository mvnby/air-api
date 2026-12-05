"""Resolve order context only from exact RFC parents in the same mailbox."""

from sqlalchemy import String, cast, func, literal, select, true, union_all
from sqlalchemy.orm import aliased

from models import OutgoingEmail
from models.incoming_mail import IncomingMail


def thread_orders(session, tenant_id: int, account_id: str, *, inbox_ids: list[int] | None = None):
    """Map unlinked incoming IDs to a single known order, without mutating historic mail."""
    postgres = session.get_bind().dialect.name == "postgresql"
    sender = OutgoingEmail.from_email
    domain = func.split_part(sender, "@", 2) if postgres else func.substr(sender, func.instr(sender, "@") + 1)
    sent_id = (literal("<kitlane-") + cast(OutgoingEmail.id, String) + "-" +
               OutgoingEmail.send_token + "@" + cast(domain, String) + ">")
    linked = aliased(IncomingMail)
    anchors = union_all(
        select(sent_id.label("message_id"), OutgoingEmail.order_id.label("order_id")).where(
            OutgoingEmail.tenant_id == tenant_id, OutgoingEmail.account_id == account_id,
            OutgoingEmail.status == "sent", OutgoingEmail.order_id.is_not(None),
            OutgoingEmail.send_token.is_not(None), sender.is_not(None)),
        select(linked.message_id, linked.order_id).where(
            linked.tenant_id == tenant_id, linked.account_id == account_id,
            linked.order_id.is_not(None), linked.message_id.is_not(None)),
    ).subquery()
    # Both supported databases store a JSON array. Compare individual IDs exactly.
    elements = (func.json_array_elements_text(IncomingMail.references) if postgres
                else func.json_each(IncomingMail.references)).table_valued("value")
    if postgres:
        elements = elements.render_derived()
    filters = [IncomingMail.tenant_id == tenant_id, IncomingMail.account_id == account_id,
               IncomingMail.order_id.is_(None)]
    if inbox_ids is not None:
        filters.append(IncomingMail.id.in_(inbox_ids))
    # Expand references once into a relation so a list request can join mailbox
    # anchors in bulk, instead of scanning every anchor per historical message.
    parents = union_all(
        select(IncomingMail.id.label("inbox_id"), IncomingMail.in_reply_to.label("parent"))
        .where(*filters, IncomingMail.in_reply_to.is_not(None)),
        select(IncomingMail.id, elements.c.value).select_from(IncomingMail).join(elements, true())
        .where(*filters),
    ).subquery()
    return (select(parents.c.inbox_id, func.min(anchors.c.order_id).label("order_id"))
            .select_from(parents).join(anchors, anchors.c.message_id == parents.c.parent)
            .group_by(parents.c.inbox_id)
            .having(func.count(func.distinct(anchors.c.order_id)) == 1))
