"""The Arabic words the site shows for each catalog value — ONE place, the same words as the master data
(units.csv: view_ar, finishing_ar), so the units page, the cards in the chat and the agent all say the same thing."""
from __future__ import annotations

from daleel.domain.enums import ConstructionStatus, Finishing, InstallmentFrequency, UnitStatus, ViewType

VIEW_AR: dict[ViewType, str] = {
    ViewType.GARDEN: "حديقة",
    ViewType.POOL: "حمام سباحة",
    ViewType.INTERNAL: "داخلي",
    ViewType.STREET: "شارع رئيسي",
}

FINISHING_AR: dict[Finishing, str] = {
    Finishing.FULLY_FINISHED: "تشطيب كامل",
    Finishing.SEMI_FINISHED: "نصف تشطيب",
}

STATUS_AR: dict[UnitStatus, str] = {
    UnitStatus.AVAILABLE: "متاحة",
    UnitStatus.RESERVED: "محجوزة لعميل",          # a deposit is paid; not to be confused with a viewing
    UnitStatus.SOLD: "اتباعت",
}

CONSTRUCTION_AR: dict[ConstructionStatus, str] = {
    ConstructionStatus.READY: "جاهزة للاستلام",
    ConstructionStatus.UNDER_CONSTRUCTION: "تحت الإنشاء",
    ConstructionStatus.OFF_PLAN: "على الخريطة",
}

FREQUENCY_AR: dict[InstallmentFrequency, str] = {
    InstallmentFrequency.NONE: "",
    InstallmentFrequency.MONTHLY: "كل شهر",
    InstallmentFrequency.QUARTERLY: "كل 3 شهور",
}
