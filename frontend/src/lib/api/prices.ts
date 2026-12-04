// The team dashboard's "الأسعار" (/api/v1/staff/prices). Shapes mirror backend services/price_desk.py.
import type { ApiClient } from './client'

export type PriceBoardView = 'all' | 'expiring' | 'pending' | 'unpriced' | 'conflict'
export type PriceMethod = 'percent' | 'fixed' | 'renew' | 'new_unit'
export type PriceRequestStatus = 'pending' | 'approved' | 'rejected' | 'cancelled' | 'stale'

/** Output: one unit on the board. `price_ar` is "9,125,000", "بيتحدّث" or "لسه مالهاش سعر". */
export type PriceBoardRow = {
  code: string
  type_ar: string
  building: string
  area_m2: number
  price: number | null
  price_ar: string
  per_m2_ar: string | null
  until_ar: string | null // "31 ديسمبر 2026"; null when open-ended or no price
  open_ended: boolean
  expiring: boolean // ends within 30 days
  conflict: boolean // two sources disagree
  listed: boolean // false: just added, hidden until its first price goes live
  pending: { code: string; new_price_ar: string } | null
}

/** One project's board (batch R1): `market` rent → every price on it is a monthly rent (and there's no price per m²). */
export type PriceBoard = {
  project: string
  project_ar: string
  market: 'sale' | 'rent' | 'land'
  rows: PriceBoardRow[]
  total: number
  page: number
  pages: number
  counts: Record<PriceBoardView, number>
}

/** Input of preview() and submit(). `prices` (code → EGP) for "fixed"; `percent` ("5" / "-3") for "percent".
 *  `starts_on` null = today; `valid_until` null = open-ended; `confirmed` = an admin saw the final review. */
export type PriceDraft = {
  method: 'percent' | 'fixed' | 'renew'
  unit_codes?: string[]
  percent?: string | null
  prices?: Record<string, number> | null
  starts_on?: string | null
  valid_until?: string | null
  reason: string
  offers?: Record<string, PriceOfferChoice> // code → what happens to its live offer
  confirmed?: boolean
}

/** What a price change does to a unit's live offer: keep its terms, take the unit out, or a new discount. */
export type PriceOfferChoice = { action: 'keep' | 'drop' | 'replace'; pct?: string | null; price?: number | null }

export type PriceLine = {
  code: string
  type_ar: string
  old: number | null
  old_ar: string
  new: number | null
  new_ar: string
  diff_pct: number | null
  favorites: number
  upcoming: number
  warnings: string[]
  problem: string | null
  offer?: { code: string; discount_ar: string; ends_ar: string | null } | null // the unit's live offer
  offer_choice_ar?: string | null
}

/** Output: the review shown before sending (staff) or publishing (admin). */
export type PriceReview = {
  method: PriceMethod
  method_ar: string
  lines: PriceLine[]
  starts_on: string
  starts_ar: string
  valid_until: string | null
  validity_ar: string
  reason: string
  goes_live_now: boolean
  problems: string[]
  warnings: string[]
}

export type PriceRequestRow = { code: string; summary_ar: string; status: PriceRequestStatus; status_ar: string; requested_by: string; created_ar: string }
export type PriceRequests = { rows: PriceRequestRow[]; total: number; page: number; pages: number; pending: number }

export type PriceRequest = {
  code: string
  method: PriceMethod
  method_ar: string
  summary_ar: string
  status: PriceRequestStatus
  status_ar: string
  reason: string
  starts_ar: string
  validity_ar: string
  requested_by: string
  created_ar: string
  decided_by: string | null
  decided_ar: string | null
  decision_note: string | null
  self_approved: boolean
  version: string | null
  lines: PriceLine[]
  can_decide: boolean
  can_cancel: boolean
}

/** One price a unit had (its page in "الوحدات"). */
export type UnitPriceLine = { price_ar: string; version: string; from_ar: string; until_ar: string; current: boolean; approved_by: string | null }

export function pricesApi(api: ApiClient) {
  const one = (code: string, action = '') => `/staff/prices/requests/${encodeURIComponent(code)}${action}`
  return {
    /** `project`: one project's units (its code); null → the main project. */
    board: (q: { q?: string; building?: string | null; view?: PriceBoardView; page?: number; project?: string | null }, signal?: AbortSignal) => {
      const p = new URLSearchParams({ view: q.view ?? 'all', page: String(q.page ?? 1) })
      if (q.project) p.set('project', q.project)
      if (q.q?.trim()) p.set('q', q.q.trim())
      if (q.building) p.set('building', q.building)
      return api.get<PriceBoard>(`/staff/prices?${p}`, { auth: true, signal })
    },
    counts: (signal?: AbortSignal) => api.get<{ pending: number; expiring: number }>('/staff/prices/counts', { auth: true, signal }),
    preview: (draft: PriceDraft) => api.post<PriceReview>('/staff/prices/preview', draft, { auth: true }),
    submit: (draft: PriceDraft) => api.post<PriceRequest>('/staff/prices/requests', draft, { auth: true }),
    requests: (tab: 'pending' | 'mine' | 'done', page = 1, signal?: AbortSignal) => api.get<PriceRequests>(`/staff/prices/requests?tab=${tab}&page=${page}`, { auth: true, signal }),
    request: (code: string, signal?: AbortSignal) => api.get<PriceRequest>(one(code), { auth: true, signal }),
    approve: (code: string) => api.post<PriceRequest>(one(code, '/approve'), undefined, { auth: true }),
    reject: (code: string, note: string) => api.post<PriceRequest>(one(code, '/reject'), { note }, { auth: true }),
    cancel: (code: string) => api.post<PriceRequest>(one(code, '/cancel'), undefined, { auth: true }),
  }
}

export type PricesApi = ReturnType<typeof pricesApi>
