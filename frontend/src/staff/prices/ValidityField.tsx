// How long a price holds: "مفتوحة" (until someone changes it) or until a day. Used when preparing a change and on
// the new-unit form. Controlled: `until` null = open-ended, "" = a day not picked yet.
import { cx } from '@/lib/cx'

type Props = { until: string | null; min: string; onChange: (until: string | null) => void; idPrefix?: string }

export function ValidityField({ until, min, onChange, idPrefix = 'validity' }: Props) {
  const open = until === null
  const choice = (on: boolean, label: string, pick: () => void) => (
    <button type="button" aria-pressed={on} onClick={pick} className={cx('h-9 cursor-pointer rounded-lg border px-3 text-sm', on ? 'border-bronze/50 bg-bronze/12 text-bronze' : 'border-line-strong text-soft hover:bg-cream/5')}>
      {label}
    </button>
  )
  return (
    <fieldset>
      <legend className="text-[12.5px] text-muted">الصلاحية</legend>
      <div className="mt-1.5 flex flex-wrap items-center gap-2">
        {choice(open, 'مفتوحة', () => onChange(null))}
        {choice(!open, 'لحد تاريخ', () => onChange(until ?? min))}
        {!open && (
          <>
            <label htmlFor={`${idPrefix}-until`} className="sr-only">
              لحد
            </label>
            <input id={`${idPrefix}-until`} type="date" min={min} value={until ?? ''} onChange={(e) => onChange(e.target.value)} className="h-9 rounded-lg border border-line-strong bg-ink/40 px-2.5 text-sm outline-none focus:border-bronze/60" />
          </>
        )}
      </div>
    </fieldset>
  )
}
