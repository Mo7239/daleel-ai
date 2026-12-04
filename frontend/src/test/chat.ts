// The chat's fake API for tests: a reply streamed as real server-sent events, and history pages.
import { http, HttpResponse } from 'msw'

import type { ChatMessage, ChatReply, ConversationRow, UnitCard } from '@/lib/api'

import { API } from './server'

export const CONV = '0d6c5b8e-1f2a-4b3c-9d4e-5f6a7b8c9d0e'

export function reply(over: Partial<ChatReply> = {}): ChatReply {
  return {
    conversation_id: CONV,
    message_id: 101,
    text: 'عندنا **وحدتين** مناسبين ليك.',
    cards: [] as UnitCard[],
    suggestions: [],
    awaiting_confirmation: false,
    is_new_conversation: true,
    ...over,
  }
}

export function message(id: number, role: ChatMessage['role'], text: string, over: Partial<ChatMessage> = {}): ChatMessage {
  return { id, role, text, created_at: '2026-11-22T10:00:00Z', cards: [], suggestions: [], awaiting_confirmation: false, ...over }
}

export const ROW: ConversationRow = { id: CONV, title: 'شقة 3 أوض في حدود 5 مليون', last_message_at: '2026-11-22T10:00:00Z' }

/** Input: the events in order, e.g. ['status', {...}], ['reply', {...}]. Output: an SSE response, like the API's. */
export function sse(events: [string, unknown][]) {
  const text = events.map(([event, data]) => `event: ${event}\ndata: ${JSON.stringify(data)}\n\n`).join(': ping\n\n')
  return new HttpResponse(text, { headers: { 'Content-Type': 'text/event-stream' } })
}

/** The send endpoint answering with these events; `seen` collects the bodies sent. */
export function sendAnswers(events: [string, unknown][], seen: unknown[] = []) {
  return http.post(`${API}/chat/messages`, async ({ request }) => {
    seen.push(await request.json())
    const n = seen.length // each reply gets its own message id, like the real API
    return sse(events.map(([e, d]) => (e === 'reply' ? [e, { ...(d as ChatReply), message_id: 100 + n }] : [e, d])))
  })
}

export const listAnswers = (rows: ConversationRow[] = []) =>
  http.get(`${API}/chat/conversations`, () => HttpResponse.json({ conversations: rows }))
