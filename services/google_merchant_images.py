"""Read-only Google gallery projection. No file or network access on the feed path."""

from __future__ import annotations

import re
from dataclasses import dataclass

from models import Product, ProductImage
from services.catalog_media_policy import CatalogMediaKind, CatalogMediaPolicy
from services.product_image_processing_contract import ProductImageVariantType
from services.product_response_mapper import (
    _approved_ready_variant_url,
    _is_same_image_url,
    _public_image_url,
)

# Deliberately separate from generic reprocess_variant: only the CDN verification
# job may mark these records ready, including when it reuses an existing file.
VARIANT = "google_merchant"
MIN_EDGE = 500
MAX_PIXELS = 64_000_000
MAX_BYTES = 16_000_000
_EXCLUDED = re.compile(
    r"(?:^|[/.\-_])(?:placeholder|banner|broken|no[-_]?image|no[-_]?photo|installation|"
    r"promo|advert|logo|mvn-social-card|missing|wrong-model|rejected)(?:$|[/.\-_])",
    re.I,
)
_VERSION = re.compile(r"/([a-f0-9]{64})\.[a-zA-Z]+$")

# Mirror mvn-web src/config/catalog-image-selection.js. Both the original
# cover and the reviewed replacement must still belong to this product.
_REVIEWED = {
    "https://cdn.mvn.by/products/variants/original/ae888204b3f673eb9ec2773821481b0dd1164df857d907d7092dc9df4ebeaeda.webp": "https://cdn.mvn.by/library/original/a3d04d98c8323f66a25260358a818833107f8945ab23e79f205c36b22ab3e5a3.webp",
    "https://cdn.mvn.by/products/variants/original/3181ecb82dba1e183ed7fa9b6e19d143dd651b0828aac62587b5b760a0252aee.webp": "https://cdn.mvn.by/library/original/d5fecd9f521c20c9e9b79656c68005666e3c2b70893a0d4b6998d308199c048a.webp",
    "https://cdn.mvn.by/products/variants/original/ece74ca12c5ac8d4d0b1cfd43bb6f914df38604827459ecc067358f2111c701a.webp": "https://cdn.mvn.by/products/variants/original/e1e47d3b00997933a44099036ce43969ddad49f6669eee2e871841cc2b29bbfd.webp",
    "https://cdn.mvn.by/products/shared/3a119a162ce2d3e8953d6e35f9e080a3d24aa8bcd8d6f33293db4489ce36074d.webp": "https://cdn.mvn.by/products/variants/original/8cc9da5343ac97a94c8707737d9f7643401145658d6dce21b471b68198b9d334.webp",
    "https://cdn.mvn.by/products/variants/original/df789e5e860c45716fbfd06484022a03f34732929c4f1de2b322e038693a36c9.webp": "https://cdn.mvn.by/library/original/a757304b8313b510c83454d4e8b6a4e59cafe60344af44582dfb24769a005fd2.webp",
    "https://cdn.mvn.by/products/shared/d33e1dd53d26c0656a4e5274da63db7eac8df233ebed51e2c1f04721a0be7fff.webp": "https://cdn.mvn.by/library/original/4e70c3dc5d5a9861013bf2dcc7fccbf987577f3adc5ceda8ace4983e6945e576.webp",
    "https://cdn.mvn.by/products/variants/original/2b9e0d0bcda4c66eb90d9cb7a63a3bf9a1a8584fa3c0062d1c99be05d1f1c56c.webp": "https://cdn.mvn.by/library/original/a757304b8313b510c83454d4e8b6a4e59cafe60344af44582dfb24769a005fd2.webp",
    "https://cdn.mvn.by/products/variants/original/b949a83f83e9b2e22581c9ae54321ffa08cbb542f81f322ef8a7396b4dc1bd12.webp": "https://cdn.mvn.by/library/original/029a0363a0679c103fcf34b058bba1059afd489cb48977d2833f5131a4555823.webp",
}


@dataclass(frozen=True)
class MerchantImage:
    source_url: str
    source_hash: str | None
    url: str | None
    reason: str | None
    image_id: int | None = None


def version(url: str) -> str | None:
    match = _VERSION.search(url)
    return match[1] if match else None


def valid_output(url: str, digest: str | None) -> bool:
    return bool(
        digest
        and version(url) == digest
        and url.lower().endswith((".webp", ".png", ".jpg", ".jpeg", ".gif"))
        and (
            CatalogMediaPolicy.is_allowed_cdn(url, kind=CatalogMediaKind.SERIES)
            or url
            in {
                f"https://cdn.mvn.by/products/variants/google-merchant/{digest}.{extension}"
                for extension in ("jpg", "webp")
            }
        )
    )


def _project(image: ProductImage) -> MerchantImage:
    variants = {v.variant_type: v for v in image.variants or []}
    original = variants.get("original")
    verified = variants.get(VARIANT)
    source = str(_public_image_url(image) or "").strip()
    digest = (original and original.content_hash) or version(source)

    def rejected(reason: str) -> MerchantImage:
        return MerchantImage(source, digest, None, reason, image.id)

    if image.is_installation_photo:
        return rejected("installation")
    if _EXCLUDED.search(source) or _EXCLUDED.search(image.url):
        return rejected("excluded_image")
    if any(v and v.manual_quality_status == "rejected" for v in (original, verified)):
        return rejected("rejected")
    if original and (original.processing_status != "ready" or not original.url):
        return rejected("original_not_ready")
    if not CatalogMediaPolicy.is_allowed_cdn(source, kind=CatalogMediaKind.SERIES):
        return rejected("invalid_url")
    if not verified:
        return rejected("missing_variant")
    if verified.source_url != source or (
        digest and verified.source_content_hash != digest
    ):
        return rejected("stale_source")
    if verified.processing_status == "failed":
        return rejected("failed_variant")
    if (
        verified.processing_status == "skipped"
        and verified.processing_error == "below_minimum"
    ):
        return rejected("below_minimum")
    if verified.processing_status != "ready" or not verified.source_content_hash:
        return rejected("not_ready")
    if min(verified.width or 0, verified.height or 0) < MIN_EDGE:
        return rejected("below_minimum")
    if verified.width * verified.height > MAX_PIXELS:
        return rejected("too_large")
    if not valid_output(verified.url or "", verified.content_hash):
        return rejected("invalid_variant_url")
    if verified.url != source and "/variants/google-merchant/" not in verified.url:
        return rejected("invalid_variant_url")
    return MerchantImage(
        source, verified.source_content_hash, verified.url, None, image.id
    )


def merchant_images(product: Product) -> list[MerchantImage]:
    """Mirror the storefront's approved cover, reviewed replacement and API order."""
    gallery = [
        i
        for i in product.gallery_images or []
        if i.product_id is None or i.product_id == product.id
    ]
    main = next(
        (i for i in gallery if _is_same_image_url(i.url, product.main_image)), None
    )
    public = _public_image_url(main) if main else product.main_image
    full = (
        _approved_ready_variant_url(main, ProductImageVariantType.FULL)
        if main
        else None
    )
    selected = _REVIEWED.get(public)
    primary = main or next(
        (i for i in gallery if public and public == _public_image_url(i)), None
    )
    if (
        selected
        and product.product_kind != "outdoor_unit"
        and (not full or full == public)
    ):
        primary = next(
            (
                i
                for i in gallery
                if not i.is_installation_photo
                and selected
                in (
                    _public_image_url(i),
                    _approved_ready_variant_url(i, ProductImageVariantType.FULL),
                )
            ),
            primary,
        )

    result: list[MerchantImage] = []
    seen: set[str] = set()
    if primary:
        gallery = [primary, *(i for i in gallery if i is not primary)]
    elif public:
        result.append(MerchantImage(public, version(public), None, "unlinked_source"))
    for image in gallery:
        item = _project(image)
        keys = {key for key in (item.source_url, item.source_hash, item.url) if key}
        # A reviewed full/card export may also be attached as another gallery
        # row. It is the same photograph even when the file hash differs.
        for variant in (ProductImageVariantType.FULL, ProductImageVariantType.CARD):
            alias = _approved_ready_variant_url(image, variant)
            if alias:
                keys.add(version(alias) or alias)
        if seen.intersection(keys):
            continue
        seen.update(keys)
        result.append(item)
    return result
