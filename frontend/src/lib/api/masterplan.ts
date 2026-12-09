// The projects on the site and each project's 3D model from the outside (batch M1), and its live 3D model (batch
// M3). Shapes mirror backend services/masterplan.py and services/live_model.py.
//
// The model: the frames of one turn round the project, and per frame where each building's outline is and where each
// unit can be seen — every point a fraction (0–1) of the frame's width and height. The units' statuses and prices are
// never in the model: they come with the page, from the database, every time.
import type { ApiClient } from './client'
import type { UnitStatus } from './units'

export type ModelPoint = [number, number]

export type StatusCounts = { available: number; reserved: number; sold: number; total: number }
/** A still of a "views" model cut into tiles (batch M4): `${base}${level}/${x}_${y}.webp`; level 0 the full size, each
 * next one half, a tile `size` px. */
export type ModelTiles = { base: string; width: number; height: number; size: number; levels: number }
export type ModelFrame = { lg: string; sm: string; xl: string; tiles?: ModelTiles | null } // 1920, 960, 3840 wide (or the lg again)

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
  has_live: boolean // a live 3D model too (batch M3)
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

/** A building (`unit` null) — or one unit's outline (`unit`; on a turn only the townhouses) — in one frame. */
export type ModelShape = { id: string; unit: string | null; polys: ModelPoint[][]; top: ModelPoint }
/** Where a unit can be seen: frame number ("1"…) → its point; `best`: the frame that shows it best. */
export type UnitSpot = { building: string; at: Record<string, ModelPoint>; best: number | null }

export type ProjectModel = {
  mode?: 'turn' | 'views' // "views" (batch M4): a few stills to drag and zoom in, every unit its own outline
  version: number
  aspect: number
  frames: ModelFrame[]
  shapes: Record<string, ModelShape[]>
  spots: Record<string, UnitSpot>
}

/** The live model (batch M3): where the viewer loads its files from (data.json, the .glb models, the textures). */
export type LiveModel = { version: number; base_url: string } // base_url ends with "/"

/** Output: GET /projects/{code}. `model` (the frames) stays with a live model: the turn for weak devices. */
export type ProjectPage = {
  project: ProjectCard
  buildings: ProjectBuilding[]
  units: ProjectUnit[]
  model: ProjectModel | null
  live: LiveModel | null
}

/** The dashboard's view of a project's model. */
export type MasterplanRow = {
  project: string
  mode?: 'turn' | 'views' // a turn's frames, or stills from above (batch M4)
  frames: number
  version: number
  updated_at: string
  cover_url: string
  buildings: string[]
  units_placed: number
  units_total: number
  unknown_units: string[]
}

/** The dashboard's view of a project's live model. */
export type LiveModelRow = {
  project: string
  version: number
  updated_at: string
  size_mb: number
  files: number
  buildings: string[]
  units_placed: number
  units_total: number
  unknown_units: string[]
  unknown_buildings: string[]
}

export function masterplanApi(api: ApiClient) {
  const staff = (code: string) => `/staff/projects/${encodeURIComponent(code)}/masterplan`
  const live = (code: string) => `/staff/projects/${encodeURIComponent(code)}/live-model`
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
    liveInfo: (code: string, signal?: AbortSignal) => api.get<LiveModelRow | null>(live(code), { auth: true, signal }),
    liveUpload: (code: string, file: File) => {
      const form = new FormData()
      form.append('file', file)
      return api.post<LiveModelRow>(live(code), form, { auth: true })
    },
    liveRemove: (code: string) => api.post<void>(`${live(code)}/delete`, undefined, { auth: true }),
  }
}

export type MasterplanApi = ReturnType<typeof masterplanApi>
