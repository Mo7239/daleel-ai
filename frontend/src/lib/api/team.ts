// The admin's "الموظفين" page (/api/v1/staff/team). Shapes mirror backend services/team.py, snake_case as sent.
import type { ApiClient } from './client'
import type { StaffRole } from './types'

/** active · must_change (hasn't chosen a password yet) · locked (too many wrong tries, 15 min) · disabled. */
export type MemberStatus = 'active' | 'must_change' | 'locked' | 'disabled'

/** Output: one row of the team list. */
export type Member = {
  id: string
  full_name: string
  phone: string | null // "01012345678"
  role: StaffRole
  status: MemberStatus
  last_login_at: string | null
  created_at: string
  is_me: boolean // the admin's own row: no disable / delete / new password on it
}

/** Output of add / new password: the temporary password, shown ONCE (the API keeps only its hash). */
export type TemporaryPassword = { member: Member; temporary_password: string }

/** Input: "إضافة موظف". */
export type MemberInput = { full_name: string; phone: string; role: StaffRole }

/** "أداء الفريق": 7d · 30d · month. Mirrors backend services/team_performance.py. */
export type PerfPeriod = '7d' | '30d' | 'month'
export type MemberPerf = {
  id: string
  full_name: string
  role_ar: string
  active: boolean
  claimed: number
  closed: number
  pickup_ar: string | null // the MEDIAN time to take a request
  on_time_pct: number | null
  agreed: number
  outcomes: Record<string, number>
  late: number
  longest_late: { code: string; late_ar: string } | null
  attended: number
  no_show: number
  late_reminders: number // right now, not in the period
  prices_sent: number
  prices_live: number
  offers_sent: number
  offers_live: number
}
export type Performance = {
  period: PerfPeriod
  period_ar: string
  range_ar: string
  totals: { closed: number; pickup_ar: string | null; on_time_pct: number | null; attended: number }
  members: MemberPerf[]
}

export function teamApi(api: ApiClient) {
  const one = (id: string) => `/staff/team/${encodeURIComponent(id)}`
  return {
    members: (signal?: AbortSignal) => api.get<{ members: Member[] }>('/staff/team', { auth: true, signal }),
    add: (input: MemberInput) => api.post<TemporaryPassword>('/staff/team', input, { auth: true }),
    newPassword: (id: string) => api.post<TemporaryPassword>(`${one(id)}/password`, undefined, { auth: true }),
    disable: (id: string) => api.post<Member>(`${one(id)}/disable`, undefined, { auth: true }),
    enable: (id: string) => api.post<Member>(`${one(id)}/enable`, undefined, { auth: true }),
    remove: (id: string) => api.request<void>('DELETE', one(id), { auth: true }),
    performance: (period: PerfPeriod, signal?: AbortSignal) => api.get<Performance>(`/staff/team/performance?period=${period}`, { auth: true, signal }),
  }
}

export type TeamApi = ReturnType<typeof teamApi>
