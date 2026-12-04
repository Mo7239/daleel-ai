// "الطلبات": what Daleel handed over to the team. Four tabs (مستنية حد · معايا · مع الفريق · اتقفلت), urgent first then
// the oldest, refreshed every 20 seconds. On a wide screen the list and the open request sit side by side; on a
// narrower one the list opens the request on its own page. The address keeps both (/requests/T-7F3K9Q?tab=mine).
import { useCallback, useEffect, useMemo, useState } from 'react'
import { Link, useNavigate, useParams, useSearchParams } from 'react-router'

import { Alert } from '@/components/ui/Alert'
import { isApiError, requestsApi, type Queue, type QueueItem, type RequestTab } from '@/lib/api'
import { cx } from '@/lib/cx'

import { useStaffSession } from '../useStaffSession'
import { RequestView } from './RequestView'
import { Badge } from './bits'

const TABS: { key: RequestTab; label: string; empty: string }[] = [
  { key: 'waiting', label: 'مستنية حد', empty: 'مفيش طلبات مستنية. أول ما دليل يحوّل حاجة هتظهر هنا.' },
  { key: 'mine', label: 'معايا', empty: 'مفيش طلبات معاك دلوقتي.' },
  { key: 'team', label: 'مع الفريق', empty: 'محدش في الفريق شغال على طلب دلوقتي.' },
  { key: 'closed', label: 'اتقفلت', empty: 'لسه مفيش طلبات اتقفلت.' },
]
const REFRESH_MS = 20_000

export function RequestsPage() {
  const { auth } = useStaffSession()
  const api = useMemo(() => requestsApi(auth.client), [auth.client])
  const { code } = useParams()
  const [params] = useSearchParams()
  const tab = (TABS.find((t) => t.key === params.get('tab'))?.key ?? 'waiting') as RequestTab
  const navigate = useNavigate()
  const [queue, setQueue] = useState<Queue | null>(null)
  const [error, setError] = useState<string | null>(null)
  const [tick, setTick] = useState(0) // a change on the open request reloads the list at once

  useEffect(() => {
    const ctrl = new AbortController()
    const load = () =>
      api
        .queue(tab, ctrl.signal)
        .then((q) => (setQueue(q), setError(null)))
        .catch((e: unknown) => !ctrl.signal.aborted && setError(isApiError(e) ? e.message : 'مقدرناش نجيب الطلبات.'))
    void load()
    const timer = setInterval(() => void load(), REFRESH_MS)
    return () => (ctrl.abort(), clearInterval(timer))
  }, [api, tab, tick])

  const changed = useCallback(() => setTick((n) => n + 1), [])
  const shown = queue?.tab === tab ? queue : null
  const href = (c: string) => `/requests/${c}?tab=${tab}`

  return (
    <div className="mx-auto max-w-[1500px]">
      <div className={cx(code && 'hidden xl:block')}>
        <h1 className="font-kufi text-[28px] font-bold">الطلبات</h1>
        <p className="mt-1.5 text-sm text-muted">اللي دليل حوّله للفريق. أول واحد يستلم الطلب بياخده، والباقيين يشوفوه مع مين.</p>

        <nav aria-label="أنواع الطلبات" className="mt-5 flex flex-wrap gap-2">
          {TABS.map((t) => {
            const n = queue?.counts[t.key as keyof Queue['counts']]
            const on = t.key === tab
            return (
              <Link
                key={t.key}
                to={`/requests?tab=${t.key}`}
                aria-current={on ? 'page' : undefined}
                className={cx(
                  'flex h-10 items-center gap-2 rounded-xl border px-4 text-sm transition',
                  on ? 'border-bronze/50 bg-bronze/12 text-bronze' : 'border-line-strong text-soft hover:bg-cream/5',
                )}
              >
                {t.label}
                {n !== undefined && t.key !== 'closed' && <span className={cx('rounded-md px-1.5 text-[12px]', on ? 'bg-bronze/20' : 'bg-cream/8')}>{n}</span>}
              </Link>
            )
          })}
        </nav>

        {queue && queue.counts.stale > 0 && (
          <div role="status" className="mt-4 flex items-center gap-3 rounded-xl border border-late/35 bg-late/8 px-4 py-3 text-sm text-soft">
            <span className="size-2 shrink-0 rounded-full bg-late" />
            {queue.counts.stale === 1 ? 'طلب واحد عدّى عليه' : `${queue.counts.stale} طلبات عدّى عليها`} أكتر من ساعتين ومحدش استلمه.
          </div>
        )}
        {error && <Alert className="mt-4">{error}</Alert>}
      </div>

      <div className="mt-5 grid gap-5 xl:grid-cols-[400px_minmax(0,1fr)]">
        <div className={cx(code && 'hidden xl:block')}>
          {!shown && !error && <p className="py-10 text-center text-muted">بنجيب الطلبات…</p>}
          {shown && shown.items.length === 0 && (
            <p className="rounded-2xl border border-line bg-card px-5 py-12 text-center text-sm text-muted">{TABS.find((t) => t.key === tab)?.empty}</p>
          )}
          {shown && shown.items.length > 0 && (
            <ul aria-label="الطلبات" className="flex flex-col gap-2.5">
              {shown.items.map((q) => (
                <Row key={q.code} item={q} selected={q.code === code} to={href(q.code)} />
              ))}
            </ul>
          )}
        </div>
        {code ? (
          <RequestView key={code} code={code} api={api} onChanged={changed} onBack={() => navigate(`/requests?tab=${tab}`)} />
        ) : (
          <div className="hidden items-center justify-center rounded-2xl border border-dashed border-line-strong p-10 text-center text-sm text-muted xl:flex">
            اختار طلب من القايمة علشان تشوف تفاصيله.
          </div>
        )}
      </div>
    </div>
  )
}

function Row({ item: q, selected, to }: { item: QueueItem; selected: boolean; to: string }) {
  return (
    <li>
      <Link
        to={to}
        aria-current={selected ? 'true' : undefined}
        className={cx('block rounded-2xl border p-4 transition', selected ? 'border-bronze/50 bg-bronze/6' : 'border-line bg-card hover:border-line-strong')}
      >
        <span className="flex items-center justify-between gap-2">
          <span className="font-semibold">{q.customer_name}</span>
          <span className="text-[12px] text-faint">{q.created_ar}</span>
        </span>
        <span className="mt-1 block text-sm text-soft">{q.reason_ar}</span>
        <span className="mt-3 flex flex-wrap items-center gap-2 text-[11.5px]">
          <bdi dir="ltr" className="text-faint">
            {q.code}
          </bdi>
          {q.priority === 'high' && <Badge tone="warn">أولوية عالية</Badge>}
          {(q.overdue || q.stale) && <Badge tone="late">{q.stale ? 'محدش استلمه' : 'متأخر'}</Badge>}
          {q.is_mine && q.status === 'assigned' && <Badge tone="bronze">معايا</Badge>}
          {!q.is_mine && q.assigned_to && q.status === 'assigned' && <Badge>مع {q.assigned_to}</Badge>}
          {q.outcome_ar && <Badge>{q.outcome_ar}</Badge>}
        </span>
      </Link>
    </li>
  )
}
