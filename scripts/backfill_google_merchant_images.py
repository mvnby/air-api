"""Plan or run the offline MVN Google Merchant image check in resumable batches."""

import argparse
import asyncio
import json
import sys

import httpx

sys.path.append(".")


async def run(args: argparse.Namespace) -> int:
    from core.database import async_session_maker
    from services.google_merchant_image_job import MerchantImageJob
    from services.product_media_url_backfill_download import (
        BoundedProductMediaDownloader,
    )

    cursor = args.after_product_id
    failures = 0
    async with httpx.AsyncClient(timeout=15, follow_redirects=False) as client:
        job = MerchantImageJob(BoundedProductMediaDownloader(client=client))
        while True:
            async with async_session_maker() as session:
                report = await job.batch(
                    session,
                    execute=args.execute,
                    limit=args.limit,
                    after_product_id=cursor,
                    product_id=args.product_id,
                    force=args.force,
                )
            print(json.dumps(report, ensure_ascii=False), flush=True)
            failures += len(report["errors"]) + report["counts"]["changed_during_job"]
            cursor = report["next_after_product_id"]
            if not args.all_batches or report["inspected"] < args.limit:
                break
    return int(bool(failures))


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument(
        "--execute", action="store_true", help="Persist verification results."
    )
    mode.add_argument("--dry-run", action="store_true", help="Plan only (default).")
    parser.add_argument(
        "--limit", type=int, default=20, help="Products per batch (1-100)."
    )
    parser.add_argument("--after-product-id", type=int, default=0)
    parser.add_argument("--product-id", type=int)
    parser.add_argument(
        "--all-batches", action="store_true", help="Continue to the end of the catalog."
    )
    parser.add_argument(
        "--force", action="store_true", help="Revalidate even previously checked files."
    )
    args = parser.parse_args()
    if (
        not 1 <= args.limit <= 100
        or args.after_product_id < 0
        or (args.product_id is not None and args.product_id < 1)
    ):
        parser.error(
            "Use a batch size of 1-100, a nonnegative cursor and a positive product id."
        )
    sys.exit(asyncio.run(run(args)))
