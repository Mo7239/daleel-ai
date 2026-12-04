// "الطلبات" of "الأسعار": the list (waiting · mine · decided) and the chosen request — its units old → new, why, from
// when, until when, who prepared it. An admin approves or rejects (with a note); whoever prepared it may withdraw it
// while it waits.
import { useEffect, useMemo, useState } from 'react'

import { Alert } from '@/components/ui/Alert'
import { Button } from '@/components/ui/Button'
import { isApiError, type PriceRequest, type PriceRequests, type PriceRequestStatus, type PricesApi } from '@/lib/api'
import { cx } from '@/lib/cx'

import { announcePrices } from './events'
import { LinesTable } from './ReviewTable'

type Tab = 'pending' | 'mine' | 'done'
const TABS: { key: Tab; label: string }[] = [
  { key: 'pending', label: 'مستنية موافقة' },
  { key: 'mine', label: 'طلباتي' },
  { key: 'done', label: 'اتقفلت' },
]
const REQUEST_TONE: Record<PriceRequestStatus, string> = {
  pending: 'bg-warn/15 text-warn',
  approved: 'bg-ok/15 text-ok',
  rejected: 'bg-late/15 text-late-text',
  cancelled: 'bg-cream/8 text-muted',
  stale: 'bg-late/15 text-late-text',
}

export function RequestsPanel({ api, initial, onChanged }: { api: PricesApi; initial?: string | null; onChanged: () => void }) {
  const [tab, setTab] = useState<Tab>('pending')
  const [list, setList] = useState<PriceRequests | null>(null)
  const [chosen, setChosen] = useState<string | null>(initial ?? null)
  const [req, setReq] = useState<PriceRequest | null>(null)
  const [tick, setTick] = useState(0)
  const [note, setNote] = useState('')
  const [rejecting, setRejecting] = useState(false)
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState<string | null>(null)

  useEffect(() => {
    const ctrl = new AbortController()
    api
      .requests(tab, 1, ctrl.signal)
      .then((l) => {
        setList(l)
        setChosen((c) => c ?? l.rows[0]?.code ?? null)
      })
      .catch(() => {})
    return () => ctrl.abort()
  }, [api, tab, tick])
  useEffect(() => {
    if (!chosen) return
    const ctrl = new AbortController()
    api
      .request(chosen, ctrl.signal)
      .then((r) => (setReq(r), setError(null)))
      .catch((e: unknown) => !ctrl.signal.aborted && setError(isApiError(e) ? e.message : 'مقدرناش نجيب الطلب.'))
    return () => ctrl.abort()
  }, [api, chosen, tick])

  const act = async (run: () => Promise<PriceRequest>) => {
    setBusy(true)
    setError(null)
    try {
      setReq(await run())
      setRejecting(false)
      setNote('')
      setTick((n) => n + 1)
      announcePrices()
      onChanged()
    } catch (e) {
      setError(isApiError(e) ? e.message : 'مقدرناش نكمل دلوقتي. جرّب تاني.')
      setTick((n) => n + 1)
    } finally {
      setBusy(false)
    }
  }
  const shown = useMemo(() => (req && req.code === chosen ? req : null), [req, chosen])

  return (
    <div className="mt-5 grid gap-5 lg:grid-cols-[360px_minmax(0,1fr)]">
      <div>
        <nav aria-label="الطلبات" className="flex flex-wrap gap-2">
          {TABS.map((t) => (
            <button key={t.key} type="button" aria-pressed={t.key === tab} onClick={() => (setTab(t.key), setChosen(null))} className={cx('h-9 cursor-pointer rounded-xl border px-3 text-sm', t.key === tab ? 'border-bronze/50 bg-bronze/12 text-bronze' : 'border-line-strong text-soft hover:bg-cream/5')}>
              {t.label}
              {t.key === 'pending' && list ? ` (${list.pending})` : ''}
            </button>
          ))}
        </nav>
        {list && list.rows.length === 0 && <p className="mt-3 rounded-2xl border border-dashed border-line-strong px-4 py-8 text-center text-sm text-muted">مفيش طلبات هنا.</p>}
        <ul className="mt-3 flex flex-col gap-2.5">
          {list?.rows.map((r) => (
            <li key={r.code}>
              <button type="button" aria-current={r.code === chosen} onClick={() => setChosen(r.code)} className={cx('w-full cursor-pointer rounded-xl border p-3.5 text-start', r.code === chosen ? 'border-bronze/50 bg-bronze/8' : 'border-line bg-card hover:border-line-strong')}>
                <span className="flex items-center justify-between gap-2 text-sm">
                  <b dir="ltr">{r.code}</b>
                  <span className={cx('rounded-md px-2 py-0.5 text-[12px]', REQUEST_TONE[r.status])}>{r.status_ar}</span>
                </span>
                <span className="mt-1 block text-[13px] text-soft">{r.summary_ar}</span>
                <span className="block text-[12px] text-faint">
                  {r.requested_by} · {r.created_ar}
                </span>
              </button>
            </li>
          ))}
        </ul>
      </div>

      <section aria-label="الطلب" className="rounded-2xl border border-line bg-card p-5">
        {!shown && <p className="py-10 text-center text-sm text-muted">{error ?? 'اختار طلب.'}</p>}
        {shown && (
          <>
            <div className="flex flex-wrap items-start justify-between gap-3">
              <div>
                <h2 className="text-lg font-semibold">
                  <bdi dir="ltr">{shown.code}</bdi> · {shown.summary_ar}
                </h2>
                <p className="mt-1 text-sm text-muted">
                  جهّزه {shown.requested_by} {shown.created_ar} · يبدأ {shown.starts_ar} · الصلاحية {shown.validity_ar}
                </p>
              </div>
              <span className={cx('rounded-md px-2 py-0.5 text-[13px]', REQUEST_TONE[shown.status])}>{shown.status_ar}</span>
            </div>
            <p className="mt-4 rounded-xl bg-cream/4 px-4 py-3 text-sm">
              <span className="text-muted">السبب:</span> {shown.reason}
            </p>
            <div className="mt-3">
              <LinesTable lines={shown.lines} />
            </div>
            {shown.decided_by && (
              <p className="mt-3 text-[13px] text-muted">
                {shown.self_approved ? `نزّله ${shown.decided_by} بنفسه بعد المراجعة` : `${shown.status === 'rejected' ? 'رفضه' : 'وافق عليه'} ${shown.decided_by}`} {shown.decided_ar}
                {shown.version && ` · قايمة ${shown.version}`}
                {shown.decision_note && <span className="block">"{shown.decision_note}"</span>}
              </p>
            )}
            {shown.status === 'stale' && <Alert className="mt-3">سعر وحدة فيه اتغيّر من ساعة ما اتجهز. جهّزه تاني من الأسعار الحالية.</Alert>}
            {error && <Alert className="mt-3">{error}</Alert>}
            {shown.can_decide && !rejecting && (
              <div className="mt-5 flex gap-3">
                <Button fit loading={busy} onClick={() => void act(() => api.approve(shown.code))}>
                  وافق
                </Button>
                <Button fit variant="secondary" disabled={busy} onClick={() => setRejecting(true)}>
                  ارفض
                </Button>
              </div>
            )}
            {rejecting && (
              <form onSubmit={(e) => (e.preventDefault(), note.trim().length >= 3 && void act(() => api.reject(shown.code, note.trim())))} className="mt-4 flex flex-col gap-3">
                <label htmlFor="reject-note" className="text-sm text-soft">
                  ليه؟ <span className="text-faint">(الفريق بيشوفه)</span>
                </label>
                <textarea id="reject-note" rows={2} maxLength={300} value={note} onChange={(e) => setNote(e.target.value)} className="w-full resize-none rounded-xl border border-line-strong bg-ink/40 px-3.5 py-2.5 text-sm outline-none focus:border-bronze/60" />
                <div className="flex gap-3">
                  <Button fit type="submit" loading={busy} disabled={note.trim().length < 3}>
                    ارفض الطلب
                  </Button>
                  <Button fit variant="secondary" disabled={busy} onClick={() => setRejecting(false)}>
                    رجوع
                  </Button>
                </div>
              </form>
            )}
            {shown.can_cancel && (
              <button type="button" disabled={busy} onClick={() => void act(() => api.cancel(shown.code))} className="mt-4 cursor-pointer text-sm text-faint hover:text-soft">
                الغي الطلب
              </button>
            )}
          </>
        )}
      </section>
    </div>
  )
}
