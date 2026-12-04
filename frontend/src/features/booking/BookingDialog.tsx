// "احجز معاينة": the calendar (the week starts on Saturday; a full day is faded and crossed out, a green / yellow dot
// says how many times are left), the day's times (a taken time is crossed out, its reason on hover / for screen
// readers), one line saying exactly what will be booked, and the confirm button. Then the result: the booking code
// and "ضيفه للتقويم" — or, when the time was taken meanwhile, why and the nearest free times.
//
// Everything shown comes from the API (GET /units/{code}/availability): the page decides nothing about rules.
// The same window moves a viewing (حجوزاتي): `replacing` = the viewing being moved; its own hour shows as free, and
// confirming moves it (the old time is freed in the same step).
import { useEffect, useMemo, useRef, useState } from 'react'

import { useSession } from '@/app/useSession'
import { Alert } from '@/components/ui/Alert'
import { Icon } from '@/components/ui/Icon'
import { monthYear } from '@/components/units/format'
import { bookingsApi, isApiError, type Availability, type BookingReply, type CalendarDay, type CalendarSlot, type MyViewing } from '@/lib/api'
import { cx } from '@/lib/cx'

import { downloadIcs } from './ics'

const WEEK = ['سبت', 'حد', 'اتنين', 'تلات', 'أربع', 'خميس', 'جمعة'] // Egypt's week starts on Saturday

/** Input: the unit, and what to do once booked (the unit page shows "عندك معاينة" from then on). */
type BookingDialogProps = {
  unitCode: string
  unitTitle: string
  phase: string
  onClose: () => void
  onBooked: (viewing: MyViewing) => void
  replacing?: { code: string; whenAr: string } // moving this viewing instead of booking a new one
}

type Load = { status: 'loading' } | { status: 'ready'; data: Availability } | { status: 'error'; message: string }

export function BookingDialog({ unitCode, unitTitle, phase, onClose, onBooked, replacing }: BookingDialogProps) {
  const { auth } = useSession()
  const api = useMemo(() => bookingsApi(auth.client), [auth.client])
  const [load, setLoad] = useState<Load>({ status: 'loading' })
  const [attempt, setAttempt] = useState(0)
  const [dayKey, setDayKey] = useState<string | null>(null)
  const [time, setTime] = useState<string | null>(null)
  const [sending, setSending] = useState(false)
  const [reply, setReply] = useState<BookingReply | null>(null)
  const [failure, setFailure] = useState<string | null>(null)
  const key = useRef(crypto.randomUUID().replaceAll('-', '')) // one per window: a retry can never book twice

  useEffect(() => {
    const ctrl = new AbortController()
    api
      .availability(unitCode, ctrl.signal, replacing?.code)
      .then((data) => {
        setLoad({ status: 'ready', data })
        setDayKey((current) => current ?? firstBookable(data.days)?.day ?? null)
      })
      .catch((e: unknown) => {
        if (!ctrl.signal.aborted) setLoad({ status: 'error', message: isApiError(e) ? e.message : 'مقدرناش نجيب المواعيد دلوقتي.' })
      })
    return () => ctrl.abort()
  }, [api, unitCode, attempt, replacing?.code])

  useEffect(() => {
    const onKey = (e: KeyboardEvent) => e.key === 'Escape' && !sending && onClose()
    document.addEventListener('keydown', onKey)
    const overflow = document.body.style.overflow
    document.body.style.overflow = 'hidden'
    return () => {
      document.removeEventListener('keydown', onKey)
      document.body.style.overflow = overflow
    }
  }, [onClose, sending])

  const data = load.status === 'ready' ? load.data : null
  const day = data?.days.find((d) => d.day === dayKey) ?? null
  const slot = day?.slots.find((s) => s.starts_at === time && s.state === 'free') ?? null // taken meanwhile: unselected

  const confirm = async () => {
    if (!slot) return
    setSending(true)
    setFailure(null)
    try {
      const answer = replacing
        ? await api.reschedule(replacing.code, { starts_at: slot.starts_at, idempotency_key: key.current })
        : await api.book({ unit_code: unitCode, starts_at: slot.starts_at, idempotency_key: key.current })
      setReply(answer)
      if (answer.booked && answer.viewing) onBooked(answer.viewing)
      else setAttempt((n) => n + 1) // the calendar changed under us: show it as it is now
    } catch (e) {
      setFailure(isApiError(e) ? e.message : 'مقدرناش نأكد الحجز. جرّب تاني.')
    } finally {
      setSending(false)
    }
  }

  const pick = (startsAt: string) => {
    const target = data?.days.find((d) => d.slots.some((s) => s.starts_at === startsAt))
    if (target) setDayKey(target.day)
    setTime(startsAt)
    setReply(null)
  }

  return (
    <div className="fixed inset-0 z-50 sm:grid sm:place-items-center sm:p-6">
      <button type="button" aria-label="اقفل" onClick={() => !sending && onClose()} className="absolute inset-0 hidden cursor-default bg-ink/80 backdrop-blur-[3px] sm:block" />
      <div
        role="dialog"
        aria-modal="true"
        aria-labelledby="booking-title"
        className="relative flex h-full w-full flex-col overflow-hidden bg-card sm:h-auto sm:max-h-[92dvh] sm:max-w-[760px] sm:rounded-[20px] sm:border sm:border-line-strong sm:shadow-[0_40px_100px_rgb(0_0_0/0.6)]"
      >
        <header className="flex items-center justify-between border-b border-line px-5 py-4 sm:px-6">
          <div>
            <h2 id="booking-title" className="text-[19px] font-semibold">
              {replacing ? 'غيّر ميعاد المعاينة' : 'احجز معاينة'}
            </h2>
            <p className="mt-0.5 text-[13px] text-muted">
              {unitTitle} · <span dir="ltr">{unitCode}</span> · {phase}
            </p>
            {replacing && <p className="mt-0.5 text-[13px] text-soft">ميعادك دلوقتي: {replacing.whenAr}</p>}
          </div>
          <button
            type="button"
            aria-label="اقفل"
            disabled={sending}
            onClick={onClose}
            className="grid size-9 cursor-pointer place-items-center rounded-full border border-line-strong text-muted hover:bg-cream/8"
          >
            <Icon name="close" />
          </button>
        </header>

        {reply?.booked && reply.viewing ? (
          <Booked viewing={reply.viewing} unitTitle={unitTitle} place={data?.place_ar ?? ''} moved={!!replacing} onClose={onClose} />
        ) : load.status === 'loading' ? (
          <p className="px-6 py-16 text-center text-muted">بنجيب المواعيد…</p>
        ) : load.status === 'error' ? (
          <div className="px-6 py-10">
            <Alert>{load.message}</Alert>
            <button
              type="button"
              onClick={() => {
                setLoad({ status: 'loading' })
                setAttempt((n) => n + 1)
              }}
              className="mt-4 flex h-11 cursor-pointer items-center gap-2 rounded-xl border border-line-strong px-4 text-sm hover:bg-cream/8"
            >
              <Icon name="refresh" />
              حاول تاني
            </button>
          </div>
        ) : data && !data.can_book ? (
          <div className="px-6 py-10">
            <Alert>{data.refusal_ar}</Alert>
            {data.my_viewing && <p className="mt-3 text-sm text-soft">معاينتك: {data.my_viewing.when_ar}، كود الحجز {data.my_viewing.code}</p>}
          </div>
        ) : data ? (
          <>
            <div className="grid min-h-0 flex-1 content-start gap-6 overflow-y-auto px-5 py-5 sm:grid-cols-[minmax(0,1fr)_250px] sm:px-6">
              <Calendar days={data.days} selected={dayKey} onSelect={(d) => (setDayKey(d), setTime(null), setReply(null))} />
              <Times day={day} selected={time} onSelect={(t) => (setTime(t), setReply(null))} />
            </div>

            {reply && !reply.booked && (
              <div className="border-t border-line px-5 py-4 sm:px-6" role="alert">
                <p className="text-sm text-late-text">{reply.message_ar}</p>
                {reply.alternatives.length > 0 && (
                  <div className="mt-2.5 flex flex-wrap gap-2">
                    {reply.alternatives.map((a) => (
                      <button
                        key={a.starts_at}
                        type="button"
                        onClick={() => pick(a.starts_at)}
                        className="cursor-pointer rounded-[10px] border border-bronze/45 bg-bronze/8 px-3 py-1.5 text-[13px] text-bronze hover:bg-bronze/15"
                      >
                        {a.label_ar}
                      </button>
                    ))}
                  </div>
                )}
              </div>
            )}
            {failure && (
              <div className="border-t border-line px-5 py-3 sm:px-6">
                <Alert>{failure}</Alert>
              </div>
            )}

            <footer className="flex flex-wrap items-center justify-between gap-3 border-t border-line bg-surface/60 px-5 py-4 sm:px-6">
              <p className="text-[13.5px] text-soft" aria-live="polite">
                {day && slot ? (
                  <>
                    معاينة يوم <b className="text-cream">{day.label_ar}</b> الساعة <b className="text-cream">{slot.label_ar}</b>
                  </>
                ) : (
                  'اختار يوم وميعاد'
                )}
              </p>
              <button
                type="button"
                disabled={!slot || sending}
                onClick={() => void confirm()}
                className="h-11 w-full cursor-pointer rounded-xl bg-linear-to-b from-bronze to-bronze-deep px-6 font-semibold text-on-bronze disabled:cursor-not-allowed disabled:opacity-50 sm:w-auto"
              >
                {sending ? 'بنأكد…' : replacing ? 'أكد الميعاد الجديد' : 'أكد الحجز'}
              </button>
            </footer>
          </>
        ) : null}
      </div>
    </div>
  )
}

function firstBookable(days: CalendarDay[]): CalendarDay | undefined {
  return days.find((d) => d.state === 'open' || d.state === 'few')
}

/** "2026-12-05" → its column (Saturday first), read from the text: no time zone can move it to another day. */
function column(isoDay: string): number {
  const [y, m, d] = isoDay.split('-').map(Number)
  return (new Date(Date.UTC(y ?? 0, (m ?? 1) - 1, d ?? 1)).getUTCDay() + 1) % 7
}

function Calendar({ days, selected, onSelect }: { days: CalendarDay[]; selected: string | null; onSelect: (day: string) => void }) {
  const months = [...new Set(days.map((d) => d.day.slice(0, 7)))] // the window spans one or two months
  const [month, setMonth] = useState(() => (selected ?? days[0]?.day ?? '').slice(0, 7))
  const shown = days.filter((d) => d.day.startsWith(month))
  const at = months.indexOf(month)
  const first = shown[0]
  return (
    <div>
      <div className="mb-3.5 flex items-center justify-between">
        <b className="text-base font-semibold">{first ? monthYear(first.day) : ''}</b>
        {months.length > 1 && (
          <div className="flex gap-1.5">
            <MonthArrow label="الشهر اللي قبله" icon="chevronStart" disabled={at <= 0} onClick={() => setMonth(months[at - 1] ?? month)} />
            <MonthArrow label="الشهر اللي بعده" icon="chevronEnd" disabled={at >= months.length - 1} onClick={() => setMonth(months[at + 1] ?? month)} />
          </div>
        )}
      </div>
      <div role="grid" aria-label="أيام المعاينة" className="grid grid-cols-7 gap-1.5 text-center">
        {WEEK.map((w) => (
          <div key={w} role="columnheader" className="pb-1 text-xs text-faint">
            {w}
          </div>
        ))}
        {first && Array.from({ length: column(first.day) }, (_, i) => <div key={`pad-${i}`} />)}
        {shown.map((d) => {
          const bookable = d.state === 'open' || d.state === 'few'
          const on = d.day === selected
          return (
            <button
              key={d.day}
              type="button"
              disabled={!bookable}
              aria-pressed={on}
              aria-label={`${d.label_ar}، ${DAY_STATE_AR[d.state](d.free_count)}`}
              onClick={() => onSelect(d.day)}
              className={cx(
                'relative grid h-11 place-items-center rounded-[11px] border text-[14.5px] transition',
                on && 'border-transparent bg-linear-to-b from-bronze to-bronze-deep font-bold text-on-bronze',
                !on && bookable && 'cursor-pointer border-line hover:border-line-strong',
                d.state === 'full' &&
                  'border-transparent bg-[repeating-linear-gradient(135deg,rgb(237_230_218/0.035)_0_6px,transparent_6px_12px)] text-[#5a554e] line-through decoration-cream/20',
                (d.state === 'closed' || d.state === 'past') && 'border-transparent text-[#4a4640]',
              )}
            >
              {Number(d.day.slice(8))}
              {bookable && (
                <span
                  aria-hidden
                  className={cx('absolute bottom-1.5 size-[5px] rounded-full', on ? 'bg-on-bronze' : d.state === 'few' ? 'bg-warn' : 'bg-ok')}
                />
              )}
            </button>
          )
        })}
      </div>
      <div className="mt-3.5 flex flex-wrap gap-4 text-xs text-muted">
        <Legend dot="bg-ok" text="مواعيد كتير" />
        <Legend dot="bg-warn" text="قربت تخلص" />
        <span className="flex items-center gap-1.5">
          <i className="inline-block size-2 rounded-[2px] border border-[#5a554e] bg-[repeating-linear-gradient(135deg,#5a554e_0_2px,transparent_2px_4px)]" />
          اليوم مليان
        </span>
      </div>
    </div>
  )
}

const DAY_STATE_AR: Record<CalendarDay['state'], (free: number) => string> = {
  open: (n) => `${n} مواعيد فاضية`,
  few: (n) => (n === 1 ? 'فاضل ميعاد واحد' : `فاضل ${n} مواعيد`),
  full: () => 'اليوم مليان',
  closed: () => 'مفيش معاينات',
  past: () => 'المواعيد خلصت',
}

function Legend({ dot, text }: { dot: string; text: string }) {
  return (
    <span className="flex items-center gap-1.5">
      <i className={cx('inline-block size-2 rounded-full', dot)} />
      {text}
    </span>
  )
}

function MonthArrow({ label, icon, disabled, onClick }: { label: string; icon: 'chevronStart' | 'chevronEnd'; disabled: boolean; onClick: () => void }) {
  return (
    <button
      type="button"
      aria-label={label}
      disabled={disabled}
      onClick={onClick}
      className="grid size-8 cursor-pointer place-items-center rounded-[9px] border border-line-strong text-soft disabled:cursor-not-allowed disabled:opacity-35"
    >
      <Icon name={icon} />
    </button>
  )
}

function Times({ day, selected, onSelect }: { day: CalendarDay | null; selected: string | null; onSelect: (startsAt: string) => void }) {
  if (!day) return <p className="text-sm text-muted">اختار يوم من التقويم.</p>
  return (
    <div>
      <h3 className="text-sm font-semibold">{day.label_ar}</h3>
      <p className="mt-1 mb-3 text-[12.5px] text-faint">المعاينة حوالي ساعة، في مركز المبيعات</p>
      <div role="group" aria-label={`مواعيد ${day.label_ar}`} className="grid grid-cols-2 gap-2">
        {day.slots.map((s: CalendarSlot) => {
          const free = s.state === 'free'
          const on = s.starts_at === selected
          return (
            <button
              key={s.starts_at}
              type="button"
              disabled={!free}
              aria-pressed={on}
              aria-label={free ? s.label_ar : `${s.label_ar}: ${s.reason_ar ?? ''}`}
              title={s.reason_ar ?? undefined}
              onClick={() => onSelect(s.starts_at)}
              className={cx(
                'h-[42px] rounded-[10px] border text-sm transition',
                free && !on && 'cursor-pointer border-line-strong hover:border-cream/30',
                on && 'border-bronze bg-bronze/14 font-semibold text-cream',
                !free && 'cursor-not-allowed border-line text-[#5a554e] line-through decoration-cream/20',
              )}
            >
              {s.label_ar}
            </button>
          )
        })}
      </div>
    </div>
  )
}

type BookedProps = { viewing: MyViewing; unitTitle: string; place: string; moved: boolean; onClose: () => void }

function Booked({ viewing, unitTitle, place, moved, onClose }: BookedProps) {
  return (
    <div className="px-6 py-10 text-center" role="status">
      <span className="mx-auto grid size-14 place-items-center rounded-full bg-ok/15 text-ok">
        <Icon name="check" size={28} strokeWidth={2.4} />
      </span>
      <h3 className="mt-4 font-kufi text-2xl font-bold">{moved ? 'ميعادك اتغير' : 'معاينتك اتأكدت'}</h3>
      <p className="mt-2 text-[15px] text-soft">{viewing.when_ar}</p>
      <p className="mt-1 text-sm text-muted">{place}</p>
      <p className="mt-4 text-sm text-soft">
        كود الحجز{' '}
        <b dir="ltr" className="rounded-md border border-line-strong px-2 py-0.5 tracking-wide text-cream">
          {viewing.code}
        </b>
      </p>
      <p className="mt-3 text-[13px] text-faint">بعتنالك إيميل فيه كل التفاصيل.</p>
      <div className="mt-6 flex flex-wrap justify-center gap-3">
        <button
          type="button"
          onClick={() => downloadIcs(viewing, unitTitle, place)}
          className="flex h-11 cursor-pointer items-center gap-2 rounded-xl border border-line-strong px-5 text-sm hover:bg-cream/8"
        >
          <Icon name="calendar" />
          ضيفه للتقويم
        </button>
        <button type="button" onClick={onClose} className="h-11 cursor-pointer rounded-xl bg-linear-to-b from-bronze to-bronze-deep px-6 font-semibold text-on-bronze">
          تمام
        </button>
      </div>
    </div>
  )
}
