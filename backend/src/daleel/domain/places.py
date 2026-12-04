"""Arabic names of the markets and governorates (batch P1) and of a rental's furnishing (batch R1) — what the
dashboards and Daleel say."""
from __future__ import annotations

from daleel.domain.enums import Furnishing, Governorate, LandPapers, LandUse, Market, UnitStatus, Utilities

MARKET_AR: dict[Market, str] = {Market.SALE: "تمليك", Market.RENT: "إيجار", Market.LAND: "أراضي"}

GOVERNORATE_AR: dict[Governorate, str] = {
    Governorate.CAIRO: "القاهرة", Governorate.GIZA: "الجيزة", Governorate.ALEXANDRIA: "الإسكندرية",
    Governorate.QALYUBIA: "القليوبية", Governorate.DAKAHLIA: "الدقهلية", Governorate.SHARQIA: "الشرقية",
    Governorate.GHARBIA: "الغربية", Governorate.MONUFIA: "المنوفية", Governorate.KAFR_EL_SHEIKH: "كفر الشيخ",
    Governorate.BEHEIRA: "البحيرة", Governorate.DAMIETTA: "دمياط", Governorate.PORT_SAID: "بورسعيد",
    Governorate.ISMAILIA: "الإسماعيلية", Governorate.SUEZ: "السويس", Governorate.FAYOUM: "الفيوم",
    Governorate.BENI_SUEF: "بني سويف", Governorate.MINYA: "المنيا", Governorate.ASSIUT: "أسيوط",
    Governorate.SOHAG: "سوهاج", Governorate.QENA: "قنا", Governorate.LUXOR: "الأقصر", Governorate.ASWAN: "أسوان",
    Governorate.RED_SEA: "البحر الأحمر", Governorate.NEW_VALLEY: "الوادي الجديد", Governorate.MATROUH: "مطروح",
    Governorate.NORTH_SINAI: "شمال سيناء", Governorate.SOUTH_SINAI: "جنوب سيناء",
}
assert set(GOVERNORATE_AR) == set(Governorate)

# the market whose units have a price quote, payment plans and purchase fees (the pricing tools). Since the agent
# phase, Daleel searches and describes rentals and plots with their own tools (ListingService), never as flats to buy
AGENT_MARKETS: frozenset[Market] = frozenset({Market.SALE})

FURNISHING_AR: dict[Furnishing, str] = {Furnishing.UNFURNISHED: "فاضية", Furnishing.SEMI_FURNISHED: "نص فرش",
                                        Furnishing.FURNISHED: "مفروشة"}

LAND_USE_AR: dict[LandUse, str] = {LandUse.RESIDENTIAL: "سكني", LandUse.COMMERCIAL: "تجاري",
                                   LandUse.ADMINISTRATIVE: "إداري", LandUse.MIXED: "سكني تجاري"}
UTILITIES_AR: dict[Utilities, str] = {Utilities.FULL: "مرافق كاملة", Utilities.PARTIAL: "مرافق جزئية",
                                      Utilities.NONE: "من غير مرافق لسه"}
PAPERS_AR: dict[LandPapers, str] = {LandPapers.REGISTERED: "مسجلة", LandPapers.PRELIMINARY: "عقد ابتدائي",
                                    LandPapers.ALLOCATION: "تخصيص"}

_STATUS_AR: dict[UnitStatus, str] = {UnitStatus.AVAILABLE: "متاحة", UnitStatus.RESERVED: "محجوزة",
                                     UnitStatus.SOLD: "اتباعت"}


def status_ar(status: UnitStatus, market: Market = Market.SALE) -> str:
    """"اتباعت" for a flat for sale, "اتأجرت" for one for rent (the same status underneath)."""
    if status is UnitStatus.SOLD and market is Market.RENT:
        return "اتأجرت"
    return _STATUS_AR[status]
