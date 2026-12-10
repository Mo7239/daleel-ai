// Recommendations (batch R2): the home page's rows, a unit's "وحدات شبيهة", and the events the page records.
// Shapes mirror backend services/recommendations.py and services/events.py, snake_case as the API sends them.
// Anyone may ask for the rows; a signed-in customer's request carries the token, so the rows are theirs.
import type { ApiClient } from './client'
import type { UnitCard } from './units'

/** Output: one recommended unit — the usual card, and why it is here (written under the card). */
export type RecommendedCard = {
  card: UnitCard
  reason_ar: string | null // the strongest reason: "شقة غرفتين في حدود ميزانيتك"
  reasons_ar: string[] // up to two
  score: number // 0..100 (sent back with the events; never shown)
}

/** What a row is (batch R3: a market's own rows share these kinds). A row with fewer than two units is left out. */
export type HomeRowKind = 'for_you' | 'continue' | 'similar' | 'budget' | 'ready' | 'available' | 'popular'

/** The markets the home page can show: flats to buy, flats for rent, plots. */
export type HomeMarket = 'sale' | 'rent' | 'land'

/** One row. `key` is unique on the page ("for_you", "for_you_rent", "available_land"); `market` is null for
 *  "كمّل من حيث وقفت" (any market). */
export type HomeRow = { key: string; kind: HomeRowKind; market: HomeMarket | null; title_ar: string; cards: RecommendedCard[] }

/** Output: GET /recommendations/home. personalized = false for a visitor (the shared rows only). */
export type HomeFeed = { personalized: boolean; rows: HomeRow[] }

/** Output: GET /units/{code}/similar. */
export type SimilarUnits = { cards: RecommendedCard[] }

/** What the page records. Views (a unit page opened) and hearts are recorded by the API itself. */
export type EventKind = 'impression' | 'click' | 'dwell' | 'filter' | 'share' | 'ask_daleel'

/** Where on the site: "home:for_you", "home:popular_rent", "units", "similar", "unit" (lower-case letters, one
 *  optional ":"). */
export type Surface = `home:${string}` | 'units' | 'similar' | 'unit'

/** Input: one event, as POST /me/events takes it. */
export type TrackEvent = {
  kind: EventKind
  unit_code?: string
  surface?: Surface
  position?: number // the card's place in its row / page, from 0
  value?: number // dwell: seconds on the unit page
  reason?: string // the reason the card was shown with
  filters?: Record<string, string | number | boolean | string[]> // kind=filter: the units page's filters
}

export function recommendationsApi(api: ApiClient) {
  return {
    home: (signal?: AbortSignal) => api.get<HomeFeed>('/recommendations/home', { auth: 'optional', signal }),
    similar: (code: string, signal?: AbortSignal) =>
      api.get<SimilarUnits>(`/units/${encodeURIComponent(code)}/similar`, { auth: 'optional', signal }),
    /** Up to 50 at a time. `keepalive`: the tab is closing — the browser still delivers it. */
    events: (events: TrackEvent[], keepalive = false) =>
      api.post<{ recorded: number }>('/me/events', { events }, { auth: true, keepalive }),
  }
}

export type RecommendationsApi = ReturnType<typeof recommendationsApi>
