// The team dashboard's "المعاينات" (/api/v1/staff/viewings). Shapes mirror backend services/viewings_board.py.
import type { ApiClient } from './client'

export type DayChip = { day: string; label_ar: string; hint_ar: string | null; closed: boolean; viewings: number }
export type ViewingState = 'booked' | 'attended' | 'no_show'

/** Output: one booked viewing in an hour. */
export type BoardViewing = {
  code: string
  customer_name: string
  phone: string | null
  unit_code: string | null
  state: ViewingState
  cancel_reason_ar: string | null
  can_mark: boolean // started (and not more than 3 days ago)
  can_cancel: boolean // not started yet
}

export type BoardHour = {
  id: string
  starts_at: string
  label_ar: string // "12 الضهر"
  capacity: number
  booked: number
  closed: boolean // the team closed it: no new bookings
  started: boolean
  viewings: BoardViewing[]
}

export type BoardDay = {
  day: string
  label_ar: string
  closed: boolean
  numbers: { total: number; attended: number; no_show: number; pending: number }
  hours: BoardHour[]
}

export type StaffCancelReason = 'no_staff' | 'unit_gone' | 'customer_asked' | 'duplicate' | 'other'

/** `project`: whose sales center (its code); null → the main project. Marking / cancelling / closing go by id. */
export function viewingsBoardApi(api: ApiClient, project: string | null = null) {
  const q = project ? `?project=${encodeURIComponent(project)}` : ''
  return {
    days: (signal?: AbortSignal) => api.get<{ today: string; days: DayChip[] }>(`/staff/viewings${q}`, { auth: true, signal }),
    day: (day: string, signal?: AbortSignal) => api.get<BoardDay>(`/staff/viewings/days/${day}${q}`, { auth: true, signal }),
    mark: (code: string, attended: boolean) =>
      api.post<BoardViewing>(`/staff/viewings/${encodeURIComponent(code)}/attendance`, { attended }, { auth: true }),
    cancel: (code: string, reason: StaffCancelReason) =>
      api.post<BoardViewing>(`/staff/viewings/${encodeURIComponent(code)}/cancel`, { reason }, { auth: true }),
    setClosed: (slotId: string, closed: boolean) =>
      api.post<BoardHour>(`/staff/viewings/hours/${slotId}/${closed ? 'close' : 'open'}`, undefined, { auth: true }),
  }
}

export type ViewingsBoardApi = ReturnType<typeof viewingsBoardApi>
