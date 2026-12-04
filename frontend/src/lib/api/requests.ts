// The team dashboard's "الطلبات" (/api/v1/staff/requests). Shapes mirror backend services/request_desk.py.
import type { ApiClient } from './client'
import type { TicketStatus } from './me'
import type { StaffRole } from './types'

export type RequestTab = 'waiting' | 'mine' | 'team' | 'closed'
export type HandoffReason =
  | 'hot_lead'
  | 'human_requested'
  | 'complaint'
  | 'discount_request'
  | 'legal_question'
  | 'price_conflict'
  | 'no_source'
  | 'data_deletion'
export type Priority = 'low' | 'normal' | 'high'
export type TicketOutcome = 'agreed' | 'follow_up' | 'not_interested' | 'unreachable'

/** Output: the numbers on the tabs (and the menu badge). stale = waiting more than 2 hours. */
export type RequestCounts = { waiting: number; mine: number; team: number; stale: number }

/** Output: one row of a tab. */
export type QueueItem = {
  code: string
  reason: HandoffReason
  reason_ar: string
  priority: Priority
  status: TicketStatus
  customer_name: string
  created_at: string
  created_ar: string
  overdue: boolean // past the time the customer was promised
  stale: boolean // nobody took it for 2 hours
  assigned_to: string | null
  is_mine: boolean
  outcome_ar: string | null
}

export type Queue = { tab: RequestTab; items: QueueItem[]; counts: RequestCounts }

export type ChatLine = { role: 'customer' | 'assistant' | 'staff'; text: string; at: string; voice?: boolean } // voice: said in the voice screen
export type TeamNote = { id: number; author: string; body: string; at_ar: string; is_mine: boolean }

/** Output: everything about one request. */
export type RequestDetail = {
  code: string
  reason: HandoffReason
  reason_ar: string
  customer_reason_ar: string
  priority: Priority
  status: TicketStatus
  summary_ar: string
  created_ar: string
  due_ar: string
  overdue: boolean
  assigned_to: string | null
  is_mine: boolean
  outcome: TicketOutcome | null
  outcome_ar: string | null
  reply_ar: string | null
  resolved_ar: string | null
  resolved_by: string | null
  can_claim: boolean
  can_release: boolean
  can_resolve: boolean
  can_assign: boolean
  customer: {
    id: string
    full_name: string
    phone: string | null
    email: string | null
    stage: string
    stage_ar: string
    marketing_ar: string
    joined_ar: string
  }
  wants: string[]
  liked: string[]
  rejected: { code: string; reason_ar: string }[]
  viewings: { code: string; unit_code: string | null; when_ar: string; status_ar: string }[]
  conversation: ChatLine[]
  notes: TeamNote[]
}

export type Assignee = { id: string; full_name: string; role: StaffRole }

export function requestsApi(api: ApiClient) {
  const one = (code: string) => `/staff/requests/${encodeURIComponent(code)}`
  return {
    queue: (tab: RequestTab, signal?: AbortSignal) => api.get<Queue>(`/staff/requests?tab=${tab}`, { auth: true, signal }),
    counts: (signal?: AbortSignal) => api.get<RequestCounts>('/staff/requests/counts', { auth: true, signal }),
    assignees: () => api.get<{ staff: Assignee[] }>('/staff/requests/assignees', { auth: true }).then((r) => r.staff),
    detail: (code: string, signal?: AbortSignal) => api.get<RequestDetail>(one(code), { auth: true, signal }),
    claim: (code: string) => api.post<RequestDetail>(`${one(code)}/claim`, undefined, { auth: true }),
    release: (code: string) => api.post<RequestDetail>(`${one(code)}/release`, undefined, { auth: true }),
    assign: (code: string, staffId: string) => api.post<RequestDetail>(`${one(code)}/assign`, { staff_id: staffId }, { auth: true }),
    note: (code: string, body: string) => api.post<RequestDetail>(`${one(code)}/notes`, { body }, { auth: true }),
    resolve: (code: string, outcome: TicketOutcome, reply: string) =>
      api.post<RequestDetail>(`${one(code)}/resolve`, { outcome, reply_ar: reply }, { auth: true }),
  }
}

export type RequestsApi = ReturnType<typeof requestsApi>
