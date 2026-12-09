// The team dashboard's "العملاء" (/api/v1/staff/customers). Shapes mirror backend services/customers_desk.py.
import type { Availability, BookingReply } from './bookings'
import type { ApiClient } from './client'
import type { LeadBand } from './leadScore'
import type { Reminder } from './reminders'
import type { Assignee, ChatLine } from './requests'

export type LeadStage = 'new' | 'contacted' | 'qualified' | 'recommended' | 'viewing_booked' | 'negotiation' | 'won' | 'lost'
export type CustomerView = 'all' | 'mine' | 'hot' | 'due_today'

export const STAGE_AR: Record<LeadStage, string> = {
  new: 'جديد',
  contacted: 'اتكلمنا معاه',
  qualified: 'عارف هو عاوز إيه',
  recommended: 'اترشحله وحدات',
  viewing_booked: 'حاجز معاينة',
  negotiation: 'تفاوض',
  won: 'اشترى',
  lost: 'مش مهتم',
}
export const STAGES = Object.keys(STAGE_AR) as LeadStage[]

/** Output: one row of the list. */
export type CustomerRow = {
  id: string
  full_name: string
  phone: string | null
  stage: LeadStage | null // null: never chatted yet
  stage_ar: string
  hot: boolean // an open "مهتم جدًا" request
  hot_why?: string | null // the signals behind it: "حدد الميزانية، سأل عن خطط السداد"
  owner: string | null
  last_ar: string // their latest activity
  viewings: number
  attended: number
  no_show: number
  open_requests: number
  next_reminder_ar: string | null
  score?: number | null // the ML lead score's latest probability (0–1, batch L3), and its band
  band?: LeadBand | null
}

export type CustomersPage = { rows: CustomerRow[]; total: number; page: number; pages: number }

/** Input of search(): the words typed (a name or a phone), the chip, the stage, the page. */
export type CustomerQuery = { q?: string; view?: CustomerView; stage?: LeadStage | null; page?: number }

export type TimelineLine = { at_ar: string; text: string; who: 'customer' | 'daleel' | 'team' | 'system' }

/** Output: one customer's page. */
export type CustomerDetail = {
  id: string
  full_name: string
  phone: string | null
  email: string | null
  joined_ar: string
  marketing_ar: string
  stage: LeadStage
  stage_ar: string
  hot: boolean
  hot_why?: string | null
  owner: { id: string; full_name: string } | null
  wants: string[]
  liked: string[]
  rejected: { code: string; reason_ar: string }[]
  viewings: { code: string; unit_code: string | null; when_ar: string; status_ar: string }[]
  no_shows: number
  requests: { code: string; reason_ar: string; status: string; outcome_ar: string | null; created_ar: string }[]
  chats: { id: string; started_ar: string; last_ar: string; messages: number; preview: string }[]
  notes: { author: string; body: string; at_ar: string }[]
  reminders: Reminder[] // every colleague's open ones about this customer
  timeline: TimelineLine[]
}

/** Input of book(): `idempotency_key` is made once per dialog, so a double click books once. */
export type StaffBooking = { unit_code: string; starts_at: string; idempotency_key: string }

/** Output: what erasing a customer deletes (admins). `confirm_with`: what the admin types — their mobile or email. */
export type ErasePreview = {
  full_name: string
  phone: string | null
  email: string | null
  confirm_with: 'phone' | 'email'
  request_code: string | null
  viewings: { unit_code: string | null; when_ar: string }[]
  open_requests: number
  chats: number
  favorites: number
  email_goes: boolean
}

export function customersApi(api: ApiClient) {
  const one = (id: string) => `/staff/customers/${encodeURIComponent(id)}`
  return {
    search: ({ q = '', view = 'all', stage = null, page = 1 }: CustomerQuery, signal?: AbortSignal) => {
      const p = new URLSearchParams({ view, page: String(page) })
      if (q.trim()) p.set('q', q.trim())
      if (stage) p.set('stage', stage)
      return api.get<CustomersPage>(`/staff/customers?${p}`, { auth: true, signal })
    },
    assignees: () => api.get<{ staff: Assignee[] }>('/staff/customers/assignees', { auth: true }).then((r) => r.staff),
    detail: (id: string, signal?: AbortSignal) => api.get<CustomerDetail>(one(id), { auth: true, signal }),
    chat: (id: string, chatId: string) => api.get<{ id: string; lines: ChatLine[] }>(`${one(id)}/chats/${chatId}`, { auth: true }),
    setStage: (id: string, stage: LeadStage, reason?: string) => api.post<CustomerDetail>(`${one(id)}/stage`, { stage, reason: reason ?? null }, { auth: true }),
    setOwner: (id: string, staffId: string | null) => api.post<CustomerDetail>(`${one(id)}/owner`, { staff_id: staffId }, { auth: true }),
    addNote: (id: string, body: string) => api.post<CustomerDetail>(`${one(id)}/notes`, { body }, { auth: true }),
    availability: (id: string, unit: string) => api.get<Availability>(`${one(id)}/availability/${encodeURIComponent(unit)}`, { auth: true }),
    book: (id: string, body: StaffBooking) => api.post<BookingReply>(`${one(id)}/bookings`, body, { auth: true }),
    erasePreview: (id: string) => api.get<ErasePreview>(`${one(id)}/erase`, { auth: true }),
    /** For good: everything personal goes; the requests and viewings stay as "عميل محذوف". */
    erase: (id: string, confirm: string) => api.post<void>(`${one(id)}/erase`, { confirm }, { auth: true }),
  }
}

export type CustomersApi = ReturnType<typeof customersApi>
