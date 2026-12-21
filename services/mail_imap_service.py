import asyncio
import email
import imaplib
import logging
import re
import shutil
import subprocess
import tempfile
import zipfile
from contextlib import suppress
from dataclasses import dataclass
from datetime import datetime, timedelta
from email.header import decode_header
from email.message import Message
from email.utils import parseaddr, parsedate_to_datetime
from io import BytesIO
from typing import Optional

from sqlalchemy.ext.asyncio import AsyncSession
from sqlmodel import select

from core.config import settings
from models import GlobalConfig
from services.bank_email_parser_service import BankEmailParserService
from services.bank_mail_archive import BankMailArchive
from services.bank_mail_operation_parser import direction_of, parse_operation
from services.bank_receipt_service import BankReceiptImportResult, BankReceiptService
from services.email_lead_intake_service import (
    EmailLeadAttachment,
    EmailLeadDecision,
    EmailLeadImportResult,
    EmailLeadIntakeService,
)
from services.tenant_scope_service import TenantScope

logger = logging.getLogger(__name__)


@dataclass(frozen=True)
class AttachmentTextExtraction:
    text: str = ""
    diagnostic: Optional[str] = None


class MailImapService:
    EMAIL_LEAD_LAST_IMPORT_KEY = "mail_lead_last_import_at"
    LEGACY_DOC_MAX_BYTES = 5 * 1024 * 1024
    LEGACY_DOC_TIMEOUT_SECONDS = 8
    PDF_TEXT_PAGE_LIMIT = 8
    PDF_OCR_PAGE_LIMIT = 4

    @staticmethod
    def _decode_bytes(value: bytes, charset: str | None = None) -> str:
        try:
            return value.decode(charset or "utf-8", errors="replace").replace("\x00", "\ufffd")
        except LookupError:
            # Broken sender-declared charset must not block the mailbox cursor.
            return value.decode("utf-8", errors="replace").replace("\x00", "\ufffd")

    @staticmethod
    def _decode_header_value(raw: Optional[str]) -> str:
        parts = decode_header(raw or "")
        decoded = []
        for value, charset in parts:
            if isinstance(value, bytes):
                decoded.append(MailImapService._decode_bytes(value, charset))
            else:
                decoded.append(value)
        return "".join(decoded).replace("\x00", "\ufffd").strip()

    @staticmethod
    def _extract_body(msg: Message) -> str:
        if msg.is_multipart():
            html_fallback = ""
            for part in msg.walk():
                if part.get_content_maintype() == "multipart":
                    continue
                disposition = str(part.get("Content-Disposition") or "").lower()
                if "attachment" in disposition:
                    continue
                payload = part.get_payload(decode=True)
                if payload is None:
                    continue
                charset = part.get_content_charset() or "utf-8"
                text = MailImapService._decode_bytes(payload, charset)
                if part.get_content_type() == "text/plain":
                    return text
                if part.get_content_type() == "text/html" and not html_fallback:
                    html_fallback = text
            return html_fallback

        payload = msg.get_payload(decode=True)
        if payload is None:
            return str(msg.get_payload() or "")
        return MailImapService._decode_bytes(payload, msg.get_content_charset())

    @staticmethod
    def _incoming_bodies(message: Message) -> tuple[str, str | None]:
        """Keep plain text and any exact procurement links hidden in its HTML alternative."""
        from html import escape
        from services.mail_tender_invitations import goszakupki_links

        plain = html = None
        pending = [message]
        while pending:
            part = pending.pop()
            if part.get_content_disposition() == "attachment" or part.get_filename():
                continue
            if part.get_content_maintype() == "multipart" and part.is_multipart():
                pending.extend(reversed(part.get_payload()))
                continue
            # Do not descend into attached/forwarded messages.
            content_type = part.get_content_type()
            if content_type not in {"text/plain", "text/html"}:
                continue
            raw = part.get_payload(decode=True)
            if not raw:
                continue
            if content_type == "text/plain" and plain is None:
                plain = MailImapService._decode_bytes(raw, part.get_content_charset())
            elif content_type == "text/html" and html is None:
                html = MailImapService._decode_bytes(raw, part.get_content_charset())
            if plain is not None and html is not None:
                break
        if plain is None:
            return MailImapService._strip_html(html or ""), html
        links = goszakupki_links(html) if html else ()
        return plain, "".join(f'<a href="{escape(url)}"></a>' for url in links) or None

    @staticmethod
    def _decode_filename(raw: Optional[str]) -> str:
        return MailImapService._decode_header_value(raw).strip()

    @staticmethod
    def _strip_html(raw: str) -> str:
        text = re.sub(r"<(script|style)[^>]*>.*?</\1>", " ", str(raw or ""), flags=re.IGNORECASE | re.DOTALL)
        text = re.sub(r"<[^>]+>", " ", text)
        return re.sub(r"\s+", " ", text).strip()

    @staticmethod
    def _readable_pdf_page_text(text: str) -> str:
        # Some scans have a hidden text layer where whole words are placeholders.
        placeholders = sum(len(match) for match in re.findall(r"\?{2,}|\ufffd", text))
        letters_and_digits = sum(char.isalnum() for char in text)
        return text.strip() if letters_and_digits > placeholders else ""

    @classmethod
    def _extract_pdf_text(cls, content: bytes) -> str:
        try:
            from pypdf import PdfReader

            pages = PdfReader(BytesIO(content)).pages[:cls.PDF_TEXT_PAGE_LIMIT]
        except Exception:
            page_texts = [""] * cls.PDF_OCR_PAGE_LIMIT
        else:
            page_texts = []
            for page in pages:
                try:
                    text = page.extract_text() or ""
                except Exception:
                    text = ""
                page_texts.append(cls._readable_pdf_page_text(text))

        unreadable = [index for index, text in enumerate(page_texts) if not text]
        for index in unreadable[:cls.PDF_OCR_PAGE_LIMIT]:
            page_texts[index] = cls._ocr_pdf_page(content, page_number=index + 1)
        return "\n".join(filter(None, page_texts))

    @classmethod
    def _ocr_pdf_page(cls, content: bytes, *, page_number: int) -> str:
        try:
            from pdf2image import convert_from_bytes
            import pytesseract

            images = convert_from_bytes(
                content, first_page=page_number, last_page=page_number, dpi=200, timeout=15,
            )
        except Exception:
            return ""
        if not images:
            return ""

        with images[0] as image:
            for language in ("rus+eng", None):
                try:
                    text = pytesseract.image_to_string(image, lang=language, timeout=20)
                    return cls._readable_pdf_page_text(text)
                except Exception:
                    continue
        return ""

    @staticmethod
    def _extract_docx_text(content: bytes) -> str:
        try:
            with zipfile.ZipFile(BytesIO(content)) as archive:
                xml = archive.read("word/document.xml").decode("utf-8", errors="replace")
        except Exception:
            return ""
        xml = re.sub(r"</w:p>", "\n", xml)
        text = re.sub(r"<[^>]+>", " ", xml)
        return re.sub(r"[ \t]+", " ", text).strip()

    @staticmethod
    def _decode_extracted_bytes(content: bytes) -> str:
        for encoding in ("utf-8", "cp1251", "cp866"):
            try:
                return content.decode(encoding)
            except UnicodeDecodeError:
                continue
        return content.decode("utf-8", errors="replace")

    @staticmethod
    def _extract_legacy_doc_text(content: bytes, *, max_chars: int = 4000) -> AttachmentTextExtraction:
        if len(content) > MailImapService.LEGACY_DOC_MAX_BYTES:
            size_mb = MailImapService.LEGACY_DOC_MAX_BYTES // (1024 * 1024)
            return AttachmentTextExtraction(diagnostic=f"legacy .doc не распознан: размер вложения больше {size_mb} МБ")

        antiword_path = shutil.which("antiword")
        if not antiword_path:
            return AttachmentTextExtraction(diagnostic="legacy .doc не распознан: antiword не установлен в runtime")

        try:
            with tempfile.NamedTemporaryFile(suffix=".doc") as tmp:
                tmp.write(content)
                tmp.flush()
                completed = subprocess.run(
                    [antiword_path, tmp.name],
                    capture_output=True,
                    timeout=MailImapService.LEGACY_DOC_TIMEOUT_SECONDS,
                    check=False,
                )
        except subprocess.TimeoutExpired:
            return AttachmentTextExtraction(diagnostic="legacy .doc не распознан: истекло время обработки antiword")
        except OSError as exc:
            detail = str(exc).strip()
            return AttachmentTextExtraction(diagnostic=f"legacy .doc не распознан: ошибка запуска antiword ({detail})")

        if completed.returncode != 0:
            detail = MailImapService._decode_extracted_bytes(completed.stderr or b"").strip()
            suffix = f": {detail[:180]}" if detail else ""
            return AttachmentTextExtraction(diagnostic=f"legacy .doc не распознан: antiword вернул код {completed.returncode}{suffix}")

        text = MailImapService._decode_extracted_bytes(completed.stdout or b"")
        text = re.sub(r"\s+", " ", text).strip()[:max_chars].strip()
        if not text:
            return AttachmentTextExtraction(diagnostic="legacy .doc не распознан: antiword не извлек текст")
        return AttachmentTextExtraction(text=text)

    @staticmethod
    def _extract_attachment_text_result(
        filename: str,
        content_type: str,
        content: bytes,
        *,
        max_chars: int = 4000,
    ) -> AttachmentTextExtraction:
        lower_name = filename.lower()
        content_type = str(content_type or "").lower()
        text = ""
        if content_type.startswith("text/") or lower_name.endswith((".txt", ".csv")):
            text = content.decode("utf-8", errors="replace")
        elif content_type == "text/html" or lower_name.endswith((".html", ".htm")):
            text = MailImapService._strip_html(content.decode("utf-8", errors="replace"))
        elif content_type == "application/pdf" or lower_name.endswith(".pdf"):
            text = MailImapService._extract_pdf_text(content)
        elif (
            content_type == "application/vnd.openxmlformats-officedocument.wordprocessingml.document"
            or lower_name.endswith(".docx")
        ):
            text = MailImapService._extract_docx_text(content)
        elif content_type in {"application/msword", "application/vnd.ms-word"} or lower_name.endswith(".doc"):
            return MailImapService._extract_legacy_doc_text(content, max_chars=max_chars)
        elif lower_name.endswith(".rtf"):
            text = content.decode("utf-8", errors="replace")
            text = re.sub(r"\\'[0-9a-fA-F]{2}", " ", text)
            text = re.sub(r"[{}\\][a-zA-Z0-9*'-]+ ?", " ", text)
        text = re.sub(r"\s+", " ", text).strip()
        return AttachmentTextExtraction(text=text[:max_chars].strip())

    @staticmethod
    def _extract_attachment_text(filename: str, content_type: str, content: bytes, *, max_chars: int = 4000) -> str:
        return MailImapService._extract_attachment_text_result(
            filename=filename,
            content_type=content_type,
            content=content,
            max_chars=max_chars,
        ).text

    @staticmethod
    def _extract_attachment_texts(msg: Message) -> list[str]:
        texts: list[str] = []
        for part in msg.walk() if msg.is_multipart() else []:
            if part.get_content_maintype() == "multipart":
                continue
            filename = MailImapService._decode_filename(part.get_filename())
            disposition = str(part.get("Content-Disposition") or "").lower()
            if not filename and "attachment" not in disposition:
                continue
            payload = part.get_payload(decode=True)
            if not payload:
                continue
            extraction = MailImapService._extract_attachment_text_result(
                filename=filename or "attachment",
                content_type=part.get_content_type(),
                content=payload,
            )
            if extraction.text:
                texts.append(f"Вложение {filename or 'attachment'}:\n{extraction.text}")
            elif extraction.diagnostic:
                texts.append(f"Вложение {filename or 'attachment'}: {extraction.diagnostic}")
            elif filename:
                texts.append(f"Вложение {filename}: текст не извлечен")
        return texts

    @staticmethod
    def _extract_original_attachments(msg: Message) -> tuple[EmailLeadAttachment, ...]:
        """Keep the MIME parts that were sent as files, without transforming them."""
        attachments: list[EmailLeadAttachment] = []
        for part in msg.walk() if msg.is_multipart() else []:
            if part.get_content_maintype() == "multipart":
                continue
            filename = MailImapService._decode_filename(part.get_filename())
            disposition = str(part.get("Content-Disposition") or "").lower()
            if not filename and "attachment" not in disposition:
                continue
            content = part.get_payload(decode=True)
            if not content:
                continue
            attachments.append(
                EmailLeadAttachment(
                    filename=filename or "attachment",
                    content_type=part.get_content_type(),
                    content=content,
                )
            )
        return tuple(attachments)

    @staticmethod
    def _connect() -> imaplib.IMAP4:
        if not settings.MAIL_IMAP_USERNAME or not settings.MAIL_IMAP_PASSWORD:
            raise RuntimeError("IMAP credentials are not configured")
        timeout = max(3, int(settings.MAIL_IMAP_TIMEOUT_SECONDS or 12))
        if settings.MAIL_IMAP_USE_SSL:
            client: imaplib.IMAP4 = imaplib.IMAP4_SSL(
                settings.MAIL_IMAP_HOST,
                settings.MAIL_IMAP_PORT,
                timeout=timeout,
            )
        else:
            client = imaplib.IMAP4(settings.MAIL_IMAP_HOST, settings.MAIL_IMAP_PORT, timeout=timeout)
        try:
            client.login(settings.MAIL_IMAP_USERNAME, settings.MAIL_IMAP_PASSWORD)
        except Exception:
            with suppress(OSError):
                client.shutdown()
            raise
        return client

    @staticmethod
    async def _connect_async() -> imaplib.IMAP4:
        try:
            return await asyncio.to_thread(MailImapService._connect)
        except (imaplib.IMAP4.abort, ConnectionError, TimeoutError) as exc:
            logger.warning("IMAP_CONNECT_RETRY error=%s", type(exc).__name__)
            await asyncio.sleep(1)
            return await asyncio.to_thread(MailImapService._connect)

    @staticmethod
    async def _imap_call(method, *args, **kwargs):
        return await asyncio.to_thread(method, *args, **kwargs)

    @staticmethod
    async def _close_async(client: imaplib.IMAP4) -> None:
        try:
            await MailImapService._imap_call(client.close)
        except Exception:
            pass
        try:
            await MailImapService._imap_call(client.logout)
        except Exception:
            pass

    @staticmethod
    def _normalize_datetime(value: datetime) -> datetime:
        if value.tzinfo is not None:
            return value.astimezone().replace(tzinfo=None)
        return value

    @staticmethod
    def _parse_email_date(raw: Optional[str]) -> Optional[datetime]:
        if not raw:
            return None
        try:
            parsed = parsedate_to_datetime(raw)
        except (TypeError, ValueError):
            return None
        return MailImapService._normalize_datetime(parsed)

    @staticmethod
    def _parse_iso_datetime(raw: Optional[str]) -> Optional[datetime]:
        if not raw:
            return None
        try:
            parsed = datetime.fromisoformat(str(raw).replace("Z", "+00:00"))
        except ValueError:
            return None
        return MailImapService._normalize_datetime(parsed)

    @staticmethod
    def _imap_since_date(value: datetime) -> str:
        return value.strftime("%d-%b-%Y")

    @staticmethod
    async def _get_global_config_value(session: AsyncSession, key: str) -> Optional[str]:
        result = await session.execute(select(GlobalConfig).where(GlobalConfig.key == key))
        cfg = result.scalar_one_or_none()
        return cfg.value if cfg and cfg.value is not None else None

    @staticmethod
    async def _set_global_config_value(session: AsyncSession, key: str, value: str, description: str) -> None:
        result = await session.execute(select(GlobalConfig).where(GlobalConfig.key == key))
        cfg = result.scalar_one_or_none()
        if cfg is None:
            cfg = GlobalConfig(key=key, value=value, description=description)
        else:
            cfg.value = value
            cfg.description = description
            cfg.updated_at = datetime.now()
        session.add(cfg)
        await session.commit()

    @staticmethod
    async def _email_lead_scan_since(session: AsyncSession) -> datetime:
        stored = await MailImapService._get_global_config_value(session, MailImapService.EMAIL_LEAD_LAST_IMPORT_KEY)
        parsed = MailImapService._parse_iso_datetime(stored)
        if parsed:
            return parsed
        days = max(1, int(settings.MAIL_IMAP_LEAD_INITIAL_LOOKBACK_DAYS or 5))
        return datetime.now() - timedelta(days=days)

    @staticmethod
    async def import_bank_receipts(session: AsyncSession, *, limit: int = 50) -> BankReceiptImportResult:
        result = BankReceiptImportResult()
        client = await MailImapService._connect_async()
        try:
            await MailImapService._imap_call(
                client.select,
                settings.MAIL_IMAP_BANK_FOLDER or "INBOX",
                readonly=not bool(settings.MAIL_IMAP_PROCESSED_FOLDER),
            )
            status, payload = await MailImapService._imap_call(
                client.search,
                None,
                "FROM",
                f'"{BankEmailParserService.BANK_SENDER}"',
            )
            if status != "OK":
                raise RuntimeError("IMAP search failed")

            message_ids = list(reversed((payload[0] or b"").split()))[: max(1, int(limit or 50))]
            for imap_id in reversed(message_ids):
                result.processed += 1
                status, message_data = await MailImapService._imap_call(client.fetch, imap_id, "(BODY.PEEK[])")
                if status != "OK" or not message_data:
                    result.failed += 1
                    continue

                raw_email = next((item[1] for item in message_data if isinstance(item, tuple)), None)
                if not raw_email:
                    result.failed += 1
                    continue

                msg = await asyncio.to_thread(email.message_from_bytes, raw_email)
                subject = MailImapService._decode_header_value(msg.get("Subject"))
                sender_email = parseaddr(MailImapService._decode_header_value(msg.get("From")))[1].lower()
                if direction_of(sender_email, subject) is None:
                    continue
                raw_body = await asyncio.to_thread(MailImapService._extract_body, msg)
                if not any(part.get_content_type() == "text/plain" and not part.get_filename() for part in msg.walk()):
                    raw_body = MailImapService._strip_html(raw_body)
                operation = parse_operation(
                    sender_email=sender_email, subject=subject, raw_body=raw_body, message_id=msg.get("Message-ID"),
                    email_date=MailImapService._parse_email_date(msg.get("Date")),
                )
                if operation is None:
                    continue
                indexed = await BankMailArchive.record(session, operation)
                result.journal_created += int(indexed)
                if operation.direction == "expense":
                    result.expenses += int(indexed and not operation.parse_error)
                    result.failed += int(indexed and bool(operation.parse_error))
                    result.duplicates += int(not indexed)
                    await session.commit()
                    continue
                if not indexed and await BankMailArchive.is_voided(session, operation):
                    # The payment command must not recreate a removed void.
                    result.duplicates += 1
                    await session.commit()
                    continue
                receipt, created = await BankReceiptService.process_email(
                    session,
                    sender_email=sender_email,
                    subject=subject,
                    raw_body=raw_body,
                    message_id=msg.get("Message-ID"),
                    email_date_raw=msg.get("Date"),
                )
                if created:
                    result.created += 1
                else:
                    # A receipt imported before the journal was introduced
                    # can have a newly inserted index row.
                    await session.commit()
                    result.duplicates += 1
                if receipt.id is not None:
                    result.receipt_ids.append(int(receipt.id))
                    if created:
                        result.created_receipt_ids.append(int(receipt.id))
                if created and settings.MAIL_IMAP_PROCESSED_FOLDER:
                    await MailImapService._imap_call(client.copy, imap_id, settings.MAIL_IMAP_PROCESSED_FOLDER)
                    await MailImapService._imap_call(client.store, imap_id, "+FLAGS", "\\Deleted")

            if settings.MAIL_IMAP_PROCESSED_FOLDER:
                await MailImapService._imap_call(client.expunge)
            return result
        finally:
            await MailImapService._close_async(client)

    @staticmethod
    async def import_email_leads(
        session: AsyncSession,
        *,
        tenant_scope: TenantScope,
        dry_run: bool = False,
        lookback_days: Optional[int] = None,
    ) -> EmailLeadImportResult:
        result = EmailLeadImportResult()
        scan_started_at = datetime.now()
        if lookback_days is not None:
            scan_since = scan_started_at - timedelta(days=max(1, min(30, int(lookback_days))))
        else:
            scan_since = await MailImapService._email_lead_scan_since(session)
        result.scanned_since = scan_since.isoformat(timespec="seconds")
        client = await MailImapService._connect_async()
        try:
            processed_folder = settings.MAIL_IMAP_LEAD_PROCESSED_FOLDER or ""
            await MailImapService._imap_call(
                client.select,
                settings.MAIL_IMAP_LEAD_FOLDER or "INBOX",
                readonly=not bool(processed_folder),
            )
            status, payload = await MailImapService._imap_call(
                client.search,
                None,
                "SINCE",
                # IMAP calendar dates use the server's timezone. Overlap a day,
                # then compare the precise delivery timestamp below.
                MailImapService._imap_since_date(scan_since - timedelta(days=1)),
            )
            if status != "OK":
                raise RuntimeError("IMAP search failed")

            message_ids = list(reversed((payload[0] or b"").split()))
            for imap_id in reversed(message_ids):
                status, message_data = await MailImapService._imap_call(client.fetch, imap_id, "(RFC822 INTERNALDATE)")
                if status != "OK" or not message_data:
                    result.failed += 1
                    continue

                raw_email = next((item[1] for item in message_data if isinstance(item, tuple)), None)
                if not raw_email:
                    result.failed += 1
                    continue

                msg = email.message_from_bytes(raw_email)
                # imaplib separates literals from response metadata. Depending on
                # server attribute order, INTERNALDATE can follow the RFC822
                # literal in a standalone bytes fragment. Never inspect tuple[1]
                # here: email content may itself contain INTERNALDATE-like text.
                metadata = b" ".join(
                    item if isinstance(item, bytes) else item[0]
                    for item in message_data
                    if isinstance(item, bytes)
                    or (isinstance(item, tuple) and item and isinstance(item[0], bytes))
                )
                delivered_match = re.search(rb'INTERNALDATE "([^"]+)"', metadata, flags=re.IGNORECASE)
                delivered_at = MailImapService._parse_email_date(
                    delivered_match.group(1).decode("ascii", errors="replace") if delivered_match else None,
                )
                # Sender Date can predate actual delivery by days. Missing server
                # metadata is replayed safely through message-id deduplication.
                # INTERNALDATE has second precision; replay equality so delivery
                # in the scan-start second remains reachable on the next run.
                if delivered_at and delivered_at < scan_since:
                    continue
                incoming = None
                if not dry_run:
                    from services.incoming_mail_service import IncomingMailService

                    incoming = await IncomingMailService.capture(
                        session, tenant_scope=tenant_scope, message=msg, raw_email=raw_email,
                    )
                result.processed += 1
                subject = MailImapService._decode_header_value(msg.get("Subject"))
                sender_name, sender_email = parseaddr(MailImapService._decode_header_value(msg.get("From")))
                sender_email = sender_email.lower()
                raw_body = await asyncio.to_thread(MailImapService._extract_body, msg)
                attachment_texts = await asyncio.to_thread(MailImapService._extract_attachment_texts, msg)
                original_attachments = await asyncio.to_thread(MailImapService._extract_original_attachments, msg)
                if attachment_texts:
                    raw_body = f"{raw_body}\n\nТекст вложений:\n" + "\n\n".join(attachment_texts)
                attachment_diagnostics = [item for item in attachment_texts if "legacy .doc не распознан" in item]

                try:
                    outcome = await EmailLeadIntakeService.process_email(
                        session,
                        sender_email=sender_email,
                        sender_name=sender_name,
                        subject=subject,
                        raw_body=raw_body,
                        message_id=msg.get("Message-ID"),
                        email_date_raw=msg.get("Date"),
                        attachments=original_attachments,
                        attachment_texts=tuple(attachment_texts),
                        dry_run=dry_run,
                        tenant_scope=tenant_scope,
                    )
                    if incoming is not None and outcome.order_id is not None:
                        from services.tenant_entity_access_service import TenantEntityAccessService

                        linked_order = await TenantEntityAccessService.get_order(
                            session, outcome.order_id, tenant_scope=tenant_scope,
                        )
                        if linked_order is not None:
                            incoming.order_id = linked_order.id
                            incoming.customer_id = linked_order.customer_id
                            session.add(incoming)
                except Exception as exc:
                    # Do not log message content or exception strings: DB/API
                    # errors can contain the original email or credentials.
                    logger.warning("Email lead processing failed error_type=%s", type(exc).__name__)
                    if not session.is_active:
                        await session.rollback()
                    result.failed += 1
                    result.decisions.append(
                        EmailLeadDecision(
                            status="failed",
                            sender_email=sender_email,
                            subject=subject,
                            reason="processing_error",
                        )
                    )
                    continue

                if outcome.is_candidate:
                    result.candidates += 1
                if outcome.is_candidate or (dry_run and outcome.status == "filtered"):
                    decision_reason = outcome.reason
                    if dry_run and outcome.status == "filtered" and attachment_diagnostics:
                        decision_reason = "; ".join(attachment_diagnostics)[:300]
                    result.decisions.append(
                        EmailLeadDecision(
                            status=outcome.status,
                            sender_email=sender_email,
                            subject=subject,
                            reason=decision_reason,
                            lead_id=outcome.lead_id,
                            order_id=outcome.order_id,
                        )
                    )
                if outcome.used_ai:
                    result.ai_checked += 1

                if outcome.status == "would_create":
                    result.would_create += 1
                elif outcome.status == "created":
                    result.created += 1
                    if outcome.order_id is not None:
                        result.order_ids.append(outcome.order_id)
                        result.created_order_ids.append(outcome.order_id)
                    if outcome.lead_id is not None:
                        result.lead_ids.append(outcome.lead_id)
                        result.created_lead_ids.append(outcome.lead_id)
                    if processed_folder:
                        await MailImapService._imap_call(client.copy, imap_id, processed_folder)
                        await MailImapService._imap_call(client.store, imap_id, "+FLAGS", "\\Deleted")
                elif outcome.status == "duplicate":
                    result.duplicates += 1
                    if outcome.order_id is not None:
                        result.order_ids.append(outcome.order_id)
                    if outcome.lead_id is not None:
                        result.lead_ids.append(outcome.lead_id)
                elif outcome.status == "rejected":
                    result.rejected += 1

            if processed_folder:
                await MailImapService._imap_call(client.expunge)
            if not dry_run and not result.failed:
                last_import_at = scan_started_at.isoformat(timespec="seconds")
                await MailImapService._set_global_config_value(
                    session,
                    MailImapService.EMAIL_LEAD_LAST_IMPORT_KEY,
                    last_import_at,
                    "Дата и время последней успешной проверки входящей почты на email-лиды.",
                )
                result.last_import_at = last_import_at
            elif not dry_run:
                # Keep captured mail visible, but retry every failed delivery
                # from the previous checkpoint on the next scan.
                await session.commit()
            return result
        finally:
            await MailImapService._close_async(client)

    @staticmethod
    async def sync_mailbox(session: AsyncSession, *, tenant_scope: TenantScope, limit: int = 50) -> dict:
        from services.mailbox_sync_service import MailboxSyncService
        return await MailboxSyncService.sync(session, tenant_scope=tenant_scope, limit=limit)
