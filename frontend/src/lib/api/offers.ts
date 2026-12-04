// The team dashboard's "العروض" (/api/v1/staff/offers). Shapes mirror backend services/offer_desk.py.
import type { ApiClient } from './client'

export type OfferKind = 'discount' | 'new_units' | 'price_drop' | 'payment_plan'
export type OfferAudience = 'all' | 'favorites' | 'matching'
export type OfferStatus = 'pending' | 'live' | 'rejected' | 'cancelled' | 'stopped'
export type OffersTab = 'live' | 'pending' | 'done'

/** Input of preview() and submit(). `discount_pct` + `ends_on` for "discount"; `plan_code` for "payment_plan";
 *  `removed`: customer ids taken off the list; `confirmed`: an admin saw the final review. */
export type OfferDraft = {
  kind: OfferKind
  title: string
  unit_codes: string[]
  discount_pct?: string | null
  plan_code?: string | null
  starts_on?: string | null
  ends_on?: string | null
  audience: OfferAudience
  removed?: string[]
  confirmed?: boolean
}

export type OfferLine = { code: string; type_ar: string; price: number | null; offer_price: number | null; price_ar: string; offer_price_ar: string | null; problem: string | null }
export type OfferRecipient = { id: string; name: string; channel: 'email' | 'sms' | 'whatsapp'; channel_ar: string; goes_now: boolean; recent_ar: string | null; removed: boolean }

/** Output: the review — every unit and price, every recipient, and the email exactly as it will arrive. */
export type OfferReview = {
  kind: OfferKind
  kind_ar: string
  title: string
  audience: OfferAudience
  audience_ar: string
  lines: OfferLine[]
  starts_ar: string
  ends_ar: string | null
  discount_ar: string | null
  plan_ar: string | null
  recipients: OfferRecipient[]
  counts: { all: number; email: number; waiting: number; recent: number; removed: number }
  audience_sizes: Record<OfferAudience, number>
  email_subject: string
  email_html: string
  goes_live_now: boolean
  problems: string[]
  warnings: string[]
}

export type OfferRow = { code: string; title: string; kind_ar: string; status: OfferStatus; status_ar: string; summary_ar: string; reach_ar: string; created_ar: string }
export type OffersList = { rows: OfferRow[]; total: number; page: number; pages: number; pending: number }

export type OfferDetail = {
  code: string
  title: string
  kind: OfferKind
  kind_ar: string
  status: OfferStatus
  status_ar: string
  summary_ar: string
  audience_ar: string
  starts_ar: string
  ends_ar: string | null
  lines: OfferLine[]
  stats: Record<'queued' | 'sent' | 'waiting_channel' | 'failed' | 'removed' | 'no_consent' | 'clicked', number>
  requested_by: string
  created_ar: string
  decided_by: string | null
  decided_ar: string | null
  decision_note: string | null
  self_approved: boolean
  stopped_by: string | null
  stopped_ar: string | null
  can_decide: boolean
  can_cancel: boolean
  can_stop: boolean
}

export function offersApi(api: ApiClient) {
  const one = (code: string, action = '') => `/staff/offers/${encodeURIComponent(code)}${action}`
  return {
    list: (tab: OffersTab, page = 1, signal?: AbortSignal) => api.get<OffersList>(`/staff/offers?tab=${tab}&page=${page}`, { auth: true, signal }),
    plans: () => api.get<{ value: string; label: string }[]>('/staff/offers/plans', { auth: true }),
    counts: (signal?: AbortSignal) => api.get<{ pending: number }>('/staff/offers/counts', { auth: true, signal }),
    preview: (draft: OfferDraft, signal?: AbortSignal) => api.post<OfferReview>('/staff/offers/preview', draft, { auth: true, signal }),
    submit: (draft: OfferDraft) => api.post<OfferDetail>('/staff/offers', draft, { auth: true }),
    detail: (code: string, signal?: AbortSignal) => api.get<OfferDetail>(one(code), { auth: true, signal }),
    approve: (code: string) => api.post<OfferDetail>(one(code, '/approve'), undefined, { auth: true }),
    reject: (code: string, note: string) => api.post<OfferDetail>(one(code, '/reject'), { note }, { auth: true }),
    cancel: (code: string) => api.post<OfferDetail>(one(code, '/cancel'), undefined, { auth: true }),
    stop: (code: string) => api.post<OfferDetail>(one(code, '/stop'), undefined, { auth: true }),
  }
}

export type OffersApi = ReturnType<typeof offersApi>
