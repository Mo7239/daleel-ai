"""The team dashboard's accounts over HTTP: staff sign in with their mobile number, a temporary password must be
changed first, and only an admin manages the team (add, new password, disable, enable, delete) — every action in the
audit log, never the password. Real MySQL + Redis."""
from __future__ import annotations

from typing import Any

from sqlalchemy import select

from daleel.db.models import AuditLog
from daleel.domain.enums import StaffRole
from tests.integration.api.test_bookings_api import Api

LOGIN = "/api/v1/staff/auth/login"
TEAM = "/api/v1/staff/team"


async def sign_in(api: Api, phone: str, password: str) -> dict[str, str]:
    r = await api.http.post(LOGIN, json={"phone": phone, "password": password})
    assert r.status_code == 200, r.text
    return {"Authorization": f"Bearer {r.json()['access_token']}"}


async def an_admin(api: Api) -> dict[str, str]:
    await api.container.staff.create("محمد واصف", "01000000001", StaffRole.ADMIN, created_by=None,
                                     password="Admin2026x")
    return await sign_in(api, "01000000001", "Admin2026x")


async def test_an_admin_adds_someone_who_must_choose_a_password_first(api: Api) -> None:
    admin = await an_admin(api)
    r = await api.http.post(TEAM, headers=admin, json={"full_name": "  هبة   علي ", "phone": "0111 222 3333"})
    assert r.status_code == 201
    body: dict[str, Any] = r.json()
    temporary = body["temporary_password"]
    assert body["member"] | {"id": "x", "created_at": "x"} == {
        "id": "x", "full_name": "هبة علي", "phone": "01112223333", "role": "staff", "status": "must_change",
        "last_login_at": None, "created_at": "x", "is_me": False}
    again = await api.http.post(TEAM, headers=admin, json={"full_name": "حد تاني", "phone": "01112223333"})
    assert again.status_code == 409 and again.json()["error"]["code"] == "phone_taken"

    hiba = await sign_in(api, "01112223333", temporary)
    blocked = await api.http.get(TEAM, headers=hiba)                       # nothing before the new password
    assert blocked.status_code == 403 and blocked.json()["error"]["code"] == "password_change_required"
    r = await api.http.post("/api/v1/staff/auth/password", headers=hiba,
                            json={"current_password": temporary, "new_password": "Hiba2026x"})
    assert r.status_code == 204
    me = (await api.http.get("/api/v1/staff/me", headers=hiba)).json()
    assert (me["full_name"], me["phone"], me["must_change_password"]) == ("هبة علي", "01112223333", False)
    assert (await api.http.get(TEAM, headers=hiba)).status_code == 403          # staff, not admin

    team = (await api.http.get(TEAM, headers=admin)).json()["members"]
    assert [(m["full_name"], m["role"], m["status"], m["is_me"]) for m in team] == [
        ("محمد واصف", "admin", "active", True), ("هبة علي", "staff", "active", False)]


async def test_new_password_disable_enable_delete_and_the_audit_trail(api: Api) -> None:
    admin = await an_admin(api)
    added = (await api.http.post(TEAM, headers=admin, json={"full_name": "نور حسن", "phone": "01012345678"})).json()
    nour_id, first = added["member"]["id"], added["temporary_password"]
    nour = await sign_in(api, "01012345678", first)

    r = await api.http.post(f"{TEAM}/{nour_id}/password", headers=admin)        # forgot it
    fresh = r.json()["temporary_password"]
    assert r.status_code == 200 and fresh != first and r.json()["member"]["status"] == "must_change"
    assert (await api.http.get("/api/v1/staff/me", headers=nour)).status_code == 401   # signed out everywhere
    assert (await api.http.post(LOGIN, json={"phone": "01012345678", "password": first})).status_code == 401
    nour = await sign_in(api, "01012345678", fresh)

    r = await api.http.post(f"{TEAM}/{nour_id}/disable", headers=admin)
    assert r.json()["status"] == "disabled"
    assert (await api.http.get("/api/v1/staff/me", headers=nour)).status_code == 401
    assert (await api.http.post(LOGIN, json={"phone": "01012345678", "password": fresh})).status_code == 401
    assert (await api.http.post(f"{TEAM}/{nour_id}/enable", headers=admin)).json()["status"] == "must_change"
    await sign_in(api, "01012345678", fresh)

    assert (await api.http.delete(f"{TEAM}/{nour_id}", headers=admin)).status_code == 204
    assert [m["full_name"] for m in (await api.http.get(TEAM, headers=admin)).json()["members"]] == ["محمد واصف"]
    assert (await api.http.post(f"{TEAM}/{nour_id}/enable", headers=admin)).status_code == 404

    async with api.db.session() as s:
        rows = (await s.execute(select(AuditLog.action, AuditLog.before, AuditLog.after)
                                .where(AuditLog.entity_id == nour_id).order_by(AuditLog.id))).all()
    assert [a for a, _, _ in rows] == ["staff.create", "staff.reset_password", "staff.disable", "staff.enable",
                                       "staff.delete"]
    assert fresh not in str(rows) and first not in str(rows)                  # never the password


async def test_an_admin_cannot_lock_themselves_out(api: Api) -> None:
    admin = await an_admin(api)
    me = (await api.http.get(TEAM, headers=admin)).json()["members"][0]["id"]
    for path in (f"{TEAM}/{me}/disable", f"{TEAM}/{me}/password"):
        r = await api.http.post(path, headers=admin)
        assert r.status_code == 403 and "حسابك" in r.json()["error"]["message_ar"]
    assert (await api.http.delete(f"{TEAM}/{me}", headers=admin)).status_code == 403
    bad = await api.http.post(TEAM, headers=admin, json={"full_name": "س", "phone": "123"})
    assert bad.status_code == 422
