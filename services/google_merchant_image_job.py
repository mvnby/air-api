"""Bounded offline validation of MVN product photos, independent of storefront jobs."""

from __future__ import annotations

import asyncio
import hashlib
from collections import Counter
from dataclasses import dataclass
from datetime import datetime
from io import BytesIO

from PIL import Image
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import selectinload
from sqlmodel import select

from models import Product, ProductImage, ProductImageVariant
from services.google_merchant_images import (
    MAX_BYTES,
    MAX_PIXELS,
    MIN_EDGE,
    VARIANT,
    MerchantImage,
    merchant_images,
    valid_output,
)
from services.media_storage_service import (
    ProductMediaStorage,
    get_product_media_storage,
)
from services.product_image_processing_provider import (
    MAX_SOURCE_PIXELS,
    _open_source_image,
    _preprocess_large_yandex_feed_source,
)
from services.product_media_url_backfill_download import (
    BoundedProductMediaDownloader,
    DownloadedProductMedia,
    ProductMediaDownloadBlockedError,
)


@dataclass(frozen=True)
class Result:
    status: str
    source_hash: str | None
    width: int | None = None
    height: int | None = None
    url: str | None = None
    digest: str | None = None
    error: str | None = None


def _check_file(media: DownloadedProductMedia) -> tuple[bytes, str] | None:
    """Return None for a reusable original, otherwise validated bytes and extension."""
    with Image.open(BytesIO(media.content)) as source:
        if getattr(source, "is_animated", False):
            raise ValueError("animated_image")
        # Legacy CDN objects include verified WebP bytes served as JPEG.
        # Republish unchanged under the right type without degrading resolution.
        if Image.MIME.get(source.format) != media.content_type:
            if source.format != "WEBP" or media.content_type != "image/jpeg":
                raise ValueError("mime_mismatch")
            if (
                media.width * media.height <= MAX_PIXELS
                and len(media.content) <= MAX_BYTES
            ):
                if media.width * media.height > MAX_SOURCE_PIXELS:
                    _preprocess_large_yandex_feed_source(media.content)
                else:
                    source.load()
                return media.content, "webp"
        if (
            valid_output(media.source_url, media.content_hash)
            and Image.registered_extensions().get(
                "." + media.source_url.rsplit(".", 1)[-1].lower()
            )
            == source.format
            and media.width * media.height <= MAX_PIXELS
            and len(media.content) <= MAX_BYTES
        ):
            # verify() in the shared downloader checks headers. Decode as well
            # to catch truncated files, using the existing bounded legacy path.
            if media.width * media.height > MAX_SOURCE_PIXELS:
                _preprocess_large_yandex_feed_source(media.content)
            else:
                source.load()
            return None

    # Legacy non-versioned / unsupported originals. Never crop, upscale or pad.
    content = _preprocess_large_yandex_feed_source(media.content)
    image = _open_source_image(content, preprocess_max_edge=3200)
    if min(image.size) < MIN_EDGE:
        raise ValueError("unsafe_aspect_ratio")
    if image.mode == "RGBA":
        canvas = Image.new("RGB", image.size, "white")
        canvas.paste(image, mask=image.getchannel("A"))
        image = canvas
    output = BytesIO()
    image.save(output, format="JPEG", quality=90)
    if output.tell() > MAX_BYTES:
        raise ValueError("too_large")
    return output.getvalue(), "jpg"


class MerchantImageJob:
    def __init__(
        self,
        downloader: BoundedProductMediaDownloader,
        storage: ProductMediaStorage | None = None,
    ):
        self.downloader = downloader
        self.storage = storage
        # Cache only successful metadata, never file buffers.
        self.cache: dict[str, Result] = {}

    async def _verify(self, item: MerchantImage) -> Result:
        cached = self.cache.get(item.source_url)
        if cached and (not item.source_hash or item.source_hash == cached.source_hash):
            return cached
        result = await self._process(item)
        if len(self.cache) >= 512:
            self.cache.clear()
        self.cache[item.source_url] = result
        return result

    async def _process(self, item: MerchantImage) -> Result:
        fetched = await self.downloader.download(
            item.source_url, allowed_hosts=("cdn.mvn.by",)
        )
        if item.source_hash and fetched.content_hash != item.source_hash:
            raise ValueError("source_hash_mismatch")
        if min(fetched.width, fetched.height) < MIN_EDGE:
            return Result(
                "skipped",
                fetched.content_hash,
                fetched.width,
                fetched.height,
                error="below_minimum",
            )
        derivative = await asyncio.to_thread(_check_file, fetched)
        output = fetched
        if derivative is not None:
            content, extension = derivative
            storage = self.storage or get_product_media_storage()
            digest = hashlib.sha256(content).hexdigest()
            target = storage.build_product_variant_object(
                content_hash=digest,
                variant_type=VARIANT,
                extension=extension,
            )
            if not valid_output(target.url, digest):
                raise ValueError("invalid_storage_target")
            await storage.save_product_variant(
                content=content, variant_type=VARIANT, extension=extension
            )
            output = await self.downloader.download(
                target.url, allowed_hosts=("cdn.mvn.by",)
            )
            if (
                output.content_hash != digest
                or output.content_type
                != {"jpg": "image/jpeg", "webp": "image/webp"}[extension]
            ):
                raise ValueError("output_mismatch")
        return Result(
            "ready",
            fetched.content_hash,
            output.width,
            output.height,
            output.source_url,
            output.content_hash,
        )

    async def batch(
        self,
        session: AsyncSession,
        *,
        execute: bool = False,
        limit: int = 20,
        after_product_id: int = 0,
        product_id: int | None = None,
        force: bool = False,
    ) -> dict:
        if not 1 <= limit <= 100:
            raise ValueError("limit must be 1..100")
        stmt = (
            select(Product)
            .where(
                Product.is_published.is_(True),
                Product.is_discontinued.is_(False),
                Product.product_kind != "service",
                Product.price > 0,
                Product.id > after_product_id,
            )
            .options(
                selectinload(Product.gallery_images).selectinload(ProductImage.variants)
            )
            .order_by(Product.id)
            .limit(limit)
            .execution_options(populate_existing=True)
        )
        if product_id is not None:
            stmt = stmt.where(Product.id == product_id)
        async with session.begin():
            if execute and session.get_bind().dialect.name == "postgresql":
                if await session.scalar(text("SELECT pg_is_in_recovery()")):
                    raise RuntimeError("Run only on the primary")
            products = (await session.execute(stmt)).scalars().all()
            plan = [(p.id, item) for p in products for item in merchant_images(p)]
            cursor = products[-1].id if products else after_product_id

        counts = Counter()
        tasks = []
        for pid, item in plan:
            if item.reason in {
                "installation",
                "excluded_image",
                "rejected",
                "original_not_ready",
                "invalid_url",
                "unlinked_source",
            }:
                counts[item.reason] += 1
            elif not force and item.reason in {None, "below_minimum"}:
                counts[item.reason or "up_to_date"] += 1
            else:
                tasks.append((pid, item))
        report = {
            "dry_run": not execute,
            "inspected": len(products),
            "planned": len(tasks),
            "next_after_product_id": cursor,
            "counts": counts,
            "errors": [],
        }
        if not execute or not tasks:
            return report

        # No open transaction while files are fetched/decoded. A crash before
        # commit can leave only an immutable object at the same deterministic key.
        results = {}
        for pid, item in tasks:
            try:
                result = await self._verify(item)
            except Exception as exc:
                error = (
                    str(exc)
                    if isinstance(exc, (ValueError, ProductMediaDownloadBlockedError))
                    else type(exc).__name__
                )
                result = Result("failed", item.source_hash, error=error[:200])
                report["errors"].append(
                    {
                        "product_id": pid,
                        "image_id": item.image_id,
                        "error": result.error,
                    }
                )
            results[item.image_id] = (item, result)

        # Only the feed-specific evidence changes. No gallery edits, public DTO
        # changes, catalog revisions, original writes or Yandex invalidations.
        async with session.begin():
            locked = (
                (
                    await session.execute(
                        stmt.where(
                            Product.id.in_({pid for pid, _ in tasks})
                        ).with_for_update()
                    )
                )
                .scalars()
                .all()
            )
            for product in locked:
                current = {i.image_id: i for i in merchant_images(product)}
                for image in product.gallery_images:
                    pair = results.get(image.id)
                    if pair is None or pair[0] != current.get(image.id):
                        continue
                    item, result = pair
                    row = next(
                        (v for v in image.variants if v.variant_type == VARIANT), None
                    )
                    if row is None:
                        row = ProductImageVariant(
                            product_image_id=image.id, variant_type=VARIANT
                        )
                    row.url = result.url
                    row.content_hash = result.digest
                    row.source_url = item.source_url
                    row.source_content_hash = result.source_hash
                    row.storage_provider = "cdn"
                    row.processing_provider = "google_merchant"
                    row.processing_stage = (
                        "storage_save"
                        if result.status == "ready"
                        else "original_ingest"
                    )
                    row.processing_status = result.status
                    row.processing_error = result.error
                    row.width, row.height = result.width, result.height
                    row.updated_at = row.processed_at = datetime.now()
                    session.add(row)
                    counts[
                        result.error if result.status == "skipped" else result.status
                    ] += 1
                    del results[image.id]
        counts["changed_during_job"] = len(results)
        return report
