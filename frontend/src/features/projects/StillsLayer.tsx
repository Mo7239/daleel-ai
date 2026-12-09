// What the project page draws on the stills (batch M4), VOOM-style: every unit is its own outline on the picture,
// washed in its status's colour — the facade itself says what is free.
//
//   units       every unit in sight that matches the filters: its outline filled (available green, reserved amber, sold
//               slate), brighter under the pointer, brightest when chosen. A chosen building shows only its own.
//   buildings   over the rest of a building (its roof, a wall with no unit): its outline in bronze and its card; the
//               chosen one stays lit and the rest of the picture dims.
//   labels      every building's letter with how many of its units match; zoomed in, every unit's number on it.
//   tooltips    over a unit: the unit in one line. Hidden while the picture moves.
// The outlines are drawn once per still in the still's own units and moved with it by the browser: dragging and zooming
// redraw nothing.
import { useMemo } from 'react'

import type { OrbitView } from '@/components/masterplan/Orbit'
import type { ModelPoint, ModelShape, ProjectBuilding, ProjectModel, ProjectPhase, ProjectUnit } from '@/lib/api'
import { cx } from '@/lib/cx'

import { BuildingTip, UnitTip } from './ModelLayer'
import { MODEL_COLOR, STATUS } from './look'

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
export const PIN_ZOOM = 2.2 // zoomed in this far: every unit's number on it
const W = 1000 // the outlines' own units: the still is W wide

export function StillsLayer(p: Props) {
  const { view, model } = p
  const key = String(view.frame + 1)
  const H = W / model.aspect
  const shapes = useMemo(() => model.shapes[key] ?? [], [model, key])
  const paths = useMemo(() => {
    const d = (s: ModelShape) => s.polys.map((poly) => poly.map(([x, y], i) => `${i ? 'L' : 'M'}${(x * W).toFixed(1)} ${(y * H).toFixed(1)}`).join('') + 'Z').join('')
    return new Map(shapes.map((s) => [s.unit ?? `b:${s.id}`, d(s)]))
  }, [shapes, H])

  const [x0, y0] = view.at([0, 0])
  const [x1, y1] = view.at([1, 1])
  const lit = p.unit ? (p.units.get(p.unit)?.building ?? null) : p.building
  const blocks = shapes.filter((s) => s.unit === null)
  const unitShapes = shapes.filter((s) => s.unit !== null)
  const matches = (b: string) => [...p.units.values()].filter((u) => u.building === b && p.shown(u)).length

  // a building's label: its roof; the townhouses (no outline of their own): over the middle of the ones in sight
  const labels = useMemo(() => {
    // over the middle of its roof: the middle of its outline across, a little under its highest point
    const out: { id: string; top: ModelPoint }[] = shapes
      .filter((s) => s.unit === null)
      .map((s) => {
        const pts = s.polys.flat()
        const xs = pts.map((q) => q[0])
        const ys = pts.map((q) => q[1])
        return { id: s.id, top: [(Math.min(...xs) + Math.max(...xs)) / 2, Math.min(...ys) + (Math.max(...ys) - Math.min(...ys)) * 0.12] as ModelPoint }
      })
    const town = shapes.filter((s) => s.id === TOWN && s.unit !== null)
    if (town.length && !out.some((l) => l.id === TOWN)) {
      const xs = town.map((s) => s.top[0])
      out.push({ id: TOWN, top: [xs.reduce((a, b) => a + b, 0) / xs.length, Math.min(...town.map((s) => s.top[1])) - 0.03] })
    }
    return out
  }, [shapes])

  // the numbers: the chosen one first, then the biggest outlines; one that would cover another is left out
  const placedPins = useMemo(() => {
    if (!(view.zoom >= PIN_ZOOM || p.unit)) return []
    const area = (s: ModelShape) => {
      let a = 0
      for (const poly of s.polys) for (let i = 0; i < poly.length; i++) {
        const [ax, ay] = poly[i]!
        const [bx, by] = poly[(i + 1) % poly.length]!
        a += ax * by - bx * ay
      }
      return Math.abs(a)
    }
    const order = unitShapes
      .filter((s) => {
        const u = p.units.get(s.unit!)
        return !!u && (u.code === p.unit || (view.zoom >= PIN_ZOOM && (u.code === p.hoverUnit || ((!p.building || u.building === p.building) && p.shown(u)))))
      })
      .sort((a, b) => Number(b.unit === p.unit) - Number(a.unit === p.unit) || area(b) - area(a))
    const boxes: [number, number][] = []
    const out: { code: string; x: number; y: number }[] = []
    for (const s of order) {
      const at = model.spots[s.unit!]?.at[key] ?? s.top
      const [x, y] = view.at(at)
      if (x < 0 || y < 0 || x > view.width || y > view.height) continue
      if (s.unit !== p.unit && boxes.some(([bx, by]) => Math.abs(bx - x) < 50 && Math.abs(by - y) < 21)) continue
      boxes.push([x, y])
      out.push({ code: s.unit!, x, y })
    }
    return out
    // eslint-disable-next-line react-hooks/exhaustive-deps -- recomputed as the picture moves (view.at changes)
  }, [unitShapes, view, p.unit, p.hoverUnit, p.building, p.shown, p.units, model, key])

  const visible = (u: ProjectUnit) => u.code === p.unit || u.code === p.hoverUnit || ((!p.building || u.building === p.building) && p.shown(u))
  const hovered = p.hoverUnit && !view.moving ? p.units.get(p.hoverUnit) : undefined
  const pinOf = (code: string): ModelPoint | null => model.spots[code]?.at[key] ?? unitShapes.find((s) => s.unit === code)?.top ?? null
  const hoveredAt = hovered ? pinOf(hovered.code) : null
  const hb = p.hoverBuilding && !view.moving && !hovered ? p.buildings.get(p.hoverBuilding) : undefined
  const hbTop = hb ? (labels.find((l) => l.id === hb.code)?.top ?? null) : null

  return (
    <>
      <svg
        aria-hidden
        viewBox={`0 0 ${W} ${H.toFixed(2)}`}
        preserveAspectRatio="none"
        className="pointer-events-none absolute overflow-visible"
        style={{ left: x0, top: y0, width: x1 - x0, height: y1 - y0 }}
      >
        {/* the chosen building lit, the rest of the picture dimmed */}
        {lit && (
          <path
            fillRule="evenodd"
            fill="rgb(10 9 8 / 0.52)"
            d={`M-${W} -${H}H${2 * W}V${2 * H}H-${W}Z ` + shapes.filter((s) => s.id === lit).map((s) => paths.get(s.unit ?? `b:${s.id}`)).join(' ')}
          />
        )}
        {blocks.map((s) => {
          const on = s.id === p.hoverBuilding || s.id === lit
          return (
            <path
              key={`b:${s.id}`}
              d={paths.get(`b:${s.id}`)}
              fill={on ? 'rgb(212 162 108 / 0.1)' : 'transparent'}
              stroke={on ? '#d4a26c' : 'transparent'}
              strokeWidth={1.6}
              vectorEffect="non-scaling-stroke"
              strokeLinejoin="round"
              className="pointer-events-auto cursor-pointer"
              onPointerEnter={() => p.onHoverBuilding(s.id)}
              onPointerLeave={() => p.onHoverBuilding(null)}
              onClick={() => !view.moving && p.onBuilding(s.id)}
            />
          )
        })}
        {unitShapes.map((s) => {
          const u = p.units.get(s.unit!)
          if (!u || !visible(u)) return null
          const c = MODEL_COLOR[u.status]
          const chosen = u.code === p.unit
          const over = u.code === p.hoverUnit
          return (
            <path
              key={s.unit}
              d={paths.get(s.unit!)}
              fill={c}
              fillOpacity={chosen ? 0.72 : over ? 0.62 : 0.4}
              stroke={chosen ? '#fff7ea' : c}
              strokeOpacity={chosen || over ? 1 : 0.85}
              strokeWidth={chosen ? 2.2 : over ? 1.6 : 1}
              vectorEffect="non-scaling-stroke"
              strokeLinejoin="round"
              className="pointer-events-auto cursor-pointer transition-[fill-opacity]"
              onPointerEnter={() => (p.onHoverUnit(u.code), p.onHoverBuilding(u.building))}
              onPointerLeave={() => (p.onHoverUnit(null), p.onHoverBuilding(null))}
              onClick={() => !view.moving && p.onUnit(u.code)}
            >
              <title>{`${u.code}، ${STATUS[u.status].label}`}</title>
            </path>
          )
        })}
      </svg>

      {/* the buildings' letters */}
      {labels.map((l) => {
        const b = p.buildings.get(l.id)
        if (!b) return null
        const [x, y] = view.at(l.top)
        if (x < -40 || y < -40 || x > view.width + 40 || y > view.height + 40) return null
        const n = matches(l.id)
        const on = l.id === lit
        return (
          <button
            key={l.id}
            type="button"
            data-hotspot
            onClick={() => p.onBuilding(l.id)}
            onPointerEnter={() => p.onHoverBuilding(l.id)}
            onPointerLeave={() => p.onHoverBuilding(null)}
            style={{ left: x, top: y }}
            aria-label={`${b.label_ar}، ${n} وحدة مناسبة`}
            className={cx(
              'absolute flex -translate-x-1/2 -translate-y-full items-center gap-1.5 rounded-full border py-1 ps-1 pe-2.5 text-[12.5px] whitespace-nowrap shadow-[0_6px_24px_-8px_rgb(0_0_0/0.8)] backdrop-blur-md transition-colors',
              on ? 'border-bronze bg-bronze text-on-bronze' : 'border-cream/25 bg-ink/70 text-cream hover:border-bronze/70',
            )}
          >
            <span className={cx('grid h-6 min-w-6 place-items-center rounded-full px-1.5', l.id === TOWN ? 'text-[12px]' : 'font-kufi text-[13px] font-bold', on ? 'bg-ink/15' : 'bg-cream/12')}>{l.id === TOWN ? b.label_ar : l.id}</span>
            <span className="tabular-nums">{n}</span>
          </button>
        )
      })}

      {/* zoomed in (or a unit chosen): the numbers on the units */}
      {placedPins.map(({ code, x, y }) => {
        const u = p.units.get(code)!
        const chosen = code === p.unit
        return (
          <button
            key={code}
            type="button"
            data-hotspot
            onClick={() => p.onUnit(code)}
            onPointerEnter={() => p.onHoverUnit(code)}
            onPointerLeave={() => p.onHoverUnit(null)}
            onFocus={() => p.onHoverUnit(code)}
            onBlur={() => p.onHoverUnit(null)}
            aria-label={`${code}، ${u.type_ar}، ${STATUS[u.status].label}`}
            style={{ left: x, top: y }}
            dir="ltr"
            className={cx(
              'absolute -translate-1/2 rounded-md px-1.5 py-px font-kufi text-[11px] leading-[16px] font-bold whitespace-nowrap shadow-[0_3px_10px_-3px_rgb(0_0_0/0.9)] transition-transform hover:scale-110',
              chosen ? 'z-10 scale-110 bg-cream text-ink ring-2 ring-bronze' : 'bg-ink/80 text-cream ring-1 ring-cream/20',
            )}
          >
            {chosen && <span className="absolute -inset-1.5 animate-ping rounded-lg border-2 border-bronze motion-reduce:animate-none" />}
            {code}
          </button>
        )
      })}

      {hovered && hoveredAt && <UnitTip unit={hovered} at={view.at(hoveredAt)} view={view} />}
      {hb && hbTop && <BuildingTip building={hb} phase={p.phases.get(hb.phase)} matching={matches(hb.code)} at={view.at(hbTop)} view={view} />}
    </>
  )
}
