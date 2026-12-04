// A team member's own reminders, "تذكيراتي" (/api/v1/staff/reminders). Shapes mirror backend services/reminders.py.
import type { ApiClient } from './client'

export type ReminderStatus = 'open' | 'done' | 'cancelled'

/** Output: one reminder. `due_at` is Cairo local time ("2026-11-27T16:00:00+02:00"). */
export type Reminder = {
  id: string
  due_at: string
  due_ar: string // "الجمعة 27 نوفمبر الساعة 4 العصر"
  note: string
  customer_id: string | null
  customer_name: string | null
  status: ReminderStatus
  postponed: number // how many times it was moved
  overdue: boolean
  mine: boolean
  owner: string // who set it
}

/** Output: the first page's "متابعاتك" — late, today, the next 7 days; `due_now` = late + today (the menu badge). */
export type Agenda = { late: Reminder[]; today: Reminder[]; soon: Reminder[]; due_now: number }

/** Output: one month of the calendar (`month` is its 1st, "2026-11-01"). */
export type ReminderMonth = { month: string; reminders: Reminder[] }

/** Input of add(): a Cairo time without an offset ("2026-11-27T16:00"), a short note, maybe a customer. */
export type ReminderIn = { due_at: string; note: string; customer_id?: string | null }

export function remindersApi(api: ApiClient) {
  const one = (id: string, action: string) => `/staff/reminders/${encodeURIComponent(id)}/${action}`
  return {
    agenda: (signal?: AbortSignal) => api.get<Agenda>('/staff/reminders/agenda', { auth: true, signal }),
    month: (month: string, signal?: AbortSignal) => api.get<ReminderMonth>(`/staff/reminders?month=${month}`, { auth: true, signal }),
    add: (body: ReminderIn) => api.post<Reminder>('/staff/reminders', body, { auth: true }),
    postpone: (id: string, due_at: string) => api.post<Reminder>(one(id, 'postpone'), { due_at }, { auth: true }),
    done: (id: string) => api.post<Reminder>(one(id, 'done'), undefined, { auth: true }),
    drop: (id: string) => api.post<Reminder>(one(id, 'drop'), undefined, { auth: true }),
  }
}

export type RemindersApi = ReturnType<typeof remindersApi>
