from datetime import datetime
from decimal import Decimal

import pytest

from services.bank_email_parser_service import BankEmailParserService as Bank
from services.bank_mail_operation_parser import DEBIT_PREFIX, parse_operation

BODY = """Уважаемый клиент, с Вашего банковского счета №BY00BANK010 02.11.26 01:45
списаны денежные средства в размере 1 020,05 BYN в пользу ООО "Тест", УНП 123456789
на счет №BY00BANK012. Реквизиты платежного документа: 1 № 007-А/2, назначение:
Материалы. В том числе доставка. Остаток по счету после списания составил 5 506.5 BYN."""
MAIL_DATE = datetime(2026, 11, 3)


def parse(body=BODY, **updates):
    return parse_operation(**dict(dict(
        sender_email=Bank.BANK_SENDER, subject=DEBIT_PREFIX, raw_body=body,
        message_id="<test@bank>", email_date=MAIL_DATE,
    ), **updates))


def test_debit_fields_and_deduplication_use_operation_not_transport():
    row = parse()
    assert row.direction == "expense" and row.occurred_at == datetime(2026, 11, 2, 1, 45)
    assert (row.account, row.amount, row.currency) == ("BY00BANK010", Decimal("1020.05"), "BYN")
    assert (row.counterparty, row.counterparty_unp, row.counterparty_account) == (
        'ООО "Тест"', "123456789", "BY00BANK012",
    )
    assert row.document_number == "007-А/2"
    assert row.purpose == "Материалы. В том числе доставка"
    assert row.balance_after == Decimal("5506.50")
    assert parse(BODY.replace(" ", "\xa0"), message_id="<copy@bank>").fingerprint == row.fingerprint
    assert parse(BODY.replace("5 506.5", "4 486.45")).fingerprint != row.fingerprint
    assert parse(BODY.replace("BY00BANK010", "OTHER")).fingerprint != row.fingerprint


@pytest.mark.parametrize("old,new", [
    ("02.11.26", "32.11.26"), ("1 020,05", "0"), ("1 020,05", "1.023"),
    ("1 020,05", "1 0"), ("5 506.5 BYN", "5 506.5 USD"),
    ("списаны", "поступили"), ("УНП", "ИНН"),
])
def test_bad_notification_remains_visible_without_invented_money(old, new):
    row = parse(BODY.replace(old, new))
    assert row.direction == "expense" and row.parse_error and row.occurred_at == MAIL_DATE
    assert row.amount is None and row.currency is None and row.balance_after is None
    assert "BY00" not in row.parse_error


def test_only_individual_notices_from_exact_sender_are_eligible():
    assert parse(sender_email="noreply@service.belapb.by.fake") is None
    assert parse(subject="Мини-выписка по счетам") is None
    assert parse(subject=f"Re: {DEBIT_PREFIX}") is None
    assert parse(subject=Bank.SUBJECT_PREFIX).parse_error
    assert parse(BODY.replace("BYN", "USD").replace("5 506.5", "-37")).balance_after == -37
