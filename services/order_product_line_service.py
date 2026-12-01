from collections import defaultdict
from typing import Any, Sequence

from sqlalchemy.ext.asyncio import AsyncSession
from sqlmodel import select

from models import OrderProductLink, SupplyRequestLine
from services.order_product_description import normalize_client_description


class OrderProductLineService:
    @staticmethod
    async def supply_referenced_ids(session: AsyncSession, link_ids: set[int]) -> set[int]:
        if not link_ids:
            return set()
        result = await session.execute(
            select(SupplyRequestLine.order_product_link_id).where(
                SupplyRequestLine.order_product_link_id.in_(link_ids)
            )
        )
        return {int(link_id) for link_id in result.scalars().all() if link_id is not None}

    @staticmethod
    async def reconcile(
        session: AsyncSession,
        *,
        order_id: int,
        proposal_id: int,
        lines: Sequence[dict[str, Any]],
        remove_link_ids: frozenset[int] | None = None,
    ) -> None:
        result = await session.execute(
            select(OrderProductLink)
            .where(
                OrderProductLink.order_id == order_id,
                OrderProductLink.proposal_id == proposal_id,
            )
            .order_by(OrderProductLink.id)
        )
        existing_links = list(result.scalars().all())
        existing_by_id = {int(link.id): link for link in existing_links if link.id is not None}
        existing_by_product: dict[int, list[OrderProductLink]] = defaultdict(list)
        for link in existing_links:
            if link.product_id is not None:
                existing_by_product[int(link.product_id)].append(link)

        claimed_ids: set[int] = set()
        reconciled: list[tuple[dict[str, Any], OrderProductLink | None]] = []
        for line in lines:
            link: OrderProductLink | None = None
            requested_link_id = line.get("link_id")
            if requested_link_id is not None:
                link = existing_by_id.get(int(requested_link_id))
                if link is None:
                    raise ValueError("Product line does not belong to the selected proposal")
                if int(link.id) in claimed_ids:
                    raise ValueError("Product line is duplicated in the request")
            elif remove_link_ids is None and line.get("product_id") is not None:
                candidates = existing_by_product.get(int(line["product_id"] or 0), [])
                link = next(
                    (candidate for candidate in candidates if int(candidate.id) not in claimed_ids),
                    None,
                )

            if link is not None and link.id is not None:
                claimed_ids.add(int(link.id))
            reconciled.append((line, link))

        existing_ids = set(existing_by_id)
        if remove_link_ids is None:
            removed_ids = existing_ids - claimed_ids
        else:
            removed_ids = set(remove_link_ids)
            if not removed_ids <= existing_ids or removed_ids & claimed_ids:
                raise ValueError("Invalid product lines to remove from the selected proposal")
        referenced_ids = await OrderProductLineService.supply_referenced_ids(
            session, removed_ids | claimed_ids,
        )

        if removed_ids & referenced_ids:
            raise ValueError(
                "Товар уже включен в поставку. Сначала удалите его из заявки поставщику."
            )

        for line, link in reconciled:
            if link is None:
                link = OrderProductLink(order_id=order_id, proposal_id=proposal_id)
            elif link.id is not None and int(link.id) in referenced_ids:
                if int(link.product_id or 0) != int(line["product_id"] or 0):
                    raise ValueError(
                        "Нельзя заменить товар в строке, уже включенной в поставку."
                    )
                if int(link.quantity or 0) != int(line["quantity"]):
                    raise ValueError(
                        "Нельзя изменить количество товара, уже включенного в поставку."
                    )

            if link.product_id != line["product_id"]:
                # A replacement product must not inherit the previous model's
                # checkout title or manager description.
                link.title_snapshot = None
                link.client_description = None
            link.product_id = int(line["product_id"]) if line["product_id"] is not None else None
            if link.product_id is None:
                title = str(line.get("title") or "").strip()
                if not title:
                    raise ValueError("Для ручного товара укажите название")
                link.title_snapshot = title
            link.quantity = int(line["quantity"])
            link.price = int(line["price"])
            link.cost = int(line["cost"])
            if "client_description" in line:
                link.client_description = normalize_client_description(
                    line.get("client_description")
                )
            if "logistics_components" in line or remove_link_ids is None:
                link.logistics_components = line.get("logistics_components")
            session.add(link)

        for link_id in removed_ids:
            await session.delete(existing_by_id[link_id])
