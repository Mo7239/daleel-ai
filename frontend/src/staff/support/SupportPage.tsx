// "الدعم الفني": the customers' chats with the team. One inbox for everyone (staff and admins): nobody claims a chat,
// anyone opens it and replies. Three tabs — مستنية رد (the customer wrote last; "جديدة" when nobody answered yet, the
// longest wait first), اتردّ عليها, اتقفلت — refreshed every 15 seconds. On a wide screen the list and the open chat
// sit side by side; on a narrower one the chat opens on its own page (/support/<id>?tab=answered).
import { useCallback, useEffect, useMemo, useState } from 'react'
import { Link, useNavigate, useParams, useSearchParams } from 'react-router'

import { rowTime } from '@/components/support/time'
import { Alert } from '@/components/ui/Alert'
import { isApiError, supportDeskApi, type Inbox, type InboxRow, type SupportTab } from '@/lib/api'
import { cx } from '@/lib/cx'

import { Badge } from '../requests/bits'
import { useStaffSession } from '../useStaffSession'
import { SUPPORT_CHANGED } from './events'
import { ThreadView } from './ThreadView'

const TABS: { key: SupportTab; label: string; empty: string }[] = [
  { key: 'waiting', label: 'مستنية رد', empty: 'مفيش حد مستني رد. أول ما عميل يكتب هتظهر رسالته هنا.' },
  { key: 'answered', label: 'اتردّ عليها', empty: 'مفيش محادثات اتردّ عليها ولسه مفتوحة.' },
  { key: 'closed', label: 'اتقفلت', empty: 'لسه مفيش محادثات اتقفلت.' },
]
const REFRESH_MS = 15_000

export function SupportPage() {
  const { auth } = useStaffSession()
  const api = useMemo(() => supportDeskApi(auth.client), [auth.client])
  const { id } = useParams()
  const [params] = useSearchParams()
  const tab = TABS.find((t) => t.key === params.get('tab'))?.key ?? 'waiting'
  const navigate = useNavigate()
  const [inbox, setInbox] = useState<Inbox | null>(null)
  const [error, setError] = useState<string | null>(null)
  const [tick, setTick] = useState(0)

  useEffect(() => {
    const ctrl = new AbortController()
    const load = () =>
      api
        .inbox(tab, ctrl.signal)
        .then((x) => (setInbox(x), setError(null)))
        .catch((e: unknown) => !ctrl.signal.aborted && setError(isApiError(e) ? e.message : 'مقدرناش نجيب المحادثات.'))
    void load()
    const timer = setInterval(() => void load(), REFRESH_MS)
    window.addEventListener(SUPPORT_CHANGED, load)
    return () => (ctrl.abort(), clearInterval(timer), window.removeEventListener(SUPPORT_CHANGED, load))
  }, [api, tab, tick])

  const changed = useCallback(() => setTick((n) => n + 1), [])
  const shown = inbox?.tab === tab ? inbox : null

  return (
    <div className="mx-auto max-w-[1500px]">
      <div className={cx(id && 'hidden xl:block')}>
        <h1 className="font-kufi text-[28px] font-bold">الدعم الفني</h1>
        <p className="mt-1.5 text-sm text-muted">رسايل العملاء للفريق، الأقدم في الانتظار الأول. أي حد في الفريق يقدر يرد.</p>
        <nav aria-label="حالة المحادثات" className="mt-5 flex flex-wrap gap-2">
          {TABS.map((t) => {
            const n = inbox?.counts[t.key]
            const on = t.key === tab
            return (
              <Link
                key={t.key}
                to={`/support?tab=${t.key}`}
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
        {error && <Alert className="mt-4">{error}</Alert>}
      </div>

      <div className="mt-5 grid gap-5 xl:grid-cols-[380px_minmax(0,1fr)]">
        <div className={cx(id && 'hidden xl:block')}>
          {!shown && !error && <p className="py-10 text-center text-muted">بنجيب المحادثات…</p>}
          {shown && shown.rows.length === 0 && (
            <p className="rounded-2xl border border-line bg-card px-5 py-12 text-center text-sm text-muted">{TABS.find((t) => t.key === tab)?.empty}</p>
          )}
          {shown && shown.rows.length > 0 && (
            <ul aria-label="المحادثات" className="flex flex-col gap-2.5">
              {shown.rows.map((r) => (
                <Row key={r.id} row={r} selected={r.id === id} to={`/support/${r.id}?tab=${tab}`} />
              ))}
            </ul>
          )}
        </div>
        {id ? (
          <ThreadView key={id} id={id} api={api} onChanged={changed} onBack={() => navigate(`/support?tab=${tab}`)} />
        ) : (
          <div className="hidden items-center justify-center rounded-2xl border border-dashed border-line-strong p-10 text-center text-sm text-muted xl:flex">
            اختار محادثة من القايمة علشان تشوفها وترد.
          </div>
        )}
      </div>
    </div>
  )
}

function Row({ row: r, selected, to }: { row: InboxRow; selected: boolean; to: string }) {
  return (
    <li>
      <Link
        to={to}
        aria-current={selected ? 'true' : undefined}
        className={cx('flex gap-3 rounded-2xl border p-4 transition', selected ? 'border-bronze/50 bg-bronze/6' : 'border-line bg-card hover:border-line-strong')}
      >
        <span aria-hidden className="grid size-10 shrink-0 place-items-center rounded-full bg-bronze/15 font-semibold text-bronze">
          {r.customer_name.trim().charAt(0)}
        </span>
        <span className="min-w-0 flex-1">
          <span className="flex items-center justify-between gap-2">
            <span className="truncate font-semibold">{r.customer_name}</span>
            <span className="shrink-0 text-[12px] text-faint">{r.waiting_ar ? `من ${r.waiting_ar}` : rowTime(r.at)}</span>
          </span>
          <span className="mt-1 block truncate text-sm text-soft">{r.preview}</span>
          <span className="mt-2.5 flex flex-wrap gap-2 text-[11.5px]">
            <StateBadge row={r} />
          </span>
        </span>
      </Link>
    </li>
  )
}

function StateBadge({ row: r }: { row: InboxRow }) {
  if (r.state === 'new') return <Badge tone="late">جديدة · محدش رد لسه</Badge>
  if (r.state === 'waiting') return <Badge tone="warn">مستنية رد{r.last_staff && ` · آخر رد من ${r.last_staff}`}</Badge>
  if (r.state === 'answered') return <Badge tone="ok">اتردّ عليها{r.last_staff && ` · ${r.last_staff}`}</Badge>
  return <Badge>اتقفلت</Badge>
}
