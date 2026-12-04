// The customer page's dialogs: why they bought / stopped (اشترى · مش مهتم need a reason), booking a viewing for them
// (the same calendar and rules as the site; they get the usual confirmation email), and one full conversation.
import { useEffect, useMemo, useState } from 'react'

import { Alert } from '@/components/ui/Alert'
import { Button } from '@/components/ui/Button'
import { isApiError, STAGE_AR, type Availability, type BookingReply, type ChatLine, type CustomersApi, type LeadStage } from '@/lib/api'
import { cx } from '@/lib/cx'

import { Modal } from '../Modal'

const MIN_REASON = 3

/** Input: the stage chosen (won or lost). Output via onSave: the reason, kept on the customer's timeline. */
export function StageDialog({ stage, busy, error, onClose, onSave }: { stage: LeadStage; busy: boolean; error: string | null; onClose: () => void; onSave: (reason: string) => void }) {
  const [reason, setReason] = useState('')
  const short = reason.trim().length < MIN_REASON
  return (
    <Modal title={`نقله لـ "${STAGE_AR[stage]}"`} busy={busy} onClose={onClose}>
      <p className="mt-2 text-sm leading-6 text-muted">{stage === 'won' ? 'اشترى إيه؟ مثلًا: "حجز C-308 كاش".' : 'ليه؟ مثلًا: "لقى أرخص في مكان تاني".'} السبب بيفضل جوه الفريق.</p>
      {error && <Alert className="mt-4">{error}</Alert>}
      <form onSubmit={(e) => (e.preventDefault(), !short && onSave(reason.trim()))} className="mt-5 flex flex-col gap-4">
        <label htmlFor="stage-reason" className="sr-only">
          السبب
        </label>
        <textarea id="stage-reason" rows={3} maxLength={300} value={reason} onChange={(e) => setReason(e.target.value)} className="w-full resize-none rounded-xl border border-line-strong bg-ink/40 px-3.5 py-2.5 outline-none focus:border-bronze/60" />
        <div className="flex gap-3">
          <Button type="submit" loading={busy} disabled={short}>
            احفظ
          </Button>
          <Button variant="secondary" disabled={busy} onClick={onClose}>
            رجوع
          </Button>
        </div>
      </form>
    </Modal>
  )
}

type BookProps = { customerId: string; name: string; units: string[]; api: CustomersApi; onClose: () => void; onBooked: (reply: BookingReply) => void }

/** Booking for the customer: a unit (one they liked, or any code), a day, a free hour. A refusal shows the API's
 *  message and the nearest free times. */
export function BookDialog({ customerId, name, units, api, onClose, onBooked }: BookProps) {
  const [unit, setUnit] = useState(units[0] ?? '')
  const [cal, setCal] = useState<Availability | null>(null)
  const [day, setDay] = useState<string | null>(null)
  const [slot, setSlot] = useState<string | null>(null)
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState<string | null>(null)
  const [alternatives, setAlternatives] = useState<BookingReply['alternatives']>([])
  const key = useMemo(() => crypto.randomUUID(), [])

  const look = async (code: string) => {
    setBusy(true)
    setError(null)
    setCal(null)
    setSlot(null)
    setAlternatives([])
    try {
      const a = await api.availability(customerId, code.trim().toUpperCase())
      setCal(a)
      setDay(a.days.find((d) => d.free_count > 0)?.day ?? null)
    } catch (e) {
      setError(isApiError(e) ? e.message : 'مقدرناش نجيب المواعيد.')
    } finally {
      setBusy(false)
    }
  }
  useEffect(() => {
    if (units[0]) void look(units[0])
    // eslint-disable-next-line react-hooks/exhaustive-deps -- once, for the first unit they liked
  }, [])

  const book = async (startsAt: string) => {
    if (!cal) return
    setBusy(true)
    setError(null)
    try {
      const reply = await api.book(customerId, { unit_code: cal.unit_code, starts_at: startsAt, idempotency_key: key })
      if (reply.booked) {
        onBooked(reply)
      } else {
        setError(reply.message_ar)
        setAlternatives(reply.alternatives)
      }
    } catch (e) {
      setError(isApiError(e) ? e.message : 'مقدرناش نحجز دلوقتي.')
    } finally {
      setBusy(false)
    }
  }
  const shownDay = cal?.days.find((d) => d.day === day)
  return (
    <Modal title={`احجز معاينة لـ ${name}`} busy={busy} onClose={onClose}>
      <p className="mt-2 text-sm leading-6 text-muted">نفس مواعيد الموقع وقواعده. العميل هيوصله إيميل التأكيد العادي.</p>
      <form onSubmit={(e) => (e.preventDefault(), unit.trim() && void look(unit))} className="mt-4 flex gap-2">
        <label htmlFor="book-unit" className="sr-only">
          كود الوحدة
        </label>
        <input id="book-unit" dir="ltr" value={unit} onChange={(e) => setUnit(e.target.value)} placeholder="C-308" className="h-11 min-w-0 flex-1 rounded-xl border border-line-strong bg-ink/40 px-3 text-center uppercase outline-none focus:border-bronze/60" />
        <Button type="submit" fit variant="secondary" disabled={busy || !unit.trim()}>
          المواعيد
        </Button>
      </form>
      {units.length > 1 && (
        <div className="mt-2 flex flex-wrap gap-1.5">
          {units.map((u) => (
            <button key={u} type="button" onClick={() => (setUnit(u), void look(u))} className="h-7 cursor-pointer rounded-md bg-cream/6 px-2 text-[12px] hover:bg-bronze/15" dir="ltr">
              {u}
            </button>
          ))}
        </div>
      )}
      {error && <Alert className="mt-4">{error}</Alert>}
      {alternatives.length > 0 && (
        <div className="mt-3 flex flex-wrap gap-1.5">
          {alternatives.map((a) => (
            <button key={a.starts_at} type="button" disabled={busy} onClick={() => void book(a.starts_at)} className="h-8 cursor-pointer rounded-lg bg-bronze/15 px-3 text-[13px] text-bronze">
              {a.label_ar}
            </button>
          ))}
        </div>
      )}
      {cal && !cal.can_book && <Alert className="mt-4">{cal.refusal_ar ?? 'مينفعش يتحجز للوحدة دي دلوقتي.'}</Alert>}
      {cal?.can_book && (
        <div className="mt-4">
          <div className="flex gap-1.5 overflow-x-auto pb-1">
            {cal.days
              .filter((d) => d.state !== 'closed' && d.state !== 'past')
              .map((d) => (
                <button
                  key={d.day}
                  type="button"
                  aria-pressed={d.day === day}
                  disabled={d.free_count === 0}
                  onClick={() => (setDay(d.day), setSlot(null))}
                  className={cx('shrink-0 cursor-pointer rounded-lg border px-2.5 py-1.5 text-[12.5px] disabled:cursor-default disabled:opacity-35', d.day === day ? 'border-bronze/60 bg-bronze/12 text-bronze' : 'border-line-strong')}
                >
                  {d.label_ar.split(' ').slice(0, 2).join(' ')}
                </button>
              ))}
          </div>
          {shownDay && (
            <div className="mt-3 grid grid-cols-3 gap-1.5">
              {shownDay.slots.map((s) => (
                <button
                  key={s.starts_at}
                  type="button"
                  aria-pressed={s.starts_at === slot}
                  disabled={s.state !== 'free'}
                  title={s.reason_ar ?? undefined}
                  onClick={() => setSlot(s.starts_at)}
                  className={cx('h-9 cursor-pointer rounded-lg border text-[13px] disabled:cursor-default disabled:line-through disabled:opacity-35', s.starts_at === slot ? 'border-bronze bg-bronze/15 text-bronze' : 'border-line-strong')}
                >
                  {s.label_ar}
                </button>
              ))}
            </div>
          )}
          <div className="mt-5 flex gap-3">
            <Button loading={busy} disabled={!slot} onClick={() => slot && void book(slot)}>
              احجز
            </Button>
            <Button variant="secondary" disabled={busy} onClick={onClose}>
              رجوع
            </Button>
          </div>
        </div>
      )}
    </Modal>
  )
}

const WHO = { customer: 'العميل', assistant: 'دليل', staff: 'الفريق' }

/** One conversation with Daleel, whole. */
export function ChatDialog({ title, lines, onClose }: { title: string; lines: ChatLine[] | null; onClose: () => void }) {
  return (
    <Modal title={title} onClose={onClose}>
      <div className="mt-4 max-h-[60dvh] overflow-y-auto pe-1">
        {!lines && <p className="py-6 text-center text-muted">بنجيب المحادثة…</p>}
        <ol className="flex flex-col gap-2.5">
          {lines?.map((l, i) => (
            <li key={i} className={cx('max-w-[88%] rounded-2xl px-3.5 py-2.5 text-[14px] leading-6', l.role === 'customer' ? 'self-start bg-cream/8' : 'self-end bg-bronze/10')}>
              <span className="mb-0.5 block text-[11px] text-faint">
                {WHO[l.role]}
                {l.voice && <span className="text-bronze"> (صوت)</span>}
              </span>
              <span className="whitespace-pre-line">{l.text}</span>
            </li>
          ))}
        </ol>
      </div>
    </Modal>
  )
}
