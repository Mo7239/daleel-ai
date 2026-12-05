"""The admin's "المشاريع" page (batch P1): more than one project, each offering ONE market.

    a project   a market (تمليك / إيجار / أراضي — fixed once it exists), a name, a developer, a governorate (one of
                the 27), a city and an area, and a 2–3 letter prefix its listings take (RH → RH-001). A compound with
                flats for sale and for rent is two projects: their PDFs, listings and prices never mix.
    ready       a project takes listings only once one of its Arabic PDFs is LIVE in Daleel's search (uploaded on
                "المستندات" and fully prepared). Until then it shows why: waiting for its first PDF, being prepared,
                or the preparation failed.
    structure   every project gets one phase when it is made (rent and land: ready now; sale: its status and expected
                delivery); its buildings — a land project's blocks — are added while adding listings.
    editing     the admin may change everything but the market and the prefix (listing codes already use it): the
                name, developer, place, size, its pin and — sale — the first phase's status and expected delivery.
    deleting    the admin types the project's name. Refused while anything hangs on it (listings, documents, price
                lists, customers' records, viewings) — that is history to keep. The main project is never deleted.
    picking     every dashboard page that works on one project (documents, a new listing, viewings) offers the same
                list: `options()`, the ready ones first.

Rentals take listings from batch R1, lands from batch L1.
"""
from __future__ import annotations

import re
import uuid
from datetime import UTC, date, datetime, timedelta
from decimal import Decimal
from typing import Literal

from pydantic import BaseModel, Field, field_validator, model_validator
from sqlalchemy import delete, func, select
from sqlalchemy.ext.asyncio import AsyncSession

from daleel.core.clock import Clock
from daleel.core.errors import Conflict, NotFound, ValidationFailed
from daleel.core.logging import get_logger
from daleel.db.models import (
    AuditLog,
    Building,
    Document,
    DocumentVersion,
    Lead,
    Phase,
    PriceList,
    Project,
    Unit,
    ViewingSlot,
)
from daleel.db.session import Database
from daleel.domain.enums import (
    ActorType,
    ApprovalStatus,
    ConstructionStatus,
    DocumentAudience,
    Governorate,
    IngestionStatus,
    Market,
)
from daleel.domain.places import GOVERNORATE_AR, MARKET_AR
from daleel.services.leads import ProjectDirectory
from daleel.services.places import PinOut, PlaceIn, check_pin

log = get_logger(__name__)

PREFIX = re.compile(r"^[A-Z]{2,3}$")
BUILDING = re.compile(r"^[A-Z0-9]{1,5}$")
STALE = timedelta(minutes=15)                    # the same rule as the documents page: an older PROCESSING mark crashed
LISTINGS_NOW: frozenset[Market] = frozenset({Market.SALE, Market.RENT, Market.LAND})   # every market (batch L1)

State = Literal["ready", "preparing", "failed", "waiting"]
STATE_AR: dict[str, str] = {"ready": "جاهز للإعلانات", "preparing": "المستند بيتجهز", "failed": "تجهيز المستند فشل",
                            "waiting": "مستني أول مستند"}
CONSTRUCTION_AR: dict[ConstructionStatus, str] = {ConstructionStatus.READY: "جاهز للاستلام",
                                                  ConstructionStatus.UNDER_CONSTRUCTION: "تحت الإنشاء",
                                                  ConstructionStatus.OFF_PLAN: "على الخريطة"}


# ------------------------------------------------------------------------------------------------------- input
class ProjectIn(BaseModel):
    """Input: a new project. `construction` + `delivery`: a sale project's one phase (ignored for rent and land)."""
    market: Market
    name: str = Field(min_length=2, max_length=80)
    developer: str = Field(min_length=2, max_length=120)
    governorate: Governorate
    city: str = Field(min_length=2, max_length=60)
    area: str = Field(min_length=2, max_length=80)
    prefix: str = Field(min_length=2, max_length=3)
    total_area_feddan: Decimal | None = Field(None, gt=0, le=100_000)
    construction: ConstructionStatus | None = None
    delivery: date | None = None
    place: PlaceIn | None = None                 # its pin on the map (the form asks for it; batch T1)

    @field_validator("name", "developer", "city", "area")
    @classmethod
    def _clean(cls, v: str) -> str:
        return " ".join(v.split())

    @field_validator("prefix")
    @classmethod
    def _prefix(cls, v: str) -> str:
        v = v.strip().upper()
        if not PREFIX.fullmatch(v):
            raise ValueError("كود الإعلانات حرفين أو 3 بالإنجليزي، زي RH.")
        return v

    @model_validator(mode="after")
    def _sale_phase(self) -> ProjectIn:
        if self.market is Market.SALE and (self.construction is None or self.delivery is None):
            raise ValueError("مشروع التمليك محتاج حالته وميعاد الاستلام المتوقع.")
        return self


class ProjectEditIn(BaseModel):
    """Input: a project changed. The market and the listings' prefix stay; `construction` + `delivery`: sale only."""
    name: str = Field(min_length=2, max_length=80)
    developer: str = Field(min_length=2, max_length=120)
    governorate: Governorate
    city: str = Field(min_length=2, max_length=60)
    area: str = Field(min_length=2, max_length=80)
    total_area_feddan: Decimal | None = Field(None, gt=0, le=100_000)
    construction: ConstructionStatus | None = None
    delivery: date | None = None
    place: PlaceIn | None = None                 # None: the pin stays as it is

    @field_validator("name", "developer", "city", "area")
    @classmethod
    def _clean(cls, v: str) -> str:
        return " ".join(v.split())


class DeleteIn(BaseModel):
    confirm: str = Field(max_length=120)           # the project's name, typed by the admin


class BuildingIn(BaseModel):
    code: str = Field(min_length=1, max_length=5)

    @field_validator("code")
    @classmethod
    def _code(cls, v: str) -> str:
        v = v.strip().upper()
        if not BUILDING.fullmatch(v):
            raise ValueError("كود العمارة حروف إنجليزي أو أرقام، لحد 5، زي A أو B2.")
        return v


# ------------------------------------------------------------------------------------------------------- output
class ProjectRow(BaseModel):
    code: str
    name: str
    developer: str
    market: Market
    market_ar: str
    governorate: Governorate
    governorate_ar: str
    city: str
    area: str
    prefix: str | None                            # None: the first project (its units keep "A-019")
    example_code: str                             # "RH-001" · "A-019"
    state: State
    state_ar: str
    listings: int
    documents: int
    main: bool                                    # the deployment's main project (can't be deleted)
    can_delete: bool
    delete_blocked_ar: str | None                 # why not, in one line
    pin: PinOut | None = None                     # where it is on the map; None: not pinned yet (batch T1)
    total_area_feddan: float | None = None
    construction: ConstructionStatus | None = None   # sale: its first phase (the edit form starts from these)
    delivery: date | None = None


class ProjectsOut(BaseModel):
    rows: list[ProjectRow]
    counts: dict[str, int]                        # "all" + per market


class ProjectOption(BaseModel):
    """One entry of the project picker (documents, a new listing, viewings)."""
    code: str
    name: str
    market: Market
    market_ar: str
    place_ar: str                                 # "الدقهلية · طلخا"
    ready: bool
    takes_listings: bool                          # ready AND its market's listing form exists
    why_not_ar: str | None                        # "مستني أول مستند عربي"
    main: bool


class BuildingOut(BaseModel):
    id: uuid.UUID
    code: str


# ------------------------------------------------------------------------------------------------------- helpers
def place_ar(p: Project) -> str:
    return f"{GOVERNORATE_AR[p.governorate]} · {p.city_ar}"


def example_code(p: Project) -> str:
    return f"{p.listing_prefix}-001" if p.listing_prefix else "A-019"


class ProjectsDesk:
    def __init__(self, db: Database, clock: Clock, projects: ProjectDirectory) -> None:
        self._db, self._clock, self._projects = db, clock, projects

    # ================================================================ reading
    async def board(self) -> ProjectsOut:
        async with self._db.session() as s:
            projects = list(await s.scalars(select(Project).order_by(Project.created_at, Project.code)))
            states = await self._states(s, [p.id for p in projects])
            listings = await self._listings(s)
            documents = dict((await s.execute(select(Document.project_id, func.count()).group_by(
                Document.project_id))).all())
            blocks = {p.id: await self._blocker(s, p) for p in projects}
            firsts = await self._first_phases(s)
        rows = [self._row(p, states[p.id], listings.get(p.id, 0), documents.get(p.id, 0), blocks[p.id],
                          firsts.get(p.id)) for p in projects]
        counts = {"all": len(rows), **{m.value: sum(r.market is m for r in rows) for m in Market}}
        return ProjectsOut(rows=rows, counts=counts)

    async def options(self, market: Market | None = None) -> list[ProjectOption]:
        """The picker: ready projects first, then by name."""
        async with self._db.session() as s:
            stmt = select(Project).order_by(Project.name_ar)
            if market is not None:
                stmt = stmt.where(Project.market == market)
            projects = list(await s.scalars(stmt))
            states = await self._states(s, [p.id for p in projects])
        out = []
        for p in projects:
            ready = states[p.id] == "ready"
            form = p.market in LISTINGS_NOW
            why = None if ready and form else (
                "مستني أول مستند عربي" if states[p.id] == "waiting" else
                STATE_AR[states[p.id]] if not ready else f"إعلانات ال{MARKET_AR[p.market]} جاية قريب")
            out.append(ProjectOption(code=p.code, name=p.name_ar, market=p.market, market_ar=MARKET_AR[p.market],
                                     place_ar=place_ar(p), ready=ready, takes_listings=ready and form,
                                     why_not_ar=why, main=p.code == self._projects.main_code))
        return sorted(out, key=lambda o: (not o.takes_listings, not o.ready, o.name))

    async def require_listings(self, project_id: uuid.UUID) -> Project:
        """For adding a listing: the project exists, is ready (a live Arabic PDF) and its form exists."""
        async with self._db.session() as s:
            p = await s.get(Project, project_id)
            if p is None:
                raise NotFound("المشروع ده مش موجود.")
            state = (await self._states(s, [p.id]))[p.id]
        if state != "ready":
            raise Conflict(f"مينفعش تضيف إعلانات في {p.name_ar} لسه: {STATE_AR[state]}. ارفع مستند عربي ليه "
                           "من صفحة المستندات واستنى لما يجهز.")
        if p.market not in LISTINGS_NOW:
            raise Conflict(f"إعلانات ال{MARKET_AR[p.market]} جاية في التحديث الجاي.")
        return p

    # ================================================================ changing
    async def create(self, me_id: uuid.UUID, body: ProjectIn) -> ProjectRow:
        today = self._clock.today_local()
        if body.place is not None:
            check_pin(body.place)
        async with self._db.session() as s:
            if await s.scalar(select(Project.id).where(Project.name_ar == body.name)):
                raise Conflict(f"فيه مشروع اسمه {body.name} قبل كده.")
            taken = await s.scalar(select(Project.id).where(
                (Project.listing_prefix == body.prefix) | (Project.code == body.prefix)))
            if taken:
                raise Conflict(f"كود الإعلانات {body.prefix} متاخد لمشروع تاني. اختار كود تاني.")
            if body.market is Market.SALE and body.delivery is not None and body.delivery < today \
                    and body.construction is not ConstructionStatus.READY:
                raise ValidationFailed("ميعاد الاستلام عدّى، فالمشروع يبقى جاهز للاستلام.")
            p = Project(code=body.prefix, name_ar=body.name, developer_ar=body.developer, market=body.market,
                        governorate=body.governorate, city_ar=body.city, district_ar=body.area,
                        total_area_feddan=body.total_area_feddan, listing_prefix=body.prefix,
                        lat=body.place.lat if body.place else None, lng=body.place.lng if body.place else None)
            s.add(p)
            await s.flush()
            if body.market in (Market.RENT, Market.LAND):
                s.add(Phase(project_id=p.id, code="P1", name_ar="المشروع", construction_status=ConstructionStatus.READY,
                            construction_pct=100, delivery_date=today))
            elif body.market is Market.SALE:
                assert body.construction is not None and body.delivery is not None   # the validator guarantees it
                pct = {ConstructionStatus.READY: 100, ConstructionStatus.UNDER_CONSTRUCTION: 50,
                       ConstructionStatus.OFF_PLAN: 0}[body.construction]
                s.add(Phase(project_id=p.id, code="P1", name_ar="المرحلة الأولى", construction_status=body.construction,
                            construction_pct=pct, delivery_date=body.delivery))
            s.add(self._audit(me_id, "project.create", p.id, None, body.model_dump(mode="json")))
            await s.commit()
            code = p.code
        log.info("project_created", code=code, market=body.market.value)
        return next(r for r in (await self.board()).rows if r.code == code)

    async def edit(self, me_id: uuid.UUID, code: str, body: ProjectEditIn) -> ProjectRow:
        """Everything but the market and the prefix. A sale project's first phase takes the status and delivery."""
        if body.place is not None:
            check_pin(body.place)
        today = self._clock.today_local()
        async with self._db.session() as s:
            p = await self._get(s, code, lock=True)
            if await s.scalar(select(Project.id).where(Project.name_ar == body.name, Project.id != p.id)):
                raise Conflict(f"فيه مشروع تاني اسمه {body.name}.")
            phase = await s.scalar(select(Phase).where(Phase.project_id == p.id).order_by(Phase.code).limit(1))
            if p.market is Market.SALE:
                if body.construction is None or body.delivery is None:
                    raise ValidationFailed("مشروع التمليك محتاج حالته وميعاد الاستلام المتوقع.")
                if body.delivery < today and body.construction is not ConstructionStatus.READY:
                    raise ValidationFailed("ميعاد الاستلام عدّى، فالمشروع يبقى جاهز للاستلام.")
            before: dict[str, object] = {
                "name": p.name_ar, "developer": p.developer_ar, "governorate": p.governorate.value,
                "city": p.city_ar, "area": p.district_ar,
                "total_area_feddan": str(p.total_area_feddan) if p.total_area_feddan is not None else None}
            p.name_ar, p.developer_ar, p.governorate = body.name, body.developer, body.governorate
            p.city_ar, p.district_ar, p.total_area_feddan = body.city, body.area, body.total_area_feddan
            if body.place is not None:
                p.lat, p.lng = body.place.lat, body.place.lng
            if p.market is Market.SALE and phase is not None:
                assert body.construction is not None and body.delivery is not None
                before |= {"construction": phase.construction_status.value,
                           "delivery": phase.delivery_date.isoformat()}
                if phase.construction_status is not body.construction:
                    phase.construction_pct = {ConstructionStatus.READY: 100, ConstructionStatus.UNDER_CONSTRUCTION: 50,
                                              ConstructionStatus.OFF_PLAN: 0}[body.construction]
                phase.construction_status, phase.delivery_date = body.construction, body.delivery
            s.add(self._audit(me_id, "project.edit", p.id, before, body.model_dump(mode="json")))
            await s.commit()
            code = p.code
        log.info("project_edited", code=code)
        return next(r for r in (await self.board()).rows if r.code == code)

    async def delete(self, me_id: uuid.UUID, code: str, confirm: str) -> None:
        async with self._db.session() as s:
            p = await self._get(s, code, lock=True)
            if " ".join(confirm.split()) != p.name_ar:
                raise ValidationFailed(f"اكتب اسم المشروع ({p.name_ar}) بالظبط علشان تمسحه.")
            if (why := await self._blocker(s, p)) is not None:
                raise Conflict(why)
            phases = list(await s.scalars(select(Phase.id).where(Phase.project_id == p.id)))
            if phases:
                await s.execute(delete(Building).where(Building.phase_id.in_(phases)))
                await s.execute(delete(Phase).where(Phase.id.in_(phases)))
            await s.execute(delete(ViewingSlot).where(ViewingSlot.project_id == p.id))   # empty: no lead = no booking
            s.add(self._audit(me_id, "project.delete", p.id, {"code": p.code, "name": p.name_ar,
                                                              "market": p.market.value}, None))
            await s.delete(p)
            await s.commit()
        self._projects.forget(code)
        log.info("project_deleted", code=code)

    async def add_building(self, me_id: uuid.UUID, project_code: str, body: BuildingIn) -> BuildingOut:
        """A building (a land project's block) in the project's first phase (while adding a listing in it)."""
        async with self._db.session() as s:
            p = await self._get(s, project_code)
            phase = await s.scalar(select(Phase).where(Phase.project_id == p.id).order_by(Phase.code).limit(1))
            if phase is None:
                raise Conflict("المشروع ده لسه مالوش مرحلة.")
            if await s.scalar(select(Building.id).join(Phase).where(Phase.project_id == p.id,
                                                                    Building.code == body.code)):
                block = "بلوك" if p.market is Market.LAND else "عمارة"
                raise Conflict(f"فيه {block} {body.code} في المشروع ده قبل كده.")
            b = Building(phase_id=phase.id, code=body.code)
            s.add(b)
            await s.flush()
            s.add(self._audit(me_id, "building.create", b.id, None, {"project": p.code, "code": body.code}))
            await s.commit()
            return BuildingOut(id=b.id, code=b.code)

    # ================================================================ internals
    async def _get(self, s: AsyncSession, code: str, *, lock: bool = False) -> Project:
        stmt = select(Project).where(Project.code == code.strip().upper())
        if lock:
            stmt = stmt.with_for_update()
        p = await s.scalar(stmt)
        if p is None:
            raise NotFound(f"مفيش مشروع بالكود {code.strip().upper()}.")
        return p

    async def _states(self, s: AsyncSession, ids: list[uuid.UUID]) -> dict[uuid.UUID, State]:
        """ready: a searchable (external, indexed) document has a LIVE version. Else what its newest is doing."""
        out: dict[uuid.UUID, State] = dict.fromkeys(ids, "waiting")
        if not ids:
            return out
        rows = (await s.execute(
            select(Document.project_id, DocumentVersion.status, DocumentVersion.ingestion_status,
                   DocumentVersion.updated_at)
            .join(Document, DocumentVersion.document_id == Document.id)
            .where(Document.project_id.in_(ids), Document.indexed.is_(True),
                   Document.audience == DocumentAudience.EXTERNAL))).all()
        now = self._clock.now_utc()
        rank = {"waiting": 0, "failed": 1, "preparing": 2, "ready": 3}
        for pid, status, ingestion, updated in rows:
            state: State = "waiting"
            if status is ApprovalStatus.ACTIVE:
                state = "ready"
            elif status is ApprovalStatus.APPROVED and ingestion is IngestionStatus.PROCESSING \
                    and now - _utc(updated) < STALE:
                state = "preparing"
            elif status is ApprovalStatus.APPROVED and ingestion in (IngestionStatus.FAILED,
                                                                     IngestionStatus.PROCESSING):
                state = "failed"                  # failed, or its preparation crashed (an old PROCESSING mark)
            elif status is ApprovalStatus.APPROVED and ingestion is IngestionStatus.PENDING:
                state = "preparing"
            if rank[state] > rank[out[pid]]:
                out[pid] = state
        return out

    @staticmethod
    async def _first_phases(s: AsyncSession) -> dict[uuid.UUID, Phase]:
        phases = await s.scalars(select(Phase).order_by(Phase.project_id, Phase.code))
        out: dict[uuid.UUID, Phase] = {}
        for ph in phases:
            out.setdefault(ph.project_id, ph)
        return out

    @staticmethod
    async def _listings(s: AsyncSession) -> dict[uuid.UUID, int]:
        return dict((await s.execute(
            select(Phase.project_id, func.count(Unit.id)).join(Building, Building.phase_id == Phase.id)
            .join(Unit, Unit.building_id == Building.id).group_by(Phase.project_id))).all())

    async def _blocker(self, s: AsyncSession, p: Project) -> str | None:
        """Why the project can't be deleted (None: it can)."""
        if p.code == self._projects.main_code:
            return "ده المشروع الأساسي، مينفعش يتمسح."
        if (await self._listings(s)).get(p.id):
            return "فيه إعلانات في المشروع ده. المشروع اللي فيه إعلانات مبيتمسحش."
        if await s.scalar(select(Document.id).where(Document.project_id == p.id).limit(1)):
            return "امسح مستندات المشروع الأول من صفحة المستندات."
        if await s.scalar(select(PriceList.id).where(PriceList.project_id == p.id).limit(1)):
            return "فيه قوايم أسعار للمشروع ده."
        if await s.scalar(select(Lead.id).where(Lead.project_id == p.id).limit(1)):
            return "فيه عملاء مسجلين على المشروع ده (طلبات أو معاينات)."
        return None

    def _row(self, p: Project, state: State, listings: int, documents: int, blocked: str | None,
             phase: Phase | None = None) -> ProjectRow:
        sale = p.market is Market.SALE and phase is not None
        return ProjectRow(code=p.code, name=p.name_ar, developer=p.developer_ar, market=p.market,
                          market_ar=MARKET_AR[p.market], governorate=p.governorate,
                          governorate_ar=GOVERNORATE_AR[p.governorate], city=p.city_ar, area=p.district_ar,
                          prefix=p.listing_prefix, example_code=example_code(p), state=state,
                          state_ar=STATE_AR[state], listings=listings, documents=documents,
                          main=p.code == self._projects.main_code, can_delete=blocked is None,
                          delete_blocked_ar=blocked,
                          pin=PinOut(lat=float(p.lat), lng=float(p.lng)) if p.lat is not None and p.lng is not None
                          else None,
                          total_area_feddan=float(p.total_area_feddan) if p.total_area_feddan is not None else None,
                          construction=phase.construction_status if sale and phase else None,
                          delivery=phase.delivery_date if sale and phase else None)

    def _audit(self, me_id: uuid.UUID, action: str, entity_id: uuid.UUID, before: dict[str, object] | None,
               after: dict[str, object] | None) -> AuditLog:
        return AuditLog(occurred_at=self._clock.now_utc(), actor_type=ActorType.STAFF, actor_id=str(me_id),
                        action=action, entity_type="project", entity_id=str(entity_id), before=before, after=after)


def _utc(at: datetime) -> datetime:
    return at if at.tzinfo else at.replace(tzinfo=UTC)
