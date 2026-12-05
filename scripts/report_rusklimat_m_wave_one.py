"""Build a dry-run report from local snapshots. This script has no write mode."""
from __future__ import annotations

import argparse
from dataclasses import asdict
import json
from pathlib import Path

from services.rusklimat_m_catalog_plan import CatalogProduct, plan_catalog_action
from services.rusklimat_m_price import SUPPLIER_CODE, parse_rusklimat_m_price


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--price-grids", type=Path, required=True, help="Local Google Sheets grid snapshot")
    parser.add_argument("--catalog", type=Path, required=True, help="Local read-only catalog snapshot")
    parser.add_argument("--verified-draft-code", action="append", default=[], help="Price code with reviewed draft data")
    args = parser.parse_args()

    grids = json.loads(args.price_grids.read_text(encoding="utf-8"))
    catalog = json.loads(args.catalog.read_text(encoding="utf-8"))
    supplier = catalog["supplier"]
    if supplier["code"] != SUPPLIER_CODE:
        parser.error(f"Catalog snapshot must include the existing {SUPPLIER_CODE} profile")
    products = [CatalogProduct(**item) for item in catalog["products"]]
    mappings = catalog["mappings"]
    draft_codes = set(args.verified_draft_code)
    report = []
    for row in parse_rusklimat_m_price(grids):
        action = plan_catalog_action(row, products, mappings, draft_codes)
        report.append({**asdict(row), "qty": row.qty, "plan": asdict(action)})
    print(json.dumps({"supplier": supplier, "rows": report}, ensure_ascii=False, default=str, indent=2))


if __name__ == "__main__":
    main()
