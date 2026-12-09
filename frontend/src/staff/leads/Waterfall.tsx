// One lead's score, explained (batch L3): a SHAP waterfall. It starts at the average lead, every feature then pushes
// the score up (bronze) or down (blue) by what it added for THIS customer, and it ends at their own score. The biggest
// nine are drawn one by one; the rest are summed in one row.
//   axis     the model's log-odds, marked in percentages; more likely runs to the left, with the reading. These
//            percentages are the trees' own, before calibration — the calibrated score is written on the last row.
//   numbers  every step is labelled with the customer's own value ("= 5", "مش معروف") and what it added (+1.40).
import { useMemo } from 'react'

import type { Explained } from '@/lib/api'
import { cx } from '@/lib/cx'

import { COLOR } from '../insights/numbers'
import { pct, shownValue } from './format'

const SHOWN = 9
const TICKS = [0.002, 0.005, 0.01, 0.02, 0.05, 0.1, 0.2, 0.4, 0.6, 0.8]
const logit = (p: number) => Math.log(p / (1 - p))
const sigmoid = (x: number) => 1 / (1 + Math.exp(-x))
type Step = { key: string; label: string; value?: string; from: number; to: number; kind: 'start' | 'up' | 'down' | 'end' }

export function Waterfall({ explained, name }: { explained: Explained; name: string }) {
  const steps = useMemo(() => {
    const out: Step[] = [{ key: 'start', label: 'العميل المتوسط', from: explained.bias, to: explained.bias, kind: 'start' }]
    let at = explained.bias
    for (const f of explained.features.slice(0, SHOWN)) {
      out.push({ key: f.feature, label: f.label_ar, value: shownValue(f), from: at, to: at + f.contribution, kind: f.contribution >= 0 ? 'up' : 'down' })
      at += f.contribution
    }
    const rest = explained.features.slice(SHOWN)
    const restSum = rest.reduce((s, f) => s + f.contribution, 0)
    if (rest.length) {
      out.push({ key: 'rest', label: `باقي المميزات (${rest.length})`, from: at, to: at + restSum, kind: restSum >= 0 ? 'up' : 'down' })
      at += restSum
    }
    out.push({ key: 'end', label: name, from: at, to: at, kind: 'end' })
    return out
  }, [explained, name])

  const all = steps.flatMap((s) => [s.from, s.to])
  const pad = 0.35
  const lo = Math.min(...all) - pad
  const hi = Math.max(...all) + pad
  const span = hi - lo || 1
  const fromRight = (v: number) => ((v - lo) / span) * 100 // more likely = further from the right edge
  const ticks = TICKS.map(logit).filter((t) => t > lo && t < hi)

  return (
    <figure aria-label={`ليه نسبة ${name} ${pct(explained.probability)}`}>
      <div className="mb-2 flex flex-wrap gap-x-4 gap-y-1 text-[12px] text-muted">
        <span className="flex items-center gap-1.5">
          <span aria-hidden className="inline-block size-2.5 rounded-[3px]" style={{ background: COLOR.a }} /> بيقرّبه من الشراء
        </span>
        <span className="flex items-center gap-1.5">
          <span aria-hidden className="inline-block size-2.5 rounded-[3px]" style={{ background: COLOR.b }} /> بيبعّده
        </span>
      </div>
      <ol className="flex flex-col">
        {steps.map((s, i) => {
          const a = Math.min(s.from, s.to)
          const b = Math.max(s.from, s.to)
          const edge = s.kind === 'start' || s.kind === 'end'
          return (
            <li key={s.key} className={cx('grid items-center gap-3 py-[5px] text-[12.5px]', edge && 'border-y border-line/60 py-2 font-medium')} style={{ gridTemplateColumns: 'minmax(120px,36%) 1fr 64px' }}>
              <span className="min-w-0 truncate" title={s.value ? `${s.label}: ${s.value}` : s.label}>
                <span className={edge ? 'text-cream' : 'text-soft'}>{s.label}</span>
                {s.value !== undefined && (
                  <span className="ms-1.5 text-[11.5px] text-faint">
                    : <bdi>{s.value}</bdi>
                  </span>
                )}
              </span>
              <span className="relative h-5">
                {ticks.map((t) => (
                  <span key={t} aria-hidden className="absolute inset-y-0 w-px bg-cream/[0.06]" style={{ right: `${fromRight(t)}%` }} />
                ))}
                {edge ? (
                  <span aria-hidden className="absolute top-1/2 size-3 -translate-y-1/2 translate-x-1/2 rounded-full ring-2 ring-card" style={{ right: `${fromRight(s.to)}%`, background: s.kind === 'end' ? COLOR.a : 'var(--color-muted)' }} />
                ) : (
                  <span
                    aria-hidden
                    className="animate-rise absolute inset-y-[3px] rounded-[3px]"
                    style={{ right: `${fromRight(a)}%`, width: `max(2px, ${((b - a) / span) * 100}%)`, background: s.kind === 'up' ? COLOR.a : COLOR.b, animationDelay: `${i * 40}ms` }}
                  />
                )}
              </span>
              <span className={cx('tabular text-end', edge ? 'font-semibold text-cream' : s.kind === 'up' ? 'text-bronze' : 'text-[#8fb3d9]')}>
                <bdi dir="ltr">{s.kind === 'start' ? pct(sigmoid(s.to)) : s.kind === 'end' ? pct(explained.probability) : `${s.to - s.from >= 0 ? '+' : '−'}${Math.abs(s.to - s.from).toFixed(2)}`}</bdi>
              </span>
            </li>
          )
        })}
      </ol>
      <div aria-hidden className="mt-1 grid gap-3 text-[10.5px] text-faint" style={{ gridTemplateColumns: 'minmax(120px,36%) 1fr 64px' }}>
        <span />
        <span className="relative h-4">
          {ticks.map((t) => (
            <span key={t} className="tabular absolute translate-x-1/2" style={{ right: `${fromRight(t)}%` }}>
              {pct(sigmoid(t))}
            </span>
          ))}
        </span>
        <span />
      </div>

    </figure>
  )
}
