"""The units page API (batch 3-a) over HTTP on the real seeded catalog: filters, sorting, pages, the filters panel,
the card's cover after the demo media is attached, and the media files themselves (cache + video seeking)."""
from __future__ import annotations

import io
from collections.abc import AsyncIterator
from pathlib import Path
from typing import Any

import pytest
from httpx import ASGITransport, AsyncClient
from PIL import Image
from pydantic import SecretStr
from redis.asyncio import Redis
from scripts.attach_demo_media import attach, store_folder

from daleel.api.app import create_app
from daleel.api.container import build_container
from daleel.core.config import ApiSettings, AuthSettings, MediaSettings, get_settings
from daleel.db.session import Database

UNITS = "/api/v1/units"


@pytest.fixture
async def http(seeded_db: Database, tmp_path: Path) -> AsyncIterator[AsyncClient]:
    settings = get_settings().model_copy(update={
        "auth": AuthSettings(jwt_secret=SecretStr("t" * 48)),
        "api": ApiSettings(allowed_origins=["http://localhost:5173"], cookie_secure=False),
        "media": MediaSettings(local_dir=tmp_path / "media")})
    redis = Redis.from_url(settings.redis.url(settings.redis.cache_db))               # unused here, never dialled
    container = build_container(settings, db=seeded_db, redis=redis)
    async with AsyncClient(transport=ASGITransport(app=create_app(settings, container)),
                           base_url="http://test") as client:
        yield client
    await container.http.aclose()
    await redis.aclose()


async def units(http: AsyncClient, **params: Any) -> dict[str, Any]:
    r = await http.get(UNITS, params=params)
    assert r.status_code == 200, r.text
    body: dict[str, Any] = r.json()
    return body


async def test_the_first_page_is_12_cards_cheapest_first(http: AsyncClient) -> None:
    page = await units(http)
    assert page["page"] == 1 and page["page_size"] == 12 and len(page["items"]) == 12
    assert page["total"] == 100 and page["pages"] == 9                    # the 100 available units, 12 a page
    prices = [c["price_egp"] for c in page["items"]]
    assert all(p is not None for p in prices) and prices == sorted(prices)
    card = page["items"][0]
    assert set(card) >= {"code", "type_ar", "phase_ar", "price_egp", "area_m2", "bedrooms", "floor", "finishing_ar",
                         "delivery", "status", "cover_url", "url", "ready_now", "photo_count"}
    assert card["status"] == "available" and card["url"] == f"/units/{card['code']}"
    assert card["cover_url"] is None and card["photo_count"] == 0           # no photos attached yet

    last = await units(http, page=9)
    assert len(last["items"]) == 100 - 8 * 12
    assert (await units(http, page=10))["items"] == []                      # past the end: empty, not an error


async def test_filters_narrow_the_list(http: AsyncClient) -> None:
    three = await units(http, type="apartment_3br", page_size=48)
    assert three["total"] == 48 and {c["type_ar"] for c in three["items"]} == {"شقة 3 غرف"}

    both = await units(http, type=["duplex", "townhouse"])
    assert both["total"] == 3 + 12

    cheap = await units(http, price_max=7_000_000, page_size=48)
    assert cheap["total"] > 0 and all(c["price_egp"] <= 7_000_000 for c in cheap["items"])

    garden = await units(http, garden="true", floor_max=0, page_size=48)
    assert garden["total"] > 0 and all(c["garden_m2"] > 0 and c["floor"] == 0 for c in garden["items"])

    ready = await units(http, ready="true", page_size=48)
    assert ready["total"] > 0 and all(c["ready_now"] for c in ready["items"])
    assert {c["phase_ar"] for c in ready["items"]} == {"المرحلة الأولى"}

    semi = await units(http, finishing="semi_finished", view="pool", page_size=48)
    assert all(c["finishing_ar"] == "نصف تشطيب" and c["view_ar"] == "حمام سباحة" for c in semi["items"])


async def test_every_sort_order(http: AsyncClient) -> None:
    high = [c["price_egp"] for c in (await units(http, sort="price_desc"))["items"]]
    assert high == sorted(high, reverse=True)
    area = [c["area_m2"] for c in (await units(http, sort="area_desc"))["items"]]
    assert area == sorted(area, reverse=True)
    soon = [c["delivery"] for c in (await units(http, sort="delivery_asc"))["items"]]
    assert soon == sorted(soon)


async def test_impossible_filters_are_a_clear_422(http: AsyncClient) -> None:
    r = await http.get(UNITS, params={"price_min": 9_000_000, "price_max": 5_000_000})
    assert r.status_code == 422 and r.json()["error"]["message_ar"] == "الفلاتر مش مظبوطة: الحد الأدنى أكبر من الأقصى."
    r = await http.get(UNITS, params={"type": "castle"})
    assert r.status_code == 422 and r.json()["error"]["fields"] == ["type.0"]


async def test_the_filters_panel_comes_from_the_data(http: AsyncClient) -> None:
    r = await http.get(f"{UNITS}/filters")
    assert r.status_code == 200
    panel = r.json()
    assert panel["total"] == 100
    assert [(o["value"], o["label"], o["count"]) for o in panel["unit_types"]] == [
        ("apartment_2br", "شقة غرفتين", 37), ("apartment_3br", "شقة 3 غرف", 48),
        ("duplex", "دوبلكس", 3), ("townhouse", "تاون هاوس", 12)]
    assert [o["value"] for o in panel["phases"]] == ["P1", "P2", "P3"]
    assert sum(o["count"] for o in panel["phases"]) == 100
    assert {o["label"] for o in panel["finishings"]} == {"تشطيب كامل", "نصف تشطيب"}
    assert {o["label"] for o in panel["views"]} == {"حديقة", "حمام سباحة", "داخلي", "شارع رئيسي"}
    assert panel["price"]["min"] < panel["price"]["max"] and panel["area"] == {"min": 110, "max": 287}


async def test_after_the_demo_media_every_card_has_its_cover(http: AsyncClient, seeded_db: Database,
                                                              tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    # a Windows machine whose registry doesn't know .webp: the type must not depend on the OS
    monkeypatch.setattr("starlette.responses.guess_type", lambda *_args, **_kwargs: (None, None))
    folder = tmp_path / "demo_media"
    folder.mkdir()
    for i, color in enumerate([(200, 150, 100), (90, 90, 95), (160, 120, 80)], 1):
        out = io.BytesIO()
        Image.new("RGB", (1800, 1200), color).save(out, "JPEG")
        (folder / f"0{i}.jpg").write_bytes(out.getvalue())
    media = MediaSettings(local_dir=tmp_path / "media")
    stored = store_folder(folder, media)
    assert stored is not None and len(stored.photo_keys) == 3 and stored.video_key is None
    units_count, rows = await attach(seeded_db, stored)
    assert units_count == 200 and rows == 600
    try:
        card = (await units(http))["items"][0]
        assert card["photo_count"] == 3
        assert card["cover_url"] == f"/media/{stored.photo_keys[0]}/card.webp"             # 01.jpg is the cover

        r = await http.get(card["cover_url"])
        assert r.status_code == 200 and r.headers["content-type"] == "image/webp"
        assert r.headers["cache-control"] == "public, max-age=31536000, immutable"
        assert r.headers["x-content-type-options"] == "nosniff"
        part = await http.get(card["cover_url"], headers={"Range": "bytes=0-99"})      # what video seeking uses
        assert part.status_code == 206 and len(part.content) == 100
        assert (await http.get("/media/photos/missing/card.webp")).status_code == 404
    finally:
        await attach(seeded_db, type(stored)([], None))                                  # other tests: no media
