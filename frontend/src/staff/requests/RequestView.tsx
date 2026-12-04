// One request: who the customer is and how to reach them, what they want, Daleel's summary, the whole conversation,
// the team's notes, and the actions — استلم · اقفل · رجّعه · حوّله (admins). Every rule is the API's: the buttons
// follow its can_* answers, and a refusal (someone claimed it first) shows its message and reloads the request.
// A data-deletion request takes admins to the customer's "امسح بيانات العميل" (the erase closes it).
import { useEffect, useState, type FormEvent } from 'react'
import { Link } from 'react-router'

import { Alert } from '@/components/ui/Alert'
import { Button } from '@/components/ui/Button'
import { Icon } from '@/components/ui/Icon'
import { isApiError, type RequestDetail, type RequestsApi } from '@/lib/api'
import { cx } from '@/lib/cx'

import { useStaffSession } from '../useStaffSession'
import { AssignDialog, ResolveDialog } from './dialogs'
import { Badge, Box } from './bits'

type Props = { code: string; api: RequestsApi; onChanged: () => void; onBack: () => void }

const FAILED = 'مقدرناش نكمل دلوقتي. جرّب تاني.'

export function RequestView({ code, api, onChanged, onBack }: Props) {
  const isAdmin = useStaffSession().me?.role === 'admin'
  const [detail, setDetail] = useState<RequestDetail | null>(null)
  const [error, setError] = useState<string | null>(null)
  const [busy, setBusy] = useState(false)
  const [dialog, setDialog] = useState<'resolve' | 'assign' | null>(null)
  const [attempt, setAttempt] = useState(0)

  useEffect(() => {
    const ctrl = new AbortController()
    api
      .detail(code, ctrl.signal)
      .then(setDetail)
      .catch((e: unknown) => !ctrl.signal.aborted && setError(isApiError(e) ? e.message : FAILED))
    return () => ctrl.abort()
  }, [api, code, attempt])

  /** Run an action; the answer is the request as it now is. A refusal: its message, and the request reloaded. */
  const act = async (run: () => Promise<RequestDetail>) => {
    setBusy(true)
    setError(null)
    try {
      setDetail(await run())
      onChanged()
      return true
    } catch (e) {
      setError(isApiError(e) ? e.message : FAILED)
      setAttempt((n) => n + 1)
      onChanged()
      return false
    } finally {
      setBusy(false)
    }
  }

  if (!detail) {
    return <section className="rounded-2xl border border-line bg-card p-8 text-center text-muted">{error ? <Alert>{error}</Alert> : 'بنجيب الطلب…'}</section>
  }
  const d = detail
  const live = d.status === 'open' || d.status === 'assigned'
  return (
    <section aria-label={`الطلب ${d.code}`} className="rounded-2xl border border-line bg-card">
      <header className="flex flex-wrap items-start justify-between gap-4 border-b border-line p-5">
        <div className="min-w-0">
          <button type="button" onClick={onBack} className="mb-3 flex cursor-pointer items-center gap-1 text-sm text-muted hover:text-cream xl:hidden">
            <Icon name="chevronStart" size={15} />
            الطلبات
          </button>
          <div className="flex flex-wrap items-center gap-2 text-[12px]">
            <bdi dir="ltr" className="text-faint">
              {d.code}
            </bdi>
            {d.priority === 'high' && <Badge tone="warn">أولوية عالية</Badge>}
            {d.overdue && <Badge tone="late">متأخر</Badge>}
            {d.status === 'resolved' && <Badge tone="ok">اتقفل</Badge>}
            {d.status === 'cancelled' && <Badge>العميل لغاه</Badge>}
          </div>
          <h2 className="mt-2 text-xl font-semibold">
            {d.reason_ar} · {d.customer.full_name}
          </h2>
          <p className="mt-1 text-[13px] text-muted">
            اتفتح {d.created_ar}
            {live && ` · ${d.due_ar}`}
            {d.assigned_to && live && ` · مع ${d.is_mine ? 'انت' : d.assigned_to}`}
          </p>
        </div>
        <div className="flex flex-wrap gap-2">
          {d.can_claim && (
            <Button fit loading={busy} onClick={() => void act(() => api.claim(d.code))}>
              <Icon name="check" />
              استلم الطلب
            </Button>
          )}
          {d.can_resolve && (
            <Button fit onClick={() => setDialog('resolve')}>
              اقفل الطلب
            </Button>
          )}
          {d.can_release && (
            <Button fit variant="secondary" loading={busy && !d.can_claim} onClick={() => void act(() => api.release(d.code))}>
              رجّعه
            </Button>
          )}
          {d.can_assign && (
            <Button fit variant="secondary" onClick={() => setDialog('assign')}>
              حوّله لموظف
            </Button>
          )}
        </div>
      </header>

      {error && <Alert className="mx-5 mt-5">{error}</Alert>}

      <div className="grid gap-5 p-5 2xl:grid-cols-[minmax(0,1fr)_330px]">
        <div className="min-w-0 space-y-5">
          {d.status === 'resolved' && d.reply_ar && (
            <div className="rounded-xl border border-ok/30 bg-ok/6 p-4">
              <p className="text-[13px] font-medium text-ok">
                {d.outcome_ar} · قفله {d.resolved_by ?? 'موظف'} {d.resolved_ar}
              </p>
              <p className="mt-2 text-sm leading-7 whitespace-pre-line text-soft">{d.reply_ar}</p>
            </div>
          )}

          {d.reason === 'data_deletion' && live && (
            <div className="flex flex-wrap items-center justify-between gap-3 rounded-xl border border-late/30 bg-late/6 p-4 text-sm">
              <p className="text-soft">{isAdmin ? 'العميل طلب يمسح بياناته. المسح بيقفل الطلب ده لوحده.' : 'العميل طلب يمسح بياناته. المسح للأدمن بس.'}</p>
              {isAdmin && (
                <Link to={`/customers/${d.customer.id}?erase=1`} className="inline-flex h-10 items-center rounded-xl border border-late/40 px-4 font-semibold text-late-text hover:bg-late/10">
                  امسح بيانات العميل
                </Link>
              )}
            </div>
          )}

          <div className="rounded-xl border border-bronze/25 bg-bronze/6 p-4">
            <p className="flex items-center gap-2 text-[13px] font-medium text-bronze">
              <Icon name="spark" size={15} />
              ملخص دليل
            </p>
            <p className="mt-2 text-sm leading-7 whitespace-pre-line text-soft">{d.summary_ar}</p>
            <p className="mt-2 text-[12px] text-faint">العميل شايف الطلب ده في طلباته كـ "{d.customer_reason_ar}".</p>
          </div>

          <Conversation detail={d} />
          <Notes detail={d} busy={busy} onAdd={(body) => act(() => api.note(d.code, body))} />
        </div>

        <aside className="space-y-4">
          <Box title="العميل">
            <dl className="space-y-2.5 text-[13.5px]">
              <Line k="الاسم" v={d.customer.full_name} />
              <Line k="الموبايل" v={d.customer.phone ? <bdi dir="ltr" className="text-bronze">{d.customer.phone}</bdi> : '—'} />
              <Line k="الإيميل" v={d.customer.email ? <bdi dir="ltr" className="break-all">{d.customer.email}</bdi> : '—'} />
              <Line k="المرحلة" v={d.customer.stage_ar} />
              <Line k="الرسايل التسويقية" v={d.customer.marketing_ar} />
              <Line k="عميل من" v={d.customer.joined_ar} />
            </dl>
            {d.customer.phone && (
              <a href={`tel:${d.customer.phone}`} className="mt-4 flex h-10 items-center justify-center rounded-xl border border-line-strong text-sm hover:bg-cream/5">
                اتصل بيه
              </a>
            )}
          </Box>
          <Box title="بيدوّر على">
            {d.wants.length === 0 ? (
              <p className="text-[13px] text-muted">مقالش لدليل تفاصيل لسه.</p>
            ) : (
              <div className="flex flex-wrap gap-2 text-[12.5px]">
                {d.wants.map((w) => (
                  <span key={w} className="rounded-full border border-line-strong px-2.5 py-1 text-soft">
                    {w}
                  </span>
                ))}
              </div>
            )}
            {(d.liked.length > 0 || d.rejected.length > 0) && (
              <div className="mt-4 space-y-1.5 text-[13px] text-muted">
                {d.liked.length > 0 && <p>حفظ: {d.liked.join('، ')}</p>}
                {d.rejected.length > 0 && <p>رفض: {d.rejected.map((r) => `${r.code} (${r.reason_ar})`).join('، ')}</p>}
              </div>
            )}
          </Box>
          <Box title="المعاينات">
            {d.viewings.length === 0 ? (
              <p className="text-[13px] text-muted">محجزش معاينات.</p>
            ) : (
              <ul className="space-y-2 text-[13px] text-soft">
                {d.viewings.map((v) => (
                  <li key={v.code}>
                    {v.unit_code ?? '—'} · {v.when_ar} · <span className="text-muted">{v.status_ar}</span>
                  </li>
                ))}
              </ul>
            )}
          </Box>
        </aside>
      </div>

      {dialog === 'resolve' && (
        <ResolveDialog
          code={d.code}
          onClose={() => setDialog(null)}
          onResolve={async (outcome, reply) => {
            if (await act(() => api.resolve(d.code, outcome, reply))) setDialog(null)
          }}
          busy={busy}
          error={error}
        />
      )}
      {dialog === 'assign' && (
        <AssignDialog
          api={api}
          onClose={() => setDialog(null)}
          onAssign={async (staffId) => {
            if (await act(() => api.assign(d.code, staffId))) setDialog(null)
          }}
          busy={busy}
        />
      )}
    </section>
  )
}

function Line({ k, v }: { k: string; v: React.ReactNode }) {
  return (
    <div className="flex items-start justify-between gap-3">
      <dt className="shrink-0 text-muted">{k}</dt>
      <dd className="text-end">{v}</dd>
    </div>
  )
}

function Conversation({ detail }: { detail: RequestDetail }) {
  const first = detail.customer.full_name.split(' ')[0]
  return (
    <section>
      <h3 className="mb-3 text-sm font-semibold">المحادثة مع دليل</h3>
      {detail.conversation.length === 0 ? (
        <p className="rounded-xl border border-line p-4 text-[13px] text-muted">مفيش رسايل.</p>
      ) : (
        <ol className="max-h-[560px] space-y-3 overflow-y-auto rounded-xl border border-line bg-ink/40 p-4">
          {detail.conversation.map((m, i) => (
            <li
              key={i}
              className={cx(
                'max-w-[85%] rounded-2xl px-4 py-2.5 text-[13.5px] leading-6 whitespace-pre-line',
                m.role === 'customer' ? 'ms-auto rounded-se-sm bg-bronze/12 text-cream' : 'me-auto rounded-ss-sm border border-line bg-surface text-soft',
              )}
            >
              <span className="mb-0.5 block text-[11px] text-faint">
                {m.role === 'customer' ? first : m.role === 'staff' ? 'الفريق' : 'دليل'}
                {m.voice && <span className="text-bronze"> (صوت)</span>}
              </span>
              {m.text}
            </li>
          ))}
        </ol>
      )}
    </section>
  )
}

function Notes({ detail, busy, onAdd }: { detail: RequestDetail; busy: boolean; onAdd: (body: string) => Promise<boolean> }) {
  const [body, setBody] = useState('')
  const submit = async (e: FormEvent) => {
    e.preventDefault()
    if (body.trim().length < 2) return
    if (await onAdd(body.trim())) setBody('')
  }
  return (
    <section>
      <h3 className="mb-3 text-sm font-semibold">ملاحظات الفريق</h3>
      <div className="rounded-xl border border-line p-4">
        <p className="text-[13px] text-muted">ملاحظات داخلية للفريق، العميل ودليل مش بيشوفوها.</p>
        {detail.notes.length > 0 && (
          <ul className="mt-3 space-y-2.5">
            {detail.notes.map((n) => (
              <li key={n.id} className="rounded-xl bg-surface px-3.5 py-2.5">
                <p className="text-[12px] text-faint">
                  {n.is_mine ? 'انت' : n.author} · {n.at_ar}
                </p>
                <p className="mt-1 text-sm leading-6 whitespace-pre-line text-soft">{n.body}</p>
              </li>
            ))}
          </ul>
        )}
        <form onSubmit={(e) => void submit(e)} className="mt-3 flex flex-col gap-2.5">
          <label htmlFor="note" className="sr-only">
            ملاحظة جديدة
          </label>
          <textarea
            id="note"
            value={body}
            onChange={(e) => setBody(e.target.value)}
            maxLength={2000}
            rows={3}
            placeholder="اكتب ملاحظة للفريق…"
            className="w-full resize-y rounded-xl border border-line-strong bg-surface px-3.5 py-2.5 text-sm leading-6 outline-none focus:border-bronze/60"
          />
          <Button fit variant="secondary" type="submit" disabled={busy || body.trim().length < 2}>
            أضف ملاحظة
          </Button>
        </form>
      </div>
    </section>
  )
}
