"""Allocate the commercial rows already priced for printing, including net installation lines."""

import hashlib
import json
from decimal import Decimal
from dataclasses import dataclass

from modules.documents.domain.business_terms import BusinessDocumentTerms
from .value_formatters import money

CATEGORY_LABELS = {"equipment": "Оборудование", "materials": "Материалы", "work": "Работы"}
FUNDING = {"own": "собственные средства заказчика", "republican_budget": "средства республиканского бюджета"}


class BusinessDocumentContextError(ValueError):
    pass


def has_contract_payment_selection(terms):
    """Old percentage-only contracts did not opt into the new template and refresh checks."""
    return bool(terms.get("funding_source") or terms.get("payment_profile")
                or terms.get("payment_mode", "percent") != "percent"
                or any(row.get("due_event") == "after_act" for row in terms.get("payment_schedule", [])))


def payment_version(version, mode, lines):
    """Bind category previews to catalog classifications absent from the legacy order fingerprint."""
    if not version or mode != "category":
        return version
    classification = sorted((line["id"], line["category"], line["amount"]) for line in lines)
    return hashlib.sha256(json.dumps([version, classification]).encode()).hexdigest()


def funding_label(terms: BusinessDocumentTerms) -> str:
    text = (terms.funding_text or "").strip()
    if terms.funding_source == "manual":
        if not text:
            raise BusinessDocumentContextError("Введите согласованную формулировку источника финансирования")
        return text
    if text:
        raise BusinessDocumentContextError("Для своего текста выберите ручной источник финансирования")
    return FUNDING.get(terms.funding_source, "")


def payment_lines(products, services, rows):
    # installation_price is historical metadata. Only separately priced service
    # rows can add work to the total. Never re-add installation components.
    categories = {
        "complete_split_system": "equipment",
        "indoor_unit": "equipment",
        "outdoor_unit": "equipment",
        "consumable": "materials",
        "accessory": "materials",
    }
    identities = [
        (f"product:{item.id}", categories.get(getattr(item.product, "product_kind", None)))
        for item in products
    ] + [(f"service:{item.id}", "work") for item, _ in services]
    return [
        dict(id=key, title=row["line.title"], category=category, amount=row["line.amount"])
        for (key, category), row in zip(identities, rows, strict=True)
    ]


@dataclass(frozen=True)
class Allocation:
    amounts: tuple[Decimal, ...]
    remaining: Decimal
    error: str | None


def allocate(terms: BusinessDocumentTerms, total: Decimal, lines=()) -> Allocation:
    schedule = terms.payment_schedule
    total = Decimal(money(total))
    error = None
    if terms.payment_mode == "category":
        selected = {}
        amounts = []
        by_category = {}
        for index, item in enumerate(schedule):
            if item.category not in CATEGORY_LABELS or item.category in by_category:
                raise BusinessDocumentContextError("Для каждой категории нужен один этап без повторов")
            by_category[item.category] = index
            amounts.append(Decimal(0))
            for key in item.line_ids:
                if key in selected:
                    raise BusinessDocumentContextError("Строка графика выбрана дважды")
                selected[key] = item.category
        if not lines:
            error = "Для распределения по категориям обновите состав договора"
        for line in lines:
            explicit = selected.pop(line["id"], None)
            category = line["category"]
            if explicit and category and explicit != category:
                raise BusinessDocumentContextError("Категория не соответствует типу строки")
            category = category or explicit
            if category not in by_category:
                error = error or f"Укажите этап оплаты для строки «{line['title']}»"
            else:
                amounts[by_category[category]] += Decimal(line["amount"])
        if selected:
            raise BusinessDocumentContextError("Выбранная строка отсутствует в составе договора")
    elif terms.payment_mode == "fixed":
        amounts = [item.amount for item in schedule]
        if any(value is None or value != Decimal(money(value)) for value in amounts):
            raise BusinessDocumentContextError("Задайте сумму с точностью до копейки")
    elif terms.payment_mode == "percent":
        amounts = []
        for index, item in enumerate(schedule):
            # Preserve the historical rounding rule, including the last penny.
            amounts.append(
                total - sum(amounts)
                if index == len(schedule) - 1
                else Decimal(money(total * item.share_percent / 100))
            )
    else:
        raise BusinessDocumentContextError("Неизвестный режим графика")
    remaining = total - sum(amounts)
    if not schedule:
        error = "Укажите график оплаты"
    elif terms.payment_mode != "percent" or total > 0:
        if any(value <= 0 for value in amounts):
            error = error or "Каждый этап должен иметь положительную сумму"
    if remaining:
        error = error or f"График не совпадает с суммой договора. Остаток {money(remaining)} BYN"
    return Allocation(tuple(amounts), remaining, error)
