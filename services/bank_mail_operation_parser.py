"""Recognize individual Belagroprombank movements, never daily summaries."""
import hashlib
import re
from datetime import datetime
from decimal import Decimal

from models import BankMailOperation
from services.bank_email_parser_service import BankEmailParseError, BankEmailParserService as Bank

DEBIT_PREFIX = "Списание средств со счета"
_DEBIT = re.compile(
    r"банковского сч[её]та\s*№\s*(?P<account>[A-Z0-9]+)\s+"
    r"(?P<time>\d{2}\.\d{2}\.\d{2,4}\s+\d{2}:\d{2})\s+"
    r"списаны денежные средства в размере\s+(?P<amount>[\d ]+(?:[.,]\d+)?)\s+"
    r"(?P<currency>[A-Z]{3})\s+в пользу\s+(?P<party>.+?),\s+УНП\s+(?P<unp>\d+)\s+"
    r"на сч[её]т\s*№\s*(?P<recipient>[A-Z0-9]+)\.",
    re.IGNORECASE,
)
_DETAILS = re.compile(
    r"Реквизиты плат[её]жного документа:\s*(?P<document>.+?),\s+назначение:\s*"
    r"(?P<purpose>.+?)\.\s+Остаток по сч[её]ту после списания (?:составил|составляет)\s+"
    r"(?P<balance>-?[\d ]+(?:[.,]\d+)?)\s+(?P<currency>[A-Z]{3})\.",
    re.IGNORECASE,
)


def direction_of(sender_email: str, subject: str) -> str | None:
    if Bank.is_bank_credit_email(sender_email, subject):
        return "income"
    if (str(sender_email or "").strip().lower() == Bank.BANK_SENDER
            and str(subject or "").strip().replace("ё", "е").startswith(DEBIT_PREFIX)):
        return "expense"
    return None


def _expense(text: str) -> dict:
    header = _DEBIT.search(text)
    details = _DETAILS.search(text, header.end()) if header else None
    if not header or not details or header["currency"].upper() != details["currency"].upper():
        raise BankEmailParseError("Invalid debit notification")
    when = Bank.parse_local_datetime(header["time"])
    amount = Bank.money_decimal(header["amount"])
    balance = Bank.money_decimal(details["balance"])
    if amount <= 0:
        raise BankEmailParseError("Invalid debit amount")
    number = re.search(r"№\s*([\w/-]+)", details["document"])
    # The same notification can be delivered with a different Message-ID.
    # Include the running balance to preserve equal payments in the same minute.
    identity = "|".join((
        "expense", header["account"], when.isoformat(), header["currency"], f"{amount:.2f}",
        header["unp"], header["recipient"], details["document"], details["purpose"], f"{balance:.2f}",
    ))
    return dict(
        direction="expense", occurred_at=when, account=header["account"], amount=amount,
        currency=header["currency"].upper(), counterparty=header["party"], counterparty_unp=header["unp"],
        counterparty_account=header["recipient"], document_number=number[1] if number else None,
        purpose=details["purpose"], balance_after=balance,
        fingerprint=hashlib.sha256(identity.casefold().encode()).hexdigest(),
    )


def parse_operation(*, sender_email: str, subject: str, raw_body: str,
                    message_id: str | None, email_date: datetime | None) -> BankMailOperation | None:
    direction = direction_of(sender_email, subject)
    if direction is None:
        return None
    message_id = (message_id or "").strip() or None
    try:
        if direction == "expense":
            fields = _expense(Bank.normalize_text(raw_body))
        else:
            credit = Bank.parse(sender_email=sender_email, subject=subject, raw_body=raw_body, message_id=message_id)
            # Keep the existing order matching key unchanged. It omits the
            # settlement accounts, currency and resulting balance.
            identity = "|".join((
                credit.fingerprint, credit.our_account, credit.currency.value,
                credit.payer_account, f"{credit.account_balance_after:.2f}",
            ))
            fields = dict(
                direction="income", occurred_at=credit.received_at, account=credit.our_account,
                amount=Decimal(str(credit.amount)), currency=credit.currency.value,
                counterparty=credit.payer_name, counterparty_unp=credit.payer_unp,
                counterparty_account=credit.payer_account, document_number=credit.payment_document_number,
                purpose=credit.payment_purpose, balance_after=Decimal(str(credit.account_balance_after)),
                fingerprint=hashlib.sha256(identity.encode()).hexdigest(),
                receipt_fingerprint=credit.fingerprint,
            )
    except BankEmailParseError:
        fields = dict(
            direction=direction, occurred_at=email_date or datetime.now(),
            fingerprint=Bank.build_fingerprint(
                sender_email=sender_email, subject=subject, received_at=None, amount=None,
                payer_unp=None, payment_document_number=None, payment_purpose=None, raw_body=raw_body,
            ),
            parse_error="Не удалось разобрать уведомление банка. Проверьте исходное письмо.",
        )
        if direction == "income":
            fields["receipt_fingerprint"] = fields["fingerprint"]
    return BankMailOperation(message_id=message_id, **fields)
