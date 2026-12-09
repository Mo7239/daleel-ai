// What the project page draws on the turning model, frame by frame (from the model's own outlines and points):
//
//   buildings   invisible until the pointer is over one: then its real outline lights up in bronze, with a card of its
//               phase, delivery and what is left. The chosen building stays lit and the rest of the picture dims.
//   labels      every building's letter on its roof with how many of its units match the filters.
//   units       a dot on each unit that matches the filters, where that unit really is (its own facade, its floor),
//               coloured by its status — only when the camera can see it. A townhouse is lit whole, in its colour.
//   tooltips    over a dot: the unit in one line. Hidden while the model turns.
import { useMemo } from 'react'

import { monthYear } from '@/components/units/format'
import type { OrbitView } from '@/components/masterplan/Orbit'
import type { ModelPoint, ModelShape, ProjectBuilding, ProjectModel, ProjectPhase, ProjectUnit } from '@/lib/api'
import { cx } from '@/lib/cx'

import { floorName, millions, STATUS } from './look'

type Props = {
  view: OrbitView
  model: ProjectModel
  units: Map<string, ProjectUnit>
  buildings: Map<string, ProjectBuilding>
  phases: Map<string, ProjectPhase>
  shown: (u: ProjectUnit) => boolean
  building: string | null
  unit: string | null
  hoverBuilding: string | null
  hoverUnit: string | null
  onHoverBuilding: (b: string | null) => void
  onHoverUnit: (u: string | null) => void
  onBuilding: (b: string) => void
  onUnit: (u: string) => void
}

const TOWN = 'T'

export function ModelLayer(p: Props) {
  const { view, model } = p
  const shapes = model.shapes[String(view.frame + 1)] ?? []
  const path = (s: ModelShape) =>
    s.polys
      .map((poly) => poly.map((pt, i) => `${i ? 'L' : 'M'}${view.at(pt).map((v) => v.toFixed(1)).join(' ')}`).join(' ') + 'Z')
      .join(' ')

  const lit = p.unit ? (p.units.get(p.unit)?.building ?? null) : p.building
  const visibleBuildings = shapes.filter((s) => s.unit === null)
  const town = shapes.filter((s) => s.unit !== null)

  // the townhouses' one label: over the middle of the ones in sight
  const townTop = useMemo<ModelPoint | null>(() => {
    if (!town.length) return null
    const xs = town.map((s) => s.top[0])
    const ys = town.map((s) => s.top[1])
    return [xs.reduce((a, b) => a + b, 0) / xs.length, Math.min(...ys) - 0.02]
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [view.frame, model])

  const matches = (b: string) => [...p.units.values()].filter((u) => u.building === b && p.shown(u)).length

  // the dots: units (not townhouses) in sight that match; the chosen building's, or everyone's
  const dots = [...p.units.values()].filter((u) => {
    if (u.building === TOWN) return false
    if (!p.shown(u) && u.code !== p.unit) return false
    if (p.building && u.building !== p.building && u.code !== p.unit) return false
    return !!model.spots[u.code]?.at[String(view.frame + 1)]
  })
  const big = !!p.building || view.zoom > 1.4
  const hovered = p.hoverUnit ? p.units.get(p.hoverUnit) : undefined
  const hoveredAt = hovered ? model.spots[hovered.code]?.at[String(view.frame + 1)] : undefined
  const hb = p.hoverBuilding && !view.moving ? p.buildings.get(p.hoverBuilding) : undefined
  const hbShape = hb ? (hb.code === TOWN ? null : visibleBuildings.find((s) => s.id === hb.code)) : undefined
  const hbTop: ModelPoint | null = hb ? (hb.code === TOWN ? townTop : (hbShape?.top ?? null)) : null

  return (
    <>
      <svg className="pointer-events-none absolute inset-0 size-full" aria-hidden>
        {lit && (
          <path
            fillRule="evenodd"
            fill="rgb(10 9 8 / 0.5)"
            className="transition-opacity"
            d={`M0 0H${view.width}V${view.height}H0Z ` + shapes.filter((s) => (lit === TOWN ? s.unit !== null : s.id === lit)).map(path).join(' ')}
          />
        )}
        {visibleBuildings.map((s) => {
          const on = s.id === p.hoverBuilding || s.id === lit
          return (
            <path
              key={s.id}
              d={path(s)}
              fill={on ? 'rgb(212 162 108 / 0.14)' : 'transparent'}
              stroke={on ? '#d4a26c' : 'transparent'}
              strokeWidth={on ? 1.6 : 0}
              strokeLinejoin="round"
              className="pointer-events-auto cursor-pointer transition-[fill]"
              onPointerEnter={() => p.onHoverBuilding(s.id)}
              onPointerLeave={() => p.onHoverBuilding(null)}
              onClick={() => !view.moving && p.onBuilding(s.id)}
            />
          )
        })}
        {town.map((s) => {
          const u = p.units.get(s.unit!)
          if (!u) return null
          const st = STATUS[u.status]
          const on = u.code === p.unit || u.code === p.hoverUnit
          const show = p.shown(u) || on
          return (
            <path
              key={s.unit}
              d={path(s)}
              fill={show ? `${st.color}${on ? '70' : '38'}` : 'transparent'}
              stroke={show ? st.color : 'transparent'}
              strokeWidth={on ? 2 : 1}
              strokeLinejoin="round"
              className="pointer-events-auto cursor-pointer"
              onPointerEnter={() => (p.onHoverUnit(u.code), p.onHoverBuilding(TOWN))}
              onPointerLeave={() => (p.onHoverUnit(null), p.onHoverBuilding(null))}
              onClick={() => !view.moving && p.onUnit(u.code)}
            />
          )
        })}
      </svg>

      {/* the buildings' letters */}
      {visibleBuildings.map((s) => {
        const b = p.buildings.get(s.id)
        if (!b) return null
        const [x, y] = view.at(s.top)
        const n = matches(s.id)
        const on = s.id === lit
        return (
          <button
            key={s.id}
            type="button"
            data-hotspot
            onClick={() => p.onBuilding(s.id)}
            onPointerEnter={() => p.onHoverBuilding(s.id)}
            onPointerLeave={() => p.onHoverBuilding(null)}
            style={{ left: x, top: y }}
            aria-label={`${b.label_ar}، ${n} وحدة مناسبة`}
            className={cx(
              'absolute flex -translate-x-1/2 -translate-y-full items-center gap-1.5 rounded-full border py-1 ps-1 pe-2.5 text-[12.5px] whitespace-nowrap shadow-[0_6px_24px_-8px_rgb(0_0_0/0.8)] backdrop-blur-md transition',
              on ? 'border-bronze bg-bronze text-on-bronze' : 'border-cream/25 bg-ink/70 text-cream hover:border-bronze/70',
            )}
          >
            <span className={cx('grid size-6 place-items-center rounded-full font-kufi text-[13px] font-bold', on ? 'bg-ink/15' : 'bg-cream/12')}>{s.id}</span>
            <span className="tabular-nums">{n}</span>
          </button>
        )
      })}
      {townTop && p.buildings.has(TOWN) && (
        <button
          type="button"
          data-hotspot
          onClick={() => p.onBuilding(TOWN)}
          onPointerEnter={() => p.onHoverBuilding(TOWN)}
          onPointerLeave={() => p.onHoverBuilding(null)}
          style={{ left: view.at(townTop)[0], top: view.at(townTop)[1] }}
          className={cx(
            'absolute -translate-x-1/2 -translate-y-full rounded-full border px-3 py-1 text-[12.5px] whitespace-nowrap shadow-[0_6px_24px_-8px_rgb(0_0_0/0.8)] backdrop-blur-md transition',
            lit === TOWN ? 'border-bronze bg-bronze text-on-bronze' : 'border-cream/25 bg-ink/70 text-cream hover:border-bronze/70',
          )}
        >
          {p.buildings.get(TOWN)!.label_ar} · <span className="tabular-nums">{matches(TOWN)}</span>
        </button>
      )}

      {/* the units */}
      {dots.map((u) => {
        const [x, y] = view.at(model.spots[u.code]!.at[String(view.frame + 1)]!)
        if (x < 0 || y < 0 || x > view.width || y > view.height) return null
        const chosen = u.code === p.unit
        const st = STATUS[u.status]
        return (
          <button
            key={u.code}
            type="button"
            data-hotspot
            onClick={() => p.onUnit(u.code)}
            onPointerEnter={() => p.onHoverUnit(u.code)}
            onPointerLeave={() => p.onHoverUnit(null)}
            onFocus={() => p.onHoverUnit(u.code)}
            onBlur={() => p.onHoverUnit(null)}
            aria-label={`${u.code}، ${u.type_ar}، ${floorName(u.floor)}، ${st.label}`}
            style={{ left: x, top: y }}
            className="group absolute -translate-1/2 p-1.5"
          >
            {chosen && <span className="absolute inset-0 m-auto size-7 animate-ping rounded-full border-2 border-bronze motion-reduce:animate-none" />}
            <span
              style={{ background: st.color }}
              className={cx(
                'block rounded-full ring-2 ring-ink/80 transition-transform group-hover:scale-150',
                chosen ? 'size-4 ring-bronze' : big ? 'size-3' : 'size-2.5',
                u.code === p.hoverUnit && 'scale-150',
              )}
            />
          </button>
        )
      })}

      {/* a unit's one line */}
      {hovered && !view.moving && (hoveredAt || hovered.building === TOWN) && (
        <UnitTip unit={hovered} at={hoveredAt ? view.at(hoveredAt) : townAt(shapes, hovered.code, view)} view={view} />
      )}
      {/* a building's card */}
      {hb && hbTop && !hovered && (
        <BuildingTip building={hb} phase={p.phases.get(hb.phase)} matching={matches(hb.code)} at={view.at(hbTop)} view={view} />
      )}
    </>
  )
}

function townAt(shapes: ModelShape[], code: string, view: OrbitView): [number, number] {
  const s = shapes.find((x) => x.unit === code)
  return s ? view.at(s.top) : [-999, -999]
}

/** Keep a card inside the stage: above the point, or below it near the top edge. */
function place(at: [number, number], view: OrbitView, w: number) {
  const left = Math.min(view.width - w - 12, Math.max(12, at[0] - w / 2))
  const below = at[1] < 190
  return { left, top: below ? at[1] + 22 : undefined, bottom: below ? undefined : view.height - at[1] + 18 }
}

export function UnitTip({ unit, at, view }: { unit: ProjectUnit; at: [number, number]; view: OrbitView }) {
  const st = STATUS[unit.status]
  return (
    <div role="tooltip" style={place(at, view, 236)} className="pointer-events-none absolute z-10 w-[236px] animate-rise rounded-2xl border border-line-strong bg-ink/88 p-3.5 text-[13px] shadow-[0_18px_50px_-20px_rgb(0_0_0/0.9)] backdrop-blur-xl">
      <div className="flex items-center justify-between gap-2">
        <span className="font-kufi text-[15px] font-bold" dir="ltr">
          {unit.code}
        </span>
        <span className="flex items-center gap-1.5 text-[12px]" style={{ color: st.color }}>
          <span className="size-2 rounded-full" style={{ background: st.color }} />
          {st.label}
        </span>
      </div>
      <p className="mt-1.5 text-soft">
        {unit.type_ar} · {unit.area_m2} م² · {floorName(unit.floor)}
      </p>
      <p className="mt-1 text-muted">
        فيو {unit.view_ar} · {unit.finishing_ar}
      </p>
      {unit.price_egp ? <p className="mt-2 font-semibold text-cream">{millions(unit.price_egp)} جنيه</p> : null}
    </div>
  )
}

export function BuildingTip({ building, phase, matching, at, view }: { building: ProjectBuilding; phase?: ProjectPhase; matching: number; at: [number, number]; view: OrbitView }) {
  const c = building.counts
  return (
    <div role="tooltip" style={place([at[0], at[1] - 34], view, 268)} className="pointer-events-none absolute z-10 w-[268px] animate-rise rounded-2xl border border-line-strong bg-ink/88 p-4 text-[13px] shadow-[0_18px_50px_-20px_rgb(0_0_0/0.9)] backdrop-blur-xl">
      <p className="font-kufi text-[17px] font-bold">{building.label_ar}</p>
      {phase && (
        <p className="mt-1 text-soft">
          {phase.name_ar} · {phase.construction_ar}
          {phase.construction_pct < 100 ? ` ${phase.construction_pct}%` : ''}
        </p>
      )}
      {phase && <p className="mt-0.5 text-muted">الاستلام {monthYear(phase.delivery)}</p>}
      <div className="mt-3 flex h-1.5 overflow-hidden rounded-full bg-cream/8">
        {(['available', 'reserved', 'sold'] as const).map((k) => (
          <span key={k} style={{ width: `${(c[k] / Math.max(1, c.total)) * 100}%`, background: STATUS[k].color }} />
        ))}
      </div>
      <p className="mt-2 flex flex-wrap gap-x-3 text-[12px] text-muted">
        <span>
          <b className="text-ok-text">{c.available}</b> متاح
        </span>
        <span>
          <b className="text-warn-text">{c.reserved}</b> محجوز
        </span>
        <span>
          <b className="text-soft">{c.sold}</b> مباع
        </span>
      </p>
      {building.price_from ? <p className="mt-2 text-cream">يبدأ من {millions(building.price_from)} جنيه</p> : null}
      <p className="mt-2 text-[12px] text-bronze">{matching ? `دوس عليها تشوف الأدوار (${matching} تناسبك)` : 'دوس عليها تشوف الأدوار'}</p>
    </div>
  )
}
