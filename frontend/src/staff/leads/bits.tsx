// The lead score's small pieces (batch L3): its band as a word with a colour (never the colour alone), the
// percentage, and the reasons for and against — the same on the board, a customer's page and the list.
import { BAND_AR, type LeadBand } from '@/lib/api'
import { cx } from '@/lib/cx'

import { pct } from './format'

const BAND_STYLE: Record<LeadBand, string> = {
  hot: 'bg-bronze/15 text-bronze ring-bronze/40',
  warm: 'bg-warn/10 text-warn-text ring-warn/30',
  cold: 'bg-cream/[0.05] text-muted ring-line-strong',
}

export function BandChip({ band, probability, className }: { band: LeadBand; probability?: number; className?: string }) {
  return (
    <span className={cx('inline-flex items-center gap-1.5 rounded-full px-2 py-0.5 text-[12px] font-medium whitespace-nowrap ring-1', BAND_STYLE[band], className)}>
      <span aria-hidden className={cx('size-1.5 rounded-full', band === 'hot' ? 'bg-bronze' : band === 'warm' ? 'bg-warn' : 'bg-graphite')} />
      {BAND_AR[band]}
      {probability !== undefined && <span className="tabular">{pct(probability)}</span>}
    </span>
  )
}

export function Reasons({ up, down, compact = false }: { up: string[]; down: string[]; compact?: boolean }) {
  if (!up.length && !down.length) return <p className="text-[12.5px] text-faint">مفيش أسباب واضحة لسه.</p>
  return (
    <ul className={cx('flex flex-col', compact ? 'gap-1' : 'gap-1.5')}>
      {up.map((r) => (
        <li key={`u${r}`} className="flex items-start gap-2 text-[13px] text-soft">
          <span aria-hidden className="mt-1.5 inline-block size-0 border-x-[4px] border-b-[6px] border-x-transparent border-b-bronze" />
          <span>
            <span className="sr-only">بيقرّبه: </span>
            {r}
          </span>
        </li>
      ))}
      {down.map((r) => (
        <li key={`d${r}`} className="flex items-start gap-2 text-[13px] text-muted">
          <span aria-hidden className="mt-1.5 inline-block size-0 border-x-[4px] border-t-[6px] border-x-transparent border-t-[#5a92c8]" />
          <span>
            <span className="sr-only">بيبعّده: </span>
            {r}
          </span>
        </li>
      ))}
    </ul>
  )
}
