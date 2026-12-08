// The projects on the site and each project's 3D model from the outside (batch M1). Shapes mirror backend
// services/masterplan.py.
//
// The model: the frames of one turn round the project, and per frame where each building's outline is and where each
// unit can be seen — every point a fraction (0–1) of the frame's width and height. The units' statuses and prices are
// never in the model: they come with the page, from the database, every time.
import type { ApiClient } from './client'
import type { UnitStatus } from './units'

export type ModelPoint = [number, number]

export type StatusCounts = { available: number; reserved: number; sold: number; total: number }
export type ModelFrame = { lg: string; sm: string; xl: string } // 1920, 960, and 3840 wide for zooming in (or the lg again)

export type ProjectPhase = {
  code: string
  name_ar: string
  construction_ar: string
  construction_pct: number
  delivery: string // ISO date
  counts: StatusCounts
}

/** One project on "المشاريع". */
export type ProjectCard = {
  code: string
  name_ar: string
  developer_ar: string
  location_ar: string
  governorate_ar: string
  total_area_feddan: number | null
  counts: StatusCounts
  price_from: number | null
  phases: ProjectPhase[]
  cover_url: string | null
  has_model: boolean
  turn: ModelFrame[] // the model's frames (empty without one): cards and the home page turn it
}

export type ProjectBuilding = {
  code: string
  label_ar: string
  phase: string
  floors: number
  counts: StatusCounts
  price_from: number | null
}

export type ProjectUnit = {
  code: string
  building: string
  floor: number
  unit_type: string
  type_ar: string
  bedrooms: number
  bathrooms: number
  area_m2: number
  garden_m2: number
  view_ar: string
  finishing_ar: string
  delivery: string
  status: UnitStatus
  status_ar: string
  price_egp: number | null // available and may be said only
  list_price_egp: number | null // before a live offer
  has_tour: boolean
}

/** A building — or one townhouse (`unit`) — in one frame. */
export type ModelShape = { id: string; unit: string | null; polys: ModelPoint[][]; top: ModelPoint }
/** Where a unit can be seen: frame number ("1"…) → its point; `best`: the frame that shows it best. */
export type UnitSpot = { building: string; at: Record<string, ModelPoint>; best: number | null }

export type ProjectModel = {
  version: number
  aspect: number
  frames: ModelFrame[]
  shapes: Record<string, ModelShape[]>
  spots: Record<string, UnitSpot>
}

/** Output: GET /projects/{code}. */
export type ProjectPage = { project: ProjectCard; buildings: ProjectBuilding[]; units: ProjectUnit[]; model: ProjectModel | null }

/** The dashboard's view of a project's model. */
export type MasterplanRow = {
  project: string
  frames: number
  version: number
  updated_at: string
  cover_url: string
  buildings: string[]
  units_placed: number
  units_total: number
  unknown_units: string[]
}

export function masterplanApi(api: ApiClient) {
  const staff = (code: string) => `/staff/projects/${encodeURIComponent(code)}/masterplan`
  return {
    /** "المشاريع": anyone. */
    projects: (signal?: AbortSignal) => api.get<ProjectCard[]>('/projects', { signal }),
    /** A project's page with its model: anyone. */
    project: (code: string, signal?: AbortSignal) => api.get<ProjectPage>(`/projects/${encodeURIComponent(code)}`, { signal }),
    info: (code: string, signal?: AbortSignal) => api.get<MasterplanRow | null>(staff(code), { auth: true, signal }),
    upload: (code: string, file: File) => {
      const form = new FormData()
      form.append('file', file)
      return api.post<MasterplanRow>(staff(code), form, { auth: true })
    },
    remove: (code: string) => api.post<void>(`${staff(code)}/delete`, undefined, { auth: true }),
  }
}

export type MasterplanApi = ReturnType<typeof masterplanApi>
