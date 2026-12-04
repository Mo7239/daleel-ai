// طلباتي: what the customer asked the sales team for through Daleel (a call, a discount, a complaint...), what is
// happening with each, and withdrawing one nobody has picked up yet. The rep's notes are never shown here.
import { useCallback, useEffect, useMemo, useState } from 'react'
import { Link } from 'react-router'

import { useSession } from '@/app/useSession'
import { Alert } from '@/components/ui/Alert'
import { ConfirmDialog } from '@/components/ui/ConfirmDialog'
import { Icon } from '@/components/ui/Icon'
import { isApiError, meApi, type RequestCard } from '@/lib/api'
import { cx } from '@/lib/cx'

type Load = { status: 'loading' } | { status: 'ready'; requests: RequestCard[] } | { status: 'error'; message: string }

const TONE: Record<RequestCard['status'], string> = {
  open: 'bg-warn/15 text-warn',
  assigned: 'bg-bronze/15 text-bronze',
  resolved: 'bg-ok/15 text-ok',
  cancelled: 'bg-cream/8 text-muted',
}

export function MyRequestsPage() {
  const { auth } = useSession()
  const api = useMemo(() => meApi(auth.client), [auth.client])
  const [load, setLoad] = useState<Load>({ status: 'loading' })
  const [attempt, setAttempt] = useState(0)
  const [cancelling, setCancelling] = useState<RequestCard | null>(null)
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState<string | null>(null)
  const [notice, setNotice] = useState<string | null>(null)
  const reload = useCallback(() => setAttempt((n) => n + 1), [])

  useEffect(() => {
    const ctrl = new AbortController()
    api
      .requests(ctrl.signal)
      .then((requests) => setLoad({ status: 'ready', requests }))
      .catch((e: unknown) => {
        if (!ctrl.signal.aborted) setLoad({ status: 'error', message: isApiError(e) ? e.message : 'مقدرناش نجيب طلباتك دلوقتي.' })
      })
    return () => ctrl.abort()
  }, [api, attempt])

  const cancel = async () => {
    if (!cancelling) return
    setBusy(true)
    setError(null)
    try {
      setNotice((await api.cancelRequest(cancelling.code)).message_ar)
      setCancelling(null)
      reload()
    } catch (e) {
      setError(isApiError(e) ? e.message : 'مقدرناش نلغي الطلب. جرّب تاني.')
    } finally {
      setBusy(false)
    }
  }

  return (
    <section aria-labelledby="requests-title" className="mt-7">
      <h1 id="requests-title" className="font-kufi text-[28px] font-bold sm:text-[32px]">
        طلباتي
      </h1>
      <p className="mt-1 text-sm text-muted">طلبات التواصل مع فريق المبيعات اللي دليل فتحهالك.</p>

      {notice && (
        <Alert tone="info" className="mt-5">
          {notice}
        </Alert>
      )}
      {load.status === 'loading' && <p className="py-16 text-center text-muted">بنجيب طلباتك…</p>}
      {load.status === 'error' && <Alert className="mt-6">{load.message}</Alert>}
      {load.status === 'ready' && load.requests.length === 0 && (
        <div className="mt-8 rounded-[18px] border border-dashed border-line-strong px-6 py-12 text-center">
          <Icon name="chat" size={30} className="mx-auto text-bronze/60" />
          <p className="mt-3 font-semibold">مفيش طلبات</p>
          <p className="mt-1 text-sm text-muted">لو حابب حد من المبيعات يكلمك، قول لدليل في الشات.</p>
          <Link to="/chat" className="mt-5 inline-flex h-10 items-center rounded-xl border border-line-strong px-4 text-sm text-soft hover:bg-cream/8">
            اسأل دليل
          </Link>
        </div>
      )}
      {load.status === 'ready' && load.requests.length > 0 && (
        <ul className="mt-6 flex flex-col gap-3.5">
          {load.requests.map((q) => (
            <li key={q.code}>
              <article className="flex flex-col gap-3 rounded-[18px] border border-line bg-card p-4 sm:flex-row sm:items-center sm:p-5">
                <div className="min-w-0 flex-1">
                  <div className="flex flex-wrap items-center gap-2">
                    <h2 className="font-semibold">{q.reason_ar}</h2>
                    <span dir="ltr" className="rounded-md border border-line-strong px-1.5 py-0.5 text-xs text-muted">
                      {q.code}
                    </span>
                    <span className={cx('rounded-md px-2 py-0.5 text-xs font-semibold', TONE[q.status])}>{q.status_ar}</span>
                  </div>
                  <p className="mt-1.5 text-[13px] text-muted">اتفتح {q.created_ar}</p>
                  {q.due_ar && <p className="mt-1 text-sm text-soft">{q.due_ar}</p>}
                  {q.reply_ar && (
                    <div className="mt-3 rounded-xl border border-bronze/25 bg-bronze/6 p-3.5">
                      <p className="text-[12.5px] font-medium text-bronze">رد فريق المبيعات{q.replied_ar && ` · ${q.replied_ar}`}</p>
                      <p className="mt-1.5 text-sm leading-7 whitespace-pre-line text-cream">{q.reply_ar}</p>
                    </div>
                  )}
                </div>
                {q.can_cancel && (
                  <button
                    type="button"
                    onClick={() => (setNotice(null), setError(null), setCancelling(q))}
                    className="h-10 shrink-0 cursor-pointer self-start rounded-xl border border-line-strong px-4 text-sm text-soft hover:bg-cream/8 sm:self-center"
                  >
                    إلغاء الطلب
                  </button>
                )}
              </article>
            </li>
          ))}
        </ul>
      )}

      {cancelling && (
        <ConfirmDialog
          title="تلغي الطلب ده؟"
          confirmLabel="أيوه، الغيه"
          busy={busy}
          error={error}
          onConfirm={() => void cancel()}
          onCancel={() => setCancelling(null)}
        >
          {cancelling.reason_ar}، الطلب <bdi dir="ltr">{cancelling.code}</bdi>. محدش من المبيعات هيكلمك بخصوصه.
        </ConfirmDialog>
      )}
    </section>
  )
}
