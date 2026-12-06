// The units page endpoints (public: browsing comes before signing up). Shapes mirror backend
// services/cards.py (UnitCard) and services/units.py (UnitPage, UnitFilters), snake_case as the API sends them.

import type { MyViewing } from './bookings'
import type { ApiClient } from './client'
import type { PlaceOut } from './places'

export type UnitStatus = 'available' | 'reserved' | 'sold'
/** Which page a unit belongs to (batch R1): "الوحدات" (sale) or "إيجار" (rent, its price a monthly rent). */
export type UnitMarket = 'sale' | 'rent' | 'land'

/** A flat for rent's terms on its card. Its `delivery` is the day it can be moved into ("متاحة من"). */
export type RentTerms = { deposit_egp: number; min_months: number; furnishing: string; furnishing_ar: string }

/** A plot's facts on its card (batch L1). Its price is the total; the pages show the price per m² beside it. */
export type LandTerms = {
  land_use: string
  land_use_ar: string // "سكني"
  build_ratio_pct: number
  floors_above_ground: number // "أرضي + 4"
  frontage_m: number
  street_width_m: number
  facades: number // 2 = ناصية
  utilities: string
  utilities_ar: string // "مرافق كاملة"
  papers: string
  papers_ar: string // "مسجلة"
}
export type UnitSort = 'price_asc' | 'price_desc' | 'area_desc' | 'delivery_asc' | 'for_you' // for_you: signed in

/** Output: one unit card — the SAME card on the units page and under the agent's replies in the chat. */
export type UnitCard = {
  code: string // "B-418"
  type_ar: string // "شقة 3 غرف"
  phase_ar: string // "المرحلة الأولى"
  price_egp: number | null // null = the price may not be said: "تواصل معانا للسعر"
  area_m2: number
  garden_m2: number
  bedrooms: number
  bathrooms: number
  floor: number // 0 = ground
  view_ar: string // "حديقة"
  finishing_ar: string // "تشطيب كامل"
  delivery: string // "2027-06-30"
  status: UnitStatus
  cover_url: string | null // null = no photo yet
  url: string // "/units/B-418"
  ready_now: boolean
  photo_count: number
  was_price_egp?: number | null // a live offer ("العروض"): the price without it, struck through
  offer_pct?: number | null // "خصم 5%"
  offer_ends?: string | null // "2026-12-31": its last day
  // batch R1 (an old saved chat card has none of these: a flat for sale)
  project?: string // "RH"
  project_ar?: string // "ريحانة"
  place_ar?: string // "المنصورة، الدقهلية"
  governorate?: string | null
  market?: UnitMarket
  rent?: RentTerms | null
  land?: LandTerms | null
}

/** Output: one page of the list. */
export type UnitPage = {
  items: UnitCard[]
  total: number // all matches
  page: number // 1-based
  pages: number // 0 when nothing matches
  page_size: number
  reasons?: Record<string, string> // sort=for_you, signed in: unit code → why it is high on this customer's list
}

export type FilterOption = { value: string; label: string; count: number }
export type NumberRange = { min: number; max: number }

/** Output: the filters panel's choices, counted from the available units. */
export type UnitFilters = {
  total: number
  unit_types: FilterOption[]
  phases: FilterOption[]
  finishings: FilterOption[]
  views: FilterOption[]
  price: NumberRange | null
  area: NumberRange | null
  floors: NumberRange | null
  // batch R1: the page's market, and where its units are
  market?: UnitMarket
  governorates?: FilterOption[]
  projects?: ProjectFilterOption[] // `governorate`: to narrow the list when governorates are chosen
  furnishings?: FilterOption[] // rent only
  land_uses?: FilterOption[] // lands only (batch L1)
  utilities?: FilterOption[]
}

export type ProjectFilterOption = FilterOption & { governorate: string }

export type UnitPhoto = { card: string; large: string } // 640 wide / 1600 wide

/** Output: one payment plan (computed by the API's PricingService: the agent quotes the same numbers). */
export type PaymentPlan = {
  code: string // "PP-R3"
  name_ar: string // "استلام فوري على 3 سنوات"
  discount_pct: number // 0 = none
  net_price_egp: number
  down_payment_pct: number
  down_payment_egp: number
  years: number // 0 = cash
  installments_count: number
  installment_egp: number // 0 for cash
  frequency_ar: string // "كل 3 شهور" ("" for cash)
}

/** Output: GET /units/{code} — one unit's page (needs a signed-in customer). */
export type UnitProfile = {
  card: UnitCard // price_egp null: sold/reserved, or the price may not be said now
  price_note_ar: string | null // "السعر بيتحدّث حاليًا"
  building: string
  phase_code: string
  construction_ar: string
  construction_pct: number
  project_ar: string
  location_ar: string
  photos: UnitPhoto[]
  video_url: string | null
  plans: PaymentPlan[] // empty unless available with a price
  similar_url: string // "/units?type=apartment_3br&phase=P1"
  my_viewing: MyViewing | null // this customer's upcoming viewing of this unit
  place?: PlaceOut | null // its pin (its own or its project's); null: not pinned yet (batch T1)
  tour?: TourBrief | null // its 3D tour, when it has one (batch T1)
  model_project?: string | null // its project's code when the project has a 3D model (batch M1)
}

/** On a unit's page: it has a 3D tour (GET /units/{code}/tour loads it when opened). */
export type TourBrief = { layout: string; name_ar: string; rooms: number }

/** Input of list(): the API's query parameters, already built (features/units/query.ts builds them). */
export type UnitListParams = URLSearchParams

export function unitsApi(api: ApiClient) {
  return {
    list: (params: UnitListParams, signal?: AbortSignal) => {
      const query = params.toString()
      return api.get<UnitPage>(query ? `/units?${query}` : '/units', { auth: 'optional', signal }) // for_you needs who
    },
    /** The panel's choices for one page: "الوحدات" (sale, the default) or "إيجار" (rent). */
    filters: (market: UnitMarket = 'sale', signal?: AbortSignal) =>
      api.get<UnitFilters>(market === 'sale' ? '/units/filters' : `/units/filters?market=${market}`, { signal }),
    profile: (code: string, signal?: AbortSignal) =>
      api.get<UnitProfile>(`/units/${encodeURIComponent(code)}`, { auth: true, signal }),
  }
}

export type UnitsApi = ReturnType<typeof unitsApi>
