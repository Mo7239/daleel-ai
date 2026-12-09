// "العملاء": everyone who signed up on the site (guests, demo data and deleted accounts are left out). A search by
// name or phone, four chips (الكل · عملائي · مهتمين جدًا · متابعتهم النهارده), a stage filter, 25 a page. The address
// keeps them all, so going back from a customer returns to the same list.
import { useEffect, useMemo, useState } from 'react'
import { Link, useSearchParams } from 'react-router'

import { Alert } from '@/components/ui/Alert'
import { Icon } from '@/components/ui/Icon'
import { customersApi, isApiError, STAGE_AR, STAGES, type CustomerRow, type CustomersPage as Page, type CustomerView, type LeadStage } from '@/lib/api'
import { cx } from '@/lib/cx'

import { Badge } from '../requests/bits'
import { BandChip } from '../leads/bits'
import { useStaffSession } from '../useStaffSession'

const VIEWS: { key: CustomerView; label: string }[] = [
  { key: 'all', label: 'الكل' },
  { key: 'mine', label: 'عملائي' },
  { key: 'hot', label: 'مهتمين جدًا' },
  { key: 'due_today', label: 'متابعتهم النهارده' },
]
const TYPING_MS = 300

export function CustomersPage() {
  const { auth } = useStaffSession()
  const api = useMemo(() => customersApi(auth.client), [auth.client])
  const [params, setParams] = useSearchParams()
  const view = (VIEWS.find((v) => v.key === params.get('view'))?.key ?? 'all') as CustomerView
  const stage = (STAGES.find((s) => s === params.get('stage')) ?? null) as LeadStage | null
  const page = Math.max(1, Number(params.get('page')) || 1)
  const q = params.get('q') ?? ''
  const [typed, setTyped] = useState(q)
  const [data, setData] = useState<Page | null>(null)
  const [error, setError] = useState<string | null>(null)

  const change = (next: Record<string, string | null>) => {
    const p = new URLSearchParams(params)
    for (const [k, v] of Object.entries(next)) if (v) p.set(k, v); else p.delete(k)
    if (!('page' in next)) p.delete('page')
    setParams(p, { replace: true })
  }
  useEffect(() => {
    if (typed === q) return
    const timer = setTimeout(() => change({ q: typed.trim() || null }), TYPING_MS)
    return () => clearTimeout(timer)
  }) // re-armed on every keystroke: the search waits until typing stops

  useEffect(() => {
    const ctrl = new AbortController()
    api
      .search({ q, view, stage, page }, ctrl.signal)
      .then((d) => (setData(d), setError(null)))
      .catch((e: unknown) => !ctrl.signal.aborted && setError(isApiError(e) ? e.message : 'مقدرناش نجيب العملاء.'))
    return () => ctrl.abort()
  }, [api, q, view, stage, page])

  const back = `?${params}`
  return (
    <div className="mx-auto max-w-[1300px]">
      <h1 className="font-kufi text-[28px] font-bold">العملاء</h1>
      <p className="mt-1.5 text-sm text-muted">كل اللي سجلوا على الموقع. أول ما حد يستلم طلب لعميل، العميل بيبقى معاه.</p>

      <div className="mt-5 flex flex-col gap-3 lg:flex-row lg:items-center">
        <label className="flex h-11 flex-1 items-center gap-2.5 rounded-xl border border-line-strong bg-card px-3.5 focus-within:border-bronze/60">
          <Icon name="filter" size={17} className="text-faint" />
          <span className="sr-only">دوّر</span>
          <input value={typed} onChange={(e) => setTyped(e.target.value)} placeholder="دوّر بالاسم أو رقم الموبايل" className="h-full flex-1 bg-transparent outline-none placeholder:text-faint" />
        </label>
        <select aria-label="المرحلة" value={stage ?? ''} onChange={(e) => change({ stage: e.target.value || null })} className="h-11 rounded-xl border border-line-strong bg-card px-3 text-sm outline-none">
          <option value="">كل المراحل</option>
          {STAGES.map((s) => (
            <option key={s} value={s}>
              {STAGE_AR[s]}
            </option>
          ))}
        </select>
      </div>
      <nav aria-label="مين" className="mt-3 flex flex-wrap gap-2">
        {VIEWS.map((v) => (
          <button
            key={v.key}
            type="button"
            aria-pressed={v.key === view}
            onClick={() => change({ view: v.key === 'all' ? null : v.key })}
            className={cx('h-9 cursor-pointer rounded-xl border px-3.5 text-sm transition', v.key === view ? 'border-bronze/50 bg-bronze/12 text-bronze' : 'border-line-strong text-soft hover:bg-cream/5')}
          >
            {v.label}
          </button>
        ))}
      </nav>
      {error && <Alert className="mt-4">{error}</Alert>}

      {!data && !error && <p className="py-10 text-center text-muted">بنجيب العملاء…</p>}
      {data && data.rows.length === 0 && (
        <p className="mt-5 rounded-2xl border border-line bg-card px-5 py-12 text-center text-sm text-muted">{q || stage || view !== 'all' ? 'مفيش عملاء بالشكل ده.' : 'لسه محدش سجّل.'}</p>
      )}
      {data && data.rows.length > 0 && (
        <>
          <p className="mt-5 text-[13px] text-muted">{data.total} عميل</p>
          <div className="mt-2 overflow-hidden rounded-2xl border border-line bg-card">
            <table className="w-full text-sm">
              <thead className="hidden border-b border-line text-start text-[12px] text-faint md:table-header-group">
                <tr>
                  <th className="px-4 py-3 text-start font-medium">العميل</th>
                  <th className="px-4 py-3 text-start font-medium">المرحلة</th>
                  <th className="px-4 py-3 text-start font-medium">مع مين</th>
                  <th className="px-4 py-3 text-start font-medium">المعاينات</th>
                  <th className="px-4 py-3 text-start font-medium">المتابعة الجاية</th>
                  <th className="px-4 py-3 text-start font-medium">آخر حاجة</th>
                </tr>
              </thead>
              <tbody>
                {data.rows.map((r) => (
                  <Row key={r.id} row={r} back={back} />
                ))}
              </tbody>
            </table>
          </div>
          {data.pages > 1 && (
            <div className="mt-4 flex items-center justify-center gap-3 text-sm">
              <button type="button" disabled={page <= 1} onClick={() => change({ page: String(page - 1) })} className="h-9 cursor-pointer rounded-lg border border-line-strong px-3 disabled:opacity-40">
                اللي قبل
              </button>
              <span className="text-muted">
                صفحة {data.page} من {data.pages}
              </span>
              <button type="button" disabled={page >= data.pages} onClick={() => change({ page: String(page + 1) })} className="h-9 cursor-pointer rounded-lg border border-line-strong px-3 disabled:opacity-40">
                اللي بعد
              </button>
            </div>
          )}
        </>
      )}
    </div>
  )
}

function Row({ row: r, back }: { row: CustomerRow; back: string }) {
  return (
    <tr className="relative block border-b border-line px-4 py-3 last:border-0 hover:bg-cream/3 md:table-row md:p-0">
      <td className="block md:table-cell md:px-4 md:py-3.5">
        <Link to={`/customers/${r.id}`} state={{ back }} className="font-semibold after:absolute after:inset-0 hover:text-bronze">
          {r.full_name}
        </Link>
        <span className="mt-0.5 flex flex-wrap items-center gap-1.5 text-[12px]">
          {r.phone && (
            <bdi dir="ltr" className="text-muted">
              {r.phone}
            </bdi>
          )}
          {r.band && r.score != null && <BandChip band={r.band} probability={r.score} />}
          {r.hot && <Badge tone="warn">مهتم جدًا</Badge>}
          {r.hot && r.hot_why && <span className="text-warn/80">{r.hot_why}</span>}
          {r.open_requests > 0 && <Badge tone="bronze">{r.open_requests === 1 ? 'طلب مفتوح' : `${r.open_requests} طلبات مفتوحة`}</Badge>}
        </span>
      </td>
      <td className="inline-block pe-3 pt-2 md:table-cell md:px-4 md:py-3.5">
        <span className="rounded-md bg-cream/6 px-2 py-0.5 text-[12.5px]">{r.stage_ar}</span>
      </td>
      <td className="inline-block pe-3 pt-2 text-soft md:table-cell md:px-4 md:py-3.5">{r.owner ?? <span className="text-faint">محدش لسه</span>}</td>
      <td className="hidden text-soft md:table-cell md:px-4 md:py-3.5">
        {r.viewings === 0 ? <span className="text-faint">مفيش</span> : `${r.viewings} · حضر ${r.attended}`}
        {r.no_show > 0 && <span className="text-late-text"> · محضرش {r.no_show}</span>}
      </td>
      <td className="block pt-1.5 text-[13px] md:table-cell md:px-4 md:py-3.5">{r.next_reminder_ar ? <span className="text-bronze">{r.next_reminder_ar}</span> : <span className="text-faint">مفيش</span>}</td>
      <td className="hidden text-[13px] text-muted md:table-cell md:px-4 md:py-3.5">{r.last_ar}</td>
    </tr>
  )
}
