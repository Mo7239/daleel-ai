// The customer chat. Shapes mirror backend agent/chat.py and api/routes/chat.py.
import type { ApiClient } from './client'
import { isApiError } from './errors'
import { readSse } from './sse'
import type { UnitCard } from './units'

/** A step of the turn ("بدوّرلك على وحدات تناسبك…"), shown while the reply is being prepared. */
export type ChatStatus = { key: string; text: string }

/** The turn's last event: the reply and what goes with it. */
export type ChatReply = {
  conversation_id: string
  message_id: number
  text: string // markdown
  cards: UnitCard[]
  suggestions: string[] // quick replies (tap = send)
  awaiting_confirmation: boolean // "أيوه أكد" / "لأ"
  is_new_conversation: boolean
  spoken?: boolean // its voice was made before ("اسمعه تاني")
}

export type ChatStreamEvent =
  | { type: 'status'; status: ChatStatus }
  | { type: 'reply'; reply: ChatReply }
  | { type: 'error'; code: string; message: string } // the turn broke midway

export type ConversationRow = { id: string; title: string; last_message_at: string | null }

export type ChatMessage = {
  id: number
  role: 'customer' | 'assistant' | 'staff'
  text: string
  created_at: string
  cards: UnitCard[]
  suggestions: string[] // only on the conversation's latest message
  awaiting_confirmation: boolean
  voice?: boolean // a customer message said in the voice screen ("صوت")
  spoken?: boolean // a reply whose voice was made ("اسمعه تاني")
}

export type ChatHistory = { conversation_id: string; messages: ChatMessage[]; has_more: boolean }

/** Where the customer is in a unit's 3D tour while writing (batch T1b): the room they stand in and where they look
 *  (the 360° u, 0..1). Daleel answers "الأوضة دي" and "أروح للمطبخ منين" from there. */
export type TourSpotIn = { unit_code: string; room: string; facing: number }

/** Input of send(): no conversation_id = a new conversation. voice: said in the voice screen (only a label).
 *  tour: sent from a unit's 3D tour. */
export type ChatSend = { conversation_id: string | null; text: string; voice?: boolean; tour?: TourSpotIn }

/** What the voice screen may offer now (GET /chat/voice). */
export type VoiceStatus = { listen: boolean; speak: boolean; max_seconds: number }

/** A reply's voice, made on the server as a job: polled until ready (then fetched) or failed. */
export type SpeechState = 'none' | 'waiting' | 'working' | 'ready' | 'failed'

export function chatApi(api: ApiClient) {
  return {
    conversations: (signal?: AbortSignal) =>
      api.get<{ conversations: ConversationRow[] }>('/chat/conversations', { auth: true, signal }).then((r) => r.conversations),

    history: (conversationId: string, before?: number, signal?: AbortSignal) =>
      api.get<ChatHistory>(
        `/chat/conversations/${encodeURIComponent(conversationId)}/messages${before ? `?before=${before}` : ''}`,
        { auth: true, signal },
      ),

    /** Sends one message and yields the turn's events as they arrive. A refusal before the turn starts (empty text,
     *  busy, too many messages, not your conversation) throws ApiError instead — nothing was streamed. */
    send: (body: ChatSend, signal?: AbortSignal) =>
      turn(api.open('POST', '/chat/messages', { auth: true, body, signal, accept: 'text/event-stream' })),

    // ---- a visitor (not signed in): ONE message, named by an httpOnly cookie the API sets on the first one
    /** The visitor's message; `captcha` = the Turnstile token (needed the first time). A second message →
     *  ApiError 403 "sign_up_required". */
    guestSend: (text: string, captcha: string | null, signal?: AbortSignal) =>
      turn(api.open('POST', '/chat/guest/messages', { body: { text }, captcha, signal, accept: 'text/event-stream' })),

    /** The visitor's conversation (after a reload). No visitor or no message yet → an empty page. */
    guestHistory: (signal?: AbortSignal): Promise<ChatHistory> =>
      api.get<ChatHistory>('/chat/guest', { signal }).catch((e: unknown) => {
        if (isApiError(e) && e.status === 404) return { conversation_id: '', messages: [], has_more: false }
        throw e
      }),

    /** Signed in: the visitor's conversation in this browser moves to the account → its id (null = none). */
    claim: () => api.post<{ conversation_id: string | null }>('/chat/claim', undefined, { auth: true }),

    // ---- talking to Daleel (signed in only)
    voiceStatus: (signal?: AbortSignal) => api.get<VoiceStatus>('/chat/voice', { auth: true, signal }),

    /** A recording (WAV) → what the customer said. Refusals: 422 no_speech / bad file, 429, 503 voice_busy. */
    transcribe: (wav: Blob, signal?: AbortSignal) =>
      api.post<{ text: string; seconds: number }>('/chat/voice/transcribe', wav, { auth: true, signal }),

    /** Start making a reply's voice (ready at once when it was made before). */
    requestSpeech: (messageId: number, signal?: AbortSignal) =>
      api.post<{ message_id: number; state: SpeechState }>(`/chat/messages/${messageId}/speech`, undefined, { auth: true, signal }),

    speech: (messageId: number, signal?: AbortSignal) =>
      api.get<{ message_id: number; state: SpeechState }>(`/chat/messages/${messageId}/speech`, { auth: true, signal }),

    /** The reply's voice, as a blob (it needs the sign-in, so it can't be a plain <audio src>). */
    speechAudio: async (messageId: number, signal?: AbortSignal) =>
      (await api.open('GET', `/chat/messages/${messageId}/speech/audio`, { auth: true, signal, accept: 'audio/wav' })).blob(),
  }
}

/** Input: the opened stream (a refusal already threw). Output: the turn's events as they arrive. */
async function* turn(opened: Promise<Response>): AsyncGenerator<ChatStreamEvent> {
  const response = await opened
  if (!response.body) return
  for await (const { event, data } of readSse(response.body)) {
    if (event === 'status') yield { type: 'status', status: data as ChatStatus }
    else if (event === 'reply') yield { type: 'reply', reply: data as ChatReply }
    else if (event === 'error') {
      const e = data as { code?: string; message_ar?: string }
      yield { type: 'error', code: e.code ?? 'internal', message: e.message_ar ?? 'حصلت مشكلة، جرّب تاني.' }
    }
  }
}

export type ChatApi = ReturnType<typeof chatApi>

/** What a conversation on the screen reads and sends with: the account's chat, or a visitor's. */
export type ChatSource = Pick<ChatApi, 'history' | 'send'>
