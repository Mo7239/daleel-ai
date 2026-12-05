// One conversation's state and the only ways to change it. The page mounts one per conversation it opens (a new
// key = a fresh start), so this never has to "switch" conversations.
//
//   open          the last 30 messages; older ones on demand (loadOlder)
//   send          the customer's bubble at once → the turn's status lines → the reply, typed out
//                 refused before the turn (busy, too many messages, chat off...) → the bubble says why + "ابعت تاني"
//                 broke midway → an Arabic line + "حاول تاني"
//   new chat      gets its id with the first reply → onCreated(id) (the page moves to /chat/{id}, same component)
//   a visitor     the same, with the visitor's source (one message): a second one → signUp (the page says "اعمل حساب")
//   a 3D tour     send(text, { tour }) beside a unit's tour: the room the customer stands in and where they look go
//                 with the message (batch T1b)
//   voice         send(text, { voice: true }) from the voice screen: the same turn, the bubble labelled "صوت", the
//                 reply shown whole (no typing: it was heard), and the reply itself returned to the voice screen
import { useCallback, useEffect, useRef, useState } from 'react'

import { isApiError, type ChatMessage, type ChatReply, type ChatSend, type ChatSource, type TourSpotIn } from '@/lib/api'

import type { UiMessage } from './Messages'

/** Input: what the page does when a new conversation gets its id, and after every reply (refresh the list). */
type Options = {
  onCreated: (conversationId: string) => void
  onTurnDone: () => void
}

const FAILED = 'مقدرناش نوصل لدليل دلوقتي، جرّب تاني.'

export function useChat(api: ChatSource, initialId: string | null, { onCreated, onTurnDone }: Options) {
  const [messages, setMessages] = useState<UiMessage[]>([])
  const [hasMore, setHasMore] = useState(false)
  const [loading, setLoading] = useState<'idle' | 'history' | 'older'>(initialId ? 'history' : 'idle')
  const [loadError, setLoadError] = useState<string | null>(null)
  const [missing, setMissing] = useState(false)
  const [status, setStatus] = useState<string | null>(null)
  const [busy, setBusy] = useState(false)
  const [turnError, setTurnError] = useState<{ message: string; text: string } | null>(null)
  const [signUp, setSignUp] = useState(false) // a visitor used their one message: only "اعمل حساب" is left
  const [cooldown, setCooldown] = useState<{ seconds: number } | null>(null) // 429: wait this long (a new object each time)
  const conversation = useRef<string | null>(initialId) // where the next message goes
  const stream = useRef<AbortController | null>(null)
  const callbacks = useRef({ onCreated, onTurnDone })
  useEffect(() => {
    callbacks.current = { onCreated, onTurnDone }
  })

  const load = useCallback(
    (signal?: AbortSignal) => {
      if (!initialId) return
      setLoading('history')
      setLoadError(null)
      api
        .history(initialId, undefined, signal)
        .then((page) => {
          setMessages(page.messages.map(fromHistory))
          setHasMore(page.has_more)
          setLoading('idle')
        })
        .catch((e: unknown) => {
          if (signal?.aborted) return
          setLoading('idle')
          if (isApiError(e) && [403, 404, 422].includes(e.status)) setMissing(true)
          else setLoadError(isApiError(e) ? e.message : FAILED)
        })
    },
    [api, initialId],
  )

  useEffect(() => {
    const ctrl = new AbortController()
    if (initialId) {
      api
        .history(initialId, undefined, ctrl.signal)
        .then((page) => {
          setMessages(page.messages.map(fromHistory))
          setHasMore(page.has_more)
          setLoading('idle')
        })
        .catch((e: unknown) => {
          if (ctrl.signal.aborted) return
          setLoading('idle')
          if (isApiError(e) && [403, 404, 422].includes(e.status)) setMissing(true)
          else setLoadError(isApiError(e) ? e.message : FAILED)
        })
    }
    return () => {
      ctrl.abort()
      stream.current?.abort() // leaving: the reply is still saved on the server, the history shows it next time
    }
  }, [api, initialId])

  const send = useCallback(
    async (text: string, { voice = false, tour }: { voice?: boolean; tour?: TourSpotIn } = {}): Promise<ChatReply | null> => {
      if (stream.current) return null
      const key = `local-${crypto.randomUUID()}`
      setMessages((list) => [...list, { key, role: 'customer', text, cards: [], suggestions: [], awaiting: false, voice }])
      setBusy(true)
      setStatus(null)
      setTurnError(null)
      const ctrl = new AbortController()
      stream.current = ctrl
      let answer: ChatReply | null = null
      try {
        const body: ChatSend = { conversation_id: conversation.current, text, ...(voice ? { voice } : {}), ...(tour ? { tour } : {}) }
        for await (const event of api.send(body, ctrl.signal)) {
          if (event.type === 'status') setStatus(event.status.text)
          else if (event.type === 'error') setTurnError({ message: event.message, text })
          else {
            const reply = event.reply
            answer = reply
            const created = conversation.current === null
            conversation.current = reply.conversation_id
            setStatus(null)
            setMessages((list) => [
              ...list,
              {
                key: String(reply.message_id),
                role: 'assistant',
                text: reply.text,
                cards: reply.cards,
                suggestions: reply.suggestions,
                awaiting: reply.awaiting_confirmation,
                typing: !voice,
              },
            ])
            if (created) callbacks.current.onCreated(reply.conversation_id)
            callbacks.current.onTurnDone()
          }
        }
      } catch (e) {
        if (ctrl.signal.aborted) return null
        const message = isApiError(e) ? e.message : FAILED
        if (isApiError(e) && e.status === 429 && e.retryAfterS) setCooldown({ seconds: e.retryAfterS })
        if (isApiError(e, 'sign_up_required')) setSignUp(true)
        setMessages((list) => list.map((m) => (m.key === key ? { ...m, failed: message } : m)))
      } finally {
        if (stream.current === ctrl) {
          stream.current = null
          setBusy(false)
          setStatus(null)
        }
      }
      return answer
    },
    [api],
  )

  /** A refused message: take the bubble back and send the same text again. */
  const retry = useCallback(
    (key: string, text: string) => {
      setMessages((list) => list.filter((m) => m.key !== key))
      void send(text)
    },
    [send],
  )

  /** A reply finished typing: its cards and buttons may show. */
  const typed = useCallback((key: string) => {
    setMessages((list) => list.map((m) => (m.key === key ? { ...m, typing: false } : m)))
  }, [])

  /** That reply's voice was made (the voice screen): "اسمعه تاني" shows under it. */
  const spoken = useCallback((messageId: number) => {
    setMessages((list) => list.map((m) => (m.key === String(messageId) ? { ...m, spoken: true } : m)))
  }, [])

  /** The page before the oldest message we have. Resolves when it's on the screen (or failed quietly). */
  const loadOlder = useCallback(async () => {
    const oldest = messages.find((m) => !m.key.startsWith('local-'))
    if (!conversation.current || !hasMore || loading !== 'idle' || !oldest) return
    setLoading('older')
    try {
      const page = await api.history(conversation.current, Number(oldest.key))
      setMessages((list) => [...page.messages.map(fromHistory), ...list])
      setHasMore(page.has_more)
    } catch {
      // nothing to show: scrolling up again tries again
    } finally {
      setLoading('idle')
    }
  }, [api, hasMore, loading, messages])

  return {
    messages,
    hasMore,
    loading,
    loadError,
    missing,
    status,
    busy,
    turnError,
    cooldown,
    signUp,
    send,
    retry,
    typed,
    spoken,
    loadOlder,
    reload: () => load(),
    endCooldown: () => setCooldown(null),
  }
}

function fromHistory(m: ChatMessage): UiMessage {
  return {
    key: String(m.id),
    role: m.role,
    text: m.text,
    cards: m.cards,
    suggestions: m.suggestions,
    awaiting: m.awaiting_confirmation,
    voice: m.voice === true,
    spoken: m.spoken === true,
  }
}
