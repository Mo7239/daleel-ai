// One customer, everything the team needs before calling them: who they are, the stage (moved by hand too; اشترى and
// مش مهتم need a reason), who they're with, the reminders about them, notes, what they want and liked, their viewings,
// requests and chats, and a timeline of all of it. "احجزله معاينة" books with the site's calendar. Opening the page
// is logged. Admins also get "امسح بيانات العميل" (?erase=1 opens it — the deletion request links here).
import { useCallback, useEffect, useMemo, useState } from 'react'
import { Link, useLocation, useNavigate, useParams, useSearchParams } from 'react-router'

import { Alert } from '@/components/ui/Alert'
import { Button } from '@/components/ui/Button'
import { Icon } from '@/components/ui/Icon'
import {
  customersApi,
  isApiError,
  remindersApi,
  STAGE_AR,
  STAGES,
  type Assignee,
  type ChatLine,
  type CustomerDetail,
  type LeadStage,
  type Reminder,
} from '@/lib/api'
import { cx } from '@/lib/cx'

import { Badge, Box } from '../requests/bits'
import { ReminderDialog } from '../reminders/ReminderDialog'
import { announce } from '../reminders/events'
import { ReminderItem } from '../reminders/ReminderItem'
import { ScoreBox } from '../leads/ScoreBox'
import { useStaffSession } from '../useStaffSession'
import { BookDialog, ChatDialog, StageDialog } from './dialogs'
import { EraseDialog } from './EraseDialog'

const FAILED = 'مقدرناش نكمل دلوقتي. جرّب تاني.'
const WHO_DOT = { customer: 'bg-cream/60', daleel: 'bg-bronze', team: 'bg-ok', system: 'bg-faint' }

type Dialog = { kind: 'stage'; stage: LeadStage } | { kind: 'book' } | { kind: 'reminder'; next?: boolean } | { kind: 'chat'; id: string; title: string }

export function CustomerPage() {
  const { id = '' } = useParams()
  const back = (useLocation().state as { back?: string } | null)?.back ?? ''
  const { me, auth } = useStaffSession()
  const navigate = useNavigate()
  const [params, setParams] = useSearchParams()
  const erasing = me?.role === 'admin' && params.get('erase') === '1' // "امسح بيانات العميل" (from the button or a deletion request)
  const api = useMemo(() => customersApi(auth.client), [auth.client])
  const reminders = useMemo(() => remindersApi(auth.client), [auth.client])
  const [c, setC] = useState<CustomerDetail | null>(null)
  const [team, setTeam] = useState<Assignee[]>([])
  const [error, setError] = useState<string | null>(null)
  const [notice, setNotice] = useState<string | null>(null)
  const [busy, setBusy] = useState(false)
  const [dialog, setDialog] = useState<Dialog | null>(null)
  const [dialogError, setDialogError] = useState<string | null>(null)
  const [chat, setChat] = useState<ChatLine[] | null>(null)
  const [note, setNote] = useState('')
  const [tick, setTick] = useState(0)

  useEffect(() => {
    const ctrl = new AbortController()
    api
      .detail(id, ctrl.signal)
      .then((d) => (setC(d), setError(null)))
      .catch((e: unknown) => !ctrl.signal.aborted && setError(isApiError(e) ? e.message : FAILED))
    return () => ctrl.abort()
  }, [api, id, tick])
  useEffect(() => {
    api.assignees().then(setTeam).catch(() => {})
  }, [api])
  const reload = useCallback(() => setTick((n) => n + 1), [])

  /** Run a change whose answer is the customer as they now are. */
  const act = async (run: () => Promise<CustomerDetail>, inDialog = false) => {
    setBusy(true)
    setError(null)
    setDialogError(null)
    try {
      setC(await run())
      setDialog(null)
      return true
    } catch (e) {
      const msg = isApiError(e) ? e.message : FAILED
      if (inDialog) setDialogError(msg)
      else setError(msg)
      return false
    } finally {
      setBusy(false)
    }
  }
  const open = (d: Dialog) => (setDialogError(null), setDialog(d))

  if (!c) {
    return (
      <div className="mx-auto max-w-[1300px]">
        <Link to={`/customers${back}`} className="text-sm text-muted hover:text-cream">
          العملاء
        </Link>
        <div className="mt-6 rounded-2xl border border-line bg-card p-8 text-center text-muted">{error ? <Alert>{error}</Alert> : 'بنجيب العميل…'}</div>
      </div>
    )
  }

  const onStage = (stage: LeadStage) => {
    if (stage === c.stage) return
    if (stage === 'won' || stage === 'lost') open({ kind: 'stage', stage })
    else void act(() => api.setStage(c.id, stage))
  }
  const addReminder = async (dueAt: string, text: string) => {
    setBusy(true)
    setDialogError(null)
    try {
      await reminders.add({ due_at: dueAt, note: text, customer_id: c.id })
      setDialog(null)
      announce()
      reload()
    } catch (e) {
      setDialogError(isApiError(e) ? e.message : FAILED)
    } finally {
      setBusy(false)
    }
  }
  const reminderChanged = (r: Reminder) => {
    reload()
    if (r.status === 'done') open({ kind: 'reminder', next: true }) // "خلصت" → the next follow-up straight away
  }
  const openChat = (chatId: string, title: string) => {
    setChat(null)
    open({ kind: 'chat', id: chatId, title })
    api.chat(c.id, chatId).then((x) => setChat(x.lines)).catch(() => setChat([]))
  }
  const units = [...new Set(c.liked)]

  return (
    <div className="mx-auto max-w-[1300px]">
      <Link to={`/customers${back}`} className="inline-flex items-center gap-1 text-sm text-muted hover:text-cream">
        <Icon name="chevronStart" size={15} />
        العملاء
      </Link>

      <header className="mt-3 rounded-2xl border border-line bg-card p-5 sm:p-6">
        <div className="flex flex-wrap items-start justify-between gap-5">
          <div className="min-w-0">
            <div className="flex flex-wrap items-center gap-2">
              <h1 className="font-kufi text-[26px] font-bold">{c.full_name}</h1>
              {c.hot && <Badge tone="warn">مهتم جدًا</Badge>}
              {c.no_shows > 0 && <Badge tone="late">{c.no_shows === 1 ? 'محضرش مرة' : `محضرش ${c.no_shows} مرات`}</Badge>}
            </div>
            {c.hot && c.hot_why && <p className="mt-1.5 text-[13px] text-warn">مهتم جدًا لأنه: {c.hot_why}</p>}
            <p className="mt-2 flex flex-wrap gap-x-4 gap-y-1 text-sm text-soft">
              {c.phone && (
                <a href={`tel:${c.phone}`} className="hover:text-bronze">
                  <bdi dir="ltr">{c.phone}</bdi>
                </a>
              )}
              {c.email && <bdi dir="ltr">{c.email}</bdi>}
            </p>
            <p className="mt-1 text-[13px] text-muted">
              سجّل {c.joined_ar} · {c.marketing_ar}
            </p>
          </div>
          <div className="flex flex-wrap items-center gap-2">
            <Button fit variant="secondary" onClick={() => open({ kind: 'reminder' })}>
              <Icon name="calendar" size={16} />
              تذكير
            </Button>
            <Button fit onClick={() => open({ kind: 'book' })}>
              احجزله معاينة
            </Button>
            {me?.role === 'admin' && (
              <Button fit variant="danger" onClick={() => setParams({ erase: '1' }, { replace: true, state: { back } })}>
                امسح بيانات العميل
              </Button>
            )}
          </div>
        </div>
        <div className="mt-5 grid gap-3 border-t border-line pt-4 sm:grid-cols-2 lg:max-w-[640px]">
          <label className="text-[12.5px] text-muted">
            المرحلة
            <select value={c.stage} disabled={busy} onChange={(e) => onStage(e.target.value as LeadStage)} className="mt-1.5 h-10 w-full rounded-xl border border-line-strong bg-ink/40 px-3 text-sm text-cream outline-none">
              {STAGES.map((s) => (
                <option key={s} value={s}>
                  {STAGE_AR[s]}
                </option>
              ))}
            </select>
          </label>
          <label className="text-[12.5px] text-muted">
            مع مين
            <select value={c.owner?.id ?? ''} disabled={busy} onChange={(e) => void act(() => api.setOwner(c.id, e.target.value || null))} className="mt-1.5 h-10 w-full rounded-xl border border-line-strong bg-ink/40 px-3 text-sm text-cream outline-none">
              <option value="">محدش</option>
              {c.owner && !team.some((t) => t.id === c.owner?.id) && <option value={c.owner.id}>{c.owner.full_name}</option>}
              {team.map((t) => (
                <option key={t.id} value={t.id}>
                  {t.full_name}
                </option>
              ))}
            </select>
          </label>
        </div>
      </header>
      {error && <Alert className="mt-4">{error}</Alert>}
      {notice && (
        <div role="status" className="mt-4 rounded-xl border border-ok/35 bg-ok/8 px-4 py-3 text-sm text-soft">
          {notice}
        </div>
      )}

      <div className="mt-5 grid gap-5 lg:grid-cols-[minmax(0,1fr)_360px]">
        <div className="flex flex-col gap-5">
          <section aria-label="المتابعات" className="rounded-2xl border border-bronze/25 bg-bronze/4 p-4 sm:p-5">
            <div className="flex items-center justify-between">
              <h2 className="font-semibold">المتابعات الجاية</h2>
              <button type="button" onClick={() => open({ kind: 'reminder' })} className="cursor-pointer text-sm text-bronze hover:underline">
                ضيف
              </button>
            </div>
            {c.reminders.length === 0 ? (
              <p className="mt-2 text-sm text-muted">مفيش متابعة متحطة للعميل ده.</p>
            ) : (
              <ul className="mt-3 flex flex-col gap-2.5">
                {c.reminders.map((r) => (
                  <ReminderItem key={r.id} reminder={r} api={reminders} showCustomer={false} onChanged={reminderChanged} />
                ))}
              </ul>
            )}
          </section>

          <section aria-label="ملاحظات الفريق" className="rounded-2xl border border-line bg-card p-4 sm:p-5">
            <h2 className="font-semibold">ملاحظات الفريق</h2>
            <form onSubmit={(e) => (e.preventDefault(), note.trim().length >= 2 && void act(() => api.addNote(c.id, note.trim())).then((ok) => ok && setNote('')))} className="mt-3 flex gap-2">
              <label htmlFor="note" className="sr-only">
                ملاحظة
              </label>
              <input id="note" value={note} maxLength={2000} onChange={(e) => setNote(e.target.value)} placeholder="مثلًا: بيفضّل نكلمه بعد 5" className="h-10 min-w-0 flex-1 rounded-xl border border-line-strong bg-ink/40 px-3 text-sm outline-none focus:border-bronze/60" />
              <Button type="submit" fit variant="secondary" disabled={busy || note.trim().length < 2}>
                ضيف
              </Button>
            </form>
            {c.notes.length > 0 && (
              <ul className="mt-3 flex flex-col gap-2">
                {c.notes.map((n, i) => (
                  <li key={i} className="rounded-xl bg-cream/4 px-3.5 py-2.5 text-sm">
                    <p className="leading-6 whitespace-pre-line">{n.body}</p>
                    <p className="mt-1 text-[12px] text-faint">
                      {n.author} · {n.at_ar}
                    </p>
                  </li>
                ))}
              </ul>
            )}
          </section>

          <section aria-label="اللي حصل" className="rounded-2xl border border-line bg-card p-4 sm:p-5">
            <h2 className="font-semibold">اللي حصل</h2>
            {c.timeline.length === 0 ? (
              <p className="mt-2 text-sm text-muted">لسه مفيش حاجة.</p>
            ) : (
              <ol className="relative mt-4 flex flex-col gap-4 border-s border-line ps-5">
                {c.timeline.map((t, i) => (
                  <li key={i} className="relative">
                    <span className={cx('absolute -start-[25px] top-1.5 size-2.5 rounded-full ring-4 ring-card', WHO_DOT[t.who])} />
                    <p className="text-[14px] leading-6">{t.text}</p>
                    <p className="text-[12px] text-faint">{t.at_ar}</p>
                  </li>
                ))}
              </ol>
            )}
          </section>
        </div>

        <aside className="flex flex-col gap-4">
          <ScoreBox customerId={c.id} name={c.full_name} />
          <Box title="بيدوّر على">
            {c.wants.length ? (
              <ul className="flex flex-wrap gap-1.5 text-[13px]">
                {c.wants.map((w) => (
                  <li key={w} className="rounded-lg bg-cream/6 px-2.5 py-1">
                    {w}
                  </li>
                ))}
              </ul>
            ) : (
              <p className="text-sm text-muted">لسه مقالش.</p>
            )}
          </Box>
          <Box title="الوحدات">
            <p className="text-[12.5px] text-muted">عجبته</p>
            <p className="mt-1 flex flex-wrap gap-1.5 text-[13px]">
              {c.liked.length ? (
                units.map((u) => (
                  <bdi key={u} dir="ltr" className="rounded-md bg-ok/12 px-2 py-0.5 text-ok">
                    {u}
                  </bdi>
                ))
              ) : (
                <span className="text-faint">لسه مفيش</span>
              )}
            </p>
            {c.rejected.length > 0 && (
              <>
                <p className="mt-3 text-[12.5px] text-muted">رفضها</p>
                <ul className="mt-1 flex flex-col gap-1 text-[13px]">
                  {c.rejected.map((r) => (
                    <li key={r.code}>
                      <bdi dir="ltr">{r.code}</bdi> <span className="text-muted">· {r.reason_ar}</span>
                    </li>
                  ))}
                </ul>
              </>
            )}
          </Box>
          <Box title="المعاينات">
            {c.viewings.length ? (
              <ul className="flex flex-col gap-2 text-[13px]">
                {c.viewings.map((v) => (
                  <li key={v.code} className="flex items-center justify-between gap-2">
                    <span>
                      <bdi dir="ltr">{v.unit_code}</bdi> <span className="text-muted">· {v.when_ar}</span>
                    </span>
                    <Badge tone={v.status_ar === 'حضر' ? 'ok' : v.status_ar === 'محضرش' ? 'late' : 'plain'}>{v.status_ar}</Badge>
                  </li>
                ))}
              </ul>
            ) : (
              <p className="text-sm text-muted">مفيش معاينات.</p>
            )}
          </Box>
          <Box title="الطلبات">
            {c.requests.length ? (
              <ul className="flex flex-col gap-2 text-[13px]">
                {c.requests.map((r) => (
                  <li key={r.code}>
                    <Link to={`/requests/${r.code}`} className="flex items-center justify-between gap-2 hover:text-bronze">
                      <span>{r.reason_ar}</span>
                      <span className="text-[12px] text-muted">{r.outcome_ar ?? (r.status === 'open' ? 'مستني حد' : r.status === 'assigned' ? 'مع حد' : r.created_ar)}</span>
                    </Link>
                  </li>
                ))}
              </ul>
            ) : (
              <p className="text-sm text-muted">مفيش طلبات.</p>
            )}
          </Box>
          <Box title="كلم دليل">
            {c.chats.length ? (
              <ul className="flex flex-col gap-2">
                {c.chats.map((ch) => (
                  <li key={ch.id}>
                    <button type="button" onClick={() => openChat(ch.id, `محادثة ${ch.started_ar}`)} className="w-full cursor-pointer rounded-xl bg-cream/4 px-3 py-2.5 text-start hover:bg-cream/8">
                      <span className="line-clamp-1 text-[13.5px]">{ch.preview}</span>
                      <span className="mt-0.5 block text-[11.5px] text-faint">
                        {ch.started_ar} · {ch.messages} رسالة
                      </span>
                    </button>
                  </li>
                ))}
              </ul>
            ) : (
              <p className="text-sm text-muted">لسه مكلمش دليل.</p>
            )}
          </Box>
        </aside>
      </div>

      {dialog?.kind === 'stage' && (
        <StageDialog stage={dialog.stage} busy={busy} error={dialogError} onClose={() => setDialog(null)} onSave={(reason) => void act(() => api.setStage(c.id, dialog.stage, reason), true)} />
      )}
      {dialog?.kind === 'reminder' && (
        <ReminderDialog
          title={dialog.next ? 'تحط المتابعة الجاية؟' : 'تذكير جديد'}
          withNote
          customerName={c.full_name}
          busy={busy}
          error={dialogError}
          onClose={() => setDialog(null)}
          onSave={(due, text) => void addReminder(due, text)}
        />
      )}
      {dialog?.kind === 'book' && (
        <BookDialog
          customerId={c.id}
          name={c.full_name}
          units={units}
          api={api}
          onClose={() => setDialog(null)}
          onBooked={(reply) => {
            setDialog(null)
            setNotice(`اتحجزت معاينة ${reply.viewing?.unit_code ?? ''} ${reply.viewing?.when_ar ?? ''}، واتبعتله إيميل التأكيد.`)
            reload()
          }}
        />
      )}
      {dialog?.kind === 'chat' && <ChatDialog title={dialog.title} lines={chat} onClose={() => setDialog(null)} />}
      {erasing && (
        <EraseDialog
          customerId={c.id}
          onClose={() => setParams({}, { replace: true, state: { back } })}
          onDone={() => void navigate(`/customers${back}`, { replace: true })}
        />
      )}
    </div>
  )
}
