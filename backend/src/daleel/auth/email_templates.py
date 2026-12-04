"""The account and booking emails — Arabic, right-to-left, in Daleel's colours, with a plain-text twin for every one.

Email clients ignore <style> blocks and modern CSS, so everything is inline and laid out with tables. Nothing a
user typed is ever put into an email (no names, no messages): only our own text, the code, and our links.
"""
from __future__ import annotations

from dataclasses import dataclass
from html import escape

from daleel.auth.senders import CodePurpose, Notice

INK, CARD, LINE, CREAM, MUTED, BRONZE = "#0A0908", "#14120F", "#2A2622", "#EDE6DA", "#A9A195", "#D4A26C"


@dataclass(frozen=True, slots=True)
class Email:
    subject: str
    html: str
    text: str


_CODE_COPY = {
    CodePurpose.SIGNUP: ("كود تأكيد حسابك في دليل", "أهلًا بيك في دليل! ده كود تأكيد حسابك:"),
    CodePurpose.CONTACT: ("كود تأكيد الإيميل في دليل", "ده كود تأكيد الإيميل اللي ضفته لحسابك:"),
    CodePurpose.RESET: ("كود تغيير الباسورد في دليل", "طلبت تغيير الباسورد. ده الكود:"),
}


def code_email(purpose: CodePurpose, code: str, minutes_valid: int) -> Email:
    title, lead = _CODE_COPY[purpose]
    digits = " ".join(code)                                                   # easier to read and to type
    body = f"""
      <p style="margin:0 0 20px;font-size:16px;line-height:1.9;color:{CREAM}">{escape(lead)}</p>
      <div dir="ltr" style="margin:0 0 20px;padding:18px 0;text-align:center;border:1px solid {BRONZE};
           border-radius:14px;font-family:Consolas,'Courier New',monospace;font-size:34px;font-weight:700;
           letter-spacing:6px;color:{BRONZE}">{escape(digits)}</div>
      <p style="margin:0 0 8px;font-size:14px;line-height:1.8;color:{MUTED}">الكود صالح {minutes_valid} دقايق،
         وينفع مرة واحدة بس.</p>
      <p style="margin:0;font-size:14px;line-height:1.8;color:{MUTED}">لو مش إنت اللي طلبته، تجاهل الإيميل ده
         وحسابك في أمان. ومحدش من دليل هيطلب منك الكود ده أبدًا.</p>"""
    text = (f"{lead}\n\n{code}\n\nالكود صالح {minutes_valid} دقايق، وينفع مرة واحدة بس.\n"
            "لو مش إنت اللي طلبته، تجاهل الإيميل ده. ومحدش من دليل هيطلب منك الكود ده أبدًا.")
    return Email(f"{title}: {code}", _layout(title, body), text)


def notice_email(notice: Notice, site_url: str) -> Email:
    login, forgot = f"{site_url}/login", f"{site_url}/forgot-password"
    if notice is Notice.ACCOUNT_EXISTS:
        title = "عندك حساب في دليل بالفعل"
        lead = "حد حاول يعمل حساب جديد بالإيميل ده، بس الإيميل ده عليه حساب فعلًا."
        tip = "لو ده كان إنت، ادخل بحسابك. ولو نسيت الباسورد غيّره في دقيقة."
        buttons = _button("ادخل بحسابك", login) + _button("نسيت الباسورد", forgot, solid=False)
        text = f"{lead}\n{tip}\n\nادخل: {login}\nنسيت الباسورد: {forgot}\n\nلو مش إنت، تجاهل الإيميل ده."
    else:
        title = "الباسورد بتاعك اتغير"
        lead = "الباسورد بتاع حسابك في دليل اتغير دلوقتي، وخرّجناك من كل الأجهزة التانية."
        tip = "لو ده مش إنت، غيّر الباسورد فورًا من الزرار ده."
        buttons = _button("غيّر الباسورد", forgot)
        text = f"{lead}\n{tip}\n\n{forgot}"
    body = f"""
      <p style="margin:0 0 12px;font-size:16px;line-height:1.9;color:{CREAM}">{escape(lead)}</p>
      <p style="margin:0 0 24px;font-size:15px;line-height:1.9;color:{MUTED}">{escape(tip)}</p>
      <div>{buttons}</div>"""
    return Email(title, _layout(title, body), text)


@dataclass(frozen=True, slots=True)
class BookingFacts:
    """Input of booking_email: only our own data (codes, times, the project's address) — nothing a user typed."""
    booking_code: str                  # "B-4K9Q2M"
    unit_code: str                     # "A-019"
    unit_title: str                    # "شقة 3 غرف بجنينة"
    when_ar: str                       # "السبت 5 ديسمبر الساعة 1 الضهر"
    place_ar: str                      # "مركز مبيعات دليل، التجمع الخامس، القاهرة الجديدة"
    minutes: int                       # 60


def booking_email(facts: BookingFacts, site_url: str) -> Email:
    """The viewing confirmation: what, when, where, the booking code, and a link to the unit."""
    title = "معاينتك اتأكدت"
    unit_url = f"{site_url}/units/{facts.unit_code}"
    rows = [("الوحدة", f"{facts.unit_title} ({facts.unit_code})"), ("الميعاد", facts.when_ar),
            ("المدة", f"حوالي {facts.minutes} دقيقة"), ("المكان", facts.place_ar), ("كود الحجز", facts.booking_code)]
    table = "".join(
        f'<tr><td style="padding:10px 0;border-bottom:1px solid {LINE};font-size:14px;color:{MUTED};width:90px">'
        f'{escape(k)}</td><td style="padding:10px 0;border-bottom:1px solid {LINE};font-size:15px;color:{CREAM}">'
        f"{escape(v)}</td></tr>" for k, v in rows)
    body = f"""
      <p style="margin:0 0 18px;font-size:16px;line-height:1.9;color:{CREAM}">حجزنالك معاينة، ومستنيينك.</p>
      <table role="presentation" width="100%" cellpadding="0" cellspacing="0" style="margin:0 0 22px">{table}</table>
      <p style="margin:0 0 22px;font-size:14px;line-height:1.8;color:{MUTED}">لو عايز تغيّر الميعاد أو تلغيه،
         من صفحة حجوزاتي، أو قول لدليل في الشات.</p>
      <div>{_button("شوف الوحدة", unit_url)}</div>"""
    text = ("معاينتك اتأكدت.\n\n" + "\n".join(f"{k}: {v}" for k, v in rows) +
            f"\n\nالوحدة: {unit_url}\nلو عايز تغيّر الميعاد أو تلغيه، من صفحة حجوزاتي أو قول لدليل في الشات.")
    return Email(f"معاينتك اتأكدت: {facts.when_ar} ({facts.booking_code})", _layout(title, body), text)


def viewing_moved_email(facts: BookingFacts, old_when_ar: str, site_url: str) -> Email:
    """The customer moved their viewing (from their bookings page): the new time, and the old one for reference."""
    rows = [("الوحدة", f"{facts.unit_title} ({facts.unit_code})"), ("الميعاد الجديد", facts.when_ar),
            ("الميعاد القديم", old_when_ar), ("المكان", facts.place_ar), ("كود الحجز", facts.booking_code)]
    body = f"""
      <p style="margin:0 0 18px;font-size:16px;line-height:1.9;color:{CREAM}">غيّرنا ميعاد معاينتك، ومستنيينك.</p>
      {_rows_table(rows)}
      <div>{_button("حجوزاتي", f"{site_url}/me/viewings")}</div>"""
    text = "اتغير ميعاد معاينتك.\n\n" + "\n".join(f"{k}: {v}" for k, v in rows) + f"\n\nحجوزاتي: {site_url}/me/viewings"
    return Email(f"ميعاد معاينتك اتغير: {facts.when_ar} ({facts.booking_code})",
                 _layout("ميعاد معاينتك اتغير", body), text)


def viewing_cancelled_email(facts: BookingFacts, site_url: str) -> Email:
    """The customer cancelled a viewing: which one, and a way to book another time."""
    rows = [("الوحدة", f"{facts.unit_title} ({facts.unit_code})"), ("الميعاد", facts.when_ar),
            ("كود الحجز", facts.booking_code)]
    unit_url = f"{site_url}/units/{facts.unit_code}"
    body = f"""
      <p style="margin:0 0 18px;font-size:16px;line-height:1.9;color:{CREAM}">لغينا المعاينة دي زي ما طلبت.</p>
      {_rows_table(rows)}
      <p style="margin:0 0 22px;font-size:14px;line-height:1.8;color:{MUTED}">
         لو حبيت تحجز ميعاد تاني، من صفحة الوحدة.</p>
      <div>{_button("احجز ميعاد تاني", unit_url)}</div>"""
    text = "لغينا معاينتك.\n\n" + "\n".join(f"{k}: {v}" for k, v in rows) + f"\n\nاحجز ميعاد تاني: {unit_url}"
    return Email(f"معاينتك اتلغت ({facts.booking_code})", _layout("معاينتك اتلغت", body), text)


def viewing_cancelled_by_team_email(facts: BookingFacts, site_url: str) -> Email:
    """The sales team cancelled a viewing: which one, an apology, and a way to book another time. Why it was
    cancelled is NOT in the email (the team's reason is internal)."""
    rows = [("الوحدة", f"{facts.unit_title} ({facts.unit_code})"), ("الميعاد", facts.when_ar),
            ("كود الحجز", facts.booking_code)]
    unit_url = f"{site_url}/units/{facts.unit_code}"
    body = f"""
      <p style="margin:0 0 18px;font-size:16px;line-height:1.9;color:{CREAM}">
         نأسف، فريق المبيعات اضطر يلغي المعاينة دي.</p>
      {_rows_table(rows)}
      <p style="margin:0 0 22px;font-size:14px;line-height:1.8;color:{MUTED}">
         تقدر تختار ميعاد تاني يناسبك من صفحة الوحدة، أو تسأل دليل عن أي حاجة.</p>
      <div>{_button("احجز ميعاد تاني", unit_url)}</div>"""
    text = ("نأسف، فريق المبيعات اضطر يلغي معاينتك.\n\n" + "\n".join(f"{k}: {v}" for k, v in rows)
            + f"\n\nاحجز ميعاد تاني: {unit_url}")
    return Email(f"معاينتك اتلغت ({facts.booking_code})", _layout("معاينتك اتلغت", body), text)


def viewing_cancelled_unit_gone_email(facts: BookingFacts, site_url: str) -> Email:
    """The unit the customer was going to see was reserved or sold to someone else, so the team cancelled the viewing:
    which one, an apology, and a way to pick another unit. Nothing typed by the team is in it."""
    rows = [("الوحدة", f"{facts.unit_title} ({facts.unit_code})"), ("الميعاد", facts.when_ar),
            ("كود الحجز", facts.booking_code)]
    units_url = f"{site_url}/units"
    body = f"""
      <p style="margin:0 0 18px;font-size:16px;line-height:1.9;color:{CREAM}">
         نأسف، الوحدة اللي كنت حاجز تعاينها مبقتش متاحة، فالمعاينة اتلغت.</p>
      {_rows_table(rows)}
      <p style="margin:0 0 22px;font-size:14px;line-height:1.8;color:{MUTED}">
         تقدر تختار وحدة تانية من الموقع، أو تسأل دليل يرشحلك وحدات شبهها.</p>
      <div>{_button("شوف الوحدات المتاحة", units_url)}</div>"""
    text = ("نأسف، الوحدة اللي كنت حاجز تعاينها مبقتش متاحة، فالمعاينة اتلغت.\n\n"
            + "\n".join(f"{k}: {v}" for k, v in rows) + f"\n\nشوف الوحدات المتاحة: {units_url}")
    return Email(f"معاينتك اتلغت ({facts.booking_code})", _layout("الوحدة مبقتش متاحة", body), text)


def data_erased_email(site_url: str) -> Email:
    """The customer asked for their data to be deleted and an admin deleted it: a fixed confirmation (sent to the
    address once more, right after; it is not kept anywhere)."""
    body = f"""
      <p style="margin:0 0 18px;font-size:16px;line-height:1.9;color:{CREAM}">
         بناءً على طلبك، اتمسحت بياناتك من دليل: حسابك، ومحادثاتك، والوحدات اللي حفظتها.</p>
      <p style="margin:0 0 22px;font-size:14px;line-height:1.8;color:{MUTED}">
         لو حبيت ترجع في أي وقت، تقدر تعمل حساب جديد من الموقع.</p>
      <div>{_button("موقع دليل", site_url)}</div>"""
    text = ("بناءً على طلبك، اتمسحت بياناتك من دليل: حسابك، ومحادثاتك، والوحدات اللي حفظتها.\n\n"
            f"لو حبيت ترجع في أي وقت، تقدر تعمل حساب جديد من الموقع: {site_url}")
    return Email("اتمسحت بياناتك من دليل", _layout("اتمسحت بياناتك", body), text)


def request_answered_email(code: str, reason_ar: str, site_url: str) -> Email:
    """The sales team answered a request: which one, and where to read the answer. The answer itself is NOT in the
    email (it was typed by a person; it stays behind the customer's sign-in)."""
    rows = [("الطلب", reason_ar), ("كود الطلب", code)]
    link = f"{site_url}/me/requests"
    body = f"""
      <p style="margin:0 0 18px;font-size:16px;line-height:1.9;color:{CREAM}">فريق المبيعات رد على طلبك.</p>
      {_rows_table(rows)}
      <p style="margin:0 0 22px;font-size:14px;line-height:1.8;color:{MUTED}">الرد مستنيك في طلباتي.</p>
      <div>{_button("اقرا الرد", link)}</div>"""
    text = "فريق المبيعات رد على طلبك.\n\n" + "\n".join(f"{k}: {v}" for k, v in rows) + f"\n\nاقرا الرد: {link}"
    return Email(f"فيه رد على طلبك ({code})", _layout("فيه رد على طلبك", body), text)


def support_answered_email(site_url: str) -> Email:
    """The team answered the customer's support chat while they were away. The reply itself is NOT in the email
    (a person typed it; it stays behind the customer's sign-in)."""
    link = f"{site_url}/support"
    body = f"""
      <p style="margin:0 0 18px;font-size:16px;line-height:1.9;color:{CREAM}">فريق دليل رد على رسالتك.</p>
      <p style="margin:0 0 22px;font-size:14px;line-height:1.8;color:{MUTED}">الرد مستنيك في صفحة الدعم الفني.</p>
      <div>{_button("اقرا الرد", link)}</div>"""
    text = f"فريق دليل رد على رسالتك في الدعم الفني.\n\nاقرا الرد: {link}"
    return Email("فريق دليل رد على رسالتك", _layout("فيه رد على رسالتك", body), text)


@dataclass(frozen=True, slots=True)
class OfferUnitLine:
    """One unit in an offer email: its code, type, the price now and (with a discount) the price before."""
    code: str
    type_ar: str
    price_egp: int | None
    was_egp: int | None
    cover_url: str | None             # absolute
    link: str                         # absolute, through the click counter


OFFER_HEADLINE = {
    "discount": "عرض لفترة محدودة",
    "new_units": "وحدات جديدة نزلت",
    "price_drop": "أسعار أقل على وحدات",
    "payment_plan": "نظام سداد جديد",
}


def offer_email(kind: str, first_name: str, units: list[OfferUnitLine], *, pct: str | None, ends_ar: str | None,
                plan_ar: str | None, cta: str, unsubscribe: str) -> Email:
    """An offer from "العروض": a fixed text for each kind (nothing typed by the team ever goes in), the units as
    cards with their prices, a button, and a one-click way to stop offers."""
    n = len(units)
    count = "وحدة" if n == 1 else ("وحدتين" if n == 2 else f"{n} وحدات")
    lead = {
        "discount": f"عندنا عرض لفترة محدودة: خصم {pct}% على {count}" + (f" لحد {ends_ar}." if ends_ar else "."),
        "new_units": f"نزلنا {count} جديدة ممكن تعجبك.",
        "price_drop": f"نزّلنا سعر {count}، شوف الأسعار الجديدة.",
        "payment_plan": f"بقى فيه نظام سداد جديد ({plan_ar}) على {count}.",
    }[kind]
    cards = "".join(_offer_card(u) for u in units[:6])
    more = (f'<p style="margin:0 0 18px;font-size:13px;color:{MUTED}">و{n - 6} وحدات تانية في العرض.</p>'
            if n > 6 else "")
    body = f"""
      <p style="margin:0 0 6px;font-size:16px;font-weight:700;color:{CREAM}">أهلًا {escape(first_name)}،</p>
      <p style="margin:0 0 18px;font-size:15px;line-height:1.9;color:{CREAM}">{escape(lead)}</p>
      <table role="presentation" width="100%" cellpadding="0" cellspacing="0" style="margin:0 0 14px">{cards}</table>
      {more}
      <div>{_button("شوف العرض", cta)}</div>"""
    lines = [f"{u.code} · {u.type_ar}" + (f" · {u.price_egp:,} جنيه" if u.price_egp else "") for u in units]
    text = f"أهلًا {first_name}،\n{lead}\n\n" + "\n".join(lines) + f"\n\nشوف العرض: {cta}\n\n" \
           f"مش عايز توصلك عروض؟ {unsubscribe}"
    footer = (f'مش عايز توصلك عروض؟ <a href="{escape(unsubscribe, quote=True)}" style="color:{MUTED}">'
              "وقّفها من هنا</a>")
    return Email(OFFER_HEADLINE[kind], _layout(OFFER_HEADLINE[kind], body, footer=footer), text)


def _offer_card(u: OfferUnitLine) -> str:
    image = (f'<img src="{escape(u.cover_url, quote=True)}" width="100%" alt="" '
             f'style="display:block;border-radius:10px;margin:0 0 8px">' if u.cover_url else "")
    was = (f'<div style="font-size:13px;color:{MUTED};text-decoration:line-through">{u.was_egp:,}</div>'
           if u.was_egp else "")
    price = (f'<div style="font-size:16px;font-weight:700;color:{BRONZE}">{u.price_egp:,} جنيه</div>'
             if u.price_egp else "")
    return (f'<tr><td style="padding:0 0 12px"><a href="{escape(u.link, quote=True)}" style="text-decoration:none">'
            f'<div style="border:1px solid {LINE};border-radius:14px;padding:10px">{image}'
            f'<div style="font-size:15px;font-weight:700;color:{CREAM}" dir="ltr">{escape(u.code)}</div>'
            f'<div style="font-size:13px;color:{MUTED};margin:0 0 6px">{escape(u.type_ar)}</div>{was}{price}'
            "</div></a></td></tr>")


def _rows_table(rows: list[tuple[str, str]]) -> str:
    cells = "".join(
        f'<tr><td style="padding:10px 0;border-bottom:1px solid {LINE};font-size:14px;color:{MUTED};width:110px">'
        f'{escape(k)}</td><td style="padding:10px 0;border-bottom:1px solid {LINE};font-size:15px;color:{CREAM}">'
        f"{escape(v)}</td></tr>" for k, v in rows)
    return ('<table role="presentation" width="100%" cellpadding="0" cellspacing="0" style="margin:0 0 22px">'
            f"{cells}</table>")


def _button(label: str, href: str, solid: bool = True) -> str:
    look = (f"background:{BRONZE};color:{INK};" if solid else f"border:1px solid {LINE};color:{CREAM};")
    return (f'<a href="{escape(href, quote=True)}" style="display:inline-block;margin:0 0 10px 10px;'
            f'padding:12px 22px;border-radius:12px;font-size:15px;font-weight:700;text-decoration:none;{look}">'
            f"{escape(label)}</a>")


def _layout(title: str, body: str, footer: str = "") -> str:
    return f"""<!doctype html>
<html lang="ar" dir="rtl"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width">
<title>{escape(title)}</title></head>
<body style="margin:0;padding:0;background:{INK}">
<table role="presentation" width="100%" cellpadding="0" cellspacing="0" style="background:{INK}">
 <tr><td align="center" style="padding:32px 16px">
  <table role="presentation" width="100%" cellpadding="0" cellspacing="0" dir="rtl"
         style="max-width:520px;background:{CARD};border:1px solid {LINE};border-radius:20px">
   <tr><td style="padding:28px 28px 8px;text-align:right;font-family:Tahoma,Arial,sans-serif">
     <div style="font-size:26px;font-weight:700;color:{CREAM}">دليل</div>
     <div style="width:36px;height:3px;background:{BRONZE};margin:10px 0 22px"></div>
     <h1 style="margin:0 0 18px;font-size:21px;line-height:1.6;color:{CREAM}">{escape(title)}</h1>
   </td></tr>
   <tr><td style="padding:0 28px 28px;text-align:right;font-family:Tahoma,Arial,sans-serif">{body}</td></tr>
   <tr><td style="padding:18px 28px;border-top:1px solid {LINE};text-align:right;
                  font-family:Tahoma,Arial,sans-serif;font-size:12px;line-height:1.8;color:{MUTED}">
       الإيميل ده اتبعت أوتوماتيك من دليل — ماترُدش عليه.{"<br>" + footer if footer else ""}</td></tr>
  </table>
 </td></tr>
</table>
</body></html>"""
