// The review of a price change: every unit's price now, the new one and the difference, then what blocks it and what
// deserves a second look (a big change, a viewing coming, people who saved it), the start day, the validity, the
// reason. The same table shows a request's lines later.
import type { PriceLine } from '@/lib/api'
import { cx } from '@/lib/cx'

export function DiffCell({ pct }: { pct: number | null }) {
  if (pct === null) return <span className="text-faint">—</span>
  return (
    <bdi dir="ltr" className={cx(pct > 0 ? 'text-ok' : pct < 0 ? 'text-late-text' : 'text-muted')}>
      {pct > 0 ? '+' : ''}
      {pct}%
    </bdi>
  )
}

export function LinesTable({ lines }: { lines: PriceLine[] }) {
  return (
    <div className="overflow-x-auto">
      <table className="w-full text-sm">
        <thead className="text-[12px] text-faint">
          <tr>
            {['الوحدة', 'دلوقتي', 'الجديد', 'الفرق', 'ملاحظة'].map((h) => (
              <th key={h} className="py-2 pe-3 text-start font-medium">
                {h}
              </th>
            ))}
          </tr>
        </thead>
        <tbody>
          {lines.map((l) => (
            <tr key={l.code} className={cx('border-t border-line', l.problem && 'bg-late/6')}>
              <td className="py-2.5 pe-3 font-semibold">
                <bdi dir="ltr">{l.code}</bdi>
                <span className="block text-[11.5px] font-normal text-faint">{l.type_ar}</span>
              </td>
              <td className="pe-3 text-muted">{l.old_ar}</td>
              <td className="pe-3 font-semibold">{l.new_ar}</td>
              <td className="pe-3">
                <DiffCell pct={l.diff_pct} />
              </td>
              <td className="py-2 text-[12.5px]">
                {l.problem && <span className="block text-late-text">{l.problem}</span>}
                {l.offer && !l.problem && <span className="block text-bronze">عليها عرض {l.offer.code} ({l.offer.discount_ar})</span>}
                {l.offer_choice_ar && <span className="block text-soft">{l.offer_choice_ar}</span>}
                {l.warnings.map((w) => (
                  <span key={w} className="block text-warn">
                    {w}
                  </span>
                ))}
                {l.favorites > 0 && <span className="block text-faint">{l.favorites} حافظينها</span>}
              </td>
            </tr>
          ))}
        </tbody>
      </table>
    </div>
  )
}
