// حجوزاتي: the coming viewings (move to another time, cancel, add to the calendar) and the past ones (done, missed,
// cancelled). Cancelling works until the viewing starts; moving until 2 hours before it — the API says which, and why not.
import { useCallback, useEffect, useMemo, useState } from 'react'
import { Link } from 'react-router'

import { useSession } from '@/app/useSession'
import { Alert } from '@/components/ui/Alert'
import { ConfirmDialog } from '@/components/ui/ConfirmDialog'
import { Icon } from '@/components/ui/Icon'
import { unitTitle } from '@/components/units/format'
import { BookingDialog } from '@/features/booking/BookingDialog'
import { downloadIcs } from '@/features/booking/ics'
import { isApiError, meApi, type MyViewings, type ViewingCard } from '@/lib/api'
import { cx } from '@/lib/cx'

type Load = { status: 'loading' } | { status: 'ready'; data: MyViewings } | { status: 'error'; message: string }

export function MyViewingsPage() {
  const { auth } = useSession()
  const api = useMemo(() => meApi(auth.client), [auth.client])
  const [load, setLoad] = useState<Load>({ status: 'loading' })
  const [attempt, setAttempt] = useState(0)
  const [tab, setTab] = useState<'upcoming' | 'past'>('upcoming')
  const [moving, setMoving] = useState<ViewingCard | null>(null)
  const [cancelling, setCancelling] = useState<ViewingCard | null>(null)
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState<string | null>(null)
  const [notice, setNotice] = useState<string | null>(null)
  const reload = useCallback(() => setAttempt((n) => n + 1), [])

  useEffect(() => {
    const ctrl = new AbortController()
    api
      .viewings(ctrl.signal)
      .then((data) => setLoad({ status: 'ready', data }))
      .catch((e: unknown) => {
        if (!ctrl.signal.aborted) setLoad({ status: 'error', message: isApiError(e) ? e.message : 'مقدرناش نجيب حجوزاتك دلوقتي.' })
      })
    return () => ctrl.abort()
  }, [api, attempt])

  const cancel = async () => {
    if (!cancelling) return
    setBusy(true)
    setError(null)
    try {
      const done = await api.cancelViewing(cancelling.code)
      setNotice(done.message_ar)
      setCancelling(null)
      reload()
    } catch (e) {
      setError(isApiError(e) ? e.message : 'مقدرناش نلغي المعاينة. جرّب تاني.')
    } finally {
      setBusy(false)
    }
  }

  const data = load.status === 'ready' ? load.data : null
  const list = data ? data[tab] : []
  return (
    <section aria-labelledby="viewings-title" className="mt-7">
      <div className="flex flex-wrap items-end justify-between gap-3">
        <div>
          <h1 id="viewings-title" className="font-kufi text-[28px] font-bold sm:text-[32px]">
            حجوزاتي
          </h1>
          {data && (
            <p className="mt-1 text-sm text-muted">تقدر تلغي في أي وقت قبل المعاينة، وتغيّر الميعاد قبلها {data.cutoff_ar} على الأقل.</p>
          )}
        </div>
        <div role="tablist" aria-label="المعاينات" className="flex gap-1 rounded-xl border border-line bg-cream/4 p-1">
          {(['upcoming', 'past'] as const).map((t) => (
            <button
              key={t}
              type="button"
              role="tab"
              aria-selected={tab === t}
              onClick={() => setTab(t)}
              className={cx('h-9 cursor-pointer rounded-lg px-4 text-sm transition', tab === t ? 'bg-surface text-cream' : 'text-muted hover:text-cream')}
            >
              {t === 'upcoming' ? 'الجاية' : 'اللي فاتت'}
              {data && <span className="ms-1.5 text-faint">{data[t].length}</span>}
            </button>
          ))}
        </div>
      </div>

      {notice && (
        <Alert tone="info" className="mt-5">
          {notice}
        </Alert>
      )}
      {load.status === 'loading' && <p className="py-16 text-center text-muted">بنجيب حجوزاتك…</p>}
      {load.status === 'error' && (
        <div className="mt-6">
          <Alert>{load.message}</Alert>
          <button type="button" onClick={reload} className="mt-3 flex h-10 cursor-pointer items-center gap-2 rounded-xl border border-line-strong px-4 text-sm hover:bg-cream/8">
            <Icon name="refresh" />
            حاول تاني
          </button>
        </div>
      )}
      {data && list.length === 0 && <Empty past={tab === 'past'} />}
      {data && list.length > 0 && (
        <ul className="mt-6 flex flex-col gap-4">
          {list.map((v) => (
            <li key={v.code}>
              <Viewing viewing={v} upcoming={tab === 'upcoming'} onMove={() => (setNotice(null), setMoving(v))} onCancel={() => (setNotice(null), setError(null), setCancelling(v))} />
            </li>
          ))}
        </ul>
      )}

      {moving && (
        <BookingDialog
          unitCode={moving.unit_code}
          unitTitle={moving.unit ? unitTitle(moving.unit) : moving.unit_code}
          phase={moving.unit?.phase_ar ?? ''}
          replacing={{ code: moving.code, whenAr: moving.when_ar }}
          onBooked={() => reload()}
          onClose={() => setMoving(null)}
        />
      )}
      {cancelling && (
        <ConfirmDialog
          title="تلغي المعاينة دي؟"
          confirmLabel="أيوه، الغيها"
          busy={busy}
          error={error}
          onConfirm={() => void cancel()}
          onCancel={() => setCancelling(null)}
        >
          معاينة {cancelling.unit ? unitTitle(cancelling.unit) : 'الوحدة'} <bdi dir="ltr">{cancelling.unit_code}</bdi> يوم{' '}
          <b className="text-cream">{cancelling.when_ar}</b>، كود الحجز <bdi dir="ltr">{cancelling.code}</bdi>. هيوصلك إيميل بالإلغاء.
        </ConfirmDialog>
      )}
    </section>
  )
}

type ViewingProps = { viewing: ViewingCard; upcoming: boolean; onMove: () => void; onCancel: () => void }

/** One viewing. `upcoming` = it has the actions: cancel (`can_cancel`), move (`can_change`, until 2 hours before). */
function Viewing({ viewing: v, upcoming, onMove, onCancel }: ViewingProps) {
  const title = v.unit ? unitTitle(v.unit) : 'وحدة'
  return (
    <article className="flex flex-col gap-4 rounded-[18px] border border-line bg-card p-4 sm:flex-row sm:items-center sm:p-5">
      <Link to={`/units/${v.unit_code}`} className="block shrink-0 overflow-hidden rounded-xl sm:w-44" aria-label={`${title}، كود ${v.unit_code}`}>
        {v.unit?.cover_url ? (
          <img src={v.unit.cover_url} alt="" className={cx('aspect-[16/10] w-full object-cover', !upcoming && 'opacity-70 grayscale')} />
        ) : (
          <div className="grid aspect-[16/10] w-full place-items-center bg-surface">
            <Icon name="building" size={32} className="text-bronze/50" />
          </div>
        )}
      </Link>
      <div className="min-w-0 flex-1">
        <div className="flex flex-wrap items-center gap-2">
          <h2 className="font-semibold">{title}</h2>
          <span dir="ltr" className="rounded-md border border-line-strong px-1.5 py-0.5 text-xs text-muted">
            {v.unit_code}
          </span>
          <span className={cx('rounded-md px-2 py-0.5 text-xs font-semibold', upcoming ? 'bg-ok/15 text-ok' : statusTone(v))}>{v.status_ar}</span>
        </div>
        <p className="mt-2 text-[17px] font-semibold text-cream">{v.when_ar}</p>
        <p className="mt-1 text-[13px] text-muted">
          {v.place_ar} · حوالي {v.minutes} دقيقة · كود الحجز <bdi dir="ltr" className="text-soft">{v.code}</bdi>
        </p>
        {upcoming && v.change_note_ar && <p className="mt-2 text-[12.5px] text-warn">{v.change_note_ar}</p>}
      </div>
      {upcoming && (
        <div className="flex shrink-0 flex-wrap gap-2 sm:flex-col">
          <button
            type="button"
            disabled={!v.can_change}
            onClick={onMove}
            className="flex h-10 cursor-pointer items-center justify-center gap-2 rounded-xl border border-bronze/45 bg-bronze/8 px-4 text-sm text-bronze hover:bg-bronze/15 disabled:cursor-not-allowed disabled:opacity-45"
          >
            <Icon name="calendar" size={15} />
            غيّر الميعاد
          </button>
          <button
            type="button"
            disabled={!v.can_cancel}
            onClick={onCancel}
            className="h-10 cursor-pointer rounded-xl border border-line-strong px-4 text-sm text-soft hover:bg-cream/8 disabled:cursor-not-allowed disabled:opacity-45"
          >
            إلغاء
          </button>
          <button
            type="button"
            onClick={() => downloadIcs({ code: v.code, unit_code: v.unit_code, starts_at: v.starts_at, when_ar: v.when_ar, minutes: v.minutes }, title, v.place_ar)}
            className="flex h-10 cursor-pointer items-center justify-center gap-1.5 rounded-xl px-3 text-[13px] text-muted hover:text-cream"
          >
            ضيفه للتقويم
          </button>
        </div>
      )}
    </article>
  )
}

/** The past list's status colour: attended green, cancelled / missed red, passed (not marked yet) grey. */
function statusTone(v: ViewingCard): string {
  if (v.status === 'completed') return 'bg-ok/15 text-ok'
  if (v.status === 'cancelled' || v.status === 'no_show') return 'bg-late/15 text-late-text'
  return 'bg-cream/8 text-muted'
}

function Empty({ past }: { past: boolean }) {
  return (
    <div className="mt-8 rounded-[18px] border border-dashed border-line-strong px-6 py-12 text-center">
      <Icon name="calendar" size={30} className="mx-auto text-bronze/60" />
      <p className="mt-3 font-semibold">{past ? 'مفيش معاينات فاتت لسه' : 'مفيش معاينات جاية'}</p>
      {!past && (
        <>
          <p className="mt-1 text-sm text-muted">اختار وحدة واحجز معاينة من صفحتها، أو اطلب من دليل.</p>
          <div className="mt-5 flex justify-center gap-2.5">
            <Link to="/units" className="flex h-10 items-center rounded-xl bg-linear-to-b from-bronze to-bronze-deep px-4 text-sm font-semibold text-on-bronze">
              شوف الوحدات
            </Link>
            <Link to="/chat" className="flex h-10 items-center rounded-xl border border-line-strong px-4 text-sm text-soft hover:bg-cream/8">
              اسأل دليل
            </Link>
          </div>
        </>
      )}
    </div>
  )
}
