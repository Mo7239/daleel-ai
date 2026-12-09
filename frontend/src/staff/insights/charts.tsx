// The charts of "المؤشرات", drawn by hand in SVG: quiet and dark, thin marks, the data the only loud thing.
//   colours   bronze · steel blue · plum (validated together on the card surface: lightness band, chroma, colour-blind
//             separation); "what is left" is never a colour, it is the track. Status (ok / warn / late) is kept for
//             the headlines and always comes with a word.
//   time      runs with the reading: the oldest day on the right, today on the left.
//   motion    lines draw themselves, bars grow from their baseline, numbers count up — and none of it for people
//             who asked their system for less motion.
// Every chart has a hover tooltip and a plain table under "جدول" (the numbers never live in colour alone).
import { useEffect, useId, useLayoutEffect, useRef, useState, type ReactNode } from 'react'

import { cx } from '@/lib/cx'
import type { DayPoint } from '@/lib/api'

import { COLOR, fmtDay, fmtNum, niceMax, smoothPath } from './numbers'

const SURFACE = '#14120f'
const GRID = 'rgb(237 230 218 / 0.07)'
const TRACK = 'rgb(237 230 218 / 0.07)'

// ------------------------------------------------------------------------------------------------ motion
function calm(): boolean {
  return typeof window === 'undefined' || !window.matchMedia || window.matchMedia('(prefers-reduced-motion: reduce)').matches
}

/** The number counting up from where it was to where it is now (once, ~0.9 s, eased); at once for calm systems. */
function useCountUp(value: number, ms = 900): number {
  const still = calm()
  const [shown, setShown] = useState(() => (still ? value : 0))
  const from = useRef(shown)
  useEffect(() => {
    if (still) return
    const start = performance.now()
    const a = from.current
    let raf = 0
    const tick = (t: number) => {
      const k = Math.min(1, (t - start) / ms)
      const v = a + (value - a) * (1 - (1 - k) ** 3)
      setShown(v)
      from.current = v
      if (k < 1) raf = requestAnimationFrame(tick)
    }
    raf = requestAnimationFrame(tick)
    return () => cancelAnimationFrame(raf)
  }, [value, ms, still])
  return still ? value : shown
}

export function CountUp({ value, format }: { value: number; format: (n: number) => string }) {
  const v = useCountUp(value)
  const exact = Number.isInteger(value) ? Math.round(v) : v
  return <>{format(exact)}</>
}

function useWidth<T extends HTMLElement>(fallback: number): [React.RefObject<T | null>, number] {
  const ref = useRef<T>(null)
  const [w, setW] = useState(fallback)
  useLayoutEffect(() => {
    const el = ref.current
    if (!el || typeof ResizeObserver === 'undefined') return
    const ro = new ResizeObserver(([e]) => e && e.contentRect.width > 0 && setW(e.contentRect.width))
    ro.observe(el)
    return () => ro.disconnect()
  }, [])
  return [ref, w]
}

// ------------------------------------------------------------------------------------------------ frame
export function Legend({ items }: { items: { label: string; color: string; track?: boolean }[] }) {
  return (
    <ul className="flex flex-wrap gap-x-4 gap-y-1 text-[12px] text-muted">
      {items.map((i) => (
        <li key={i.label} className="flex items-center gap-1.5">
          <span aria-hidden className="inline-block size-2.5 rounded-[3px]" style={{ background: i.track ? 'rgb(237 230 218 / 0.16)' : i.color }} />
          {i.label}
        </li>
      ))}
    </ul>
  )
}

/** A card holding one chart: a title, a one-line "what this says", the chart, and its numbers as a table. */
export function Panel({ title, note, legend, table, className, children }: { title: string; note?: ReactNode; legend?: ReactNode; table?: ReactNode; className?: string; children: ReactNode }) {
  const [asTable, setAsTable] = useState(false)
  return (
    <section aria-label={title} className={cx('flex min-w-0 flex-col rounded-2xl border border-line bg-card p-5', className)}>
      <div className="flex items-start justify-between gap-3">
        <div className="min-w-0">
          <h3 className="text-[15px] font-semibold">{title}</h3>
          {note && <p className="mt-1 text-[12.5px] leading-relaxed text-muted">{note}</p>}
        </div>
        {table && (
          <button type="button" aria-pressed={asTable} onClick={() => setAsTable(!asTable)} className={cx('h-7 shrink-0 cursor-pointer rounded-md border px-2 text-[11.5px]', asTable ? 'border-bronze/40 text-bronze' : 'border-line text-faint hover:text-soft')}>
            جدول
          </button>
        )}
      </div>
      {legend && <div className="mt-3">{legend}</div>}
      <div className="mt-4 flex-1">{asTable && table ? table : children}</div>
    </section>
  )
}

export function DataTable({ head, rows }: { head: string[]; rows: (string | number)[][] }) {
  return (
    <div className="max-h-[260px] overflow-auto">
      <table className="tabular w-full text-[12.5px]">
        <thead className="sticky top-0 bg-card text-muted">
          <tr>
            {head.map((h) => (
              <th key={h} className="py-1.5 text-start font-medium">
                {h}
              </th>
            ))}
          </tr>
        </thead>
        <tbody>
          {rows.map((r, i) => (
            <tr key={i} className="border-t border-line/60">
              {r.map((c, j) => (
                <td key={j} className="py-1.5">
                  {c}
                </td>
              ))}
            </tr>
          ))}
        </tbody>
      </table>
    </div>
  )
}

// ------------------------------------------------------------------------------------------------ sparkline
/** A KPI's day-by-day line: the past in a quiet tone, today a bronze dot. */
export function Spark({ values, label }: { values: number[]; label: string }) {
  const id = useId()
  if (values.length < 2) return <div className="h-8" />
  const W = 120
  const H = 32
  const max = Math.max(...values, 1)
  const x = (i: number) => W - (i / (values.length - 1)) * W // today on the left
  const y = (v: number) => H - 3 - (v / max) * (H - 8)
  const d = values.map((v, i) => `${i ? 'L' : 'M'}${x(i).toFixed(1)},${y(v).toFixed(1)}`).join('')
  const last = values.length - 1
  return (
    <svg viewBox={`0 0 ${W} ${H}`} className="h-8 w-[120px] overflow-visible" role="img" aria-label={label}>
      <defs>
        <linearGradient id={`${id}g`} x1="0" x2="0" y1="0" y2="1">
          <stop offset="0" stopColor={COLOR.a} stopOpacity="0.18" />
          <stop offset="1" stopColor={COLOR.a} stopOpacity="0" />
        </linearGradient>
      </defs>
      <path d={`${d}L${x(last)},${H}L${W},${H}Z`} fill={`url(#${id}g)`} />
      <path d={d} pathLength={1} strokeDasharray="1" className="animate-draw" fill="none" stroke="rgb(237 230 218 / 0.38)" strokeWidth={1.5} strokeLinejoin="round" strokeLinecap="round" />
      <circle cx={x(last)} cy={y(values[last] ?? 0)} r={3.5} fill={COLOR.a} stroke={SURFACE} strokeWidth={2} />
    </svg>
  )
}

// ------------------------------------------------------------------------------------------------ day chart
export type Series = { key: string; label: string; color: string; area?: boolean }

/** Days on x (oldest on the right), one to three lines; a crosshair with every value on hover. */
export function DayChart({ days, series, format = fmtNum, height = 190, label }: { days: DayPoint[]; series: Series[]; format?: (n: number) => string; height?: number; label: string }) {
  const [box, width] = useWidth<HTMLDivElement>(640)
  const [hover, setHover] = useState<number | null>(null)
  const id = useId()
  const n = days.length
  const PAD = { top: 10, right: 46, bottom: 24, left: 10 }
  const W = Math.max(240, width)
  const H = height
  const iw = W - PAD.left - PAD.right
  const ih = H - PAD.top - PAD.bottom
  const max = niceMax(Math.max(0, ...days.flatMap((d) => series.map((s) => d.values[s.key] ?? 0))))
  const x = (i: number) => PAD.left + iw - (n <= 1 ? iw / 2 : (i / (n - 1)) * iw)
  const y = (v: number) => PAD.top + ih - (v / max) * ih
  const whole = days.every((d) => series.every((s) => Number.isInteger(d.values[s.key] ?? 0)))
  const ticks = whole && !Number.isInteger(max / 2) ? [0, max] : [0, max / 2, max] // counts never get a 0.5 line
  const dates = n > 2 ? [0, Math.floor((n - 1) / 2), n - 1] : [0, n - 1]

  const onMove = (e: React.PointerEvent<SVGRectElement>) => {
    const r = e.currentTarget.getBoundingClientRect()
    const px = ((e.clientX - r.left) / r.width) * iw
    setHover(Math.max(0, Math.min(n - 1, Math.round(((iw - px) / iw) * (n - 1)))))
  }
  const hv = hover === null ? null : days[hover]
  return (
    <div ref={box} className="relative">
      <svg width="100%" height={H} viewBox={`0 0 ${W} ${H}`} role="img" aria-label={label} direction="ltr" className="block overflow-visible">
        <defs>
          {series.map((s) => (
            <linearGradient key={s.key} id={`${id}${s.key}`} x1="0" x2="0" y1="0" y2="1">
              <stop offset="0" stopColor={s.color} stopOpacity="0.22" />
              <stop offset="1" stopColor={s.color} stopOpacity="0" />
            </linearGradient>
          ))}
        </defs>
        {ticks.map((t) => (
          <g key={t}>
            <line x1={PAD.left} x2={PAD.left + iw} y1={y(t)} y2={y(t)} stroke={GRID} />
            <text x={W - 4} y={y(t) + 4} textAnchor="end" className="tabular fill-faint text-[10.5px]">
              {format(t)}
            </text>
          </g>
        ))}
        {dates.map((i) => (
          <text key={i} x={x(i)} y={H - 6} textAnchor={i === 0 ? 'end' : i === n - 1 ? 'start' : 'middle'} className="fill-faint text-[10.5px]">
            {fmtDay(days[i]?.day ?? '')}
          </text>
        ))}
        {series.map((s) => {
          const pts = days.map((d, i) => [x(i), y(d.values[s.key] ?? 0)] as const)
          const line = smoothPath(pts)
          return (
            <g key={s.key}>
              {s.area && <path d={`${line}L${x(n - 1)},${PAD.top + ih}L${x(0)},${PAD.top + ih}Z`} fill={`url(#${id}${s.key})`} />}
              <path d={line} pathLength={1} strokeDasharray="1" className="animate-draw" fill="none" stroke={s.color} strokeWidth={2} strokeLinejoin="round" strokeLinecap="round" />
              <circle cx={pts[n - 1]?.[0]} cy={pts[n - 1]?.[1]} r={4} fill={s.color} stroke={SURFACE} strokeWidth={2} />
            </g>
          )
        })}
        {hv && hover !== null && (
          <g pointerEvents="none">
            <line x1={x(hover)} x2={x(hover)} y1={PAD.top} y2={PAD.top + ih} stroke="rgb(237 230 218 / 0.22)" />
            {series.map((s) => (
              <circle key={s.key} cx={x(hover)} cy={y(hv.values[s.key] ?? 0)} r={4.5} fill={s.color} stroke={SURFACE} strokeWidth={2} />
            ))}
          </g>
        )}
        <rect x={PAD.left} y={PAD.top} width={iw} height={ih} fill="transparent" onPointerMove={onMove} onPointerLeave={() => setHover(null)} />
      </svg>
      {hv && hover !== null && (
        <div role="tooltip" className="pointer-events-none absolute top-0 z-10 min-w-[130px] -translate-x-1/2 rounded-xl border border-line-strong bg-surface/95 px-3 py-2 text-[12px] shadow-xl backdrop-blur" style={{ left: Math.min(W - 70, Math.max(70, x(hover))) }}>
          <p className="text-faint">{fmtDay(hv.day)}</p>
          {series.map((s) => (
            <p key={s.key} className="mt-1 flex items-center gap-1.5">
              <span aria-hidden className="inline-block size-2 rounded-full" style={{ background: s.color }} />
              <span className="text-muted">{s.label}</span>
              <b className="tabular ms-auto ps-3 font-semibold">{format(hv.values[s.key] ?? 0)}</b>
            </p>
          ))}
        </div>
      )}
    </div>
  )
}

export function DayTable({ days, series, format = fmtNum }: { days: DayPoint[]; series: Series[]; format?: (n: number) => string }) {
  return <DataTable head={['اليوم', ...series.map((s) => s.label)]} rows={[...days].reverse().map((d) => [fmtDay(d.day), ...series.map((s) => format(d.values[s.key] ?? 0))])} />
}

// ------------------------------------------------------------------------------------------------ bars
export type BarRow = { key: string; label: string; value: number; shown?: string; sub?: string; color?: string; href?: string }

/** Horizontal bars from the start edge, the value at the tip; the longest sets the scale. */
export function Bars({ rows, empty = 'مفيش بيانات في الفترة دي.', labelWidth = '38%' }: { rows: BarRow[]; empty?: string; labelWidth?: string }) {
  if (!rows.length) return <Empty text={empty} />
  const max = Math.max(...rows.map((r) => r.value), 1)
  return (
    <ul className="flex flex-col gap-3">
      {rows.map((r, i) => (
        <li key={r.key} className="grid items-center gap-3 text-[13px]" style={{ gridTemplateColumns: `${labelWidth} 1fr auto` }} title={`${r.label}: ${r.shown ?? fmtNum(r.value)}${r.sub ? ` · ${r.sub}` : ''}`}>
          <span className="truncate text-soft">
            {r.label}
            {r.sub && <span className="ms-1.5 text-[11.5px] text-faint">{r.sub}</span>}
          </span>
          <span className="h-2.5 rounded-e-[4px]" style={{ background: TRACK }}>
            <span className="animate-grow block h-full origin-right rounded-e-[4px]" style={{ width: `${Math.max(1.5, (r.value / max) * 100)}%`, background: r.color ?? COLOR.a, animationDelay: `${i * 60}ms` }} />
          </span>
          <b className="tabular min-w-[2.5ch] text-end text-[12.5px] font-semibold">{r.shown ?? fmtNum(r.value)}</b>
        </li>
      ))}
    </ul>
  )
}

/** Two numbers side by side for each row (demand vs supply): two thin bars on the same scale. */
export function PairBars({ rows, a, b, empty }: { rows: { key: string; label: string; a: number; b: number }[]; a: { label: string; color: string }; b: { label: string; color: string }; empty: string }) {
  if (!rows.length) return <Empty text={empty} />
  const max = Math.max(1, ...rows.flatMap((r) => [r.a, r.b]))
  return (
    <ul className="flex flex-col gap-3.5">
      {rows.map((r, i) => (
        <li key={r.key} className="grid items-center gap-3 text-[13px]" style={{ gridTemplateColumns: '34% 1fr' }} title={`${r.label}: ${a.label} ${r.a} · ${b.label} ${r.b}`}>
          <span className="truncate text-soft">{r.label}</span>
          <span className="flex flex-col gap-1">
            {(
              [
                [r.a, a.color],
                [r.b, b.color],
              ] as const
            ).map(([v, c], j) => (
              <span key={j} className="flex items-center gap-2">
                <span className="h-[7px] flex-1 rounded-e-[3px]" style={{ background: TRACK }}>
                  <span className="animate-grow block h-full origin-right rounded-e-[3px]" style={{ width: `${v ? Math.max(1.5, (v / max) * 100) : 0}%`, background: c, animationDelay: `${i * 60}ms` }} />
                </span>
                <span className="tabular w-[3ch] text-end text-[11.5px] text-soft">{v}</span>
              </span>
            ))}
          </span>
        </li>
      ))}
    </ul>
  )
}

/** One whole split into parts (sold · reserved · what is left as the track), counts printed where they fit. */
export function Segmented({ parts, label }: { parts: { label: string; value: number; color: string | null }[]; label: string }) {
  const total = parts.reduce((s, p) => s + p.value, 0)
  if (!total) return <div className="h-[22px] rounded-[4px]" style={{ background: TRACK }} />
  return (
    <div role="img" aria-label={`${label}: ${parts.map((p) => `${p.label} ${p.value}`).join('، ')}`} className="flex h-[22px] gap-[2px]">
      {parts
        .filter((p) => p.value > 0)
        .map((p) => {
          const pct = (p.value / total) * 100
          return (
            <span key={p.label} title={`${p.label}: ${p.value} (${Math.round(pct)}%)`} className="flex h-full items-center rounded-[4px] px-1.5 text-[11px] font-semibold" style={{ width: `${pct}%`, background: p.color ?? 'rgb(237 230 218 / 0.09)', color: p.color ? '#140f0a' : 'var(--color-muted)' }}>
              {pct >= 9 ? p.value : ''}
            </span>
          )
        })}
    </div>
  )
}

/** Share done of a whole: the fill on a lighter step of its own hue. */
export function Meter({ value, max, color = COLOR.a }: { value: number; max: number; color?: string }) {
  const pct = max ? Math.min(100, (value / max) * 100) : 0
  return (
    <span className="block h-2 rounded-full" style={{ background: `${color}26` }}>
      <span className="animate-grow block h-full origin-right rounded-full" style={{ width: `${pct}%`, background: color }} />
    </span>
  )
}

export function Empty({ text }: { text: string }) {
  return <p className="grid min-h-[120px] place-items-center rounded-xl border border-dashed border-line px-4 text-center text-[13px] text-faint">{text}</p>
}
