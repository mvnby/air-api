from services.rusklimat_m_catalog_plan import CatalogProduct, plan_catalog_action
from services.rusklimat_m_price import WAVE_ONE, RusklimatPriceRow


def test_draft_replay_finds_the_existing_product_and_mapping():
    kit = WAVE_ONE[0]
    row = RusklimatPriceRow(kit=kit, qty_raw="3", indoor_qty=3, outdoor_qty=3)
    draft_codes = {kit.price_code}
    first = plan_catalog_action(row, [], {}, draft_codes)
    assert first.action == "create_draft"

    draft = CatalogProduct(42, f"Ballu Tessey DC {kit.model}", first.slug, "Ballu", 1550, "complete_split_system")
    replay = plan_catalog_action(row, [draft], {kit.price_code: draft.id}, draft_codes)
    assert (replay.action, replay.reason, replay.product_id, replay.retail_price) == (
        "link", "already_linked", draft.id, 1550,
    )


def test_no_stock_still_allows_exact_avalanche_link_and_keeps_v2_separate():
    kit = next(row for row in WAVE_ONE if row.model == "EACS/I-09HAV/N8_22Y")
    row = RusklimatPriceRow(kit=kit, qty_raw="наличие уточняйте")
    avalanche = CatalogProduct(
        1, f"Electrolux Avalanche {kit.model}", "electrolux-eacs-i-09hav-n8-22y",
        "Electrolux", 2650, "complete_split_system",
    )
    different = CatalogProduct(
        2, "Electrolux Avalanche EACS/I-09HAV/N8_V2/WF", "electrolux-eacs-i-09hav-n8-v2-wf",
        "Electrolux", 2700, "complete_split_system",
    )
    assert plan_catalog_action(row, [avalanche, different], {}, set()).product_id == avalanche.id
    assert plan_catalog_action(row, [different], {}, set()).action == "review"
    assert plan_catalog_action(row, [avalanche, different], {kit.price_code: different.id}, set()).action == "review"
