// The units page's state lives in the URL (?type=apartment_3br&price_max=9500000&page=2): a filtered list can be
// shared, bookmarked, refreshed, and the Back button undoes the last filter. This file is the ONE translation:
//
//   page URL  ⇄  UnitQuery (what the page works with)  →  API parameters (what /api/v1/units expects)
//
// Anything odd in a URL someone typed (an unknown sort, "page=-3", "price_max=abc") is dropped, never an error.
// The default sort depends on who looks: "الأنسب ليك" (for_you) for a signed-in customer, the cheapest first for a
// visitor (who can't have for_you: a URL carrying it reads as the cheapest first).
// Two pages share it (batch R1): "الوحدات" (/units, for sale) and "إيجار" (/rent, the price a monthly rent). The
// page is the market — never a URL parameter — so a link can't mix them; "إيجار" has no "الأنسب ليك" and no phases.
// "أراضي" (/lands, batch L1) is the third: plots, filtered by use and utilities instead of a flat's facts.
import type { TrackEvent, UnitMarket, UnitSort } from '@/lib/api'

/** The floor choices the panel offers (the API gets them as floor_min / floor_max). */
export const FLOOR_BANDS = {
  ground: { label: 'أرضي', min: 0, max: 0 },
  low: { label: '1 - 3', min: 1, max: 3 },
  mid: { label: '4 - 7', min: 4, max: 7 },
  high: { label: '8 وأعلى', min: 8, max: null },
} as const
export type FloorBand = keyof typeof FLOOR_BANDS

export const SORTS: Record<UnitSort, string> = {
  for_you: 'الأنسب ليك',
  price_asc: 'الأرخص الأول',
  price_desc: 'الأغلى الأول',
  area_desc: 'الأكبر مساحة',
  delivery_asc: 'الأقرب تسليمًا',
}
export const DEFAULT_SORT: UnitSort = 'price_asc'
export const SIGNED_IN_SORT: UnitSort = 'for_you'

/** The sorts this person may pick on this page (a visitor has no "الأنسب ليك"; every market's page has it since
 *  batch R3). */
export function sortsFor(signedIn: boolean, market: UnitMarket = 'sale'): [UnitSort, string][] {
  return (Object.entries(SORTS) as [UnitSort, string][])
    .filter(([value]) => signedIn || value !== 'for_you')
    .map(([value, label]) => [value, market !== 'sale' && value === 'delivery_asc' ? 'المتاحة الأول' : label])
}

/** What the page works with. Empty list / null / false = that filter is off. */
export type UnitQuery = {
  governorates: string[] // batch R1: where (any of them)
  projects: string[] // project codes (any of them)
  furnishing: string | null // a rental's (the rent page only)
  landUses: string[] // a plot's use (the lands page only)
  utilities: string | null
  types: string[]
  phases: string[]
  views: string[]
  finishing: string | null
  priceMin: number | null
  priceMax: number | null
  areaMin: number | null
  areaMax: number | null
  floor: FloorBand | null
  garden: boolean
  ready: boolean
  sort: UnitSort
  page: number
}

export const EMPTY_QUERY: UnitQuery = {
  governorates: [],
  projects: [],
  furnishing: null,
  landUses: [],
  utilities: null,
  types: [],
  phases: [],
  views: [],
  finishing: null,
  priceMin: null,
  priceMax: null,
  areaMin: null,
  areaMax: null,
  floor: null,
  garden: false,
  ready: false,
  sort: DEFAULT_SORT,
  page: 1,
}

const positive = (raw: string | null): number | null => {
  if (raw === null || !/^\d+$/.test(raw)) return null
  const n = Number(raw)
  return n > 0 ? n : null
}
const isSort = (raw: string | null): raw is UnitSort => raw !== null && raw in SORTS
const isBand = (raw: string | null): raw is FloorBand => raw !== null && raw in FLOOR_BANDS
const unique = (values: string[]) => [...new Set(values.filter(Boolean))]

/** Input: the page URL's search params, and the sort when the URL names none. Output: the query (invalid parts
 *  dropped; for_you only when it is the default, i.e. for a signed-in customer). */
export function parseQuery(params: URLSearchParams, defaultSort: UnitSort = DEFAULT_SORT): UnitQuery {
  const raw = params.get('sort')
  const sort = raw === 'for_you' && defaultSort !== 'for_you' ? null : raw
  const floor = params.get('floor')
  return {
    governorates: unique(params.getAll('governorate')),
    projects: unique(params.getAll('project').map((p) => p.toUpperCase())),
    furnishing: params.get('furnishing') || null,
    landUses: unique(params.getAll('land_use')),
    utilities: params.get('utilities') || null,
    types: unique(params.getAll('type')),
    phases: unique(params.getAll('phase')),
    views: unique(params.getAll('view')),
    finishing: params.get('finishing') || null,
    priceMin: positive(params.get('price_min')),
    priceMax: positive(params.get('price_max')),
    areaMin: positive(params.get('area_min')),
    areaMax: positive(params.get('area_max')),
    floor: isBand(floor) ? floor : null,
    garden: params.get('garden') === '1',
    ready: params.get('ready') === '1',
    sort: isSort(sort) ? sort : defaultSort,
    page: positive(params.get('page')) ?? 1,
  }
}

/** Input: the query (and the default sort). Output: the page URL's search params — only what differs from the
 *  defaults (short URLs). */
export function toSearch(q: UnitQuery, defaultSort: UnitSort = DEFAULT_SORT): URLSearchParams {
  const out = new URLSearchParams()
  places(q, out)
  q.types.forEach((t) => out.append('type', t))
  q.phases.forEach((p) => out.append('phase', p))
  q.views.forEach((v) => out.append('view', v))
  if (q.finishing) out.set('finishing', q.finishing)
  if (q.priceMin) out.set('price_min', String(q.priceMin))
  if (q.priceMax) out.set('price_max', String(q.priceMax))
  if (q.areaMin) out.set('area_min', String(q.areaMin))
  if (q.areaMax) out.set('area_max', String(q.areaMax))
  if (q.floor) out.set('floor', q.floor)
  if (q.garden) out.set('garden', '1')
  if (q.ready) out.set('ready', '1')
  if (q.sort !== defaultSort) out.set('sort', q.sort)
  if (q.page > 1) out.set('page', String(q.page))
  return out
}

/** The governorates, projects and furnishing (the page URL and the API use the same names). */
function places(q: UnitQuery, out: URLSearchParams) {
  q.governorates.forEach((g) => out.append('governorate', g))
  q.projects.forEach((p) => out.append('project', p))
  if (q.furnishing) out.set('furnishing', q.furnishing)
  q.landUses.forEach((u) => out.append('land_use', u))
  if (q.utilities) out.set('utilities', q.utilities)
}

/** Input: the query and the page's market. Output: /api/v1/units parameters (the API's own names: floor band →
 *  floor_min/max ...). */
export function toApiParams(q: UnitQuery, market: UnitMarket = 'sale'): URLSearchParams {
  const out = new URLSearchParams()
  if (market !== 'sale') out.set('market', market)
  places(q, out)
  q.types.forEach((t) => out.append('type', t))
  q.phases.forEach((p) => out.append('phase', p))
  q.views.forEach((v) => out.append('view', v))
  if (q.finishing) out.set('finishing', q.finishing)
  if (q.priceMin) out.set('price_min', String(q.priceMin))
  if (q.priceMax) out.set('price_max', String(q.priceMax))
  if (q.areaMin) out.set('area_min', String(q.areaMin))
  if (q.areaMax) out.set('area_max', String(q.areaMax))
  if (q.floor) {
    const band = FLOOR_BANDS[q.floor]
    out.set('floor_min', String(band.min))
    if (band.max !== null) out.set('floor_max', String(band.max))
  }
  if (q.garden) out.set('garden', 'true')
  if (q.ready) out.set('ready', 'true')
  out.set('sort', q.sort)
  out.set('page', String(q.page))
  return out
}

/** A filter changed: every other filter stays, and the list goes back to page 1 (page 4 may not exist anymore). */
export function withFilter(q: UnitQuery, change: Partial<Omit<UnitQuery, 'page'>>): UnitQuery {
  return { ...q, ...change, page: 1 }
}

/** How many filters are on (the "الفلاتر · 3" button on phones). Sort and page are not filters. */
export function activeCount(q: UnitQuery): number {
  return (
    q.governorates.length +
    q.projects.length +
    Number(q.furnishing !== null) +
    q.landUses.length +
    Number(q.utilities !== null) +
    q.types.length +
    q.phases.length +
    q.views.length +
    Number(q.finishing !== null) +
    Number(q.priceMin !== null || q.priceMax !== null) +
    Number(q.areaMin !== null || q.areaMax !== null) +
    Number(q.floor !== null) +
    Number(q.garden) +
    Number(q.ready)
  )
}

/** Add `value` if missing, remove it if there (a multi-choice chip). */
export function toggle(list: string[], value: string): string[] {
  return list.includes(value) ? list.filter((v) => v !== value) : [...list, value]
}

/** 1 … 4 5 [6] 7 8 … 12: the first, the last, and two on each side of the current page. */
export function pageNumbers(page: number, pages: number): (number | 'gap')[] {
  const shown = new Set([1, pages, page - 2, page - 1, page, page + 1, page + 2].filter((n) => n >= 1 && n <= pages))
  const sorted = [...shown].sort((a, b) => a - b)
  return sorted.flatMap((n, i) => (i > 0 && n - (sorted[i - 1] ?? n) > 1 ? ['gap' as const, n] : [n]))
}

/** Input: the query. Output: the "filter" event (the filters the customer uses tell the recommender their taste),
 *  or null when no filter is on (the sort alone says little). Same names as the API's parameters. */
export function filterEvent(q: UnitQuery, market: UnitMarket = 'sale'): TrackEvent | null {
  // the recommender learns a buyer's taste from the sale page only (a monthly rent is not a budget)
  if (market !== 'sale' || activeCount(q) === 0) return null
  const api = toApiParams(q)
  const filters: NonNullable<TrackEvent['filters']> = {}
  for (const key of ['type', 'phase', 'view']) {
    const all = api.getAll(key)
    if (all.length) filters[key] = all
  }
  for (const key of ['finishing', 'sort']) {
    const v = api.get(key)
    if (v) filters[key] = v
  }
  for (const key of ['price_min', 'price_max', 'area_min', 'area_max', 'floor_min', 'floor_max']) {
    const v = api.get(key)
    if (v) filters[key] = Number(v)
  }
  if (q.garden) filters.garden = true
  if (q.ready) filters.ready = true
  return { kind: 'filter', surface: 'units', filters }
}
