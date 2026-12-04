// الدعم الفني: a plain chat with the team, apart from Daleel — one chat per customer that goes on like WhatsApp.
// A team reply comes from "فريق دليل · نور" (the first name only); the customer's messages show "اتبعتت", then
// "اتقرت" once anyone in the team opened the chat; "الفريق بيكتب…" while someone types. Outside working hours the
// message still arrives and the page says when the team answers. Asked again every 4 seconds while the page is open
// (only the newer messages). A visitor signs in first and comes back here.
import { useCallback, useEffect, useLayoutEffect, useMemo, useRef, useState } from 'react'
import { Navigate, useLocation } from 'react-router'

import { useSession } from '@/app/useSession'
import { DayLine, MessageBox, SUPPORT_SEEN, TypingLine } from '@/components/support/MessageBox'
import { cairoDay, clockAr, dayAr } from '@/components/support/time'
import { Alert } from '@/components/ui/Alert'
import { Icon } from '@/components/ui/Icon'
import { isApiError, supportApi, type SupportApi, type SupportChat, type SupportLine } from '@/lib/api'
import { cx } from '@/lib/cx'

const POLL_MS = 4_000
type Meta = Omit<SupportChat, 'messages'>

export function SupportPage() {
  const { status, auth } = useSession()
  const location = useLocation()
  const api = useMemo(() => supportApi(auth.client), [auth.client])
  if (status === 'loading') return <main className="min-h-[60vh]" />
  if (status === 'guest') return <Navigate to="/login" replace state={{ from: location.pathname }} />
  return <Chat api={api} />
}

function Chat({ api }: { api: SupportApi }) {
  const [messages, setMessages] = useState<SupportLine[]>([])
  const [meta, setMeta] = useState<Meta | null>(null)
  const [error, setError] = useState<string | null>(null)
  const [draft, setDraft] = useState('')
  const [sending, setSending] = useState(false)
  const [sendError, setSendError] = useState<string | null>(null)
  const lastId = useRef<number | undefined>(undefined)
  const list = useRef<HTMLDivElement>(null)

  const merge = useCallback((more: SupportLine[]) => {
    if (more.length === 0) return
    setMessages((now) => {
      const known = new Set(now.map((m) => m.id))
      return [...now, ...more.filter((m) => !known.has(m.id))].sort((a, b) => a.id - b.id)
    })
    lastId.current = Math.max(lastId.current ?? 0, ...more.map((m) => m.id))
  }, [])

  useEffect(() => {
    const ctrl = new AbortController()
    const load = () =>
      api
        .chat(lastId.current, ctrl.signal)
        .then(({ messages: more, ...rest }) => {
          merge(more)
          setMeta(rest)
          setError(null)
          window.dispatchEvent(new Event(SUPPORT_SEEN)) // opening it read the team's replies
        })
        .catch((e: unknown) => {
          if (!ctrl.signal.aborted) setError(isApiError(e) ? e.message : 'مقدرناش نجيب المحادثة دلوقتي.')
        })
    void load()
    const timer = setInterval(() => void load(), POLL_MS)
    return () => (ctrl.abort(), clearInterval(timer))
  }, [api, merge])

  useLayoutEffect(() => {
    const el = list.current
    if (el) el.scrollTop = el.scrollHeight
  }, [messages.length, meta?.team_typing])

  const send = async (text: string) => {
    setSending(true)
    setSendError(null)
    try {
      merge([await api.send(text)])
      setDraft('')
      setMeta((m) => (m ? { ...m, closed: false } : m))
    } catch (e) {
      setSendError(isApiError(e) ? e.message : 'رسالتك موصلتش. جرّب تاني.')
    } finally {
      setSending(false)
    }
  }

  const last = messages.at(-1)
  return (
    <main className="mx-auto flex h-[calc(100dvh-var(--header-h,72px))] max-w-[880px] flex-col px-4 sm:px-8">
      <header className="flex flex-wrap items-center gap-x-4 gap-y-2 border-b border-line py-5">
        <span className="grid size-11 shrink-0 place-items-center rounded-xl border border-line-strong text-bronze">
          <Icon name="headset" size={20} />
        </span>
        <div className="min-w-0 flex-1">
          <h1 className="font-kufi text-[22px] font-bold sm:text-[24px]">الدعم الفني</h1>
          <p className="mt-0.5 text-[13px] text-muted">كلّم فريق دليل مباشرة لو عندك مشكلة في الموقع أو حسابك.{meta && ` بنرد ${meta.hours_ar}.`}</p>
        </div>
        {meta && (
          <p className={cx('flex items-center gap-2 text-[13px]', meta.open_now ? 'text-ok-text' : 'text-faint')}>
            <span className={cx('size-2 rounded-full', meta.open_now ? 'bg-ok' : 'bg-graphite')} />
            {meta.open_now ? 'الفريق متاح دلوقتي' : 'الفريق مش متاح دلوقتي'}
          </p>
        )}
      </header>

      <div ref={list} className="flex-1 overflow-y-auto py-5">
        {error && <Alert className="mb-4">{error}</Alert>}
        {!meta && !error && <p className="py-10 text-center text-muted">بنجيب المحادثة…</p>}
        {meta && messages.length === 0 && (
          <div className="mx-auto mt-8 max-w-md rounded-2xl border border-line bg-card px-6 py-8 text-center">
            <p className="font-semibold">اكتب مشكلتك وحد من الفريق هيرد عليك هنا</p>
            <p className="mt-2 text-[13.5px] leading-7 text-muted">
              زي إنك مش عارف تدخل حسابك، أو الكود مش بيوصلك، أو صفحة مش شغالة. أسئلة الوحدات والأسعار دليل يجاوبك عليها في "اسأل دليل".
            </p>
          </div>
        )}
        <ol aria-label="المحادثة" className="flex flex-col gap-3">
          {messages.map((m, i) => {
            const prev = messages[i - 1]
            const newDay = !prev || cairoDay(prev.at) !== cairoDay(m.at)
            const showWho = !m.mine && (newDay || prev?.mine || prev?.who !== m.who)
            return (
              <Line key={m.id} line={m} day={newDay ? dayAr(m.at) : null} showWho={showWho} read={m.mine && (meta?.team_seen_id ?? 0) >= m.id} />
            )
          })}
        </ol>
        {meta?.team_typing && (
          <div className="mt-4">
            <TypingLine text="الفريق بيكتب…" />
          </div>
        )}
        {meta && last?.mine && !meta.open_now && (
          <p className="mx-auto mt-5 max-w-md text-center text-[13px] leading-7 text-faint">
            الفريق مش متاح دلوقتي. رسالتك وصلت، وهنرد عليك {meta.hours_ar}، وهتلاقي الرد هنا.
          </p>
        )}
        {meta?.closed && last && !last.mine && (
          <p className="mx-auto mt-5 max-w-md text-center text-[13px] leading-7 text-faint">
            الفريق قفل المحادثة دي على إن المشكلة اتحلت. لو محتاج حاجة تاني اكتب هنا وهنشوفها.
          </p>
        )}
      </div>

      <div className="pb-5">
        {sendError && <Alert className="mb-3">{sendError}</Alert>}
        <MessageBox value={draft} onChange={setDraft} onSend={(t) => void send(t)} busy={sending || !meta} label="رسالتك للفريق" placeholder="اكتب رسالتك للفريق…" />
      </div>
    </main>
  )
}

function Line({ line, day, showWho, read }: { line: SupportLine; day: string | null; showWho: boolean; read: boolean }) {
  return (
    <>
      {day && <DayLine label={day} />}
      <li className={cx('flex max-w-[85%] flex-col sm:max-w-[70%]', line.mine ? 'items-start self-start' : 'items-end self-end')}>
        {showWho && <span className="mb-1 text-[12px] text-faint">فريق دليل · {line.who}</span>}
        <p
          className={cx(
            'rounded-2xl border px-4 py-2.5 text-[15px] leading-7 break-words whitespace-pre-wrap',
            line.mine ? 'border-line-strong bg-surface' : 'border-bronze/35 bg-bronze/8',
          )}
        >
          {line.text}
        </p>
        <span className="mt-1 text-[11.5px] text-faint">
          {clockAr(line.at)}
          {line.mine && (read ? ' · اتقرت' : ' · اتبعتت')}
        </span>
      </li>
    </>
  )
}
