"""Typed readers for the master facts files.

`master_facts.json` + `units.csv` are parsed into Pydantic models FIRST, so a broken file fails here with a
clear message ("row 37: area_m2 must be > 0") instead of half-way through writing to the database.
"""
from __future__ import annotations

import csv
import json
from datetime import date
from decimal import Decimal
from pathlib import Path
from typing import Self

from pydantic import BaseModel, ConfigDict, Field, ValidationError, field_validator, model_validator

from daleel.core.errors import ValidationFailed
from daleel.domain.enums import (
    ApprovalStatus,
    ConstructionStatus,
    Finishing,
    Governorate,
    InstallmentFrequency,
    UnitStatus,
    UnitTypeCode,
    ViewType,
)


class _Model(BaseModel):
    model_config = ConfigDict(extra="ignore", frozen=True)


class ProjectFacts(_Model):
    name_ar: str
    developer_ar: str
    governorate: Governorate = Governorate.CAIRO     # the seeded project is in New Cairo (batch P1)
    city_ar: str
    district_ar: str
    total_area_feddan: Decimal


class PhaseFacts(_Model):
    phase_id: str = Field(pattern=r"^P\d$")
    name_ar: str
    buildings: list[str] = Field(min_length=1)
    status: ConstructionStatus
    delivery_date: date
    construction_pct: int = Field(ge=0, le=100)


class UnitTypeFacts(_Model):
    type_ar: str
    bedrooms: int = Field(gt=0)
    bathrooms: int = Field(gt=0)


class PriceListFacts(_Model):
    version: str
    title_ar: str
    valid_from: date
    valid_until: date | None
    status: str

    @property
    def approval_status(self) -> ApprovalStatus:
        return ApprovalStatus(self.status)


class PaymentPlanFacts(_Model):
    plan_id: str
    name_ar: str
    down_payment_pct: Decimal = Field(gt=0, le=100)
    years: int = Field(ge=0)
    frequency: InstallmentFrequency
    discount_pct: dict[str, Decimal]
    phases: list[str] = Field(min_length=1)


class FeesFacts(_Model):
    maintenance_deposit_pct: Decimal
    garage_price: int
    club_membership: int
    club_annual_fee: int
    contract_admin_fee: int
    transfer_fee_pct: Decimal


class BookingTermsFacts(_Model):
    reservation_deposit: int
    reservation_hold_days: int
    contract_deadline_days: int
    post_contract_cancellation_deduction_pct: Decimal
    delivery_grace_months: int
    late_installment_penalty_pct_monthly: Decimal


class AddendumPrice(_Model):
    unit_id: str
    price_v2: int
    price_addendum: int


class MasterFacts(_Model):
    data_version: str
    project: ProjectFacts
    phases: list[PhaseFacts]
    unit_types: dict[UnitTypeCode, UnitTypeFacts]
    price_lists: list[PriceListFacts]
    payment_plans: list[PaymentPlanFacts]
    fees: FeesFacts
    booking_terms: BookingTermsFacts
    addendum_prices: list[AddendumPrice]


class UnitRow(_Model):
    unit_id: str = Field(pattern=r"^[A-Z]-\d{3}$")
    phase_id: str
    building: str
    floor: int = Field(ge=0)
    unit_type: UnitTypeCode
    area_m2: Decimal = Field(gt=0)
    garden_m2: Decimal = Field(ge=0)
    view: ViewType
    finishing: Finishing
    delivery_date: date
    price_v1: int = Field(gt=0)
    price_v2: int = Field(gt=0)
    status: UnitStatus

    @field_validator("unit_id")
    @classmethod
    def _building_prefix(cls, v: str) -> str:
        return v.upper()

    @model_validator(mode="after")
    def _code_matches_building(self) -> Self:
        if not self.unit_id.startswith(f"{self.building}-"):
            raise ValueError(f"unit {self.unit_id} is not in building {self.building}")
        return self


class MasterData(_Model):
    """Everything the seeder needs, already validated and cross-checked."""
    facts: MasterFacts
    units: list[UnitRow]

    @model_validator(mode="after")
    def _cross_checks(self) -> Self:
        codes = [u.unit_id for u in self.units]
        if len(codes) != len(set(codes)):
            raise ValueError("duplicate unit codes in units.csv")
        buildings = {b for p in self.facts.phases for b in p.buildings}
        unknown = {u.building for u in self.units} - buildings
        if unknown:
            raise ValueError(f"units reference unknown buildings: {sorted(unknown)}")
        missing = {a.unit_id for a in self.facts.addendum_prices} - set(codes)
        if missing:
            raise ValueError(f"addendum prices for unknown units: {sorted(missing)}")
        return self

    @classmethod
    def from_dir(cls, directory: Path) -> MasterData:
        facts_path, units_path = directory / "master_facts.json", directory / "units.csv"
        for p in (facts_path, units_path):
            if not p.is_file():
                raise ValidationFailed(f"الملف مش موجود: {p}", path=str(p))
        try:
            facts = MasterFacts.model_validate(json.loads(facts_path.read_text(encoding="utf-8")))
            with units_path.open(encoding="utf-8-sig", newline="") as fh:          # -sig: Excel's BOM
                units = []
                for line_no, row in enumerate(csv.DictReader(fh), start=2):
                    try:
                        units.append(UnitRow.model_validate(row))
                    except ValidationError as exc:
                        raise ValidationFailed(f"units.csv سطر {line_no}: {exc.errors()[0]['msg']}",
                                               line=line_no) from exc
            return cls(facts=facts, units=units)
        except ValidationError as exc:
            raise ValidationFailed(f"master facts مش سليمة: {exc.errors()[0]['loc']} {exc.errors()[0]['msg']}") from exc
