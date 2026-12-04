// "تذكيراتي": a month calendar of the member's own reminders (a number on every day that has some, red when one is
// late) and the chosen day's list beside it, with adding, postponing, "خلصت". Only the owner ever sees them.
import { useEffect, useMemo, useState } from 'react'

import { Alert } from '@/components/ui/Alert'
import { Button } from '@/components/ui/Button'
import { Icon } from '@/components/ui/Icon'
import { isApiError, remindersApi, type Reminder, type ReminderMonth } from '@/lib/api'
import { cx } from '@/lib/cx'

import { useStaffSession } from '../useStaffSession'
import { ReminderDialog } from './ReminderDialog'
import { announce, REMINDERS_CHANGED } from './events'
import { ReminderItem } from './ReminderItem'
import { addMonths, cairo, dayLabel, monthGrid, monthLabel, WEEKDAYS } from './time'

const FAILED = 'مقدرناش نجيب التذكيرات.'

export function RemindersPage() {
  const { auth } = useStaffSession()
  const api = useMemo(() => remindersApi(auth.client), [auth.client])
  const today = cairo().day
  const [month, setMonth] = useState(`${today.slice(0, 8)}01`)
  const [day, setDay] = useState(today)
  const [data, setData] = useState<ReminderMonth | null>(null)
  const [error, setError] = useState<string | null>(null)
  const [tick, setTick] = useState(0)
  const [adding, setAdding] = useState(false)
  const [busy, setBusy] = useState(false)
  const [formError, setFormError] = useState<string | null>(null)

  useEffect(() => {
    const ctrl = new AbortController()
    api
      .month(month, ctrl.signal)
      .then((m) => (setData(m), setError(null)))
      .catch((e: unknown) => !ctrl.signal.aborted && setError(isApiError(e) ? e.message : FAILED))
    return () => ctrl.abort()
  }, [api, month, tick])
  useEffect(() => {
    const again = () => setTick((n) => n + 1)
    window.addEventListener(REMINDERS_CHANGED, again)
    return () => window.removeEventListener(REMINDERS_CHANGED, again)
  }, [])

  const byDay = useMemo(() => {
    const out = new Map<string, Reminder[]>()
    for (const r of data?.month === month ? data.reminders : []) out.set(r.due_at.slice(0, 10), [...(out.get(r.due_at.slice(0, 10)) ?? []), r])
    return out
  }, [data, month])
  const list = byDay.get(day) ?? []
  const move = (n: number) => {
    const next = addMonths(month, n)
    setMonth(next)
    setDay(next.slice(0, 7) === today.slice(0, 7) ? today : next)
  }

  const add = async (dueAt: string, note: string) => {
    setBusy(true)
    setFormError(null)
    try {
      const r = await api.add({ due_at: dueAt, note })
      setAdding(false)
      setMonth(`${r.due_at.slice(0, 8)}01`)
      setDay(r.due_at.slice(0, 10))
      announce()
    } catch (e) {
      setFormError(isApiError(e) ? e.message : 'مقدرناش نحفظ التذكير.')
    } finally {
      setBusy(false)
    }
  }

  return (
    <div className="mx-auto max-w-[1200px]">
      <div className="flex flex-wrap items-end justify-between gap-4">
        <div>
          <h1 className="font-kufi text-[28px] font-bold">تذكيراتي</h1>
          <p className="mt-1.5 text-sm text-muted">متابعاتك انت بس: محدش في الفريق بيشوفها هنا. اللي عن عميل بتظهر كمان في صفحته.</p>
        </div>
        <Button fit onClick={() => (setFormError(null), setAdding(true))}>
          <Icon name="plus" size={17} />
          تذكير جديد
        </Button>
      </div>
      {error && <Alert className="mt-4">{error}</Alert>}

      <div className="mt-6 grid gap-5 lg:grid-cols-[minmax(0,1fr)_380px]">
        <section aria-label="الشهر" className="rounded-2xl border border-line bg-card p-4 sm:p-5">
          <header className="flex items-center justify-between">
            <button type="button" aria-label="الشهر اللي فات" onClick={() => move(-1)} className="grid size-9 cursor-pointer place-items-center rounded-lg border border-line-strong hover:bg-cream/5">
              <Icon name="chevronStart" size={16} />
            </button>
            <h2 className="text-lg font-semibold">{monthLabel(month)}</h2>
            <button type="button" aria-label="الشهر الجاي" onClick={() => move(1)} className="grid size-9 cursor-pointer place-items-center rounded-lg border border-line-strong hover:bg-cream/5">
              <Icon name="chevronEnd" size={16} />
            </button>
          </header>
          <div className="mt-4 grid grid-cols-7 gap-1.5 text-center">
            {WEEKDAYS.map((w) => (
              <span key={w} className="pb-1 text-[11.5px] text-faint">
                {w}
              </span>
            ))}
            {monthGrid(month).map((d, i) => {
              if (!d) return <span key={`x${i}`} />
              const items = (byDay.get(d) ?? []).filter((r) => r.status === 'open')
              const late = items.some((r) => r.overdue)
              const on = d === day
              return (
                <button
                  key={d}
                  type="button"
                  aria-pressed={on}
                  aria-label={`${dayLabel(d)}${items.length ? `، ${items.length} تذكير` : ''}`}
                  onClick={() => setDay(d)}
                  className={cx(
                    'flex aspect-square cursor-pointer flex-col items-center justify-center gap-1 rounded-xl border text-[14px] transition sm:aspect-[1.25]',
                    on ? 'border-bronze/60 bg-bronze/12' : 'border-transparent hover:bg-cream/5',
                    d < today && 'text-faint',
                  )}
                >
                  <span className={cx(d === today && 'font-bold text-bronze')}>{Number(d.slice(8))}</span>
                  {items.length > 0 ? (
                    <span className={cx('min-w-5 rounded-full px-1 text-[10.5px] font-semibold', late ? 'bg-late text-cream' : 'bg-bronze text-on-bronze')}>{items.length}</span>
                  ) : (
                    <span className="h-[15px]" />
                  )}
                </button>
              )
            })}
          </div>
        </section>

        <section aria-label={`تذكيرات ${dayLabel(day)}`}>
          <div className="flex items-center justify-between">
            <h2 className="font-semibold">
              {day === today ? 'النهارده' : dayLabel(day)}
              {day === today && <span className="ms-2 text-sm font-normal text-muted">{dayLabel(day)}</span>}
            </h2>
            {day >= today && (
              <button type="button" onClick={() => (setFormError(null), setAdding(true))} className="cursor-pointer text-sm text-bronze hover:underline">
                ضيف لليوم ده
              </button>
            )}
          </div>
          {list.length === 0 ? (
            <p className="mt-3 rounded-2xl border border-dashed border-line-strong px-5 py-10 text-center text-sm text-muted">مفيش تذكيرات في اليوم ده.</p>
          ) : (
            <ul className="mt-3 flex flex-col gap-2.5">
              {list.map((r) => (
                <ReminderItem key={r.id} reminder={r} api={api} showDay={false} onChanged={() => setTick((n) => n + 1)} />
              ))}
            </ul>
          )}
        </section>
      </div>

      {adding && (
        <ReminderDialog
          title="تذكير جديد"
          withNote
          initialDay={day >= today ? day : undefined}
          busy={busy}
          error={formError}
          onClose={() => setAdding(false)}
          onSave={(due, note) => void add(due, note)}
        />
      )}
    </div>
  )
}
