// The team dashboard's "الوحدات" (/api/v1/staff/units). Shapes mirror backend services/units_desk.py.
import type { ApiClient } from './client'
import type { Pin, UnitPlace, UnitPlaceIn } from './places'
import type { UnitPriceLine } from './prices'
import type { Market } from './projects'
import type { TourChoice, UnitTour } from './tours'

export type DeskUnitStatus = 'available' | 'reserved' | 'sold'
export type UnitStatusFilter = 'all' | DeskUnitStatus

/** Output: one row of the list. `price_ar` is "4,250,000", "بيتحدّث" (no price may be said yet) or "—" (not for sale). */
export type DeskUnitRow = {
  code: string
  project: string // its project's code (batch P1)
  project_ar: string
  market: Market // rent: `price_ar` is a monthly rent (batch R1)
  furnishing_ar: string | null // a flat for rent's furnishing ("مفروشة")
  land_use_ar: string | null // a plot's use ("سكني") (batch L1)
  cover: string | null
  type_ar: string
  building: string
  floor: number
  area_m2: number
  view_ar: string
  status: DeskUnitStatus
  status_ar: string
  listed: boolean // false: waiting for its first price (on no page, unknown to Daleel)
  photos: number
  has_video: boolean
  favorites: number
  upcoming: number
  price_ar: string
}

export type DeskUnitsPage = { rows: DeskUnitRow[]; total: number; page: number; pages: number; counts: Record<UnitStatusFilter, number> }

/** Input of search(). */
export type DeskUnitQuery = { q?: string; status?: UnitStatusFilter; building?: string | null; type?: string | null; page?: number; project?: string | null }

export type DeskChoice = { value: string; label: string; bathrooms?: number | null } // a type's: its usual bathrooms

/** Output: what the forms and filters offer, for ONE project. `next_code` is the suggested code of a new unit; a
 *  project with a `prefix` numbers its units itself (RH-001), the first project by building (A-201). */
export type UnitChoices = {
  project: string
  project_ar: string
  market: Market // rent: the form asks for the rental terms, "متاحة من" and a monthly rent
  prefix: string | null
  next_code: string | null
  buildings: { id: string; code: string; phase_ar: string; next_code: string }[]
  types: DeskChoice[]
  views: DeskChoice[]
  finishings: DeskChoice[]
  furnishings: DeskChoice[]
  land_uses: DeskChoice[] // a plot's (batch L1)
  utilities: DeskChoice[]
  papers: DeskChoice[]
  max_photos: number
  max_image_mb: number
  max_video_mb: number
  project_pin?: Pin | null // where a new unit is unless it gets its own pin (batch T1)
  max_tour_mb?: number // one layout's ZIP (batch T3)
}

/** A flat for rent's terms (batch R1). The deposit is an amount set per flat. `null` only while the form is filled. */
export type DeskRent = { deposit_egp: number | null; min_months: number | null; furnishing: string }

/** A plot's facts (batch L1). Decimals travel as strings. `null` only while the form is filled. */
export type DeskLand = {
  land_use: string
  build_ratio_pct: number | null
  floors_above_ground: number | null // "أرضي + 4" → 4
  frontage_m: string
  street_width_m: string
  facades: number // 1 واجهة · 2 ناصية · 3 واجهات · 4
  utilities: string
  papers: string
}

/** The facts that can be corrected (the code and the building never change). Decimals travel as strings.
 *  A flat for rent: `delivery_date` is the day it can be moved into, and `rent` holds its terms (null for sale). */
export type DeskUnitFacts = {
  unit_type_code: string
  floor: number
  area_m2: string
  garden_m2: string
  view: string
  finishing: string
  delivery_date: string // "2027-06-30"
  rent?: DeskRent | null
  land?: DeskLand | null
  bathrooms?: number | null // a flat's own (batch L1); a plot has none
}

export type DeskPhoto = { key: string; card: string; large: string }
export type DeskVideo = { key: string; url: string; seconds?: number | null }
export type DeskViewing = { code: string; customer_id: string | null; customer: string; when_ar: string }

/** Output: one unit's page. */
export type DeskUnit = {
  code: string
  project: string
  project_ar: string
  market: Market
  building_id: string
  building: string
  phase_ar: string
  status: DeskUnitStatus
  status_ar: string
  facts: DeskUnitFacts
  type_ar: string
  photos: DeskPhoto[]
  video: DeskVideo | null
  favorites: number
  viewings: DeskViewing[] // still to come
  price_ar: string
  listed: boolean
  price_request: string | null // the price request waiting for it ("PR-7K2Q")
  prices: UnitPriceLine[] // every price it had, newest first
  history: { text: string; at_ar: string }[]
  place?: UnitPlace // its project's pin or its own (batch T1)
  tour?: UnitTour // its 3D tour: the layout that fits, one chosen by hand, or none (batch T1)
}

/** Input of setMedia() and part of create(): the photos in the site's order (the first is the cover) and the video. */
export type DeskMedia = { photo_keys: string[]; video_key: string }

/** Input of create(): everything at once, its first price included — there are no drafts. The unit is hidden until
 *  the price goes live (an admin's at once, after `confirmed`; a staff member's after an admin approves). */
export type NewUnit = DeskUnitFacts & DeskMedia & { building_id: string; code: string; price_egp: number; price_until: string | null; confirmed?: boolean; place?: UnitPlaceIn | null; tour?: TourChoice | null }

/** Input of setStatus(). Back to available needs `reason`; the customer is optional (written on their page). */
export type StatusChange = { status: DeskUnitStatus; customer_id?: string | null; reason?: string | null }

export function unitsDeskApi(api: ApiClient) {
  const one = (code: string) => `/staff/units/${encodeURIComponent(code)}`
  const file = (f: File) => {
    const form = new FormData()
    form.append('file', f)
    return form
  }
  return {
    search: ({ q = '', status = 'all', building = null, type = null, page = 1, project = null }: DeskUnitQuery, signal?: AbortSignal) => {
      const p = new URLSearchParams({ status, page: String(page) })
      if (project) p.set('project', project)
      if (q.trim()) p.set('q', q.trim())
      if (building) p.set('building', building)
      if (type) p.set('type', type)
      return api.get<DeskUnitsPage>(`/staff/units?${p}`, { auth: true, signal })
    },
    choices: (project: string | null = null) => api.get<UnitChoices>(`/staff/units/choices${project ? `?project=${encodeURIComponent(project)}` : ''}`, { auth: true }),
    detail: (code: string, signal?: AbortSignal) => api.get<DeskUnit>(one(code), { auth: true, signal }),
    uploadPhoto: (f: File) => api.post<DeskPhoto>('/staff/units/media/photos', file(f), { auth: true }),
    uploadVideo: (f: File) => api.post<DeskVideo>('/staff/units/media/videos', file(f), { auth: true }),
    create: (body: NewUnit) => api.post<DeskUnit>('/staff/units', body, { auth: true }),
    update: (code: string, facts: DeskUnitFacts) => api.request<DeskUnit>('PATCH', one(code), { body: facts, auth: true }),
    setMedia: (code: string, media: DeskMedia) => api.request<DeskUnit>('PUT', `${one(code)}/media`, { body: media, auth: true }),
    impact: (code: string, customerId: string | null) =>
      api.get<{ viewings: DeskViewing[] }>(`${one(code)}/impact${customerId ? `?customer_id=${customerId}` : ''}`, { auth: true }),
    setStatus: (code: string, body: StatusChange) => api.post<{ unit: DeskUnit; cancelled: number }>(`${one(code)}/status`, body, { auth: true }),
  }
}

export type UnitsDeskApi = ReturnType<typeof unitsDeskApi>
