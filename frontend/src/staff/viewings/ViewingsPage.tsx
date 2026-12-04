// "المعاينات": the sales center's viewings day by day. A strip of days (yesterday + 13), the chosen day's numbers,
// then its hours with who booked each. حضر / محضرش once a viewing started; إلغاء before (with a reason the customer
// never sees); an hour nobody can cover is closed to new bookings (the booked ones stay). The day is in the
// address (/viewings?day=2026-11-28&project=RH) so a refresh keeps it. Each project has its own sales center.
import { useCallback, useEffect, useMemo, useState } from 'react'
import { useSearchParams } from 'react-router'

import { Alert } from '@/components/ui/Alert'
import { Button } from '@/components/ui/Button'
import { Icon } from '@/components/ui/Icon'
import { isApiError, viewingsBoardApi, type BoardDay, type BoardHour, type BoardViewing, type DayChip, type StaffCancelReason } from '@/lib/api'
import { cx } from '@/lib/cx'

import { Modal } from '../Modal'
import { ProjectPicker } from '../projects/ProjectPicker'
import { useStaffSession } from '../useStaffSession'

const FAILED = 'مقدرناش نكمل دلوقتي. جرّب تاني.'
const REASONS: [StaffCancelReason, string][] = [
  ['no_staff', 'مفيش حد فاضي'],
  ['unit_gone', 'الوحدة اتباعت أو اتحجزت'],
  ['customer_asked', 'العميل طلب يلغي'],
  ['duplicate', 'حجز مكرر'],
  ['other', 'سبب تاني'],
]

export function ViewingsPage() {
  const { auth } = useStaffSession()
  const [params, setParams] = useSearchParams()
  const project = params.get('project')
  const api = useMemo(() => viewingsBoardApi(auth.client, project), [auth.client, project])
  const [loadedStrip, setStrip] = useState<{ today: string; days: DayChip[]; project: string | null } | null>(null)
  const strip = loadedStrip && loadedStrip.project === project ? loadedStrip : null
  const [board, setBoard] = useState<(BoardDay & { project: string | null }) | null>(null)
  const [error, setError] = useState<string | null>(null)
  const [tick, setTick] = useState(0)
  const [cancelling, setCancelling] = useState<BoardViewing | null>(null)
  const day = params.get('day') ?? strip?.today ?? null

  useEffect(() => {
    const ctrl = new AbortController()
    api
      .days(ctrl.signal)
      .then((d) => ({ ...d, project }))
      .then(setStrip)
      .catch((e: unknown) => !ctrl.signal.aborted && setError(isApiError(e) ? e.message : FAILED))
    return () => ctrl.abort()
  }, [api, project, tick])

  useEffect(() => {
    if (!day) return
    const ctrl = new AbortController()
    api
      .day(day, ctrl.signal)
      .then((b) => (setBoard({ ...b, project }), setError(null)))
      .catch((e: unknown) => !ctrl.signal.aborted && setError(isApiError(e) ? e.message : FAILED))
    return () => ctrl.abort()
  }, [api, day, project, tick])

  const reload = useCallback(() => setTick((n) => n + 1), [])
  /** Run one action; a refusal shows its message, and the day is reloaded either way. */
  const act = useCallback(
    async (run: () => Promise<unknown>) => {
      setError(null)
      try {
        await run()
        return true
      } catch (e) {
        setError(isApiError(e) ? e.message : FAILED)
        return false
      } finally {
        reload()
      }
    },
    [reload],
  )

  const shown = board && board.day === day && board.project === project ? board : null
  return (
    <div className="mx-auto max-w-[1200px]">
      <h1 className="font-kufi text-[28px] font-bold">المعاينات</h1>
      <p className="mt-1.5 text-sm text-muted">مواعيد مركز المبيعات يوم بيوم. سجّل مين حضر، والغي لو لازم، واقفل ميعاد لو مفيش حد فاضي.</p>
      <ProjectPicker value={project} onChange={(code) => setParams(code ? { project: code } : {})} className="mt-5" />

      {strip && (
        <nav aria-label="الأيام" className="mt-6 flex gap-2 overflow-x-auto pb-1">
          {strip.days.map((d) => {
            const on = d.day === day
            return (
              <button
                key={d.day}
                type="button"
                aria-pressed={on}
                onClick={() => setParams(project ? { day: d.day, project } : { day: d.day })}
                className={cx(
                  'flex min-w-[108px] shrink-0 cursor-pointer flex-col items-center rounded-2xl border px-3 py-3 text-center transition',
                  on ? 'border-bronze/50 bg-bronze/12' : 'border-line bg-card hover:border-line-strong',
                  d.closed && 'opacity-50',
                )}
              >
                <span className="text-[11.5px] text-faint">{d.hint_ar ?? ' '}</span>
                <span className={cx('mt-0.5 text-sm font-semibold', on && 'text-bronze')}>{d.label_ar.split(' ').slice(0, 2).join(' ')}</span>
                <span className="mt-1.5 text-[12px] text-muted">{d.closed ? 'أجازة' : count(d.viewings)}</span>
              </button>
            )
          })}
        </nav>
      )}

      {error && <Alert className="mt-5">{error}</Alert>}
      {!shown && !error && <p className="py-16 text-center text-muted">بنجيب المواعيد…</p>}
      {shown && (
        <>
          <h2 className="mt-7 text-lg font-semibold">{shown.label_ar}</h2>
          {shown.closed && shown.hours.length === 0 ? (
            <p className="mt-4 rounded-2xl border border-line bg-card px-5 py-12 text-center text-sm text-muted">مركز المبيعات مقفول اليوم ده.</p>
          ) : (
            <>
              <dl className="mt-4 grid grid-cols-2 gap-3 sm:grid-cols-4">
                {(
                  [
                    ['المعاينات', shown.numbers.total],
                    ['حضروا', shown.numbers.attended],
                    ['محضروش', shown.numbers.no_show],
                    ['لسه', shown.numbers.pending],
                  ] as const
                ).map(([k, v]) => (
                  <div key={k} className="rounded-2xl border border-line bg-card px-5 py-4">
                    <dd className="font-kufi text-[26px] font-bold">{v}</dd>
                    <dt className="text-[13px] text-muted">{k}</dt>
                  </div>
                ))}
              </dl>
              <ol aria-label="المواعيد" className="mt-5 space-y-3">
                {shown.hours.map((h) => (
                  <Hour key={h.id} hour={h} act={act} api={api} onCancel={setCancelling} />
                ))}
              </ol>
            </>
          )}
        </>
      )}

      {cancelling && (
        <CancelDialog
          viewing={cancelling}
          onClose={() => setCancelling(null)}
          onCancel={async (reason) => {
            if (await act(() => api.cancel(cancelling.code, reason))) setCancelling(null)
          }}
        />
      )}
    </div>
  )
}

/** 0 → مفيش, 1 → معاينة واحدة, 2 → معاينتين, 3–10 → 3 معاينات, 11+ → 11 معاينة. */
function count(n: number): string {
  if (n === 0) return 'مفيش'
  if (n === 1) return 'معاينة واحدة'
  if (n === 2) return 'معاينتين'
  return `${n} ${n <= 10 ? 'معاينات' : 'معاينة'}`
}

function Hour({ hour: h, act, api, onCancel }: { hour: BoardHour; act: (run: () => Promise<unknown>) => Promise<boolean>; api: ReturnType<typeof viewingsBoardApi>; onCancel: (v: BoardViewing) => void }) {
  return (
    <li aria-label={h.label_ar} className={cx('grid grid-cols-[100px_minmax(0,1fr)] gap-4 rounded-2xl border p-4 sm:grid-cols-[130px_minmax(0,1fr)]', h.closed ? 'border-dashed border-line-strong' : 'border-line bg-card')}>
      <div>
        <p className="font-semibold">{h.label_ar}</p>
        <p className="mt-1 text-[12px] text-muted">{h.closed ? 'مقفول' : `${h.booked} من ${h.capacity}`}</p>
        {!h.started && (
          <button type="button" onClick={() => void act(() => api.setClosed(h.id, !h.closed))} className="mt-3 cursor-pointer text-[12.5px] text-bronze hover:underline">
            {h.closed ? 'افتحه' : 'اقفل الميعاد'}
          </button>
        )}
      </div>
      <div className="min-w-0 space-y-2.5">
        {h.viewings.length === 0 && <p className="py-2 text-[13px] text-faint">{h.closed ? 'محدش يقدر يحجز الميعاد ده.' : h.started ? 'محدش حجز.' : 'فاضي.'}</p>}
        {h.viewings.map((v) => (
          <div key={v.code} className="flex flex-wrap items-center gap-3 rounded-xl border border-line-strong bg-surface/60 px-4 py-3">
            <div className="min-w-0 flex-1">
              <p className="font-medium">
                {v.customer_name} {v.unit_code && <span className="text-[12.5px] font-normal text-muted">· {v.unit_code}</span>}
              </p>
              <p className="mt-0.5 text-[12.5px] text-muted">
                {v.phone && (
                  <>
                    <bdi dir="ltr">{v.phone}</bdi> ·{' '}
                  </>
                )}
                <bdi dir="ltr">{v.code}</bdi>
              </p>
            </div>
            {v.state === 'attended' && <span className="rounded-full bg-ok/12 px-2.5 py-1 text-[12px] text-ok">حضر</span>}
            {v.state === 'no_show' && <span className="rounded-full bg-late/15 px-2.5 py-1 text-[12px] text-late">محضرش</span>}
            {v.can_mark && (
              <div className="flex gap-2">
                {v.state !== 'attended' && (
                  <button type="button" onClick={() => void act(() => api.mark(v.code, true))} className="flex h-9 cursor-pointer items-center gap-1.5 rounded-lg border border-ok/40 px-3 text-[13px] text-ok hover:bg-ok/10">
                    <Icon name="check" size={14} />
                    حضر
                  </button>
                )}
                {v.state !== 'no_show' && (
                  <button type="button" onClick={() => void act(() => api.mark(v.code, false))} className="flex h-9 cursor-pointer items-center gap-1.5 rounded-lg border border-line-strong px-3 text-[13px] text-soft hover:bg-cream/6">
                    <Icon name="close" size={14} />
                    محضرش
                  </button>
                )}
              </div>
            )}
            {v.can_cancel && (
              <button type="button" onClick={() => onCancel(v)} className="flex h-9 cursor-pointer items-center rounded-lg border border-late/35 px-3 text-[13px] text-late hover:bg-late/10">
                إلغاء
              </button>
            )}
          </div>
        ))}
      </div>
    </li>
  )
}

function CancelDialog({ viewing, onClose, onCancel }: { viewing: BoardViewing; onClose: () => void; onCancel: (reason: StaffCancelReason) => Promise<void> }) {
  const [reason, setReason] = useState<StaffCancelReason>('no_staff')
  const [busy, setBusy] = useState(false)
  return (
    <Modal title={`تلغي معاينة ${viewing.customer_name}؟`} busy={busy} onClose={onClose}>
      <p className="mt-2 text-sm leading-6 text-muted">هيوصله إيميل إن المعاينة اتلغت وإنه يقدر يحجز ميعاد تاني. السبب بيتسجل عندنا بس، ومش بيتكتب في الإيميل.</p>
      <form
        onSubmit={(e) => {
          e.preventDefault()
          setBusy(true)
          void onCancel(reason).finally(() => setBusy(false))
        }}
        className="mt-5 flex flex-col gap-5"
      >
        <fieldset>
          <legend className="mb-2 text-sm font-medium text-soft">السبب</legend>
          <div className="grid gap-2 sm:grid-cols-2">
            {REASONS.map(([value, label]) => (
              <label key={value} className="flex cursor-pointer items-center gap-2.5 rounded-xl border border-line-strong px-3 py-2.5 text-sm has-checked:border-bronze/60 has-checked:bg-bronze/8">
                <input type="radio" name="reason" value={value} checked={reason === value} onChange={() => setReason(value)} className="accent-bronze" />
                {label}
              </label>
            ))}
          </div>
        </fieldset>
        <div className="flex flex-col-reverse gap-2.5 sm:flex-row sm:justify-end">
          <Button fit variant="secondary" onClick={onClose} disabled={busy}>
            رجوع
          </Button>
          <Button fit variant="danger" type="submit" loading={busy}>
            ألغي المعاينة
          </Button>
        </div>
      </form>
    </Modal>
  )
}
