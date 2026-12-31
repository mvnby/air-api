"""Private MVN inventory report. No API route, network probes or data writes."""

import argparse
import asyncio
import csv
import json
import sys
from collections import Counter
from pathlib import Path

sys.path.append(".")

from core.database import async_session_maker
from services.google_merchant_feed import RSS_START, RSS_END, item_xml, offers


def cell(value):
    # Opening the operator CSV in a spreadsheet must not evaluate catalog text.
    if isinstance(value, str) and value.lstrip().startswith(("=", "+", "-", "@")):
        return "'" + value
    return value


async def report(session, writer, sample=None, ids=()):
    counts = Counter()
    histogram = Counter(dict.fromkeys(["0", "1", "2", "3", "4", "5+"], 0))
    reasons = Counter()
    unique = set()
    ready = set()
    exported = set()
    writer.writerow(
        [
            "id",
            "model",
            "brand",
            "canonical",
            "price_BYN",
            "availability",
            "included",
            "photos",
            "reason",
            "image_id",
            "source_url",
            "cover",
        ]
    )
    if sample:
        sample.write(RSS_START)
    async for offer in offers(session):
        counts["published"] += 1
        pictures = offer.pictures
        number = len(pictures)
        histogram[str(number) if number < 5 else "5+"] += 1
        if not offer.errors:
            counts["included"] += 1
            counts["exported_photos"] += number
            if sample and offer.catalog_id in ids:
                sample.write(item_xml(offer))
                exported.add(offer.catalog_id)
        issues = [(error, "", "") for error in offer.errors]
        for image in offer.images:
            unique.add(image.source_hash or image.source_url)
            if image.url:
                ready.add(image.url)
            elif image.reason:
                issues.append(
                    (
                        image.reason,
                        image.image_id,
                        image.source_url.split("?")[0].split("#")[0],
                    )
                )
        if pictures and not offer.images[0].url:
            issues.append(("cover_replaced", offer.images[0].image_id, ""))
        if number < 4:
            issues.append(("needs_more_photos", "", ""))
        if issues:
            reasons.update(reason for reason, _, _ in issues)
        for reason, image_id, source_url in issues or [("", "", "")]:
            writer.writerow(
                map(
                    cell,
                    [
                        offer.catalog_id,
                        offer.model or offer.title,
                        offer.brand,
                        offer.link,
                        offer.price,
                        offer.availability,
                        int(not offer.errors),
                        number,
                        reason,
                        image_id,
                        source_url,
                        pictures[0] if pictures else "",
                    ],
                )
            )
    if sample:
        sample.write(RSS_END)
    return {
        "published": counts["published"],
        "included": counts["included"],
        "skipped": counts["published"] - counts["included"],
        "unique_sources": len(unique),
        "unique_ready": len(ready),
        "reasons": dict(reasons),
        "photos_per_published": dict(histogram),
        "average_exported": round(
            counts["exported_photos"] / max(1, counts["included"]), 2
        ),
        "sample_missing": sorted(set(ids) - exported),
    }


async def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--csv", type=Path, required=True)
    parser.add_argument("--sample-xml", type=Path)
    parser.add_argument("--id", action="append", type=int, default=[])
    args = parser.parse_args()
    if bool(args.id) != bool(args.sample_xml) or len(args.id) > 20:
        parser.error("Use --sample-xml with 1 to 20 explicit --id values")
    async with async_session_maker() as session:
        with args.csv.open("x", encoding="utf-8-sig", newline="") as output:
            writer = csv.writer(output)
            if args.sample_xml:
                with args.sample_xml.open("xb") as sample:
                    result = await report(session, writer, sample, args.id)
            else:
                result = await report(session, writer)
    print(json.dumps(result, ensure_ascii=False))
    return int(bool(result["sample_missing"]))


if __name__ == "__main__":
    sys.exit(asyncio.run(main()))
