// The project page's side panel: a building's floors (every unit a square in its status's colour, the ones that don't
// match the filters faded), and one unit's card with where to go from it — its page, its 3D tour, Daleel.
import { Link } from 'react-router'

import { Icon } from '@/components/ui/Icon'
import { money, monthYear } from '@/components/units/format'
import type { ProjectBuilding, ProjectPhase, ProjectUnit } from '@/lib/api'
import { cx } from '@/lib/cx'

import { floorName, STATUS, STATUSES } from './look'

const TOWN = 'T'

export function BuildingPanel({
  building,
  phase,
  units,
  shown,
  hoverUnit,
  onHoverUnit,
  onUnit,
}: {
  building: ProjectBuilding
  phase?: ProjectPhase
  units: ProjectUnit[]
  shown: (u: ProjectUnit) => boolean
  hoverUnit: string | null
  onHoverUnit: (u: string | null) => void
  onUnit: (u: string) => void
}) {
  const floors = Array.from({ length: building.floors }, (_, i) => building.floors - 1 - i)
  const c = building.counts
  return (
    <div>
      <p className="text-[12.5px] text-bronze">{phase ? `${phase.name_ar} · ${phase.construction_ar}` : 'المشروع'}</p>
      <h2 className="mt-1 font-kufi text-[24px] font-bold">{building.label_ar}</h2>
      {phase && (
        <div className="mt-3">
          <div className="flex items-center justify-between text-[12.5px] text-muted">
            <span>نسبة التنفيذ</span>
            <span className="tabular-nums text-soft">{phase.construction_pct}%</span>
          </div>
          <div className="mt-1.5 h-1.5 overflow-hidden rounded-full bg-cream/8">
            <div className="h-full rounded-full bg-linear-to-l from-bronze to-bronze-deep" style={{ width: `${phase.construction_pct}%` }} />
          </div>
          <p className="mt-2 text-[13px] text-soft">الاستلام {monthYear(phase.delivery)}</p>
        </div>
      )}
      <dl className="mt-4 grid grid-cols-3 gap-2 text-center">
        {STATUSES.map((s) => (
          <div key={s} className="rounded-xl border border-line bg-cream/3 px-2 py-2.5">
            <dd className="font-kufi text-[20px] font-bold" style={{ color: STATUS[s].color }}>
              {c[s]}
            </dd>
            <dt className="text-[12px] text-muted">{STATUS[s].plural}</dt>
          </div>
        ))}
      </dl>
      {building.price_from ? <p className="mt-3 text-[13.5px] text-soft">المتاح يبدأ من {money(building.price_from)} جنيه</p> : null}

      <h3 className="mt-6 flex items-center gap-2 text-[14px] font-semibold">
        <Icon name="layers" size={16} className="text-bronze" />
        {building.code === TOWN ? 'الفيلات' : 'الأدوار'}
      </h3>
      <p className="mt-1 text-[12.5px] text-muted">دوس على أي وحدة تشوف تفاصيلها ومكانها على الموديل.</p>
      <div className="mt-3 space-y-1.5" role="list" aria-label={`وحدات ${building.label_ar}`}>
        {floors.map((f) => {
          const row = units.filter((u) => u.floor === f).sort((a, b) => a.code.localeCompare(b.code))
          if (!row.length) return null
          return (
            <div key={f} className="flex items-center gap-2" role="listitem">
              <span className="w-12 shrink-0 text-[11.5px] text-faint">{building.code === TOWN ? '' : floorName(f)}</span>
              <div className="flex flex-1 flex-wrap gap-1.5">
                {row.map((u) => (
                  <button
                    key={u.code}
                    type="button"
                    onClick={() => onUnit(u.code)}
                    onPointerEnter={() => onHoverUnit(u.code)}
                    onPointerLeave={() => onHoverUnit(null)}
                    onFocus={() => onHoverUnit(u.code)}
                    onBlur={() => onHoverUnit(null)}
                    aria-label={`${u.code}، ${u.type_ar}، ${STATUS[u.status].label}`}
                    title={`${u.code} · ${u.type_ar} · ${u.area_m2} م²`}
                    className={cx(
                      'h-8 min-w-[52px] cursor-pointer rounded-lg border px-1.5 text-[11.5px] tabular-nums transition',
                      STATUS[u.status].cell,
                      !shown(u) && 'opacity-30',
                      hoverUnit === u.code && 'ring-2 ring-bronze',
                    )}
                    dir="ltr"
                  >
                    {u.code}
                  </button>
                ))}
              </div>
            </div>
          )
        })}
      </div>
    </div>
  )
}

export function UnitPanel({ unit, projectCode, located, onLocate }: { unit: ProjectUnit; projectCode: string; located: boolean; onLocate: (() => void) | null }) {
  const st = STATUS[unit.status]
  const facts: [string, string][] = [
    ['النوع', unit.type_ar],
    ['المساحة', `${unit.area_m2} م²`],
    ['الدور', floorName(unit.floor)],
    ['الفيو', unit.view_ar],
    ['التشطيب', unit.finishing_ar],
    ['الحمامات', String(unit.bathrooms)],
    ...(unit.garden_m2 > 0 ? ([['الجنينة', `${unit.garden_m2} م²`]] as [string, string][]) : []),
    ['الاستلام', monthYear(unit.delivery)],
  ]
  const free = unit.status === 'available'
  return (
    <div>
      <div className="flex items-start justify-between gap-3">
        <div>
          <p className="text-[12.5px] text-bronze">{unit.type_ar}</p>
          <h2 className="mt-1 font-kufi text-[28px] leading-none font-bold" dir="ltr">
            {unit.code}
          </h2>
        </div>
        <span className="flex items-center gap-1.5 rounded-full border px-3 py-1 text-[12.5px]" style={{ color: st.color, borderColor: `${st.color}66` }}>
          <span className="size-2 rounded-full" style={{ background: st.color }} />
          {st.label}
        </span>
      </div>

      {free && unit.price_egp ? (
        <div className="mt-4 rounded-2xl border border-bronze/30 bg-bronze/8 px-4 py-3.5">
          <p className="text-[12.5px] text-soft">السعر الرسمي</p>
          <p className="mt-0.5 font-kufi text-[24px] font-bold text-cream">
            {money(unit.price_egp)} <span className="text-[14px] font-normal text-soft">جنيه</span>
          </p>
          {unit.list_price_egp && unit.list_price_egp > unit.price_egp ? (
            <p className="mt-0.5 text-[12.5px] text-muted line-through">{money(unit.list_price_egp)} جنيه</p>
          ) : null}
        </div>
      ) : (
        <p className="mt-4 rounded-2xl border border-line bg-cream/3 px-4 py-3 text-[13.5px] leading-6 text-soft">
          {unit.status === 'sold'
            ? 'الوحدة دي اتباعت. دليل يقدر يلاقيلك وحدة شبهها لسه متاحة.'
            : unit.status === 'reserved'
              ? 'الوحدة دي محجوزة دلوقتي. اسأل دليل عن وحدات شبهها متاحة.'
              : 'السعر بيتحدّث حاليًا. اسأل دليل وهيقولك أول ما يتأكد.'}
        </p>
      )}

      <dl className="mt-4 grid grid-cols-2 gap-x-4 gap-y-3">
        {facts.map(([k, v]) => (
          <div key={k}>
            <dt className="text-[12px] text-faint">{k}</dt>
            <dd className="mt-0.5 text-[14px] text-cream">{v}</dd>
          </div>
        ))}
      </dl>

      <div className="mt-5 grid gap-2">
        {free && (
          <Link
            to={`/units/${unit.code}`}
            className="flex h-11 items-center justify-center gap-2 rounded-xl bg-linear-to-b from-bronze to-bronze-deep font-semibold text-on-bronze hover:brightness-110"
          >
            تفاصيل الوحدة واحجز معاينة
          </Link>
        )}
        {unit.has_tour && (
          <Link to={`/units/${unit.code}/tour`} className="flex h-11 items-center justify-center gap-2 rounded-xl border border-bronze/45 font-semibold text-bronze hover:bg-bronze/10">
            <Icon name="cube" size={17} />
            ادخل جوه الوحدة 3D
          </Link>
        )}
        <Link
          to={`/chat?unit=${encodeURIComponent(unit.code)}`}
          className="flex h-11 items-center justify-center gap-2 rounded-xl border border-line-strong bg-cream/4 font-semibold hover:bg-cream/8"
        >
          <Icon name="chat" size={17} />
          {free ? 'اسأل دليل عنها' : 'اسأل دليل عن وحدة شبهها'}
        </Link>
        {!free && (
          <Link to={`/units?project=${encodeURIComponent(projectCode)}&type=${encodeURIComponent(unit.unit_type)}`} className="py-1 text-center text-[13px] text-bronze hover:underline">
            شوف المتاح من نفس النوع
          </Link>
        )}
        {onLocate && (
          <button type="button" onClick={onLocate} className="flex items-center justify-center gap-1.5 py-1 text-[13px] text-soft hover:text-cream">
            <Icon name="pin" size={15} />
            {located ? 'لف الموديل لأحسن زاوية ليها' : 'ورّيني مكانها على الموديل'}
          </button>
        )}
      </div>
    </div>
  )
}
