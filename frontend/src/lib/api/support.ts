// الدعم الفني: the customer's chat with the team (/api/v1/support) and the team's shared inbox (/api/v1/staff/support).
// Shapes mirror backend services/support.py.
import type { ApiClient } from './client'

/** Output: one message as the customer sees it (who: the team member's first name; null on theirs). */
export type SupportLine = { id: number; mine: boolean; text: string; at: string; who: string | null }

/** Output of GET /support (with `after`: only the newer messages). */
export type SupportChat = {
  messages: SupportLine[]
  team_seen_id: number | null // their messages up to this one show "اتقرت"
  team_typing: boolean
  open_now: boolean
  hours_ar: string // "من السبت للخميس، من 9 الصبح لـ 6 المسا"
  closed: boolean
}

export function supportApi(api: ApiClient) {
  return {
    chat: (after?: number, signal?: AbortSignal) =>
      api.get<SupportChat>(after === undefined ? '/support' : `/support?after=${after}`, { auth: true, signal }),
    send: (body: string) => api.post<SupportLine>('/support/messages', { body }, { auth: true }),
    unread: (signal?: AbortSignal) => api.get<{ unread: number }>('/support/unread', { auth: true, signal }).then((r) => r.unread),
  }
}

export type SupportApi = ReturnType<typeof supportApi>

export type SupportTab = 'waiting' | 'answered' | 'closed'
export type SupportState = 'new' | 'waiting' | 'answered' | 'closed'

/** Output: one thread in the inbox. */
export type InboxRow = {
  id: string
  customer_id: string
  customer_name: string
  preview: string // the latest message (the team's start with "الفريق: ")
  state: SupportState
  last_staff: string | null // who in the team replied last (first name)
  at: string | null
  waiting_ar: string | null // "6 دقايق" (the waiting tab only)
}

export type Inbox = { tab: SupportTab; rows: InboxRow[]; counts: Record<SupportTab, number> }

/** Output: one message as the team sees it. */
export type DeskLine = { id: number; author: 'customer' | 'staff'; text: string; at: string; staff_name: string | null; mine: boolean }

/** Output of GET /staff/support/{id} (with `after`: only the newer messages). */
export type SupportThread = {
  id: string
  customer: { id: string; full_name: string; phone: string | null; email: string | null; since: string }
  state: SupportState
  messages: DeskLine[]
  last_id: number | null // the newest message: sent back as seen_id
  typing: string[] // OTHER team members typing now (first names)
  customer_seen_id: number | null // the team's replies up to this one were seen
  open_now: boolean
}

export function supportDeskApi(api: ApiClient) {
  const one = (id: string) => `/staff/support/${encodeURIComponent(id)}`
  return {
    inbox: (tab: SupportTab, signal?: AbortSignal) => api.get<Inbox>(`/staff/support?tab=${tab}`, { auth: true, signal }),
    waiting: (signal?: AbortSignal) => api.get<{ waiting: number }>('/staff/support/count', { auth: true, signal }).then((r) => r.waiting),
    thread: (id: string, after?: number, signal?: AbortSignal) =>
      api.get<SupportThread>(after === undefined ? one(id) : `${one(id)}?after=${after}`, { auth: true, signal }),
    reply: (id: string, body: string, seenId: number | null, force = false) =>
      api.post<DeskLine>(`${one(id)}/messages`, { body, seen_id: seenId, force }, { auth: true }),
    typing: (id: string) => api.post<void>(`${one(id)}/typing`, undefined, { auth: true }),
    close: (id: string) => api.post<SupportThread>(`${one(id)}/close`, undefined, { auth: true }),
  }
}

export type SupportDeskApi = ReturnType<typeof supportDeskApi>
