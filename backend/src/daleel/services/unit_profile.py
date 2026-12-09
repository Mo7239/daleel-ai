"""One unit's page: everything about it, from the same rules the agent uses (no second source of facts).

    the unit (any status: an old chat card, a favorite or a shared link may point to a sold one)
      + its card (the official price only when it may be said)
      + its photos (cover first) and video
      + the payment plans (PricingService.payment_options: the very numbers the agent quotes)
      + a "viewed" event for the recommender (one per customer and unit per half hour)
      + the customer's upcoming viewing of this unit, if any (shown instead of the booking button)
      + where it is on the map, and whether it has a 3D tour (the page loads the tour when it is opened; batch T1)

A flat for rent (batch R1) shows its monthly rent and its terms (on the card), never payment plans.
A unit that is sold or reserved shows no price and no plans, and points to similar available units instead.
An available unit whose price may not be said (two sources disagree, or no approved list today) says
"السعر بيتحدّث حاليًا" instead of a number.
"""
from __future__ import annotations

import uuid
from datetime import timedelta
from urllib.parse import urlencode

from pydantic import BaseModel
from sqlalchemy import select

from daleel.core.clock import Clock
from daleel.core.errors import NotFound
from daleel.core.logging import get_logger
from daleel.db.models import InteractionEvent, ProjectLiveModel, ProjectMasterplan
from daleel.db.session import Database
from daleel.db.uow import UnitOfWork
from daleel.domain.enums import InteractionKind, Market, UnitStatus
from daleel.domain.labels import CONSTRUCTION_AR, FREQUENCY_AR
from daleel.domain.pricing import PlanOption, QuoteStatus
from daleel.repositories.catalog import UnitRepository
from daleel.repositories.media import MediaRepository
from daleel.services.booking import BookingService
from daleel.services.cards import UnitCard, Where
from daleel.services.catalog import unit_details
from daleel.services.media import MediaStore, photo_urls
from daleel.services.places import PlaceOut, place_of
from daleel.services.pricing import PricingService
from daleel.services.tours import TourBrief, brief_of
from daleel.services.viewings import MyViewing

log = get_logger(__name__)

PRICE_UPDATING_AR = "السعر بيتحدّث حاليًا"
VIEW_AGAIN_AFTER = timedelta(minutes=30)         # a refresh or a quick back-and-forth is one view, not ten


class PhotoOut(BaseModel):
    card: str                                    # 640 wide: thumbnails
    large: str                                   # 1600 wide: the gallery


class PlanOut(BaseModel):
    """Output: one payment plan, computed by PricingService (the agent quotes the same numbers)."""
    code: str                                    # "PP-R3"
    name_ar: str                                 # "استلام فوري على 3 سنوات"
    discount_pct: float                          # the plan's own discount for this phase (0 = none)
    net_price_egp: int                           # the price after that discount
    down_payment_pct: float
    down_payment_egp: int
    years: int                                   # 0 = cash
    installments_count: int
    installment_egp: int                         # 0 for cash
    frequency_ar: str                            # "كل 3 شهور" ("" for cash)

    @classmethod
    def of(cls, plan: PlanOption) -> PlanOut:
        return cls(code=plan.plan_code, name_ar=plan.name_ar, discount_pct=float(plan.discount_pct),
                   net_price_egp=plan.net_price_egp, down_payment_pct=float(plan.down_payment_pct),
                   down_payment_egp=plan.down_payment_egp, years=plan.years,
                   installments_count=plan.installments_count, installment_egp=plan.installment_egp,
                   frequency_ar=FREQUENCY_AR[plan.frequency])


class UnitProfile(BaseModel):
    """Output: GET /units/{code} — the unit's page."""
    card: UnitCard                               # the same card as the list and the chat (price None = not said)
    price_note_ar: str | None                    # "السعر بيتحدّث حاليًا": available, but its price may not be said
    building: str                                # "A"
    phase_code: str                              # "P1"
    construction_ar: str                         # "جاهزة للاستلام" / "تحت الإنشاء" / "على الخريطة"
    construction_pct: int
    project_ar: str                              # "دليل"
    location_ar: str                             # "التجمع الخامس، القاهرة الجديدة"
    photos: list[PhotoOut]
    video_url: str | None
    plans: list[PlanOut]                         # empty unless the unit is available and its price may be said
    similar_url: str                             # its market's page filtered to the same type and project
    my_viewing: MyViewing | None = None          # this customer's upcoming viewing of this unit
    place: PlaceOut | None = None                # its pin (its own or its project's); None: not pinned yet
    tour: TourBrief | None = None                # its 3D tour, when it has one (GET /units/{code}/tour)
    model_project: str | None = None             # its project's code when the project has a 3D model (M1 or M3)


class UnitProfiles:
    def __init__(self, db: Database, pricing: PricingService, store: MediaStore, clock: Clock,
                 bookings: BookingService) -> None:
        self._db = db
        self._pricing = pricing
        self._store = store
        self._clock = clock
        self._bookings = bookings

    async def profile(self, unit_code: str, customer_id: uuid.UUID) -> UnitProfile:
        """Input: the unit's code (any case), the signed-in customer. Output: the unit's page.
        NotFound (Arabic) for a code that doesn't exist."""
        async with self._db.session() as s:
            unit = await UnitRepository(s).get_by_code(unit_code)
            if unit is None:
                raise NotFound("الوحدة دي مش موجودة.", unit_code=unit_code)
            photos, video = await MediaRepository(s).media_of(unit.id)
            tour = await brief_of(s, unit)
            pid = unit.building.phase.project_id
            modelled = (await s.scalar(select(ProjectMasterplan.id).where(ProjectMasterplan.project_id == pid))
                        or await s.scalar(select(ProjectLiveModel.id).where(ProjectLiveModel.project_id == pid)))
        quote = (await self._pricing.quotes_for([unit]))[unit.code]
        details = unit_details(unit, quote)
        available = unit.status is UnitStatus.AVAILABLE
        plans: list[PlanOut] = []
        phase = unit.building.phase
        project = phase.project
        if available and quote.status is QuoteStatus.OK and project.market is Market.SALE:
            plans = [PlanOut.of(p) for p in (await self._pricing.payment_options(unit.code)).plans]
        await self._record_view(customer_id, unit.id)
        mine = next((b for b in await self._bookings.upcoming(customer_id) if b.unit_code == unit.code), None)
        return UnitProfile(
            card=UnitCard.of(details, photos, self._store, Where.of(unit)),
            price_note_ar=PRICE_UPDATING_AR if available and quote.status is not QuoteStatus.OK else None,
            building=unit.building.code, phase_code=phase.code,
            construction_ar=CONSTRUCTION_AR[phase.construction_status], construction_pct=phase.construction_pct,
            project_ar=project.name_ar, location_ar=f"{project.district_ar}، {project.city_ar}",
            photos=[PhotoOut(card=u.card, large=u.large) for u in (photo_urls(k, self._store) for k in photos)],
            video_url=self._store.url(video) if video else None,
            plans=plans,
            similar_url=_similar_url(unit.unit_type_code.value, project.code, phase.code, project.market),
            my_viewing=MyViewing.of(mine, self._bookings.rules.slot_minutes) if mine else None,
            place=place_of(unit, project), tour=tour,
            model_project=project.code if modelled is not None else None)

    async def _record_view(self, customer_id: uuid.UUID, unit_id: uuid.UUID) -> None:
        """The recommender's input. Never breaks the page: a failure here is logged and the page still opens."""
        now = self._clock.now_utc()
        try:
            async with UnitOfWork(self._db) as uow:
                recent = await uow.session.scalar(
                    select(InteractionEvent.id).where(
                        InteractionEvent.customer_id == customer_id, InteractionEvent.unit_id == unit_id,
                        InteractionEvent.kind == InteractionKind.VIEW,
                        InteractionEvent.occurred_at >= now - VIEW_AGAIN_AFTER).limit(1))
                if recent is None:
                    uow.session.add(InteractionEvent(customer_id=customer_id, unit_id=unit_id,
                                                     kind=InteractionKind.VIEW, occurred_at=now))
                    await uow.commit()
        except Exception:
            log.exception("unit_view_not_recorded", unit_id=str(unit_id))


def _similar_url(unit_type: str, project: str, phase: str, market: Market) -> str:
    """The same type nearby: in its project (and phase, for sale) on its market's page ("/units", "/rent" or
    "/lands" — a plot's: the project's other plots)."""
    if market is Market.RENT:
        return "/rent?" + urlencode({"type": unit_type, "project": project})
    if market is Market.LAND:
        return "/lands?" + urlencode({"project": project})
    return "/units?" + urlencode({"type": unit_type, "phase": phase})
