import hashlib
from io import BytesIO

import pytest
from PIL import Image
from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine
from sqlmodel import SQLModel, select

from models import Product, ProductImage, ProductImageVariant
from services.google_merchant_image_job import MerchantImageJob
from services.google_merchant_images import VARIANT, _REVIEWED, merchant_images
from services.media_storage_service import S3CompatibleProductMediaStorage
from services.product_media_url_backfill_download import (
    BoundedProductMediaDownloader,
    DownloadedProductMedia,
)

CDN = "https://cdn.mvn.by"


class Files:
    def __init__(self):
        self.data = {}
        self.calls = []

    def add(self, size, color, name=None):
        output = BytesIO()
        Image.new("RGB", size, color).save(output, "PNG")
        content = output.getvalue()
        digest = hashlib.sha256(content).hexdigest()
        url = f"{CDN}/products/shared/{name or digest}.png"
        self.data[url] = (content, "image/png")
        return url

    async def download(self, url, *, allowed_hosts):
        self.calls.append(url)
        assert allowed_hosts == ("cdn.mvn.by",)
        content, mime = self.data[url]
        digest = hashlib.sha256(content).hexdigest()
        width, height = BoundedProductMediaDownloader._validate_image_content(content)
        return DownloadedProductMedia(url, url, mime, content, digest, width, height)

    def put_object(self, **kwargs):
        self.data[f"{CDN}/{kwargs['Key']}"] = (kwargs["Body"], kwargs["ContentType"])


@pytest.fixture
async def session(tmp_path):
    engine = create_async_engine(f"sqlite+aiosqlite:///{tmp_path / 'merchant.db'}")
    async with engine.begin() as conn:
        await conn.run_sync(SQLModel.metadata.create_all)
    async with async_sessionmaker(engine, expire_on_commit=False)() as session:
        yield session
    await engine.dispose()


def add_product(session, pid, *urls, **kwargs):
    product = Product(
        id=pid,
        title=f"AC {pid}",
        slug=f"ac-{pid}",
        price=1234,
        main_image=urls[0],
        **kwargs,
    )
    product.gallery_images = [ProductImage(url=url) for url in urls]
    session.add(product)
    return product


@pytest.mark.asyncio
async def test_offline_job_dry_run_resume_retry_and_refresh(session):
    files = Files()
    small = files.add((1000, 352), "red")
    good = files.add((1500, 500), "green")
    broken = files.add((600, 700), "blue")
    original, mime = files.data[broken]
    files.data[broken] = (b"not an image", mime)
    product = add_product(session, 1, small, good, broken)
    add_product(session, 2, small, is_published=False)
    add_product(session, 3, small, is_discontinued=True)
    add_product(session, 4, good)
    yandex = ProductImageVariant(variant_type="yandex_feed", url="untouched.jpg")
    product.gallery_images[0].variants = [yandex]
    await session.commit()

    job = MerchantImageJob(files)
    plan = await job.batch(session, limit=1)
    assert plan["planned"] == 3 and plan["dry_run"] and files.calls == []
    first = await job.batch(session, execute=True, limit=1)
    assert first["counts"]["ready"] == first["counts"]["below_minimum"] == 1
    assert len(first["errors"]) == 1
    assert first["next_after_product_id"] == 1
    tail = await job.batch(session, after_product_id=1)
    assert tail["inspected"] == 1 and tail["next_after_product_id"] == 4
    files.data[broken] = (original, mime)
    retry = await job.batch(session, execute=True, product_id=1)
    assert retry["planned"] == 1 and retry["counts"]["ready"] == 1
    repeat = await job.batch(session, execute=True, product_id=1)
    assert repeat["planned"] == 0
    assert files.calls == [small, good, broken, broken]
    assert [i.url for i in merchant_images(product)] == [None, good, broken]
    assert merchant_images(product)[0].reason == "below_minimum"

    replacement = files.add((700, 500), "yellow")
    product.gallery_images[1].url = replacement
    await session.commit()
    assert merchant_images(product)[1].reason == "stale_source"
    changed = await job.batch(session, execute=True, product_id=1)
    assert changed["planned"] == 1 and files.calls[-1] == replacement
    variants = (await session.execute(select(ProductImageVariant))).scalars().all()
    assert len(variants) == 4 and yandex.url == "untouched.jpg"
    assert product.main_image == small


@pytest.mark.asyncio
async def test_derivative_preserves_aspect_ratio_is_versioned_and_get_verified(session):
    files = Files()
    source = files.add((2000, 520), "blue", "legacy")
    product = add_product(session, 1, source)
    await session.commit()
    storage = S3CompatibleProductMediaStorage(
        client=files,
        public_base_url=CDN,
        bucket="test",
        endpoint_url=CDN,
    )
    job = MerchantImageJob(files, storage)
    report = await job.batch(session, execute=True)
    assert not report["errors"]
    await job.batch(session)
    variant = product.gallery_images[0].variants[0]
    assert variant.variant_type == VARIANT
    assert files.calls == [source, variant.url]
    assert (variant.width, variant.height) == (2000, 520)
    data, mime = files.data[variant.url]
    assert mime == "image/jpeg"
    assert (
        variant.url
        == f"{CDN}/products/variants/google-merchant/{hashlib.sha256(data).hexdigest()}.jpg"
    )
    assert merchant_images(product)[0].url == variant.url


@pytest.mark.asyncio
async def test_rejects_mime_mismatch_wrong_digest_and_non_catalog_sources(session):
    files = Files()
    source = files.add((700, 800), "blue")
    files.data[source] = (files.data[source][0], "image/webp")
    wrong = files.add((600, 600), "green", "0" * 64)
    product = add_product(
        session,
        1,
        source,
        wrong,
        "https://supplier.example/photo.jpg",
        f"{CDN}/products/shared/banner.jpg",
        f"{CDN}/products/shared/install.jpg",
    )
    product.gallery_images[-1].is_installation_photo = True
    await session.commit()
    job = MerchantImageJob(files)
    report = await job.batch(session, execute=True)
    assert files.calls == [source, wrong]
    assert {e["error"] for e in report["errors"]} == {
        "mime_mismatch",
        "source_hash_mismatch",
    }
    assert report["counts"]["installation"] == report["counts"]["invalid_url"] == 1
    assert report["counts"]["excluded_image"] == 1


def test_reviewed_cover_applies_only_to_attached_and_eligible_sources():
    old, chosen = next(iter(_REVIEWED.items()))
    product = Product(id=1, title="AC", slug="ac", price=100, main_image=old)
    product.gallery_images = [ProductImage(url=old), ProductImage(url=chosen)]
    assert [i.source_url for i in merchant_images(product)] == [chosen, old]
    product.product_kind = "outdoor_unit"
    assert merchant_images(product)[0].source_url == old
    product.product_kind = "complete_split_system"
    product.gallery_images[0].variants = [
        ProductImageVariant(
            variant_type="full",
            manual_quality_status="approved",
            processing_status="ready",
            url=f"{CDN}/products/variants/full/manual.webp",
        )
    ]
    assert merchant_images(product)[0].source_url == old
    product.gallery_images[0].variants = []
    product.gallery_images[1].is_installation_photo = True
    assert merchant_images(product)[0].source_url == old


def test_public_source_aliases_and_unrelated_product_rows_are_not_extra_photos():
    files = Files()
    cover = files.add((1500, 500), "green")
    alias = files.add((1000, 500), "green")
    product = Product(id=1, title="AC", slug="ac", price=100, main_image=cover)
    main = ProductImage(product_id=1, url=cover)
    main.variants = [
        ProductImageVariant(
            variant_type="full",
            manual_quality_status="approved",
            processing_status="ready",
            url=alias,
        )
    ]
    product.gallery_images = [
        ProductImage(product_id=1, url=alias),
        ProductImage(product_id=1, url=cover.replace("shared", "variants/original")),
        ProductImage(product_id=2, url=files.add((600, 500), "red")),
        main,
    ]
    assert [i.source_url for i in merchant_images(product)] == [cover]


@pytest.mark.asyncio
async def test_image_replaced_during_download_cannot_publish_stale_evidence(session):
    files = Files()
    source = files.add((700, 500), "blue")
    replacement = files.add((700, 500), "red")
    product = add_product(session, 1, source)
    await session.commit()
    download = files.download

    async def concurrent_update(url, **kwargs):
        async with session.begin():
            product.gallery_images[0].url = replacement
            product.main_image = replacement
        return await download(url, **kwargs)

    files.download = concurrent_update
    result = await MerchantImageJob(files).batch(session, execute=True)
    assert result["counts"]["changed_during_job"] == 1
    assert product.gallery_images[0].variants == []
    assert merchant_images(product)[0].source_url == replacement


@pytest.mark.asyncio
async def test_republish_mislabeled_webp_without_changing_original(session):
    files = Files()
    data = BytesIO()
    Image.new("RGB", (1700, 800), "red").save(data, "WEBP")
    content = data.getvalue()
    digest = hashlib.sha256(content).hexdigest()
    source = f"{CDN}/products/variants/original/{digest}.jpg"
    files.data[source] = (content, "image/jpeg")
    product = add_product(session, 1, source)
    await session.commit()
    job = MerchantImageJob(
        files,
        S3CompatibleProductMediaStorage(
            client=files,
            public_base_url=CDN,
            bucket="test",
            endpoint_url=CDN,
        ),
    )
    result = await job.batch(session, execute=True)
    assert not result["errors"]
    assert (await job.batch(session, execute=True))["planned"] == 0
    url = merchant_images(product)[0].url
    assert url == f"{CDN}/products/variants/google-merchant/{digest}.webp"
    assert files.data[url] == (content, "image/webp")
    assert files.data[source] == (content, "image/jpeg")
