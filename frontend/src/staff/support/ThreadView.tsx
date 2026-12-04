// One support chat, as the team sees it: the customer's messages and every team member's replies (full names).
// Asked again every 4 seconds (only the newer messages). Two people at once:
//   typing     while I type, the others see "نور بيكتب دلوقتي…" (told every 3 seconds at most), and I see theirs;
//   replying   my reply carries the newest message on my screen; if someone else replied after it, the server refuses
//              (someone_replied): their reply shows up, my text stays, and I choose "ابعت ردي برضه" or "امسح ردي".
// "اتحلّت، اقفلها" moves it to اتقفلت (the customer writing again opens it).
import { useCallback, useEffect, useLayoutEffect, useRef, useState } from 'react'
import { Link } from 'react-router'

import { DayLine, MessageBox, TypingLine } from '@/components/support/MessageBox'
import { cairoDay, clockAr, dayAr } from '@/components/support/time'
import { Alert } from '@/components/ui/Alert'
import { Icon } from '@/components/ui/Icon'
import { isApiError, type DeskLine, type SupportDeskApi, type SupportThread } from '@/lib/api'
import { cx } from '@/lib/cx'

import { announce } from './events'

const POLL_MS = 4_000
const TYPING_EVERY_MS = 3_000
type Meta = Omit<SupportThread, 'messages'>

type Props = { id: string; api: SupportDeskApi; onChanged: () => void; onBack: () => void }

export function ThreadView({ id, api, onChanged, onBack }: Props) {
  const [messages, setMessages] = useState<DeskLine[]>([])
  const [meta, setMeta] = useState<Meta | null>(null)
  const [error, setError] = useState<string | null>(null)
  const [draft, setDraft] = useState('')
  const [sending, setSending] = useState(false)
  const [sendError, setSendError] = useState<string | null>(null)
  const [conflict, setConflict] = useState<string | null>(null)
  const [closing, setClosing] = useState(false)
  const lastId = useRef<number | undefined>(undefined)
  const typedAt = useRef(0)
  const list = useRef<HTMLDivElement>(null)
  const state = useRef<string | null>(null)

  const take = useCallback(
    ({ messages: more, ...rest }: SupportThread) => {
      if (more.length) {
        setMessages((now) => {
          const known = new Set(now.map((m) => m.id))
          return [...now, ...more.filter((m) => !known.has(m.id))].sort((a, b) => a.id - b.id)
        })
        lastId.current = Math.max(lastId.current ?? 0, ...more.map((m) => m.id))
      }
      setMeta(rest)
      if (state.current !== null && state.current !== rest.state) onChanged()
      state.current = rest.state
    },
    [onChanged],
  )

  const load = useCallback(
    (signal?: AbortSignal) =>
      api
        .thread(id, lastId.current, signal)
        .then((t) => (take(t), setError(null)))
        .catch((e: unknown) => {
          if (!signal?.aborted) setError(isApiError(e) ? e.message : 'مقدرناش نجيب المحادثة.')
        }),
    [api, id, take],
  )

  useEffect(() => {
    const ctrl = new AbortController()
    void load(ctrl.signal)
    const timer = setInterval(() => void load(ctrl.signal), POLL_MS)
    return () => (ctrl.abort(), clearInterval(timer))
  }, [load])

  useLayoutEffect(() => {
    const el = list.current
    if (el) el.scrollTop = el.scrollHeight
  }, [messages.length, meta?.typing.length])

  const type = (text: string) => {
    setDraft(text)
    const now = Date.now()
    if (text.trim() && now - typedAt.current > TYPING_EVERY_MS) {
      typedAt.current = now
      api.typing(id).catch(() => {})
    }
  }

  const send = async (text: string, force = false) => {
    setSending(true)
    setSendError(null)
    try {
      const line = await api.reply(id, text, lastId.current ?? null, force)
      setMessages((now) => (now.some((m) => m.id === line.id) ? now : [...now, line]))
      lastId.current = Math.max(lastId.current ?? 0, line.id)
      setDraft('')
      setConflict(null)
      typedAt.current = 0
      await load()
      onChanged()
      announce()
    } catch (e) {
      if (isApiError(e) && e.code === 'someone_replied') {
        setConflict(e.message)
        await load() // their reply shows up above mine
      } else setSendError(isApiError(e) ? e.message : 'الرد موصلش. جرّب تاني.')
    } finally {
      setSending(false)
    }
  }

  const close = async () => {
    setClosing(true)
    setSendError(null)
    try {
      take(await api.close(id))
      onChanged()
      announce()
    } catch (e) {
      setSendError(isApiError(e) ? e.message : 'مقدرناش نقفل المحادثة. جرّب تاني.')
    } finally {
      setClosing(false)
    }
  }

  if (!meta)
    return (
      <section className="rounded-2xl border border-line bg-card p-6">
        {error ? <Alert>{error}</Alert> : <p className="py-10 text-center text-muted">بنجيب المحادثة…</p>}
      </section>
    )

  const c = meta.customer
  return (
    <section aria-label={`محادثة ${c.full_name}`} className="flex h-[calc(100dvh-120px)] min-h-[480px] flex-col rounded-2xl border border-line bg-card xl:h-[calc(100dvh-250px)]">
      <header className="flex flex-wrap items-center gap-3 border-b border-line p-4 sm:px-5">
        <button type="button" onClick={onBack} aria-label="رجوع للمحادثات" className="grid size-9 cursor-pointer place-items-center rounded-lg border border-line-strong xl:hidden">
          <Icon name="send" size={16} className="rotate-180" />
        </button>
        <span aria-hidden className="grid size-11 shrink-0 place-items-center rounded-full bg-bronze/15 font-semibold text-bronze">
          {c.full_name.trim().charAt(0)}
        </span>
        <div className="min-w-0 flex-1">
          <h2 className="truncate text-lg font-bold">{c.full_name}</h2>
          <p className="mt-0.5 flex flex-wrap gap-x-2 text-[12.5px] text-muted">
            {c.phone && <bdi dir="ltr">{c.phone}</bdi>}
            {c.email && <bdi dir="ltr">{c.email}</bdi>}
            <span>عميل من {dayAr(c.since)}</span>
          </p>
        </div>
        <div className="flex gap-2">
          <Link to={`/customers/${c.id}`} className="flex h-10 items-center gap-2 rounded-xl border border-line-strong px-3.5 text-sm text-soft hover:bg-cream/5">
            <Icon name="user" size={16} />
            صفحة العميل
          </Link>
          {meta.state !== 'closed' ? (
            <button
              type="button"
              onClick={() => void close()}
              disabled={closing}
              className="flex h-10 cursor-pointer items-center gap-2 rounded-xl border border-bronze/45 px-3.5 text-sm text-bronze hover:bg-bronze/8 disabled:opacity-50"
            >
              <Icon name="check" size={16} />
              اتحلّت، اقفلها
            </button>
          ) : (
            <span className="flex h-10 items-center rounded-xl bg-cream/6 px-3.5 text-sm text-muted">اتقفلت</span>
          )}
        </div>
      </header>

      <div ref={list} className="flex-1 overflow-y-auto px-4 py-5 sm:px-5">
        {error && <Alert className="mb-4">{error}</Alert>}
        <ol aria-label="الرسايل" className="flex flex-col gap-3">
          {messages.map((m, i) => {
            const prev = messages[i - 1]
            const newDay = !prev || cairoDay(prev.at) !== cairoDay(m.at)
            const showName = m.author === 'staff' && (newDay || prev?.author !== 'staff' || prev.staff_name !== m.staff_name)
            return <Line key={m.id} line={m} day={newDay ? dayAr(m.at) : null} showName={showName} seen={m.author === 'staff' && (meta.customer_seen_id ?? 0) >= m.id} />
          })}
        </ol>
      </div>

      <div className="flex flex-col gap-3 border-t border-line p-4 sm:px-5">
        {meta.typing.length > 0 && <TypingLine text={`${meta.typing.join(' و')} ${meta.typing.length > 1 ? 'بيكتبوا' : 'بيكتب'} دلوقتي…`} />}
        {conflict && (
          <div role="alert" className="flex flex-wrap items-center gap-3 rounded-xl border border-warn/40 bg-warn/8 px-4 py-3">
            <p className="flex-1 text-sm text-warn-text">{conflict}</p>
            <button type="button" disabled={sending} onClick={() => void send(draft.trim(), true)} className="h-9 cursor-pointer rounded-lg border border-line-strong px-3 text-[13px] text-cream hover:bg-cream/5">
              ابعت ردي برضه
            </button>
            <button type="button" onClick={() => (setDraft(''), setConflict(null))} className="h-9 cursor-pointer rounded-lg border border-line-strong px-3 text-[13px] text-soft hover:bg-cream/5">
              امسح ردي
            </button>
          </div>
        )}
        {sendError && <Alert>{sendError}</Alert>}
        <MessageBox value={draft} onChange={type} onSend={(t) => void send(t)} busy={sending || !!conflict} label="ردك على العميل" placeholder={`اكتب ردك على ${c.full_name.split(' ')[0] ?? ''}…`} />
      </div>
    </section>
  )
}

function Line({ line, day, showName, seen }: { line: DeskLine; day: string | null; showName: boolean; seen: boolean }) {
  const customer = line.author === 'customer'
  return (
    <>
      {day && <DayLine label={day} />}
      <li className={cx('flex max-w-[85%] flex-col sm:max-w-[70%]', customer ? 'items-start self-start' : 'items-end self-end')}>
        {showName && <span className="mb-1 text-[12px] text-faint">{line.mine ? `${line.staff_name} (انت)` : line.staff_name}</span>}
        <p
          className={cx(
            'rounded-2xl border px-4 py-2.5 text-[15px] leading-7 break-words whitespace-pre-wrap',
            customer ? 'border-line-strong bg-surface' : 'border-bronze/35 bg-bronze/8',
          )}
        >
          {line.text}
        </p>
        <span className="mt-1 text-[11.5px] text-faint">
          {clockAr(line.at)}
          {seen && ' · اتقرت'}
        </span>
      </li>
    </>
  )
}
