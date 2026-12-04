"""One unit's page (batch 3-b) over HTTP on the real seeded catalog: who may open it, what it says for an available /
a sold / a price-updating unit, its media, the payment plans, and the "viewed" event."""
from __future__ import annotations

import uuid
from collections.abc import AsyncIterator
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import pytest
from httpx import ASGITransport, AsyncClient
from pydantic import SecretStr
from redis.asyncio import Redis
from sqlalchemy import func, select

from daleel.api.app import create_app
from daleel.api.container import Container, build_container
from daleel.core.config import ApiSettings, AuthSettings, MediaSettings, get_settings
from daleel.db.models import InteractionEvent, Unit
from daleel.db.session import Database
from daleel.db.uow import UnitOfWork
from daleel.domain.enums import SessionSubject, UnitStatus
from daleel.repositories.media import MediaRepository
from tests.integration.agent.support import make_customer


@dataclass
class Api:
    http: AsyncClient
    container: Container
    db: Database

    async def customer(self, n: int = 1) -> tuple[uuid.UUID, dict[str, str]]:
        customer_id = await make_customer(self.db, "سلمى", n)
        issued = await self.container.sessions.open(SessionSubject.CUSTOMER, customer_id, None, "pytest", None)
        return customer_id, {"Authorization": f"Bearer {issued.access.token}"}

    async def unit(self, code: str, headers: dict[str, str]) -> dict[str, Any]:
        r = await self.http.get(f"/api/v1/units/{code}", headers=headers)
        assert r.status_code == 200, r.text
        body: dict[str, Any] = r.json()
        return body


@pytest.fixture
async def api(seeded_db: Database, tmp_path: Path) -> AsyncIterator[Api]:
    settings = get_settings().model_copy(update={
        "auth": AuthSettings(jwt_secret=SecretStr("t" * 48)),
        "api": ApiSettings(allowed_origins=["http://localhost:5173"], cookie_secure=False),
        "media": MediaSettings(local_dir=tmp_path / "media")})
    redis = Redis.from_url(settings.redis.url(settings.redis.cache_db))               # unused here, never dialled
    container = build_container(settings, db=seeded_db, redis=redis)
    async with AsyncClient(transport=ASGITransport(app=create_app(settings, container)),
                           base_url="http://test") as client:
        yield Api(client, container, seeded_db)
    await container.http.aclose()
    await redis.aclose()


async def test_a_guest_must_sign_in_first(api: Api) -> None:
    r = await api.http.get("/api/v1/units/A-019")
    assert r.status_code == 401


async def test_an_available_unit_with_its_plans(api: Api) -> None:
    _, salma = await api.customer()
    page = await api.unit("a-019", salma)                                   # any case
    card = page["card"]
    assert card["code"] == "A-019" and card["status"] == "available" and card["price_egp"] > 0
    assert page["price_note_ar"] is None
    assert page["building"] == "A" and page["phase_code"] == "P1"
    assert page["construction_ar"] == "جاهزة للاستلام" and page["construction_pct"] == 100
    assert page["project_ar"] == "دليل" and page["location_ar"] == "التجمع الخامس، القاهرة الجديدة"
    assert page["photos"] == [] and page["video_url"] is None                 # no media attached in this test
    assert page["similar_url"] == "/units?type=apartment_3br&phase=P1"

    plans = {p["code"]: p for p in page["plans"]}
    assert set(plans) == {"PP-CASH", "PP-R3"}                               # the plans of phase 1
    cash, r3 = plans["PP-CASH"], plans["PP-R3"]
    assert cash["years"] == 0 and cash["installment_egp"] == 0 and cash["frequency_ar"] == ""
    assert cash["net_price_egp"] == round(card["price_egp"] * (1 - cash["discount_pct"] / 100))
    assert r3["down_payment_pct"] == 30 and r3["years"] == 3 and r3["installments_count"] == 12
    assert r3["frequency_ar"] == "كل 3 شهور"
    assert abs(r3["down_payment_egp"] + 12 * r3["installment_egp"] - r3["net_price_egp"]) <= 12   # rounding only


async def test_a_unit_whose_price_is_being_updated_says_so(api: Api) -> None:
    _, salma = await api.customer()
    page = await api.unit("E-306", salma)                                   # two price sources disagree
    assert page["card"]["status"] == "available" and page["card"]["price_egp"] is None
    assert page["price_note_ar"] == "السعر بيتحدّث حاليًا" and page["plans"] == []


async def test_a_sold_unit_opens_without_price_and_points_to_similar_ones(api: Api) -> None:
    _, salma = await api.customer()
    async with api.db.session() as s:
        sold = await s.scalar(select(Unit.code).where(Unit.status == UnitStatus.SOLD).order_by(Unit.code).limit(1))
    assert sold is not None
    page = await api.unit(sold, salma)
    assert page["card"]["status"] == "sold" and page["card"]["price_egp"] is None
    assert page["price_note_ar"] is None and page["plans"] == []
    assert page["similar_url"].startswith("/units?type=")


async def test_an_unknown_code_is_a_clear_404(api: Api) -> None:
    _, salma = await api.customer()
    r = await api.http.get("/api/v1/units/Z-999", headers=salma)
    assert r.status_code == 404 and r.json()["error"]["message_ar"] == "الوحدة دي مش موجودة."


async def test_the_photos_and_video_in_order(api: Api) -> None:
    _, salma = await api.customer()
    async with UnitOfWork(api.db) as uow:
        unit_id = await uow.session.scalar(select(Unit.id).where(Unit.code == "A-019"))
        assert unit_id is not None
        await MediaRepository(uow.session).replace([unit_id], ["photos/aaaaaaaaaaaaaaaa", "photos/bbbbbbbbbbbbbbbb"],
                                                   "videos/cccccccccccccccc.mp4")
        await uow.commit()
    try:
        page = await api.unit("A-019", salma)
        assert page["photos"] == [
            {"card": "/media/photos/aaaaaaaaaaaaaaaa/card.webp", "large": "/media/photos/aaaaaaaaaaaaaaaa/large.webp"},
            {"card": "/media/photos/bbbbbbbbbbbbbbbb/card.webp", "large": "/media/photos/bbbbbbbbbbbbbbbb/large.webp"}]
        assert page["video_url"] == "/media/videos/cccccccccccccccc.mp4"
        assert page["card"]["cover_url"] == page["photos"][0]["card"] and page["card"]["photo_count"] == 2
    finally:
        async with UnitOfWork(api.db) as uow:
            await MediaRepository(uow.session).replace([unit_id], [], None)
            await uow.commit()


async def test_a_view_is_recorded_once_per_half_hour(api: Api) -> None:
    salma_id, salma = await api.customer()
    for _ in range(3):                                                      # a refresh is not three views
        await api.unit("A-019", salma)
    await api.unit("A-025", salma)
    async with api.db.session() as s:
        views = await s.scalar(select(func.count()).select_from(InteractionEvent)
                               .where(InteractionEvent.customer_id == salma_id))
    assert views == 2
