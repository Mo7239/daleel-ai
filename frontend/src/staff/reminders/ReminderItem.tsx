// One reminder with what can be done to it: "خلصت", "أجّل" (an hour, tomorrow, two days, next week, or another time —
// as many times as needed, each one counted: "اتأجلت 3 مرات"), and "مبقتش محتاجها". Only its owner gets the buttons;
// a colleague's reminder on a customer's page just says who set it. Every change tells the menu's badge to recount.
import { useState } from 'react'
import { Link } from 'react-router'

import { Alert } from '@/components/ui/Alert'
import { isApiError, type Reminder, type RemindersApi } from '@/lib/api'
import { cx } from '@/lib/cx'

import { Badge } from '../requests/bits'
import { announce } from './events'
import { ReminderDialog } from './ReminderDialog'
import { postponeChoices, postponedAr } from './time'


const FAILED = 'مقدرناش نكمل دلوقتي. جرّب تاني.'

type Props = {
  reminder: Reminder
  api: RemindersApi
  onChanged: (r: Reminder) => void
  showCustomer?: boolean // the agenda and the calendar link to the customer; their own page doesn't
  showDay?: boolean // the full date, or only the hour (inside a day's list)
}

export function ReminderItem({ reminder: r, api, onChanged, showCustomer = true, showDay = true }: Props) {
  const [menu, setMenu] = useState(false)
  const [custom, setCustom] = useState(false)
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState<string | null>(null)

  const act = async (run: () => Promise<Reminder>) => {
    setBusy(true)
    setError(null)
    try {
      const out = await run()
      setMenu(false)
      setCustom(false)
      onChanged(out)
      announce()
      return true
    } catch (e) {
      setError(isApiError(e) ? e.message : FAILED)
      return false
    } finally {
      setBusy(false)
    }
  }
  const when = showDay ? r.due_ar : r.due_ar.split(' الساعة ').pop()

  return (
    <li className={cx('rounded-xl border p-3.5', r.overdue ? 'border-late/35 bg-late/5' : 'border-line bg-card', r.status !== 'open' && 'opacity-60')}>
      <div className="flex flex-wrap items-center gap-2 text-[12px]">
        <span className={cx('font-medium', r.overdue ? 'text-late-text' : 'text-bronze')}>{when}</span>
        {r.overdue && <Badge tone="late">فات ميعادها</Badge>}
        {r.status === 'done' && <Badge tone="ok">خلصت</Badge>}
        {r.postponed > 0 && <Badge>{postponedAr(r.postponed)}</Badge>}
        {!r.mine && <span className="text-faint">· حطها {r.owner}</span>}
      </div>
      <p className="mt-1.5 text-[14.5px] leading-6">{r.note}</p>
      {showCustomer && r.customer_id && (
        <Link to={`/customers/${r.customer_id}`} className="mt-1 inline-block text-[13px] text-soft underline-offset-4 hover:text-cream hover:underline">
          {r.customer_name}
        </Link>
      )}
      {error && <Alert className="mt-3">{error}</Alert>}
      {r.mine && r.status === 'open' && (
        <div className="mt-3 flex flex-wrap gap-2">
          <button type="button" disabled={busy} onClick={() => void act(() => api.done(r.id))} className="h-8 cursor-pointer rounded-lg bg-ok/15 px-3 text-[13px] font-medium text-ok hover:bg-ok/25 disabled:opacity-50">
            خلصت
          </button>
          <button type="button" disabled={busy} aria-expanded={menu} onClick={() => setMenu(!menu)} className="h-8 cursor-pointer rounded-lg border border-line-strong px-3 text-[13px] text-soft hover:bg-cream/5 disabled:opacity-50">
            أجّل
          </button>
          <button type="button" disabled={busy} onClick={() => void act(() => api.drop(r.id))} className="h-8 cursor-pointer rounded-lg px-2 text-[13px] text-faint hover:text-soft disabled:opacity-50">
            مبقتش محتاجها
          </button>
        </div>
      )}
      {menu && (
        <div role="group" aria-label="أجّلها لإمتى" className="mt-2.5 flex flex-wrap gap-1.5">
          {postponeChoices(r.due_at).map((c) => (
            <button key={c.key} type="button" disabled={busy} onClick={() => void act(() => api.postpone(r.id, c.to))} className="h-8 cursor-pointer rounded-lg bg-cream/6 px-3 text-[13px] hover:bg-bronze/15 hover:text-bronze disabled:opacity-50">
              {c.label}
            </button>
          ))}
          <button type="button" disabled={busy} onClick={() => setCustom(true)} className="h-8 cursor-pointer rounded-lg bg-cream/6 px-3 text-[13px] hover:bg-bronze/15 hover:text-bronze">
            ميعاد تاني
          </button>
        </div>
      )}
      {custom && (
        <ReminderDialog
          title="أجّلها لميعاد تاني"
          initial={r.due_at}
          busy={busy}
          error={error}
          onClose={() => setCustom(false)}
          onSave={(due) => void act(() => api.postpone(r.id, due))}
        />
      )}
    </li>
  )
}
