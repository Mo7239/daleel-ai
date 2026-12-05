// "اسأل دليل" beside a unit's 3D tour (batch T1b): a conversation in the page, and every message carries the room the
// customer stands in and where they look — so "الأوضة دي مساحتها كام؟" and "أروح للمطبخ منين؟" are answered from
// there ("الباب اللي على إيدك اليمين…"). Daleel reads the unit's plan with its MCP tools; nothing is worked out here.
// The conversation is a normal one: it continues on "اسأل دليل". A visitor is asked to sign in first.
import { useEffect, useMemo, useRef, useState, type ReactNode, type RefObject } from 'react'
import { Link, useLocation } from 'react-router'

import { useSession } from '@/app/useSession'
import { useTracker } from '@/app/useTracker'
import type { Spot } from '@/components/tour/TourView'
import { Icon } from '@/components/ui/Icon'
import { AssistantMessage, CustomerMessage, StatusLine, TurnError } from '@/features/chat/Messages'
import { Composer } from '@/features/chat/Composer'
import { useChat } from '@/features/chat/useChat'
import { chatApi, type Tour } from '@/lib/api'
import { cx } from '@/lib/cx'

const THINKING = 'دليل بيفكّر…'

type Props = { code: string; tour: Tour; spotRef: RefObject<Spot | null>; roomAr: string | null }

export function TourChat({ code, tour, spotRef, roomAr }: Props) {
  const session = useSession()
  const { pathname } = useLocation()
  if (session.status !== 'signed-in') {
    return (
      <Card roomAr={roomAr}>
        <p className="text-sm leading-6 text-soft">اسأله عن أي أوضة وانت واقف فيها، ويقولك تروح فين منين. محتاج تدخل بحسابك الأول.</p>
        <Link
          to="/login"
          state={{ from: pathname }}
          className="mt-3 flex h-11 items-center justify-center rounded-xl bg-bronze text-[15px] font-semibold text-on-bronze hover:brightness-110"
        >
          ادخل واسأل دليل
        </Link>
      </Card>
    )
  }
  return <Conversation code={code} tour={tour} spotRef={spotRef} roomAr={roomAr} />
}

function Conversation({ code, tour, spotRef, roomAr }: Props) {
  const { auth } = useSession()
  const { track } = useTracker()
  const api = useMemo(() => chatApi(auth.client), [auth.client])
  const [id, setId] = useState<string | null>(null)
  const chat = useChat(api, null, { onCreated: setId, onTurnDone: () => {} })
  const [draft, setDraft] = useState('')
  const list = useRef<HTMLDivElement>(null)
  const locked = chat.busy || chat.cooldown !== null

  const send = (text: string) => {
    setDraft('')
    if (chat.messages.length === 0) track({ kind: 'ask_daleel', unit_code: code, surface: 'unit' })
    const here = spotRef.current
    void chat.send(text, here ? { tour: { unit_code: code, room: here.room, facing: here.facing } } : {})
  }
  // the newest message (and the status line) stays in view while the answer arrives
  useEffect(() => {
    const el = list.current
    if (el) el.scrollTop = el.scrollHeight
  }, [chat.messages, chat.status])
  const [starters] = useState(() => startersFor(tour, tour.start))
  const last = chat.messages.at(-1)
  const lastAssistant = chat.messages.findLastIndex((m) => m.role === 'assistant')

  return (
    <Card roomAr={roomAr}>
      <div ref={list} aria-live="polite" className={cx('flex flex-col overflow-y-auto', chat.messages.length > 0 && 'max-h-[420px] min-h-[160px]')}>
        {chat.messages.length === 0 && (
          <div className="flex flex-wrap gap-1.5">
            {starters.map((s) => (
              <button key={s} type="button" onClick={() => send(s)} className="cursor-pointer rounded-full border border-line-strong px-3 py-1.5 text-[13px] text-cream hover:border-bronze/50 hover:text-bronze">
                {s}
              </button>
            ))}
          </div>
        )}
        {chat.messages.map((m, i) =>
          m.role === 'customer' ? (
            <CustomerMessage key={m.key} msg={m} onRetry={() => chat.retry(m.key, m.text)} />
          ) : (
            <AssistantMessage key={m.key} msg={m} latest={i === lastAssistant && i === chat.messages.length - 1} locked={locked} onQuick={send} onTyped={() => chat.typed(m.key)} />
          ),
        )}
        {chat.busy && (chat.status !== null || last?.role === 'customer') && !last?.failed && <StatusLine text={chat.status ?? THINKING} />}
        {chat.turnError && !chat.busy && <TurnError message={chat.turnError.message} onRetry={() => send(chat.turnError!.text)} />}
      </div>
      <div className="mt-3">
        <Composer value={draft} onChange={setDraft} onSend={send} locked={locked} />
      </div>
      {id && (
        <Link to={`/chat/${id}`} className="mt-2 inline-flex items-center gap-1 text-[12.5px] text-muted hover:text-bronze">
          كمّل في صفحة المحادثة
          <Icon name="chevronEnd" size={13} />
        </Link>
      )}
    </Card>
  )
}

function Card({ roomAr, children }: { roomAr: string | null; children: ReactNode }) {
  return (
    <section aria-label="اسأل دليل عن الوحدة دي" className="rounded-[22px] border border-bronze/35 bg-card p-4">
      <div className="mb-3 flex items-center gap-2.5">
        <span className="grid size-9 shrink-0 place-items-center rounded-full bg-bronze font-kufi font-bold text-on-bronze">د</span>
        <div className="min-w-0">
          <h2 className="font-semibold">اسأل دليل عن الوحدة دي</h2>
          <p className="text-[12.5px] text-muted">{roomAr ? `عارف إنك واقف في ${roomAr}` : 'عارف أوض الشقة ومساحاتها'}</p>
        </div>
      </div>
      {children}
    </section>
  )
}

/** Three questions that show what Daleel knows here: this room, the way to another one, the rooms by size. */
function startersFor(tour: Tour, here: string): string[] {
  const rooms = tour.rooms.filter((r) => !r.outdoor)
  const target = rooms.find((r) => r.kind === 'kitchen' && r.key !== here) ?? rooms.find((r) => r.key !== here)
  return [
    'الأوضة دي مساحتها كام وفيها كام شباك؟',
    ...(target ? [`أروح ${towards(target.name_ar)} منين؟`] : []),
    'رتبلي الأوض من الأكبر للأصغر',
  ]
}

/** "المطبخ" → "للمطبخ", "أوضة النوم" → "لأوضة النوم". */
const towards = (name: string) => (name.startsWith('ال') ? `ل${name.slice(1)}` : `ل${name}`)
