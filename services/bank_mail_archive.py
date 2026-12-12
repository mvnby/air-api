"""Append-only bank mail index. Indexing never invokes order/payment commands."""
from collections.abc import Sequence

from sqlalchemy import or_, select, update
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.ext.asyncio import AsyncSession

from models import BankMailOperation as Entry, BankReceipt, IncomingMail
from models.tenancy import TenantScope
from schemas_bank_operations import BankArchiveImportResponse
from services.bank_email_parser_service import BankEmailParserService
from services.bank_mail_operation_parser import parse_operation


class BankMailArchive:
    @staticmethod
    async def _insert(session: AsyncSession, entries: Sequence[Entry]) -> list[str | None]:
        if not entries:
            return []
        statement = insert(Entry.__table__).values([item.model_dump(exclude={"id"}) for item in entries])
        # Both the transport message ID and the normalized operation fingerprint
        # are unique. A concurrent inbox sync and IMAP poll must not roll back
        # each other's unrelated work on either conflict.
        result = await session.scalars(statement.on_conflict_do_nothing().returning(Entry.parse_error))
        return list(result)

    @classmethod
    async def record(cls, session: AsyncSession, entry: Entry) -> bool:
        return bool(await cls._insert(session, [entry]))

    @staticmethod
    def _identity(entry: Entry):
        key = Entry.fingerprint == entry.fingerprint
        if entry.message_id:
            return or_(key, Entry.message_id == entry.message_id)
        return key

    @classmethod
    async def retain_void(cls, session: AsyncSession, receipt: BankReceipt) -> None:
        """A deleted, explicitly voided receipt must not resurface through archive replay."""
        if receipt.status != "void" or receipt.operation_type != "incoming_funds":
            return
        entry = parse_operation(
            sender_email=receipt.sender_email, subject=receipt.subject, raw_body=receipt.raw_body,
            message_id=receipt.message_id, email_date=receipt.email_date or receipt.created_at,
        )
        if entry is None or entry.direction != "income":
            return
        entry.voided = True
        if not await cls.record(session, entry):
            await session.execute(update(Entry).where(
                Entry.direction == "income", cls._identity(entry),
            ).values(voided=True))

    @classmethod
    async def is_voided(cls, session: AsyncSession, entry: Entry) -> bool:
        return bool(await session.scalar(select(Entry.voided).where(
            Entry.direction == "income", Entry.voided, cls._identity(entry),
        ).limit(1)))

    @classmethod
    async def capture_incoming(cls, session: AsyncSession, mail: IncomingMail) -> None:
        if mail.account_id != "system" or mail.sender_email != BankEmailParserService.BANK_SENDER:
            return
        entry = parse_operation(
            sender_email=mail.sender_email, subject=mail.subject, raw_body=mail.body_text,
            message_id=mail.message_id, email_date=mail.received_at,
        )
        if entry is not None:
            await cls.record(session, entry)

    @classmethod
    async def import_saved(cls, session: AsyncSession, *, scope: TenantScope,
                           dry_run: bool) -> BankArchiveImportResponse:
        if not scope.is_system:
            raise PermissionError("System bank mailbox required")
        processed = created = failed = 0
        seen_keys: set[str] = set()
        seen_ids: set[str] = set()
        cursor = 0
        while True:
            batch = (await session.execute(
                select(IncomingMail.id, IncomingMail.sender_email, IncomingMail.subject, IncomingMail.message_id,
                       IncomingMail.received_at, IncomingMail.body_text)
                .where(IncomingMail.tenant_id == scope.tenant_id, IncomingMail.account_id == "system",
                       IncomingMail.sender_email == BankEmailParserService.BANK_SENDER, IncomingMail.id > cursor)
                .order_by(IncomingMail.id).limit(100)
            )).all()
            if not batch:
                break
            cursor = batch[-1].id
            entries = []
            for mail in batch:
                entry = parse_operation(
                    sender_email=mail.sender_email, subject=mail.subject, raw_body=mail.body_text,
                    message_id=mail.message_id, email_date=mail.received_at,
                )
                if entry is not None:
                    entries.append(entry)
            processed += len(entries)
            if dry_run and entries:
                existing = await session.execute(select(Entry.fingerprint, Entry.message_id).where(or_(
                    Entry.fingerprint.in_([item.fingerprint for item in entries]),
                    Entry.message_id.in_([item.message_id for item in entries if item.message_id]),
                )))
                for key, message_id in existing:
                    seen_keys.add(key)
                    if message_id:
                        seen_ids.add(message_id)
                for entry in entries:
                    if entry.fingerprint in seen_keys or entry.message_id in seen_ids:
                        continue
                    seen_keys.add(entry.fingerprint)
                    if entry.message_id:
                        seen_ids.add(entry.message_id)
                    created += 1
                    failed += int(entry.parse_error is not None)
            elif not dry_run:
                errors = await cls._insert(session, entries)
                created += len(errors)
                failed += sum(error is not None for error in errors)

        if not dry_run:
            await session.commit()
        return BankArchiveImportResponse(processed=processed, created=created, duplicates=processed - created,
                                         failed=failed, dry_run=dry_run)
