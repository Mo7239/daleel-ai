// "اسأل دليل": the conversations on the right, the open conversation in the middle, the box at the bottom.
//   /chat              a new conversation: a welcome and four starters (a tap sends it)
//   /chat?unit=A-019   a new conversation about one unit (from the unit page): a chip and the box already started
//   /chat/{id}         an earlier conversation: its last 30 messages, older ones when scrolling to the top
// The first reply of a new conversation moves the address to /chat/{id} (replace, and without restarting the
// conversation on the screen).
//
// A visitor (not signed in) gets the same page without the conversations list, and ONE message: after the answer
// the box becomes "اعمل حساب" (SignUpCard). Signing up or logging in comes back to /chat?claim=1, where that
// conversation moves to the account and opens. /chat/{id} itself still needs an account.
//
// Signed in, "كلّم دليل" opens the voice screen over the conversation (voice/VoiceMode.tsx): what is said there is
// sent like a typed message, so it is all here after closing it.
import { useCallback, useEffect, useLayoutEffect, useMemo, useRef, useState } from 'react'
import { Link, Navigate, useLocation, useNavigate, useParams, useSearchParams } from 'react-router'

import { Turnstile } from '@/components/ui/Turnstile'
import { useCaptcha, type Captcha } from '@/features/auth/useCaptcha'

import { useSession } from '@/app/useSession'
import { Icon } from '@/components/ui/Icon'
import { Logo } from '@/components/ui/Logo'
import { chatApi, type ChatApi, type ChatSource, type ConversationRow, type VoiceStatus } from '@/lib/api'
import { cx } from '@/lib/cx'

import { Composer } from './Composer'
import { claimGuestChat, hasGuestChat, markGuestChat } from './guestClaim'
import { SignUpCard } from './SignUpCard'
import { STARTERS, unitDraft } from './starters'
import { AssistantMessage, CustomerMessage, StatusLine, TurnError } from './Messages'
import { Sidebar } from './Sidebar'
import { useChat } from './useChat'
import { Replay } from './voice/Replay'
import { VoiceMode } from './voice/VoiceMode'

const THINKING = 'دليل بيفكّر…'
const NEAR_EDGE = 120 // px: "at the bottom" (keep following the reply) / "at the top" (load older)
const FULL_HEIGHT = 'h-[calc(100dvh-var(--header-h,73px))]' // the screen under the header (AppShell measures it)
const GUEST = 'guest' // the visitor's conversation: loaded from the cookie, not an id

/** Router state of our own move from /chat to /chat/{new id}: the same conversation, don't restart it. */
type Moved = { created?: boolean } | null

export function ChatPage() {
  const location = useLocation()
  const session = useSession()
  const { id } = useParams()
  if (session.status === 'loading') return <div className={FULL_HEIGHT} />
  if (session.status === 'guest') {
    if (id) return <Navigate to="/login" replace state={{ from: location.pathname + location.search }} />
    return <GuestChat />
  }
  return <SignedInChat />
}

/** A visitor: one message (with the bot check the first time), then "اعمل حساب". */
function GuestChat() {
  const { auth } = useSession()
  const api = useMemo(() => chatApi(auth.client), [auth.client])
  const [params] = useSearchParams()
  const unit = (params.get('unit')?.trim().toUpperCase() ?? null) || null
  const captcha = useCaptcha()
  const token = useRef<string | null>(null)
  useEffect(() => {
    token.current = captcha.token
  })
  const { afterAttempt } = captcha
  const source = useMemo<ChatSource>(
    () => ({
      history: (_id, _before, signal) => api.guestHistory(signal),
      send: (body, signal) => {
        const once = token.current // a token works once: the widget fetches the next one
        afterAttempt()
        return api.guestSend(body.text, once, signal)
      },
    }),
    [api, afterAttempt],
  )
  return (
    <div className={cx('flex', FULL_HEIGHT)}>
      <div className="flex min-w-0 flex-1 flex-col">
        <Conversation source={source} id={GUEST} unit={unit} firstName="" guest={captcha} onCreated={noop} onTurnDone={markGuestChat} />
      </div>
    </div>
  )
}

const noop = () => {}

function SignedInChat() {
  const { auth, customer } = useSession()
  const api = useMemo(() => chatApi(auth.client), [auth.client])
  const { id = null } = useParams()
  const [params] = useSearchParams()
  const location = useLocation()
  const navigate = useNavigate()
  const unit = id ? null : (params.get('unit')?.trim().toUpperCase() ?? null) || null
  const [rows, setRows] = useState<ConversationRow[] | null>(null)
  const [drawer, setDrawer] = useState(false)
  const claimAsked = params.get('claim') === '1' // back from signing up after a visitor's message
  const [claiming, setClaiming] = useState(() => claimAsked || hasGuestChat())

  // a new key = a fresh conversation on the screen; our own move to /chat/{id} keeps the key
  const [view, setView] = useState({ seen: location.key, key: id ?? `new-${location.key}` })
  if (view.seen !== location.key) {
    const moved = (location.state as Moved)?.created === true
    setView({ seen: location.key, key: moved ? view.key : (id ?? `new-${location.key}`) })
  }

  const [listFailed, setListFailed] = useState(false) // the list didn't load: say so, never show it as empty
  const refresh = useCallback(() => {
    api
      .conversations()
      .then((r) => (setRows(r), setListFailed(false)))
      .catch(() => setListFailed(true)) // a list already shown stays; none yet: the sidebar says it failed
  }, [api])
  useEffect(refresh, [refresh])

  // the visitor's conversation in this browser moves to the account, then opens (one request, shared with the header)
  useEffect(() => {
    if (!claiming) return
    let live = true
    void claimGuestChat(api).then((moved) => {
      if (!live) return
      setClaiming(false)
      if (moved) {
        refresh()
        void navigate(`/chat/${moved}`, { replace: true })
      } else if (claimAsked) void navigate('/chat', { replace: true })
    })
    return () => {
      live = false
    }
    // eslint-disable-next-line react-hooks/exhaustive-deps -- once, when the page opens
  }, [])

  const onCreated = useCallback(
    (newId: string) => void navigate(`/chat/${newId}`, { replace: true, state: { created: true } }),
    [navigate],
  )

  const title = rows?.find((r) => r.id === id)?.title ?? 'محادثة جديدة'
  return (
    <div className={cx('flex', FULL_HEIGHT)}>
      <aside className="hidden w-[290px] shrink-0 border-e border-line bg-ink lg:block">
        <Sidebar rows={rows} activeId={id} failed={listFailed && rows === null} onRetry={refresh} />
      </aside>

      {drawer && (
        <div className="fixed inset-0 z-40 lg:hidden" role="dialog" aria-modal aria-label="المحادثات">
          <button type="button" aria-label="اقفل" className="absolute inset-0 bg-black/60" onClick={() => setDrawer(false)} />
          <div className="absolute inset-y-0 start-0 w-[86%] max-w-[320px] border-e border-line bg-ink">
            <Sidebar rows={rows} activeId={id} onNavigate={() => setDrawer(false)} failed={listFailed && rows === null} onRetry={refresh} />
          </div>
        </div>
      )}

      <div className="flex min-w-0 flex-1 flex-col">
        <div className="flex h-12 shrink-0 items-center gap-2 border-b border-line px-3 lg:hidden">
          <button
            type="button"
            onClick={() => setDrawer(true)}
            aria-label="المحادثات"
            className="grid size-9 cursor-pointer place-items-center rounded-lg text-soft hover:bg-cream/8"
          >
            <Icon name="menu" />
          </button>
          <p className="min-w-0 flex-1 truncate text-sm text-soft">{title}</p>
          <Link to="/chat" aria-label="محادثة جديدة" className="grid size-9 place-items-center rounded-lg text-bronze hover:bg-cream/8">
            <Icon name="plus" />
          </Link>
        </div>
        {claiming ? (
          <p role="status" className="grid flex-1 place-items-center text-sm text-faint">
            بننقل محادثتك لحسابك…
          </p>
        ) : (
          <Conversation key={view.key} source={api} voice={api} id={id} unit={unit} firstName={customer?.first_name ?? ''} onCreated={onCreated} onTurnDone={refresh} />
        )}
      </div>
    </div>
  )
}

type ConversationProps = {
  source: ChatSource // the account's chat, or a visitor's
  voice?: ChatApi // signed in: "كلّم دليل" and "اسمعه تاني"
  id: string | null
  unit: string | null // opened from a unit's page
  firstName: string
  guest?: Captcha // a visitor: the bot check before their message, no quick replies, then "اعمل حساب"
  onCreated: (id: string) => void
  onTurnDone: () => void
}

function Conversation({ source, voice, id, unit, firstName, guest, onCreated, onTurnDone }: ConversationProps) {
  const [openedAs] = useState(id) // the address moving to /chat/{new id} must not reload what's on the screen
  const chat = useChat(source, openedAs, { onCreated, onTurnDone })
  const [draft, setDraft] = useState(unit ? unitDraft(unit) : '')
  const scroller = useRef<HTMLDivElement>(null)
  const content = useRef<HTMLDivElement>(null)
  const follow = useRef(true) // the customer is at the bottom: keep the newest text in view
  const keepFromBottom = useRef<number | null>(null) // older messages are being added above: hold the view still
  const remaining = useCountdown(chat.cooldown, chat.endCooldown)
  const [voiceStatus, setVoiceStatus] = useState<VoiceStatus | null>(null)
  const [voiceOpen, setVoiceOpen] = useState(false)

  useEffect(() => {
    if (!voice) return
    const ctrl = new AbortController()
    voice
      .voiceStatus(ctrl.signal)
      .then(setVoiceStatus)
      .catch(() => !ctrl.signal.aborted && setVoiceStatus(null))
    return () => ctrl.abort()
  }, [voice])

  const typing = chat.messages.some((m) => m.typing)
  const locked = chat.busy || typing || remaining > 0 || (guest !== undefined && !guest.ready)
  const answered = chat.messages.some((m) => m.role !== 'customer' && !m.typing)
  const signUp = guest !== undefined && (chat.signUp || answered)
  const lastAssistant = chat.messages.findLastIndex((m) => m.role !== 'customer')
  const last = chat.messages.at(-1)
  const empty = chat.messages.length === 0 && chat.loading === 'idle' && !chat.busy

  const send = (text: string) => {
    follow.current = true
    setDraft('')
    void chat.send(text)
  }

  const openVoice = async () => {
    if (!voice) return
    try {
      setVoiceStatus(await voice.voiceStatus()) // fresh: the voice service may have started or stopped since
    } catch {
      setVoiceStatus(null)
      return
    }
    setVoiceOpen(true)
  }
  const closeVoice = () => {
    follow.current = true // back at the newest messages: what was just said
    setVoiceOpen(false)
  }

  // stay at the bottom while the reply grows (typing, cards appearing), unless the customer scrolled up to read
  useEffect(() => {
    const box = scroller.current
    const inner = content.current
    if (!box || !inner || typeof ResizeObserver === 'undefined') return
    const observer = new ResizeObserver(() => {
      if (keepFromBottom.current !== null) {
        box.scrollTop = box.scrollHeight - keepFromBottom.current
        keepFromBottom.current = null
      } else if (follow.current) box.scrollTop = box.scrollHeight
    })
    observer.observe(inner)
    return () => observer.disconnect()
  }, [])

  useLayoutEffect(() => {
    const box = scroller.current
    if (box && follow.current && keepFromBottom.current === null) box.scrollTop = box.scrollHeight
  }, [chat.messages.length, chat.status, chat.busy])

  const onScroll = () => {
    const box = scroller.current
    if (!box) return
    follow.current = box.scrollHeight - box.scrollTop - box.clientHeight < NEAR_EDGE
    if (box.scrollTop < NEAR_EDGE && chat.hasMore && chat.loading === 'idle') {
      keepFromBottom.current = box.scrollHeight - box.scrollTop
      void chat.loadOlder()
    }
  }

  if (chat.missing) {
    return (
      <main className="grid flex-1 place-items-center px-4 text-center">
        <div>
          <h1 className="font-kufi text-2xl font-bold">المحادثة دي مش موجودة</h1>
          <p className="mt-2 text-muted">ممكن تبدأ محادثة جديدة مع دليل.</p>
          <Link to="/chat" className="mt-5 inline-block rounded-xl border border-line-strong px-5 py-2.5 text-sm hover:bg-cream/8">
            محادثة جديدة
          </Link>
        </div>
      </main>
    )
  }

  return (
    <main className="flex min-h-0 flex-1 flex-col" aria-label="المحادثة">
      <div ref={scroller} onScroll={onScroll} className="min-h-0 flex-1 overflow-y-auto">
        <div ref={content} className="mx-auto w-full max-w-[820px] px-4 pt-4 pb-6 sm:px-6">
          {chat.loading === 'older' && <p className="py-2 text-center text-xs text-faint">بنجيب الرسايل الأقدم…</p>}
          {chat.loading === 'history' && <p className="py-10 text-center text-sm text-faint">بنفتح المحادثة…</p>}
          {chat.loadError && <TurnError message={chat.loadError} onRetry={chat.reload} />}

          {empty && (!openedAs || guest) && <Welcome firstName={firstName} unit={unit} guest={!!guest} locked={locked} onStart={send} />}

          {chat.messages.map((m, i) =>
            m.role === 'customer' ? (
              <CustomerMessage key={m.key} msg={m} onRetry={() => chat.retry(m.key, m.text)} />
            ) : (
              <AssistantMessage
                key={m.key}
                msg={m}
                latest={!guest && i === lastAssistant && i === chat.messages.length - 1}
                locked={locked}
                onQuick={send}
                onTyped={() => chat.typed(m.key)}
                listen={voice && m.spoken ? <Replay api={voice} messageId={Number(m.key)} /> : undefined}
              />
            ),
          )}

          {chat.busy && (chat.status !== null || last?.role === 'customer') && !last?.failed && (
            <StatusLine text={chat.status ?? THINKING} />
          )}
          {chat.turnError && !chat.busy && <TurnError message={chat.turnError.message} onRetry={() => send(chat.turnError!.text)} />}
        </div>
      </div>

      <div className="mx-auto w-full max-w-[820px] shrink-0 px-3 pb-3 sm:px-6 sm:pb-5">
        {unit && (
          <p className="mb-2 inline-flex items-center gap-1.5 rounded-full border border-bronze/35 bg-bronze/8 px-3 py-1 text-[12.5px] text-bronze">
            <Icon name="building" size={14} />
            عن الوحدة <bdi dir="ltr">{unit}</bdi>
          </p>
        )}
        {signUp ? (
          <SignUpCard />
        ) : (
          <>
            <Composer
              value={draft}
              onChange={setDraft}
              onSend={send}
              locked={locked}
              lockReason={remaining > 0 ? `بعت رسايل كتير ورا بعض. تقدر تبعت تاني بعد ${remaining} ثانية.` : null}
              autoFocus
              onVoice={voice ? () => void openVoice() : undefined}
              voiceReady={voiceStatus?.listen === true}
            />
            {guest && <Turnstile {...guest.widget} />}
          </>
        )}
      </div>
      {voice && voiceOpen && voiceStatus && (
        <VoiceMode
          api={voice}
          status={voiceStatus}
          send={(text) => chat.send(text, { voice: true })}
          onSpoken={chat.spoken}
          onClose={closeVoice}
          onShowUnits={closeVoice}
        />
      )}
    </main>
  )
}

type WelcomeProps = { firstName: string; unit: string | null; guest: boolean; locked: boolean; onStart: (t: string) => void }

function Welcome({ firstName, unit, guest, locked, onStart }: WelcomeProps) {
  return (
    <section className="flex flex-col items-center pt-[8vh] text-center">
      <Logo size={64} />
      <h1 className="mt-5 font-kufi text-[26px] leading-tight font-bold sm:text-3xl">
        {firstName ? `أهلًا يا ${firstName}، ` : 'أهلًا، '}أنا دليل
      </h1>
      <p className="mt-2 max-w-md text-[15px] leading-7 text-muted">
        {unit
          ? 'اكتب سؤالك عن الوحدة دي: السعر، خطط السداد، الاستلام، أو احجز معاينة.'
          : 'اسألني عن الوحدات والأسعار وخطط السداد، أو احجز معاينة. بجاوبك من البيانات الرسمية.'}
      </p>
      {guest && (
        <p className="mt-3 rounded-xl border border-line-strong px-3.5 py-1.5 text-[12.5px] leading-5 text-faint">
          تقدر تسأل سؤال واحد من غير حساب، وبعدها تعمل حساب مجاني وتكمّل
        </p>
      )}
      {!unit && (
        <div className="mt-7 grid w-full max-w-[620px] gap-2.5 sm:grid-cols-2">
          {STARTERS.map((s) => (
            <button
              key={s}
              type="button"
              disabled={locked}
              onClick={() => onStart(s)}
              className={cx(
                'cursor-pointer rounded-[14px] border border-line-strong bg-card px-4 py-3.5 text-start text-[14.5px] text-soft transition',
                'hover:border-bronze/45 hover:text-cream disabled:cursor-not-allowed disabled:opacity-55',
              )}
            >
              {s}
            </button>
          ))}
        </div>
      )}
    </section>
  )
}

/** Seconds left of a "too many messages" wait, ticking once a second; calls onEnd at zero. */
function useCountdown(cooldown: { seconds: number } | null, onEnd: () => void): number {
  const [left, setLeft] = useState(cooldown?.seconds ?? 0)
  const [seen, setSeen] = useState(cooldown)
  if (seen !== cooldown) {
    setSeen(cooldown)
    setLeft(cooldown?.seconds ?? 0)
  }
  const end = useRef(onEnd)
  useEffect(() => {
    end.current = onEnd
  })
  const counting = left > 0
  useEffect(() => {
    if (!counting) return
    const timer = setInterval(() => setLeft((n) => Math.max(0, n - 1)), 1000)
    return () => clearInterval(timer)
  }, [counting])
  useEffect(() => {
    if (cooldown && left === 0) end.current()
  }, [cooldown, left])
  return left
}
