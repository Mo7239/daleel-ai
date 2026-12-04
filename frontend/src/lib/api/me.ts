// The customer's own pages: حجوزاتي, المفضلة, طلباتي. Shapes mirror backend services/my_viewings.py, favorites.py,
// my_requests.py (and api/routes/me.py).
import type { MyViewing } from './bookings'
import type { ApiClient } from './client'
import type { Customer } from './types'
import type { UnitCard } from './units'

export type BookingStatus = 'booked' | 'cancelled' | 'completed' | 'no_show'

/** One viewing on the bookings page. */
export type ViewingCard = {
  code: string // "B-4K9Q2M"
  unit: UnitCard | null // the unit's card (null if the unit was removed)
  unit_code: string
  starts_at: string // Cairo local, with its offset
  when_ar: string // "السبت 5 ديسمبر الساعة 1 الضهر"
  minutes: number
  place_ar: string
  status: BookingStatus
  status_ar: string // "متأكدة" / "اتلغت" / "خلص ميعادها" ...
  can_cancel: boolean // an upcoming viewing: cancel any time until it starts
  can_change: boolean // move allowed right now (until 2 hours before it)
  change_note_ar: string | null // why it can't be moved any more (less than 2 hours away)
}

/** Output: GET /me/viewings. */
export type MyViewings = { upcoming: ViewingCard[]; past: ViewingCard[]; cutoff_ar: string }

export type TicketStatus = 'open' | 'assigned' | 'resolved' | 'cancelled'

/** One request to the sales team. */
export type RequestCard = {
  code: string // "T-7F3K9Q"
  reason: string
  reason_ar: string // "طلبت تكلم حد من المبيعات"
  status: TicketStatus
  status_ar: string
  created_at: string
  created_ar: string
  due_ar: string | null // "هيتواصل معاك حد من فريق المبيعات قبل ..." (open / with a rep only)
  can_cancel: boolean // only before a rep picked it up
  reply_ar?: string | null // the sales team's answer, once a rep closed it
  replied_ar?: string | null // when they answered
}

/** Output: GET /me/account. */
export type AccountPage = { customer: Customer; deletion: Deletion | null }

/** An open request to delete the customer's data. */
export type Deletion = { code: string; due_ar: string; days: number; already_open: boolean }

export function meApi(api: ApiClient) {
  const code = (c: string) => encodeURIComponent(c)
  return {
    viewings: (signal?: AbortSignal) => api.get<MyViewings>('/me/viewings', { auth: true, signal }),
    cancelViewing: (c: string) =>
      api.post<{ message_ar: string; viewing: MyViewing }>(`/me/viewings/${code(c)}/cancel`, undefined, { auth: true }),

    favorites: (signal?: AbortSignal) =>
      api.get<{ cards: UnitCard[] }>('/me/favorites', { auth: true, signal }).then((r) => r.cards),
    favoriteCodes: (signal?: AbortSignal) =>
      api.get<{ codes: string[] }>('/me/favorites/codes', { auth: true, signal }).then((r) => r.codes),
    addFavorite: (c: string) =>
      api.request<{ codes: string[] }>('PUT', `/me/favorites/${code(c)}`, { auth: true }).then((r) => r.codes),
    removeFavorite: (c: string) =>
      api.request<{ codes: string[] }>('DELETE', `/me/favorites/${code(c)}`, { auth: true }).then((r) => r.codes),

    requests: (signal?: AbortSignal) =>
      api.get<{ requests: RequestCard[] }>('/me/requests', { auth: true, signal }).then((r) => r.requests),
    cancelRequest: (c: string) => api.post<{ message_ar: string }>(`/me/requests/${code(c)}/cancel`, undefined, { auth: true }),

    account: (signal?: AbortSignal) => api.get<AccountPage>('/me/account', { auth: true, signal }),
    updateProfile: (body: { full_name?: string; phone?: string }) =>
      api.request<Customer>('PATCH', '/me/profile', { auth: true, body }),
    changePassword: (current_password: string, new_password: string) =>
      api.post<{ ended: number }>('/me/password', { current_password, new_password }, { auth: true }),
    setMarketingEmail: (email: boolean) =>
      api.request<{ marketing_email: boolean; marketing_whatsapp: boolean }>('PATCH', '/me/marketing', { auth: true, body: { email } }),
    requestDeletion: () => api.post<Deletion>('/me/deletion', undefined, { auth: true }),
  }
}

export type MeApi = ReturnType<typeof meApi>
