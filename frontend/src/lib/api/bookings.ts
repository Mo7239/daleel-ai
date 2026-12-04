// Viewings from the unit page (a signed-in customer). Shapes mirror backend services/viewings.py.
import type { ApiClient } from './client'

export type SlotState = 'free' | 'full' | 'unit_taken' | 'yours' | 'too_soon'
export type DayState = 'open' | 'few' | 'full' | 'closed' | 'past'

export type CalendarSlot = {
  starts_at: string // "2026-12-05T13:00:00+02:00" — sent back as is to book it
  label_ar: string // "1 الضهر"
  state: SlotState
  reason_ar: string | null // why it can't be chosen (null when free)
}

export type CalendarDay = {
  day: string // "2026-12-05"
  label_ar: string // "السبت 5 ديسمبر"
  state: DayState
  free_count: number
  slots: CalendarSlot[]
}

/** A viewing the customer holds. */
export type MyViewing = {
  code: string // "B-4K9Q2M"
  unit_code: string
  starts_at: string
  when_ar: string // "السبت 5 ديسمبر الساعة 1 الضهر"
  minutes: number
}

/** Output: GET /units/{code}/availability. */
export type Availability = {
  unit_code: string
  minutes: number
  place_ar: string // "مركز مبيعات دليل، التجمع الخامس، القاهرة الجديدة"
  can_book: boolean
  refusal_ar: string | null
  my_viewing: MyViewing | null
  days: CalendarDay[] // today … the end of the booking window
}

export type BookingResult =
  | 'booked'
  | 'slot_not_offered'
  | 'outside_window'
  | 'slot_full'
  | 'unit_taken'
  | 'customer_busy'
  | 'duplicate_unit'
  | 'too_many_active'
  | 'unit_unavailable'

/** Output: POST /bookings. booked false = a refusal to act on: its message and the nearest free times. */
export type BookingReply = {
  booked: boolean
  result: BookingResult
  message_ar: string
  viewing: MyViewing | null
  alternatives: { starts_at: string; label_ar: string }[]
  replayed: boolean
}

/** Input of book(): `idempotency_key` is made once per booking window, so a retry can't book twice. */
export type BookingRequest = { unit_code: string; starts_at: string; idempotency_key: string }

export function bookingsApi(api: ApiClient) {
  return {
    /** `replacing` = the code of a viewing being moved: its own hour shows as free again. */
    availability: (unitCode: string, signal?: AbortSignal, replacing?: string) =>
      api.get<Availability>(
        `/units/${encodeURIComponent(unitCode)}/availability${replacing ? `?replacing=${encodeURIComponent(replacing)}` : ''}`,
        { auth: true, signal },
      ),
    book: (body: BookingRequest) => api.post<BookingReply>('/bookings', body, { auth: true }),
    /** Move one of the customer's viewings (حجوزاتي): the same answer as book(). */
    reschedule: (code: string, body: Omit<BookingRequest, 'unit_code'>) =>
      api.post<BookingReply>(`/me/viewings/${encodeURIComponent(code)}/reschedule`, body, { auth: true }),
  }
}

export type BookingsApi = ReturnType<typeof bookingsApi>
