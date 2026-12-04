"""The team dashboard's "الوحدات" over HTTP: the list, uploading photos and a video, a new unit only when complete,
correcting facts (the code is fixed), the photos' order, and the status — اتحجزت cancels the other customers'
viewings with the "no longer available" email and writes on the buyer's page; back to متاحة needs a reason.
Real MySQL + Redis."""
from __future__ import annotations

import asyncio
import io
import shutil
import subprocess
from pathlib import Path

from PIL import Image

from tests.integration.api.ready import make_ready
from tests.integration.api.test_bookings_api import Api, free_slots
from tests.integration.api.test_customers_desk_api import rep

UNITS = "/api/v1/staff/units"
FACTS = {"unit_type_code": "apartment_2br", "floor": 3, "area_m2": "120.00", "garden_m2": "0", "view": "pool",
         "finishing": "fully_finished", "delivery_date": "2027-06-30", "bathrooms": 2}


def jpeg(color: tuple[int, int, int]) -> bytes:
    out = io.BytesIO()
    Image.new("RGB", (900, 600), color).save(out, "JPEG")
    return out.getvalue()


async def upload_video(api: Api, headers: dict[str, str], tmp_path: Path) -> str:
    """A real 3-second MP4 through the endpoint when ffmpeg is installed; otherwise placed in the store directly."""
    if shutil.which("ffmpeg") is None:
        api.container.media.save("videos/00112233445566aa.mp4", b"not checked here")
        return "videos/00112233445566aa.mp4"
    path = tmp_path / "tour.mp4"
    await asyncio.to_thread(subprocess.run, ["ffmpeg", "-loglevel", "error", "-f", "lavfi", "-i",
                                             "color=c=black:s=64x64:d=3", "-c:v", "libx264", "-pix_fmt", "yuv420p",
                                             str(path)], check=True)
    r = await api.http.post(f"{UNITS}/media/videos", headers=headers,
                            files={"file": ("tour.mp4", path.read_bytes(), "video/mp4")})
    assert r.status_code == 201, r.text
    assert round(r.json()["seconds"]) == 3
    return str(r.json()["key"])


async def test_a_new_unit_only_when_complete_then_corrected(api: Api, tmp_path: Path) -> None:
    _, nour = await rep(api, "نور حسن", "01011111111")
    await make_ready(api.db, "DALEEL")                     # a project takes units once a PDF of it is live (P1)
    assert (await api.http.get(UNITS)).status_code == 401

    page = (await api.http.get(UNITS, headers=nour)).json()
    assert page["counts"]["all"] == sum(page["counts"][s] for s in ("available", "reserved", "sold")) == page["total"]
    assert (await api.http.get(UNITS, params={"q": "a-019"}, headers=nour)).json()["rows"][0]["code"] == "A-019"
    choices = (await api.http.get(f"{UNITS}/choices", headers=nour)).json()
    a = next(b for b in choices["buildings"] if b["code"] == "A")
    assert a["next_code"].startswith("A-") and len(choices["types"]) == 4

    keys = []
    for color in ((200, 60, 60), (60, 200, 60), (60, 60, 200)):
        r = await api.http.post(f"{UNITS}/media/photos", headers=nour,
                                files={"file": ("p.jpg", jpeg(color), "image/jpeg")})
        assert r.status_code == 201, r.text
        keys.append(r.json()["key"])
    r = await api.http.post(f"{UNITS}/media/photos", headers=nour,
                            files={"file": ("x.jpg", b"not a photo", "image/jpeg")})
    assert r.status_code == 422
    video = await upload_video(api, nour, tmp_path)

    new = {**FACTS, "building_id": a["id"], "code": a["next_code"], "photo_keys": keys, "video_key": video,
           "price_egp": 6_500_000}
    assert (await api.http.post(UNITS, headers=nour, json={k: v for k, v in new.items() if k != "price_egp"})
            ).status_code == 422                                                   # no price, no unit
    assert (await api.http.post(UNITS, headers=nour, json={**new, "photo_keys": keys[:2]})).status_code == 422
    assert (await api.http.post(UNITS, headers=nour, json={k: v for k, v in new.items() if k != "video_key"})
            ).status_code == 422
    assert (await api.http.post(UNITS, headers=nour, json={**new, "code": "B-999"})).status_code == 422
    assert (await api.http.post(UNITS, headers=nour, json={**new, "photo_keys": [*keys[:2], "photos/0000000000000000"]})
            ).status_code == 422                                                   # never uploaded
    r = await api.http.post(UNITS, headers=nour, json=new)
    assert r.status_code == 201, r.text
    unit = r.json()
    assert unit["status"] == "available" and [p["key"] for p in unit["photos"]] == keys
    assert unit["video"]["key"] == video
    assert unit["price_ar"] == "مستنية سعر" and unit["listed"] is False and unit["price_request"]
    assert (await api.http.post(UNITS, headers=nour, json=new)).status_code == 409   # the code is taken
    _, salma = await api.customer(1)
    assert (await api.http.get(f"/api/v1/units/{a['next_code']}", headers=salma)).status_code == 404  # hidden
    _, boss = await rep(api, "محمد واصف", "01099999999", admin=True)
    r = await api.http.post(f"/api/v1/staff/prices/requests/{unit['price_request']}/approve", headers=boss)
    assert r.status_code == 200, r.text
    site = await api.http.get(f"/api/v1/units/{a['next_code']}", headers=salma)    # on the site once priced
    assert site.status_code == 200, site.text

    code = a["next_code"]
    r = await api.http.patch(f"{UNITS}/{code}", headers=nour, json={**FACTS, "area_m2": "125.50"})
    assert r.json()["facts"]["area_m2"] == "125.50"
    assert r.json()["history"][0]["text"] == "نور حسن غيّر المساحة من 120 م² لـ 125.5 م²"
    assert (await api.http.patch(f"{UNITS}/{code}", headers=nour, json={**FACTS, "area_m2": "125.50"})
            ).status_code == 409                                                   # nothing changed
    r = await api.http.put(f"{UNITS}/{code}/media", headers=nour, json={"photo_keys": keys[::-1], "video_key": video})
    assert [p["key"] for p in r.json()["photos"]] == keys[::-1]
    assert r.json()["history"][0]["text"] == "نور حسن غيّر الغلاف"
    assert (await api.http.put(f"{UNITS}/{code}/media", headers=nour, json={"photo_keys": keys[:2], "video_key": video})
            ).status_code == 422                                                   # never below 3 photos
    assert [h["text"] for h in r.json()["history"]][-1] == "نور حسن ضاف الوحدة"


async def test_reserving_cancels_the_others_viewings_and_back_needs_a_reason(api: Api) -> None:
    salma_id, salma = await api.customer(1)
    _, omar = await api.customer(2)
    _, nour = await rep(api, "نور حسن", "01011111111")
    slots = free_slots(await api.calendar("A-019", salma))
    assert (await api.book("A-019", slots[0]["starts_at"], salma, key="key-salma-001")).status_code == 201
    assert (await api.book("A-019", slots[1]["starts_at"], omar, key="key-omar-0001")).status_code == 201
    one = (await api.http.get(f"{UNITS}/A-019", headers=nour)).json()
    assert len(one["viewings"]) == 2

    impact = (await api.http.get(f"{UNITS}/A-019/impact", params={"customer_id": str(salma_id)}, headers=nour)).json()
    assert len(impact["viewings"]) == 1 and impact["viewings"][0]["customer_id"] != str(salma_id)
    api.mail.sent.clear()
    r = await api.http.post(f"{UNITS}/A-019/status", headers=nour,
                            json={"status": "reserved", "customer_id": str(salma_id)})
    assert r.status_code == 200, r.text
    assert r.json()["cancelled"] == 1 and r.json()["unit"]["status"] == "reserved"
    assert len(r.json()["unit"]["viewings"]) == 1                                  # the buyer's own stays
    [(to, email, kind)] = api.mail.sent
    assert to.value == "u2@example.com" and kind == "viewing_cancelled_unit_gone" and "مبقتش متاحة" in email.text
    timeline = (await api.http.get(f"/api/v1/staff/customers/{salma_id}", headers=nour)).json()["timeline"]
    assert any(t["text"] == "نور حسن حجزله A-019" for t in timeline)
    assert (await api.http.post(f"{UNITS}/A-019/status", headers=nour, json={"status": "reserved"})).status_code == 409

    assert (await api.http.post(f"{UNITS}/A-019/status", headers=nour, json={"status": "available"})
            ).status_code == 422
    r = await api.http.post(f"{UNITS}/A-019/status", headers=nour,
                            json={"status": "available", "reason": "الحجز اتلغى، العميل مدفعش"})
    assert r.json()["unit"]["status"] == "available"
    texts = [h["text"] for h in r.json()["unit"]["history"]]
    assert texts[0] == 'نور حسن رجّعها متاحة: "الحجز اتلغى، العميل مدفعش"'
    assert texts[1].startswith("نور حسن حجزها لـ ")
