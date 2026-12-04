"""The team dashboard's "المعاينات" over HTTP: the day strip, a day's hours with who booked, closing an hour
(customers can't book it; the booked one stays), cancelling with a reason the customer never sees, and حضر/محضرش
once the viewing started. Real MySQL + Redis, the real booking flow."""
from __future__ import annotations

from datetime import date, datetime, timedelta

from sqlalchemy import select, update

from daleel.db.models import AuditLog, Booking, ViewingSlot
from daleel.domain.enums import BookingStatus, StaffRole
from tests.integration.api.test_bookings_api import Api, free_slots

BOARD = "/api/v1/staff/viewings"


async def rep(api: Api) -> dict[str, str]:
    await api.container.staff.create("نور حسن", "01011111111", StaffRole.STAFF, created_by=None, password="Team2026x")
    r = await api.http.post("/api/v1/staff/auth/login", json={"phone": "01011111111", "password": "Team2026x"})
    return {"Authorization": f"Bearer {r.json()['access_token']}"}


async def test_a_day_closing_an_hour_cancelling_and_attendance(api: Api) -> None:
    _, salma = await api.customer(1)
    _, omar = await api.customer(2)
    nour = await rep(api)
    first, second = free_slots(await api.calendar("A-019", salma))[:2]
    assert (await api.book("A-019", first["starts_at"], salma)).status_code == 201
    day = datetime.fromisoformat(first["starts_at"]).date()

    strip = (await api.http.get(BOARD, headers=nour)).json()
    assert len(strip["days"]) == 14 and strip["days"][1]["hint_ar"] == "النهارده"
    assert next(d for d in strip["days"] if d["day"] == day.isoformat())["viewings"] == 1
    assert any(d["closed"] for d in strip["days"])                          # Friday

    board = (await api.http.get(f"{BOARD}/days/{day}", headers=nour)).json()
    hour = next(h for h in board["hours"] if h["starts_at"] == first["starts_at"])
    [row] = hour["viewings"]
    assert row["unit_code"] == "A-019" and row["state"] == "booked" and row["can_cancel"] and not row["can_mark"]
    assert board["numbers"] == {"total": 1, "attended": 0, "no_show": 0, "pending": 1}

    r = await api.http.post(f"{BOARD}/hours/{hour['id']}/close", headers=nour)    # the booked one stays
    assert r.json()["closed"] is True and r.json()["booked"] == 1
    states = {s["starts_at"]: s["state"] for d in (await api.calendar("A-025", omar))["days"] for s in d["slots"]}
    assert states[first["starts_at"]] == "full"                                    # omar can't book it
    refused = await api.book("A-025", first["starts_at"], omar)
    assert refused.status_code != 201
    assert (await api.http.post(f"{BOARD}/hours/{hour['id']}/open", headers=nour)).json()["closed"] is False

    r = await api.http.post(f"{BOARD}/{row['code']}/attendance", headers=nour, json={"attended": True})
    assert r.status_code == 409                                                    # not started yet
    r = await api.http.post(f"{BOARD}/{row['code']}/cancel", headers=nour, json={"reason": "no_staff"})
    assert r.status_code == 200 and r.json()["cancel_reason_ar"] == "مفيش حد فاضي"
    async with api.db.session() as s:
        booking = await s.scalar(select(Booking).where(Booking.code == row["code"]))
        assert booking is not None and booking.status is BookingStatus.CANCELLED and booking.cancel_reason
    [(_, mail, _)] = [m for m in api.mail.sent if m[2] == "viewing_cancelled_team"]
    assert "مفيش حد فاضي" not in mail.html and row["code"] in mail.subject       # never the reason
    mine = (await api.http.get("/api/v1/me/viewings", headers=salma)).json()
    assert all(v["code"] != row["code"] or v["status"] == "cancelled" for v in mine.get("viewings", []))

    # a viewing that already started: حضر / محضرش (and a mistake flipped)
    assert (await api.book("A-019", second["starts_at"], salma)).status_code == 201
    async with api.db.session() as s:
        code = await s.scalar(select(Booking.code).where(Booking.status == BookingStatus.BOOKED))
        slot_id = await s.scalar(select(Booking.slot_id).where(Booking.code == code))
        await s.execute(update(ViewingSlot).where(ViewingSlot.id == slot_id)
                        .values(starts_at=api.container.clock.now_utc() - timedelta(minutes=30)))
        await s.commit()
    r = await api.http.post(f"{BOARD}/{code}/attendance", headers=nour, json={"attended": False})
    assert r.json()["state"] == "no_show"
    r = await api.http.post(f"{BOARD}/{code}/attendance", headers=nour, json={"attended": True})
    assert r.json()["state"] == "attended"
    assert (await api.http.post(f"{BOARD}/{code}/cancel", headers=nour, json={"reason": "other"})).status_code == 409
    async with api.db.session() as s:
        actions = set((await s.scalars(select(AuditLog.action))).all())
    assert {"slot.close", "slot.open", "booking.cancelled_by_team", "booking.no_show", "booking.attended"} <= actions


async def test_the_board_is_for_the_team(api: Api) -> None:
    _, salma = await api.customer(1)
    assert (await api.http.get(BOARD)).status_code == 401
    assert (await api.http.get(BOARD, headers=salma)).status_code == 401
    nour = await rep(api)
    assert (await api.http.get(f"{BOARD}/days/{date(2026, 11, 27)}", headers=nour)).json()["closed"] is True  # Friday
