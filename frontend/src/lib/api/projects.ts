// The admin's "المشاريع" and the project picker (/api/v1/staff/projects). Shapes mirror backend
// services/projects_desk.py. One project = one market: a compound with flats for sale and for rent is two projects.
import type { ApiClient } from './client'
import type { Pin, PinIn } from './places'

export type Market = 'sale' | 'rent' | 'land'
export type ConstructionStatus = 'ready' | 'under_construction' | 'off_plan'
export type ProjectState = 'ready' | 'preparing' | 'failed' | 'waiting'

export const MARKET_AR: Record<Market, string> = { sale: 'تمليك', rent: 'إيجار', land: 'أراضي' }

/** Egypt's 27 governorates, in the order people usually look for them. */
export const GOVERNORATES: [string, string][] = [
  ['cairo', 'القاهرة'], ['giza', 'الجيزة'], ['alexandria', 'الإسكندرية'], ['qalyubia', 'القليوبية'],
  ['dakahlia', 'الدقهلية'], ['sharqia', 'الشرقية'], ['gharbia', 'الغربية'], ['monufia', 'المنوفية'],
  ['kafr_el_sheikh', 'كفر الشيخ'], ['beheira', 'البحيرة'], ['damietta', 'دمياط'], ['port_said', 'بورسعيد'],
  ['ismailia', 'الإسماعيلية'], ['suez', 'السويس'], ['fayoum', 'الفيوم'], ['beni_suef', 'بني سويف'],
  ['minya', 'المنيا'], ['assiut', 'أسيوط'], ['sohag', 'سوهاج'], ['qena', 'قنا'], ['luxor', 'الأقصر'],
  ['aswan', 'أسوان'], ['red_sea', 'البحر الأحمر'], ['new_valley', 'الوادي الجديد'], ['matrouh', 'مطروح'],
  ['north_sinai', 'شمال سيناء'], ['south_sinai', 'جنوب سيناء'],
]

export type ProjectRow = {
  code: string
  name: string
  developer: string
  market: Market
  market_ar: string
  governorate: string
  governorate_ar: string
  city: string
  area: string
  prefix: string | null // null: the first project (its units keep "A-019")
  example_code: string
  state: ProjectState
  state_ar: string
  listings: number
  documents: number
  main: boolean
  can_delete: boolean
  delete_blocked_ar: string | null
  pin?: Pin | null // where it is on the map; null: not pinned yet (batch T1)
  total_area_feddan?: number | null
  construction?: ConstructionStatus | null // sale: its first phase (the edit form starts from these)
  delivery?: string | null
}

export type ProjectsBoard = { rows: ProjectRow[]; counts: Record<'all' | Market, number> }

/** One entry of the picker. `takes_listings`: ready AND its market's listing form exists. */
export type ProjectOption = {
  code: string
  name: string
  market: Market
  market_ar: string
  place_ar: string
  ready: boolean
  takes_listings: boolean
  why_not_ar: string | null
  main: boolean
}

/** Input of create(). `construction` + `delivery` only for a sale project. */
export type NewProject = {
  market: Market
  name: string
  developer: string
  governorate: string
  city: string
  area: string
  prefix: string
  total_area_feddan?: string | null
  construction?: ConstructionStatus | null
  delivery?: string | null
  place?: PinIn | null // its pin (the form asks for it; batch T1)
}

/** Input of edit(): everything but the market and the prefix. `place` null: the pin stays. */
export type ProjectEdit = Omit<NewProject, 'market' | 'prefix'>

export function projectsApi(api: ApiClient) {
  const one = (code: string) => `/staff/projects/${encodeURIComponent(code)}`
  return {
    board: (signal?: AbortSignal) => api.get<ProjectsBoard>('/staff/projects', { auth: true, signal }),
    options: (market?: Market, signal?: AbortSignal) =>
      api.get<ProjectOption[]>(`/staff/projects/options${market ? `?market=${market}` : ''}`, { auth: true, signal }),
    create: (body: NewProject) => api.post<ProjectRow>('/staff/projects', body, { auth: true }),
    edit: (code: string, body: ProjectEdit) => api.request<ProjectRow>('PATCH', one(code), { auth: true, body }),
    remove: (code: string, confirm: string) => api.post<void>(`${one(code)}/delete`, { confirm }, { auth: true }),
    addBuilding: (code: string, building: string) => api.post<{ id: string; code: string }>(`${one(code)}/buildings`, { code: building }, { auth: true }),
  }
}

export type ProjectsApi = ReturnType<typeof projectsApi>
