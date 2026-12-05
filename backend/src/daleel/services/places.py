"""Where things are on the map (batch T1).

    a project   one pin, set by an admin (the project form, or later from its row). Every unit of it is there.
    a unit      its project's pin, unless it has its own ("نفس مكان المشروع" unticked): a flat for rent somewhere
                else in the city, say.
    a link      the team usually has a Google Maps link: pasted, it gives the pin. A full link carries the
                coordinates; a short one (maps.app.goo.gl) is followed to the full one — only Google's short-link
                hosts are ever contacted, over HTTPS, and only the address it redirects to is read.

A pin must be inside Egypt (a typo in a coordinate is caught before it reaches a customer's map).
"""
from __future__ import annotations

import asyncio
import re
import urllib.error
import urllib.request
import uuid
from decimal import Decimal
from urllib.parse import unquote, urlsplit

from pydantic import BaseModel, Field
from sqlalchemy import select
from sqlalchemy.orm import selectinload

from daleel.core.clock import Clock
from daleel.core.errors import NotFound, ValidationFailed
from daleel.core.logging import get_logger
from daleel.db.models import AuditLog, Building, Phase, Project, Unit
from daleel.db.session import Database
from daleel.domain.enums import ActorType

log = get_logger(__name__)

LAT = (Decimal("21.5"), Decimal("32.0"))          # Egypt, with a margin
LNG = (Decimal("24.5"), Decimal("37.5"))
SHORT_HOSTS = frozenset({"maps.app.goo.gl", "goo.gl"})
GOOGLE = re.compile(r"(^|\.)google\.[a-z.]+$")
RESOLVE_TIMEOUT_S = 6.0
MAX_HOPS = 4
_PAIR = r"(-?\d{1,2}\.\d{3,})[\s+]*,[\s+]*(-?\d{1,3}\.\d{3,})"      # "30.05,31.53" · "30.05,+31.53" (a space)
_PATTERNS = (re.compile(r"!3d(-?\d+\.\d+)!4d(-?\d+\.\d+)"),        # the place itself (data=…!3d<lat>!4d<lng>)
             re.compile(r"[?&](?:q|query|ll|destination|daddr)=" + _PAIR),
             re.compile(r"@" + _PAIR),                               # the map's centre
             re.compile(r"/place/" + _PAIR),
             re.compile(r"/search/" + _PAIR))
# a dropped pin's degrees, minutes, seconds: 30°02'37.8"N 31°27'12.3"E (in /place/ or /search/, spaces as "+")
_DMS = re.compile(r"(\d{1,2})°\s*(\d{1,2})'\s*(\d{1,2}(?:\.\d+)?)\"?\s*([NS])[\s+,]*"
                  r"(\d{1,3})°\s*(\d{1,2})'\s*(\d{1,2}(?:\.\d+)?)\"?\s*([EW])")
NOT_EGYPT_AR = "المكان ده برا مصر — راجع الإحداثيات أو اللينك."


# ------------------------------------------------------------------------------------------------ input / output
class PlaceIn(BaseModel):
    """Input: a pin (checked to be in Egypt by `check_pin`, so the team reads why in Arabic)."""
    lat: Decimal = Field(ge=-90, le=90, max_digits=9, decimal_places=6)
    lng: Decimal = Field(ge=-180, le=180, max_digits=9, decimal_places=6)


class UnitPlaceIn(BaseModel):
    """Input: a unit's place — its project's, or its own pin."""
    same_as_project: bool = True
    pin: PlaceIn | None = None


def check_pin(pin: PlaceIn) -> PlaceIn:
    if not (LAT[0] <= pin.lat <= LAT[1] and LNG[0] <= pin.lng <= LNG[1]):
        raise ValidationFailed(NOT_EGYPT_AR)
    return pin


class LinkIn(BaseModel):
    link: str = Field(min_length=8, max_length=2000)


class PinOut(BaseModel):
    lat: float
    lng: float


class PlaceOut(BaseModel):
    """Output: where a unit is (the site's map)."""
    lat: float
    lng: float
    maps_url: str                     # opens Google Maps at the pin
    own: bool                         # the unit's own pin (not its project's)


class UnitPlaceOut(BaseModel):
    """Output: a unit's place on the team's form."""
    same_as_project: bool
    pin: PinOut | None                # where it shows (its own, or its project's); None: neither is pinned
    project_pin: PinOut | None


def maps_url(lat: float, lng: float) -> str:
    return f"https://www.google.com/maps/search/?api=1&query={lat:.6f},{lng:.6f}"


def _pin(lat: Decimal | None, lng: Decimal | None) -> PinOut | None:
    return PinOut(lat=float(lat), lng=float(lng)) if lat is not None and lng is not None else None


def place_of(unit: Unit, project: Project) -> PlaceOut | None:
    """The unit's own pin, else its project's; None when neither is pinned."""
    if unit.lat is not None and unit.lng is not None:
        return PlaceOut(lat=float(unit.lat), lng=float(unit.lng), maps_url=maps_url(float(unit.lat), float(unit.lng)),
                        own=True)
    if project.lat is not None and project.lng is not None:
        return PlaceOut(lat=float(project.lat), lng=float(project.lng),
                        maps_url=maps_url(float(project.lat), float(project.lng)), own=False)
    return None


def unit_place(unit: Unit, project: Project) -> UnitPlaceOut:
    own = _pin(unit.lat, unit.lng)
    proj = _pin(project.lat, project.lng)
    return UnitPlaceOut(same_as_project=own is None, pin=own or proj, project_pin=proj)


def apply_unit_place(unit: Unit, body: UnitPlaceIn | None) -> None:
    """Set (or clear) a unit's own pin. None / same_as_project: its project's."""
    if body is None or body.same_as_project:
        unit.lat = unit.lng = None
        return
    if body.pin is None:
        raise ValidationFailed("حط دبوس الوحدة على الخريطة، أو علّم «نفس مكان المشروع».")
    check_pin(body.pin)
    unit.lat, unit.lng = body.pin.lat, body.pin.lng


def parse_maps_link(url: str) -> tuple[Decimal, Decimal] | None:
    """The coordinates in a full Google Maps link (the place's own first, then the map's centre)."""
    text = unquote(url)
    for pattern in _PATTERNS:
        m = pattern.search(text)
        if m:
            try:
                return Decimal(m.group(1)).quantize(Decimal("0.000001")), Decimal(m.group(2)).quantize(
                    Decimal("0.000001"))
            except ArithmeticError:
                continue
    m = _DMS.search(text)
    if m:
        def degrees(d: str, mi: str, se: str, side: str) -> Decimal:
            v = Decimal(d) + Decimal(mi) / 60 + Decimal(se) / 3600
            return (-v if side in "SW" else v).quantize(Decimal("0.000001"))
        return degrees(*m.group(1, 2, 3, 4)), degrees(*m.group(5, 6, 7, 8))
    return None


class _NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, *args, **kwargs):              # type: ignore[no-untyped-def]
        return None                                             # hand the 30x back: we read its Location ourselves


def _follow_short(url: str) -> str | None:
    """Follow a Google short link to the full one (at most MAX_HOPS redirects, Google hosts only)."""
    opener = urllib.request.build_opener(_NoRedirect)
    current = url
    for _ in range(MAX_HOPS):
        parts = urlsplit(current)
        host = (parts.hostname or "").lower()
        if parts.scheme != "https" or not (host in SHORT_HOSTS or GOOGLE.search(host)):
            return None
        if parse_maps_link(current) is not None:
            return current
        req = urllib.request.Request(current, method="GET", headers={"User-Agent": "Mozilla/5.0 (Daleel)"})
        try:
            with opener.open(req, timeout=RESOLVE_TIMEOUT_S) as resp:     # 200: no more redirects
                return str(resp.geturl())
        except urllib.error.HTTPError as e:
            location = e.headers.get("Location") if e.code in (301, 302, 303, 307, 308) else None
            if not location:
                return None
            current = location
        except (urllib.error.URLError, TimeoutError, ValueError):
            return None
    return current


class PlaceDesk:
    def __init__(self, db: Database, clock: Clock) -> None:
        self._db, self._clock = db, clock

    async def resolve(self, body: LinkIn) -> PinOut:
        """A pasted Google Maps link → its pin."""
        link = body.link.strip()
        found = parse_maps_link(link)
        if found is None:
            host = (urlsplit(link).hostname or "").lower()
            if host in SHORT_HOSTS:
                full = await asyncio.to_thread(_follow_short, link)
                found = parse_maps_link(full) if full else None
        if found is None:
            raise ValidationFailed("مش لاقي مكان في اللينك ده. افتح المكان في جوجل ماب وانسخ اللينك تاني، "
                                   "أو حط الدبوس بإيدك على الخريطة.")
        pin = check_pin(PlaceIn(lat=found[0], lng=found[1]))    # inside Egypt, or the Arabic error
        return PinOut(lat=float(pin.lat), lng=float(pin.lng))

    async def set_project(self, me_id: uuid.UUID, code: str, body: PlaceIn) -> PinOut:
        check_pin(body)
        async with self._db.session() as s:
            p = await s.scalar(select(Project).where(Project.code == code.strip().upper()).with_for_update())
            if p is None:
                raise NotFound(f"مفيش مشروع بالكود {code.strip().upper()}.")
            before = _plain(p.lat, p.lng)
            p.lat, p.lng = body.lat, body.lng
            s.add(AuditLog(occurred_at=self._clock.now_utc(), actor_type=ActorType.STAFF, actor_id=str(me_id),
                           action="project.place", entity_type="project", entity_id=str(p.id), before=before,
                           after=_plain(body.lat, body.lng)))
            await s.commit()
        log.info("project_pinned", code=code)
        return PinOut(lat=float(body.lat), lng=float(body.lng))

    async def set_unit(self, me_id: uuid.UUID, code: str, body: UnitPlaceIn) -> UnitPlaceOut:
        async with self._db.session() as s:
            u = await s.scalar(select(Unit).where(Unit.code == code.strip().upper()).with_for_update().options(
                selectinload(Unit.building).selectinload(Building.phase).selectinload(Phase.project)))
            if u is None:
                raise NotFound("الوحدة دي مش موجودة.")
            before = _plain(u.lat, u.lng)
            apply_unit_place(u, body)
            s.add(AuditLog(occurred_at=self._clock.now_utc(), actor_type=ActorType.STAFF, actor_id=str(me_id),
                           action="unit.place", entity_type="unit", entity_id=str(u.id), before=before,
                           after=_plain(u.lat, u.lng)))
            await s.commit()
            return unit_place(u, u.building.phase.project)


def _plain(lat: Decimal | None, lng: Decimal | None) -> dict[str, object] | None:
    return None if lat is None or lng is None else {"lat": str(lat), "lng": str(lng)}
