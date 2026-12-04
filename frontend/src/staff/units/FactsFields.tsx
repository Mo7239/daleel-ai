// The facts of a unit as form fields (the new-unit form and the unit page). Controlled: the parent keeps the values.
//   a flat     type, bathrooms (starting from the type's usual count), floor, area, garden, view, finishing, delivery
//   for rent   + "متاحة من" and its terms: the deposit (an amount set per flat), the shortest contract, the furnishing
//   a plot     (batch L1) only its own facts: area, use, building ratio, height, frontage, street, facades, utilities,
//              papers, "متاحة من" — the flat-only facts stay at the fixed values the API keeps
import type { DeskChoice, DeskLand, DeskRent, DeskUnitFacts, UnitChoices } from '@/lib/api'

import { dateLabel, EMPTY_LAND } from './facts'

type Props = { facts: DeskUnitFacts; choices: UnitChoices; onChange: (f: DeskUnitFacts) => void; disabled?: boolean }

const BOX = 'mt-1.5 h-10 w-full rounded-xl border border-line-strong bg-ink/40 px-3 text-sm text-cream outline-none focus:border-bronze/60 disabled:opacity-60'
const FACADES: DeskChoice[] = [
  { value: '1', label: 'واجهة واحدة' },
  { value: '2', label: 'ناصية (واجهتين)' },
  { value: '3', label: '3 واجهات' },
  { value: '4', label: '4 واجهات' },
]

/** "1,500" → 1500 ('' → null): whole numbers typed with or without commas. */
const count = (text: string) => (text.trim() === '' ? null : Math.max(0, Math.round(Number(text.replace(/[^\d]/g, '')) || 0)))
const decimal = (text: string) => text.replace(/[^\d.]/g, '')

function Choose({ label, id, value, options, onPick, disabled }: { label: string; id: string; value: string; options: DeskChoice[]; onPick: (v: string) => void; disabled?: boolean }) {
  return (
    <label htmlFor={id} className="text-[12.5px] text-muted">
      {label}
      <select id={id} value={value} disabled={disabled} onChange={(e) => onPick(e.target.value)} className={BOX}>
        <option value="" disabled>
          اختار
        </option>
        {options.map((o) => (
          <option key={o.value} value={o.value}>
            {o.label}
          </option>
        ))}
      </select>
    </label>
  )
}

export function FactsFields({ facts: f, choices, onChange, disabled }: Props) {
  const set = (patch: Partial<DeskUnitFacts>) => onChange({ ...f, ...patch })
  const area = (
    <label htmlFor="unit-area" className="text-[12.5px] text-muted">
      المساحة م²
      <input id="unit-area" inputMode="decimal" value={f.area_m2} disabled={disabled} onChange={(e) => set({ area_m2: decimal(e.target.value) })} className={BOX} />
    </label>
  )
  const delivery = (
    <label htmlFor="unit-delivery" className="text-[12.5px] text-muted">
      {dateLabel(choices.market)}
      <input id="unit-delivery" type="date" value={f.delivery_date} disabled={disabled} onChange={(e) => set({ delivery_date: e.target.value })} className={BOX} />
    </label>
  )
  if (choices.market === 'land') return <LandFields facts={f} choices={choices} set={set} disabled={disabled} area={area} delivery={delivery} />

  const rent = f.rent ?? { deposit_egp: null, min_months: 12, furnishing: '' }
  const setRent = (patch: Partial<DeskRent>) => set({ rent: { ...rent, ...patch } })
  // a new type brings its usual bathrooms, unless someone already changed them from the old type's
  const pickType = (code: string) => {
    const usual = (c: string) => choices.types.find((t) => t.value === c)?.bathrooms ?? null
    const untouched = f.bathrooms == null || f.bathrooms === usual(f.unit_type_code)
    set({ unit_type_code: code, ...(untouched ? { bathrooms: usual(code) } : {}) })
  }
  return (
    <div className="grid grid-cols-2 gap-3">
      <Choose label="النوع" id="unit-type" value={f.unit_type_code} options={choices.types} onPick={pickType} disabled={disabled} />
      <label htmlFor="unit-baths" className="text-[12.5px] text-muted">
        الحمامات
        <input id="unit-baths" type="number" min={1} max={10} value={f.bathrooms ?? ''} disabled={disabled} onChange={(e) => set({ bathrooms: count(e.target.value) })} className={BOX} />
      </label>
      <label htmlFor="unit-floor" className="text-[12.5px] text-muted">
        الدور <span className="text-faint">(0 = الأرضي)</span>
        <input id="unit-floor" type="number" min={0} max={60} value={f.floor} disabled={disabled} onChange={(e) => set({ floor: Math.max(0, Number(e.target.value) || 0) })} className={BOX} />
      </label>
      {area}
      <label htmlFor="unit-garden" className="text-[12.5px] text-muted">
        الجاردن م²
        <input id="unit-garden" inputMode="decimal" value={f.garden_m2} disabled={disabled} onChange={(e) => set({ garden_m2: decimal(e.target.value) })} className={BOX} />
      </label>
      <Choose label="الفيو" id="unit-view" value={f.view} options={choices.views} onPick={(view) => set({ view })} disabled={disabled} />
      <Choose label="التشطيب" id="unit-finishing" value={f.finishing} options={choices.finishings} onPick={(finishing) => set({ finishing })} disabled={disabled} />
      {delivery}
      {choices.market === 'rent' && (
        <>
          <label htmlFor="unit-deposit" className="text-[12.5px] text-muted">
            التأمين <span className="text-faint">(جنيه)</span>
            <input id="unit-deposit" inputMode="numeric" dir="ltr" value={rent.deposit_egp == null ? '' : rent.deposit_egp.toLocaleString('en-US')} disabled={disabled} onChange={(e) => setRent({ deposit_egp: count(e.target.value) })} className={BOX} />
          </label>
          <label htmlFor="unit-months" className="text-[12.5px] text-muted">
            أقل مدة للعقد <span className="text-faint">(شهر)</span>
            <input id="unit-months" type="number" min={1} max={60} value={rent.min_months ?? ''} disabled={disabled} onChange={(e) => setRent({ min_months: count(e.target.value) })} className={BOX} />
          </label>
          <Choose label="الفرش" id="unit-furnishing" value={rent.furnishing} options={choices.furnishings} onPick={(furnishing) => setRent({ furnishing })} disabled={disabled} />
        </>
      )}
    </div>
  )
}

function LandFields({ facts: f, choices, set, disabled, area, delivery }: {
  facts: DeskUnitFacts
  choices: UnitChoices
  set: (patch: Partial<DeskUnitFacts>) => void
  disabled?: boolean
  area: React.ReactNode
  delivery: React.ReactNode
}) {
  const land: DeskLand = f.land ?? EMPTY_LAND
  const setLand = (patch: Partial<DeskLand>) => set({ land: { ...land, ...patch } })
  return (
    <div className="grid grid-cols-2 gap-3">
      {area}
      <Choose label="الاستخدام" id="land-use" value={land.land_use} options={choices.land_uses} onPick={(land_use) => setLand({ land_use })} disabled={disabled} />
      <label htmlFor="land-ratio" className="text-[12.5px] text-muted">
        نسبة البناء <span className="text-faint">(%)</span>
        <input id="land-ratio" type="number" min={1} max={100} value={land.build_ratio_pct ?? ''} disabled={disabled} onChange={(e) => setLand({ build_ratio_pct: count(e.target.value) })} className={BOX} />
      </label>
      <label htmlFor="land-floors" className="text-[12.5px] text-muted">
        الارتفاع <span className="text-faint">(أرضي + كام دور)</span>
        <input id="land-floors" type="number" min={0} max={40} value={land.floors_above_ground ?? ''} disabled={disabled} onChange={(e) => setLand({ floors_above_ground: count(e.target.value) })} className={BOX} />
      </label>
      <label htmlFor="land-frontage" className="text-[12.5px] text-muted">
        عرض الواجهة <span className="text-faint">(م)</span>
        <input id="land-frontage" inputMode="decimal" value={land.frontage_m} disabled={disabled} onChange={(e) => setLand({ frontage_m: decimal(e.target.value) })} className={BOX} />
      </label>
      <label htmlFor="land-street" className="text-[12.5px] text-muted">
        عرض الشارع <span className="text-faint">(م)</span>
        <input id="land-street" inputMode="decimal" value={land.street_width_m} disabled={disabled} onChange={(e) => setLand({ street_width_m: decimal(e.target.value) })} className={BOX} />
      </label>
      <Choose label="الواجهات" id="land-facades" value={String(land.facades)} options={FACADES} onPick={(v) => setLand({ facades: Number(v) })} disabled={disabled} />
      <Choose label="المرافق" id="land-utilities" value={land.utilities} options={choices.utilities} onPick={(utilities) => setLand({ utilities })} disabled={disabled} />
      <Choose label="الورق" id="land-papers" value={land.papers} options={choices.papers} onPick={(papers) => setLand({ papers })} disabled={disabled} />
      {delivery}
    </div>
  )
}
