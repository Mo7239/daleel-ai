// "العروض": the offers (live · waiting for an admin · ended), each with what it is and how far it went, and the one
// chosen: its units with the price before and after, the delivery numbers (sent · waiting for a channel · taken
// off · failed · opened the unit from the email), who prepared and who approved it. An admin approves, rejects
// (with a note) or stops a live offer early; whoever prepared it may withdraw it while it waits.
import { useEffect, useMemo, useState } from 'react'
import { Link, useSearchParams } from 'react-router'

import { Alert } from '@/components/ui/Alert'
import { Button } from '@/components/ui/Button'
import { Icon } from '@/components/ui/Icon'
import { isApiError, offersApi, type OfferDetail, type OffersList, type OffersTab, type OfferStatus } from '@/lib/api'
import { cx } from '@/lib/cx'

import { useStaffSession } from '../useStaffSession'
import { announceOffers } from './events'

const TABS: { key: OffersTab; label: string }[] = [
  { key: 'live', label: 'شغالة' },
  { key: 'pending', label: 'مستنية موافقة' },
  { key: 'done', label: 'اتقفلت' },
]
const TONE: Record<OfferStatus, string> = {
  live: 'bg-ok/15 text-ok',
  pending: 'bg-warn/15 text-warn',
  rejected: 'bg-late/15 text-late-text',
  cancelled: 'bg-cream/8 text-muted',
  stopped: 'bg-cream/8 text-muted',
}

export function OffersPage() {
  const { auth } = useStaffSession()
  const api = useMemo(() => offersApi(auth.client), [auth.client])
  const [params, setParams] = useSearchParams()
  const tab = (TABS.find((t) => t.key === params.get('tab'))?.key ?? 'live') as OffersTab
  const chosen = params.get('code')
  const [list, setList] = useState<OffersList | null>(null)
  const [offer, setOffer] = useState<OfferDetail | null>(null)
  const [tick, setTick] = useState(0)
  const [note, setNote] = useState('')
  const [rejecting, setRejecting] = useState(false)
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState<string | null>(null)

  useEffect(() => {
    const ctrl = new AbortController()
    api
      .list(tab, 1, ctrl.signal)
      .then(setList)
      .catch(() => {})
    return () => ctrl.abort()
  }, [api, tab, tick])
  const code = chosen ?? list?.rows[0]?.code ?? null
  useEffect(() => {
    if (!code) return
    const ctrl = new AbortController()
    api
      .detail(code, ctrl.signal)
      .then((o) => (setOffer(o), setError(null)))
      .catch((e: unknown) => !ctrl.signal.aborted && setError(isApiError(e) ? e.message : 'مقدرناش نجيب العرض.'))
    return () => ctrl.abort()
  }, [api, code, tick])

  const act = async (run: () => Promise<OfferDetail>) => {
    setBusy(true)
    setError(null)
    try {
      setOffer(await run())
      setRejecting(false)
      setNote('')
      setTick((n) => n + 1)
      announceOffers()
    } catch (e) {
      setError(isApiError(e) ? e.message : 'مقدرناش نكمل دلوقتي. جرّب تاني.')
    } finally {
      setBusy(false)
    }
  }
  const shown = offer && offer.code === code ? offer : null

  return (
    <div className="mx-auto max-w-[1300px]">
      <div className="flex flex-wrap items-end justify-between gap-4">
        <div>
          <h1 className="font-kufi text-[28px] font-bold">العروض</h1>
          <p className="mt-1.5 text-sm text-muted">عرض على وحدات معينة، بخصم أو من غيره، بيتبعت للعملاء الموافقين على الرسايل وبيظهر على الموقع.</p>
        </div>
        <Link to="/offers/new" className="inline-flex h-11 items-center gap-2 rounded-xl bg-bronze px-5 text-sm font-semibold text-on-bronze hover:brightness-105">
          <Icon name="plus" size={17} />
          عرض جديد
        </Link>
      </div>
      <nav aria-label="العروض" className="mt-5 flex flex-wrap gap-2">
        {TABS.map((t) => (
          <button key={t.key} type="button" aria-pressed={t.key === tab} onClick={() => setParams(t.key === 'live' ? {} : { tab: t.key }, { replace: true })} className={cx('h-9 cursor-pointer rounded-xl border px-3.5 text-sm', t.key === tab ? 'border-bronze/50 bg-bronze/12 text-bronze' : 'border-line-strong text-soft hover:bg-cream/5')}>
            {t.label}
            {t.key === 'pending' && list ? ` (${list.pending})` : ''}
          </button>
        ))}
      </nav>

      {list && list.rows.length === 0 && <p className="mt-5 rounded-2xl border border-dashed border-line-strong px-5 py-12 text-center text-sm text-muted">مفيش عروض هنا.</p>}
      <ul className="mt-5 grid gap-4 md:grid-cols-2 xl:grid-cols-3">
        {list?.rows.map((o) => (
          <li key={o.code}>
            <button type="button" aria-current={o.code === code} onClick={() => setParams({ ...(tab === 'live' ? {} : { tab }), code: o.code }, { replace: true })} className={cx('w-full cursor-pointer rounded-2xl border p-5 text-start transition', o.code === code ? 'border-bronze/50 bg-bronze/6' : 'border-line bg-card hover:border-line-strong')}>
              <span className="flex items-center justify-between gap-2 text-sm">
                <b dir="ltr">{o.code}</b>
                <span className={cx('rounded-md px-2 py-0.5 text-[12px]', o.status_ar === 'خلص' ? 'bg-cream/8 text-muted' : TONE[o.status])}>{o.status_ar}</span>
              </span>
              <span className="mt-3 block text-[17px] font-semibold">{o.title}</span>
              <span className="mt-1 block text-sm text-muted">{o.summary_ar}</span>
              <span className="mt-3 block text-[13px] text-soft">
                {o.reach_ar} · {o.created_ar}
              </span>
            </button>
          </li>
        ))}
      </ul>

      {error && <Alert className="mt-5">{error}</Alert>}
      {shown && (
        <section aria-label="العرض" className="mt-6 rounded-2xl border border-line bg-card p-5">
          <div className="flex flex-wrap items-start justify-between gap-3">
            <div>
              <h2 className="text-lg font-semibold">
                <bdi dir="ltr">{shown.code}</bdi> · {shown.title}
              </h2>
              <p className="mt-1 text-sm text-muted">
                {shown.kind_ar} · {shown.summary_ar} · {shown.audience_ar}
              </p>
            </div>
            <span className={cx('rounded-md px-2 py-0.5 text-[13px]', shown.status_ar === 'خلص' ? 'bg-cream/8 text-muted' : TONE[shown.status])}>{shown.status_ar}</span>
          </div>
          <div className="mt-4 grid grid-cols-2 gap-3 sm:grid-cols-3 lg:grid-cols-6">
            {(
              [
                [shown.status === 'pending' ? 'هيتبعت' : 'اتبعت', shown.status === 'pending' ? shown.stats.queued : shown.stats.sent, 'text-ok'],
                ['مستنيين القناة (واتساب/SMS)', shown.stats.waiting_channel, 'text-muted'],
                ['اتشالوا من القايمة', shown.stats.removed, 'text-muted'],
                ['وقّفوا العروض قبل الإرسال', shown.stats.no_consent, 'text-muted'],
                ['فشل', shown.stats.failed, 'text-late-text'],
                ['فتحوا الوحدة من الإيميل', shown.stats.clicked, 'text-bronze'],
              ] as const
            ).map(([k, v, tone]) => (
              <div key={k} className="rounded-xl bg-cream/4 p-3">
                <p className={cx('text-2xl font-bold', tone)}>{v}</p>
                <p className="mt-1 text-[12px] text-muted">{k}</p>
              </div>
            ))}
          </div>
          <div className="mt-4 overflow-x-auto">
            <table className="w-full text-sm">
              <thead className="text-[12px] text-faint">
                <tr>
                  {['الوحدة', 'السعر', 'بالعرض'].map((h) => (
                    <th key={h} className="py-2 pe-3 text-start font-medium">
                      {h}
                    </th>
                  ))}
                </tr>
              </thead>
              <tbody>
                {shown.lines.map((l) => (
                  <tr key={l.code} className="border-t border-line">
                    <td className="py-2 pe-3 font-semibold">
                      <bdi dir="ltr">{l.code}</bdi> <span className="text-[12px] font-normal text-faint">{l.type_ar}</span>
                    </td>
                    <td className={cx('pe-3', l.offer_price_ar ? 'text-muted line-through' : '')}>{l.price_ar}</td>
                    <td className="pe-3 font-semibold text-bronze">{l.offer_price_ar ?? '—'}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
          <p className="mt-3 text-[12.5px] text-faint">
            جهّزه {shown.requested_by} {shown.created_ar}
            {shown.decided_by && ` · ${shown.self_approved ? 'بعته بنفسه بعد المراجعة' : shown.status === 'rejected' ? `رفضه ${shown.decided_by}` : `وافق عليه ${shown.decided_by}`} ${shown.decided_ar}`}
            {shown.stopped_by && ` · وقّفه ${shown.stopped_by} ${shown.stopped_ar}`} · من {shown.starts_ar}
            {shown.ends_ar && ` لحد ${shown.ends_ar}`}
          </p>
          {shown.decision_note && <p className="mt-1 text-[13px] text-muted">"{shown.decision_note}"</p>}

          {shown.can_decide && !rejecting && (
            <div className="mt-5 flex gap-3">
              <Button fit loading={busy} onClick={() => void act(() => api.approve(shown.code))}>
                وافق وابعته
              </Button>
              <Button fit variant="secondary" disabled={busy} onClick={() => setRejecting(true)}>
                ارفض
              </Button>
            </div>
          )}
          {rejecting && (
            <form onSubmit={(e) => (e.preventDefault(), note.trim().length >= 3 && void act(() => api.reject(shown.code, note.trim())))} className="mt-4 flex flex-col gap-3">
              <label htmlFor="offer-reject" className="text-sm text-soft">
                ليه؟ <span className="text-faint">(الفريق بيشوفه)</span>
              </label>
              <textarea id="offer-reject" rows={2} maxLength={300} value={note} onChange={(e) => setNote(e.target.value)} className="w-full resize-none rounded-xl border border-line-strong bg-ink/40 px-3.5 py-2.5 text-sm outline-none focus:border-bronze/60" />
              <div className="flex gap-3">
                <Button fit type="submit" loading={busy} disabled={note.trim().length < 3}>
                  ارفض العرض
                </Button>
                <Button fit variant="secondary" disabled={busy} onClick={() => setRejecting(false)}>
                  رجوع
                </Button>
              </div>
            </form>
          )}
          {shown.can_stop && (
            <button type="button" disabled={busy} onClick={() => void act(() => api.stop(shown.code))} className="mt-4 cursor-pointer text-sm text-late-text hover:underline">
              وقّف العرض دلوقتي (الأسعار ترجع عادي)
            </button>
          )}
          {shown.can_cancel && (
            <button type="button" disabled={busy} onClick={() => void act(() => api.cancel(shown.code))} className="ms-4 mt-4 cursor-pointer text-sm text-faint hover:text-soft">
              الغي العرض
            </button>
          )}
        </section>
      )}
    </div>
  )
}
